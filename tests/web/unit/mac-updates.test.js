import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {EventEmitter} from "node:events";
import {mkdtempSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {updates, newer, addUpdateCheck} from "../../../packaging/macos/updates.cjs";

test("only strictly newer stable versions qualify", () => {
  assert.ok(newer("1.10.0", "1.9.9"));
  for (const v of ["1.9.9", "0.99.99", "2.0.0-rc1", "../main", "2.0.0/extra"]) {
    assert.equal(newer(v, "1.9.9"), false);
  }
});

function fixture(t, signed, transfer, writable = () => true) {
  const dir = mkdtempSync(join(tmpdir(), "reflexio-update-"));
  t.after(() => rmSync(dir, {recursive:true, force:true}));
  const calls = [];
  const arch = process.arch === "x64" ? "x86_64" : process.arch;
  const base = "Reflexio-Agent-" + arch;
  const updater = Object.assign(new EventEmitter(), {
    setFeedURL: feed => calls.push(feed), checkForUpdates: () => calls.push("download"),
  });
  const windows = [];
  class BrowserWindow extends EventEmitter {
    constructor() {
      super();
      windows.push(this);
      this.webContents = Object.assign(new EventEmitter(), {
        ipc:new EventEmitter(), setWindowOpenHandler() {},
        send: (_, state) => { this.state = state; },
      });
    }
    loadFile() { queueMicrotask(() => this.webContents.emit("did-finish-load")); }
    isMinimized() { return false; }
    show() {}
    showInactive() { this.inactive = true; }
    focus() { this.focused = true; }
    close() { this.emit("closed"); }
    click(action = this.state.action) { this.webContents.ipc.emit("update-action", {}, action); }
  }
  const electron = {
    app: {getPath: () => dir, getVersion: () => "1.0.0"},
    BrowserWindow, autoUpdater: updater, dialog: {},
    shell: {openExternal: async url => calls.push(url)},
  };
  const release = {tag_name:"v1.1.0", assets:[{name:base+".json"}, {name:base+".zip"}]};
  const menu = () => updates(electron, () => calls.push("restart"), () => calls.push("changed"), () => signed, async (url, options) => {
    if (transfer && !url.endsWith("/latest")) return transfer(url, options);
    calls.push("request");
    return {ok:true, json:async () => release};
  }, writable, async () => {});
  return {calls, updater, menu, release, base, windows, dir};
}

test("automatic checks offer release notes and require confirmation before downloading", async t => {
  const {calls, updater, menu, base, windows} = fixture(t,true);
  const {manual, checkbox: automatic, deferred} = menu();
  assert.equal(automatic.checked,true);
  automatic.click({checked:true});
  await new Promise(resolve => setImmediate(resolve));
  const [win] = windows;
  assert.match(win.state.title, /1.1.0/);
  assert.match(win.state.detail, /1.0.0/);
  assert.equal(win.state.action, "Update and Restart");
  win.click("details");
  assert.deepEqual(calls, ["request", "changed", "https://github.com/ReflexioAI/reflexio-agent/releases/tag/v1.1.0"]);
  win.click();
  win.click("Update and Restart");
  assert.deepEqual(calls.slice(3), [{
    url:"https://github.com/ReflexioAI/reflexio-agent/releases/download/v1.1.0/"+base+".json",
    serverType:"json",
  }, "download"]);
  updater.emit("update-available");
  assert.match(win.state.title, /Downloading/);
  assert.match(win.state.detail, /minute/);
  win.close();
  await manual.click();
  await Promise.resolve();
  assert.match(windows.at(-1).state.title, /Downloading/);
  updater.emit("update-downloaded");
  assert.equal(calls.at(-1),"restart");
  assert.match(windows.at(-1).state.title, /Restarting/);
  deferred("Service is busy");
  assert.equal(windows.at(-1).state.detail, "Service is busy");
  assert.equal(windows.at(-1).state.action, "Restart Now");
  windows.at(-1).click();
  assert.deepEqual(calls.slice(5), ["restart", "restart"]);
});

test("disabled setting persists and a manual preview check only opens GitHub", async t => {
  const {calls, menu, release, windows} = fixture(t,false);
  menu().automatic(false);
  const {manual, checkbox: automatic} = menu();
  assert.equal(automatic.checked,false);
  assert.deepEqual(calls,[]);
  await manual.click();
  assert.equal(windows[0].state.action, "View Release");
  windows[0].click();
  assert.equal(calls.at(-1),"https://github.com/ReflexioAI/reflexio-agent/releases/tag/v1.1.0");
  windows[0].close();
  release.draft = true;
  await manual.click();
  assert.match(windows[1].state.detail,/No newer/);
  windows[1].click();
  assert.ok(!calls.includes("download"));
});

test("dismissal leaves the app alone and download errors allow a fresh check", async t => {
  const {calls, updater, menu, windows} = fixture(t,true);
  const {manual} = menu();
  await manual.click();
  windows[0].close();
  assert.deepEqual(calls, ["request"]);
  await manual.click();
  windows[1].click();
  updater.emit("error", new Error());
  assert.equal(windows[1].state.action, "Try Again");
  windows[1].click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(windows[1].state.action, "Update and Restart");
  windows[1].click();
  updater.emit("update-not-available");
  assert.equal(windows[1].state.action, "Done");
  assert.ok(!calls.includes("restart"));
});

test("application menu shares the tray check and preserves native actions", async t => {
  const {menu, calls, windows} = fixture(t, true);
  const {manual} = menu();
  const submenu = {
    items: [{role:"about"}, {type:"separator"}, {role:"quit"}],
    insert(index, item) { this.items.splice(index, 0, item); },
  };
  const original = {items:[{role:"appmenu", submenu}, {role:"editmenu"}]};
  const Menu = {
    getApplicationMenu: () => original,
    setApplicationMenu: value => assert.equal(value, original),
  };
  addUpdateCheck({Menu, MenuItem: class { constructor(item) { Object.assign(this, item); } }}, manual);
  assert.deepEqual(submenu.items.map(i => i.role || i.label || i.type),
    ["about", "Check for Updates…", "separator", "quit"]);
  const checking = submenu.items[1].click();
  await Promise.resolve();
  assert.match(windows[0].state.title, /Checking/);
  manual.click();
  await checking;
  manual.click();
  assert.equal(windows.length, 1);
  assert.ok(windows[0].focused);
  assert.equal(calls.filter(c => c === "request").length, 1);
  assert.deepEqual(calls, ["request"]);
});

test("tray and settings share the preference across launches", t => {
  const {calls, menu} = fixture(t, false);
  const {checkbox, automatic} = menu();
  checkbox.click({checked:false});
  assert.equal(automatic(), false);
  assert.deepEqual(calls, ["changed"]);
  automatic(true);
  assert.equal(menu().checkbox.checked, true);
  assert.equal(calls.at(-1), "request");
});

function staged(t, request = async () => new Response("archive"), writable) {
  const f = fixture(t, true, request, writable);
  Object.assign(f.release.assets[1], {
    size:7, digest:"sha256:" + createHash("sha256").update("archive").digest("hex")
  });
  const menu = f.menu();
  t.after(() => f.updater.emit("error", Error("cleanup")));
  return {...f,...menu};
}

async function waitFor(test) {
  for (let i=0; i<500; i++) {
    if (test()) return;
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  assert.fail("Timed out");
}

test("background stages a private feed, waits for restart, and retries after busy service", async t => {
  const {automatic, manual, calls, updater, windows} = staged(t);
  automatic(true);
  await waitFor(() => calls.includes("download"));
  assert.equal(windows.length,0);
  const feed = calls.find(c=>c.url);
  const origin = new URL(feed.url).origin;
  assert.equal(new URL(origin).hostname, "127.0.0.1");
  assert.equal((await fetch(origin+"/file")).status, 404);
  const update = (await (await fetch(feed.url)).json()).releases[0].updateTo;
  assert.equal(update.version,"1.1.0");
  assert.equal(await (await fetch(update.url)).text(),"archive");
  updater.emit("update-downloaded");
  await Promise.resolve();
  const win = windows.at(-1);
  assert.equal(win.inactive,true);
  assert.equal(win.state.secondary,"Later");
  assert.ok(!calls.includes("restart"));
  win.close();
  await manual.click();
  await Promise.resolve();
  assert.equal(windows.at(-1).state.action, "Restart Now");
  windows.at(-1).click();
  assert.equal(calls.at(-1),"restart");
  await assert.rejects(fetch(feed.url));
});

test("manual progress can be hidden, bad digest offers retry, cached ZIP avoids retransfer", async t => {
  let attempt = 0;
  const {automatic, manual, calls, updater, windows} = staged(t, async () => {
    attempt++;
    if (attempt === 1) return new Response("damaged");
    return new Response(new ReadableStream({start(stream) {
      stream.enqueue(Buffer.from("arc"));
      setTimeout(()=>{ stream.enqueue(Buffer.from("hive")); stream.close(); },150);
    }}));
  });
  automatic(false);
  await manual.click();
  const [win] = windows;
  assert.equal(win.state.action,"Download Update");
  win.click();
  await waitFor(()=>win.state.action === "Try Again");
  assert.ok(!calls.includes("download"));
  win.click();
  await waitFor(()=>win.state.action === "Download Update");
  win.click();
  await waitFor(()=>win.state.progress === 3/7);
  assert.equal(win.state.secondary,"Continue in Background");
  win.close();
  await waitFor(()=>calls.includes("download"));
  updater.emit("error", Error("native failed"));
  await waitFor(()=>windows.at(-1).state?.action === "Try Again");
  assert.ok(windows.at(-1).inactive);
  windows.at(-1).click();
  await waitFor(()=>windows.at(-1).state.action === "Download Update");
  windows.at(-1).click();
  await waitFor(()=>calls.filter(c=>c==="download").length===2);
  assert.equal(attempt,2);
  updater.emit("update-downloaded");
  assert.ok(!calls.includes("restart"));
});

test("disabling automatic updates stops an active background transfer", async t => {
  let active;
  const {automatic, manual, windows, calls} = staged(t, async (_, {signal}) => {
    active = signal;
    return new Promise((_, reject)=>signal.addEventListener("abort",()=>reject(signal.reason)));
  });
  automatic(true);
  await waitFor(()=>active);
  await manual.click();
  automatic(false);
  assert.ok(active.aborted);
  await waitFor(()=>windows[0].state.action === "Download Update");
  assert.equal(windows[0].state.title,"Background download stopped");
  assert.ok(!calls.includes("download"));
});

test("administrator authorization is deferred until deliberate confirmation", async t=>{
  const {automatic, windows, calls, updater, manual, restartPrepared} = staged(t,undefined,()=>false);
  automatic(true);
  await waitFor(()=>windows[0]?.state?.action === "Continue");
  assert.ok(!calls.includes("download"));
  windows[0].close();
  automatic(true);
  await manual.click();
  await waitFor(()=>windows[1]?.state?.action === "Continue");
  assert.equal(calls.filter(x=>x==="request").length,1);
  windows[1].click();
  await waitFor(()=>calls.includes("download"));
  updater.emit("update-downloaded");
  assert.ok(!calls.includes("restart"));
  windows[1].close();
  assert.equal(restartPrepared(),true);
  assert.equal(calls.at(-1),"restart");
});

test("a scheduled check can replace a dismissed authorization prompt",async t=>{
  const {automatic, windows, release} = staged(t,undefined,()=>false);
  automatic(true);
  await waitFor(()=>windows[0]?.state?.action === "Continue");
  windows[0].close();
  release.tag_name = "v1.2.0";
  const future = Date.now()+7*3600000;
  t.mock.method(Date,"now",()=>future);
  automatic(true);
  await waitFor(()=>windows[1]?.state?.action === "Continue");
});

test("hiding a manual download still shows the required authorization step",async t=>{
  const {manual, windows} = staged(t,undefined,()=>false);
  await manual.click();
  windows[0].click("Download Update");
  windows[0].close();
  await waitFor(()=>windows[1]?.state?.action === "Continue");
  assert.equal(windows[1].inactive,true);
});
