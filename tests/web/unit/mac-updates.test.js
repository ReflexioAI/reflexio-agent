import test from "node:test";
import assert from "node:assert/strict";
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

function fixture(t, signed) {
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
  const menu = () => updates(electron, () => calls.push("restart"), () => calls.push("changed"), () => signed, async () => {
    calls.push("request");
    return {ok:true, json:async () => release};
  });
  return {calls, updater, menu, release, base, windows};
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
