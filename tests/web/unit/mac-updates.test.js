import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {EventEmitter} from "node:events";
import {mkdtempSync, rmSync, writeFileSync} from "node:fs";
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
  const powerMonitor = Object.assign(new EventEmitter(), {getSystemIdleState: () => "active"});
  const electron = {
    app: {getPath: () => dir, getVersion: () => "1.0.0"},
    BrowserWindow, autoUpdater: updater, dialog: {}, powerMonitor,
    shell: {openExternal: async url => calls.push(url)},
  };
  const release = {tag_name:"v1.1.0", assets:[{name:base+".json"}, {name:base+".zip"}]};
  const menu = () => updates(electron, () => calls.push("restart"), () => calls.push("changed"), () => signed, async (url, options) => {
    if (transfer && !url.endsWith("/latest")) return transfer(url, options);
    calls.push("request");
    return {ok:true, json:async () => release};
  }, writable, async () => {});
  return {calls, updater, menu, release, base, windows, dir, powerMonitor};
}

const flush = () => new Promise(resolve => setImmediate(resolve));
const interval = 6 * 3600000;

test("startup and six-hour polls invite once, then respect a day of reminders", async t => {
  t.mock.timers.enable({apis:["Date", "setTimeout"]});
  const {menu, calls, windows, release} = fixture(t,true);
  menu();
  t.mock.timers.tick(14999);
  assert.deepEqual(calls, []);
  t.mock.timers.tick(1);
  await flush();
  assert.equal(windows.length, 1);
  assert.equal(windows[0].inactive, true);
  assert.equal(windows[0].state.secondary, "Remind Me Later");
  t.mock.timers.tick(interval);
  await flush();
  assert.deepEqual(calls, ["request"]);
  windows[0].close();
  for (let i=0; i<4; i++) {
    t.mock.timers.tick(interval);
    await flush();
    assert.equal(windows.length, i === 3 ? 2 : 1);
  }
  windows[1].close();
  release.tag_name = "v1.2.0";
  t.mock.timers.tick(interval);
  await flush();
  assert.match(windows[2].state.title, /1\.2\.0/);
  assert.equal(calls.filter(c => c === "request").length, 6);
});

test("dismissal survives a relaunch, but never blocks a manual check", async t => {
  const {menu, windows, dir} = fixture(t,true);
  const reminder = join(dir, "update-reminder.json");
  writeFileSync(reminder, "{");
  menu().automatic(true);
  await flush();
  windows[0].close();
  const {automatic, manual} = menu();
  automatic(true);
  await flush();
  assert.equal(windows.length, 1);
  await manual.click();
  assert.equal(windows.length, 2);
  assert.equal(windows[1].state.action, "Update and Restart");
});

test("wake checks only when overdue, waits for unlock and respects opt-out", async t => {
  t.mock.timers.enable({apis:["Date", "setTimeout"]});
  const {menu, calls, windows, powerMonitor, release} = fixture(t,true);
  const {automatic} = menu();
  release.prerelease = true;
  t.mock.timers.tick(15000);
  await flush();
  powerMonitor.emit("resume");
  assert.deepEqual(calls, ["request"]);
  assert.equal(windows.length, 0);
  release.prerelease = false;
  powerMonitor.getSystemIdleState = () => "locked";
  t.mock.timers.setTime(Date.now() + interval * 3);
  powerMonitor.emit("resume");
  assert.deepEqual(calls, ["request"]);
  powerMonitor.getSystemIdleState = () => "active";
  powerMonitor.emit("unlock-screen");
  powerMonitor.emit("resume");
  await flush();
  assert.equal(windows.length, 1);
  windows[0].close();
  automatic(false);
  t.mock.timers.tick(interval);
  powerMonitor.emit("resume");
  assert.deepEqual(calls, ["request", "request"]);
});

test("a Mac locked during verification defers the invitation until unlock", async t => {
  const {promise, resolve} = Promise.withResolvers();
  const {menu, windows, powerMonitor} = fixture(t, promise);
  menu().automatic(true);
  await flush();
  powerMonitor.getSystemIdleState = () => "locked";
  resolve(true);
  await flush();
  assert.equal(windows.length, 0);
  powerMonitor.getSystemIdleState = () => "active";
  powerMonitor.emit("unlock-screen");
  await flush();
  assert.equal(windows.length, 1);
  assert.equal(windows[0].inactive, true);
});

test("manual checks share a poll and closing during verification leaves no stuck prompt", async t => {
  const {promise, resolve} = Promise.withResolvers();
  const {menu, windows, calls} = fixture(t, promise);
  const {automatic, manual} = menu();
  automatic(true);
  await flush();
  await manual.click();
  windows[0].close();
  resolve(true);
  await flush();
  assert.deepEqual(calls, ["request"]);
  assert.equal(windows.length, 1);
  automatic(true);
  await flush();
  assert.equal(windows[1].state.action, "Update and Restart");
});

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
  assert.match(windows[0].state.detail, /couldn’t be verified/);
  windows[0].click();
  assert.equal(calls.at(-1),"https://github.com/ReflexioAI/reflexio-agent/releases/tag/v1.1.0");
  windows[0].close();
  release.draft = true;
  await manual.click();
  assert.match(windows[1].state.detail,/No newer/);
  windows[1].click();
  assert.ok(!calls.includes("download"));
});

test("an unverifiable copy offers the matching official installer only after a click", async t => {
  const {calls, menu, base, release, windows} = fixture(t, false);
  const name = base + "-1.1.0.dmg";
  release.assets.push({name, browser_download_url:"https://example.com/untrusted"});
  const {manual} = menu();
  await manual.click();
  const [win] = windows;
  assert.deepEqual(calls, ["request"]);
  assert.match(win.state.detail, /couldn’t be verified/);
  assert.match(win.state.detail, /replace it in Applications/);
  assert.equal(win.state.action, "Download Installer");
  win.click("Download Update");
  assert.deepEqual(calls, ["request"]);
  win.click();
  assert.equal(calls.at(-1), "https://github.com/ReflexioAI/reflexio-agent/releases/download/v1.1.0/" + name);
  win.close();
  release.assets = [{name:base+"-1.0.0.dmg"}];
  await manual.click();
  assert.equal(windows[1].state.action, "View Release");
  assert.match(windows[1].state.detail, /in-app update isn’t available/);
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

test("scheduled signed updates wait for approval before staging and can finish in the background", async t => {
  let transfers = 0;
  const {automatic, manual, calls, updater, windows, deferred} = staged(t, async () => {
    transfers++;
    return new Response("archive");
  });
  automatic(true);
  await flush();
  assert.equal(transfers,0);
  assert.equal(windows[0].inactive,true);
  assert.equal(windows[0].state.notes,true);
  assert.equal(windows[0].state.action,"Download Update");
  assert.equal(windows[0].state.secondary,"Remind Me Later");
  windows[0].click();
  assert.equal(windows[0].state.secondary,"Continue in Background");
  windows[0].close();
  automatic(false);
  await waitFor(() => calls.includes("download"));
  assert.equal(transfers,1);
  assert.equal(windows.length,1);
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
  deferred("The service is busy.");
  assert.match(windows.at(-1).state.detail,/current tasks/);
  windows.at(-1).click();
  assert.equal(calls.filter(c => c === "restart").length, 2);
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

test("disabling checks during signature verification suppresses the invitation", async t => {
  const {promise, resolve} = Promise.withResolvers();
  const {menu, windows, calls} = fixture(t, promise);
  const {automatic, manual} = menu();
  automatic(true);
  await flush();
  automatic(false);
  resolve(true);
  await flush();
  assert.equal(windows.length, 0);
  assert.deepEqual(calls, ["request"]);
  await manual.click();
  assert.equal(windows[0].state.secondary,"Later");
});

test("administrator authorization is deferred until deliberate confirmation", async t=>{
  const {automatic, windows, calls, updater, manual, restartPrepared} = staged(t,undefined,()=>false);
  automatic(true);
  await flush();
  windows[0].click();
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
  await flush();
  windows[0].click();
  await waitFor(()=>windows[0]?.state?.action === "Continue");
  windows[0].close();
  release.tag_name = "v1.2.0";
  const future = Date.now()+7*3600000;
  t.mock.method(Date,"now",()=>future);
  automatic(true);
  await waitFor(()=>windows[1]?.state?.action === "Download Update");
  assert.match(windows[1].state.title, /1\.2\.0/);
});

test("hiding a manual download still shows the required authorization step",async t=>{
  const {manual, windows} = staged(t,undefined,()=>false);
  await manual.click();
  windows[0].click("Download Update");
  windows[0].close();
  await waitFor(()=>windows[1]?.state?.action === "Continue");
  assert.equal(windows[1].inactive,true);
});

test("explicit local update while locked waits for service shutdown and can retry busy", async t => {
  const f = staged(t);
  f.powerMonitor.getSystemIdleState = () => "locked";
  f.automatic(false);
  const results = [];
  const reply = (...args) => results.push(args);
  f.command(reply);
  f.command(reply);
  assert.equal(results.pop()[0], false);
  await waitFor(() => f.calls.includes("download"));
  f.updater.emit("update-downloaded");
  assert.equal(f.calls.at(-1), "restart");
  assert.deepEqual(results, []);
  f.deferred("The service is busy.");
  assert.match(results.pop()[1], /still working/);
  f.release.tag_name = "v1.2.0";
  await f.command(reply);
  assert.equal(results.pop()[0], false);
  f.release.tag_name = "v1.1.0";
  await f.command(reply);
  assert.equal(f.calls.at(-1), "restart");
  f.restartAccepted();
  assert.equal(f.calls.filter(c => c === "restart").length, 2);
  assert.equal(results.pop()[0], true);
  assert.equal(f.automatic(), false);
  assert.deepEqual(f.windows, []);
});

test("command reports current, unsupported, administrator and failed checks without UI", async t => {
  for (const mode of ["current","unsupported","administrator","failed","unsigned","changed","invalid"]) {
    let checks = 0;
    const f = fixture(t, mode !== "unsigned", async () => new Response("archive"),
      () => mode !== "administrator" && (mode !== "changed" || ++checks === 1));
    if (mode === "current") f.release.tag_name = "v1.0.0";
    if (mode === "invalid") f.release.tag_name = "vX";
    if (mode === "failed") f.release.assets = null;
    if (mode === "changed") Object.assign(f.release.assets[1], {
      size:7, digest:"sha256:" + createHash("sha256").update("archive").digest("hex")
    });
    const menu = f.menu();
    const result = await new Promise(resolve => menu.command((ok,message) => resolve({ok,message})));
    assert.equal(result.ok, mode === "current", mode);
    assert.ok(result.message);
    assert.deepEqual(f.windows, []);
    assert.ok(!f.calls.includes("restart"));
  }
});

test("local app command accepts only the exact option and a fixed reply destination", async t => {
  const {singleInstance} = await import("../../../packaging/macos/update-command.cjs");
  const {dir} = fixture(t,true);
  let shown = 0, requests = 0, data;
  const app = Object.assign(new EventEmitter(), {
    getPath: () => dir, requestSingleInstanceLock: payload => { data = payload; return true; },
  });
  assert.ok(singleInstance(app, () => shown++, reply => {
    requests++;
    reply(true, "Current");
  }, ["--update-and-restart","url"]));
  assert.deepEqual(data, {});
  for (const payload of [undefined, {}, {updateId:"../path"}]) {
    app.emit("second-instance", {}, ["--update-and-restart"], "", payload);
  }
  assert.equal(shown, 3);
  assert.equal(requests, 0);
  const key = "12345678-1234-1234-1234-123456789abc";
  app.emit("second-instance", {}, [], "", {updateId:key});
  assert.equal(requests, 1);
  const {readFileSync} = await import("node:fs");
  assert.deepEqual(JSON.parse(readFileSync(join(dir,"update-"+key+".result"))), {ok:true,message:"Current"});
});

test("shutdown and native rejection settle the terminal request without restarting", async t => {
  for (const shutdown of [true,false]) {
    const f = staged(t);
    const result = new Promise(resolve => f.command(resolve));
    await waitFor(() => f.calls.includes("download"));
    if (shutdown) {
      f.interrupt();
      f.updater.emit("update-downloaded");
    } else f.updater.emit("update-not-available");
    assert.equal(await result,false);
    assert.ok(!f.calls.includes("restart"));
  }
});

test("a manual restart cannot claim a pending terminal recheck", async t => {
  t.mock.timers.enable({apis:["Date"]});
  const f = staged(t);
  f.command(() => {});
  await waitFor(() => f.calls.includes("download"));
  f.updater.emit("update-downloaded");
  f.deferred("The service is busy.");
  const results = [];
  const pending = f.command(ok => results.push(ok));
  t.mock.timers.tick(30 * 60_000);
  assert.equal(f.restartPrepared(),true);
  f.restartAccepted();
  await pending;
  assert.deepEqual(results,[false]);
  assert.equal(f.calls.filter(c => c === "restart").length,2);
});

test("interrupting the transfer prevents a later native installation", async t => {
  let deliver, signal;
  const f = staged(t, (_, options) => new Promise(resolve => {
    signal = options.signal;
    deliver = resolve;
  }));
  const result = new Promise(resolve => f.command(resolve));
  await waitFor(() => deliver);
  f.interrupt();
  assert.ok(signal.aborted);
  deliver(new Response("archive"));
  assert.equal(await result,false);
  f.manual.click();
  await waitFor(() => f.windows[0].state?.title === "Update interrupted");
  assert.ok(!f.calls.includes("download"));
});

test("a late native download cannot restart after the terminal deadline", async t => {
  t.mock.timers.enable({apis:["Date"]});
  const f = staged(t);
  const result = new Promise(resolve => f.command(resolve));
  await waitFor(() => f.calls.includes("download"));
  t.mock.timers.tick(30 * 60_000);
  f.updater.emit("update-downloaded");
  assert.equal(await result,false);
  assert.ok(!f.calls.includes("restart"));
  assert.equal(f.windows.length,1);
});

test("a stalled preparation cannot enter native staging after the deadline", async t => {
  t.mock.timers.enable({apis:["Date"]});
  const f = staged(t, async () => {
    t.mock.timers.tick(30 * 60_000);
    return new Response("archive");
  });
  assert.equal(await new Promise(resolve => f.command(resolve)),false);
  assert.ok(!f.calls.includes("download"));
});
