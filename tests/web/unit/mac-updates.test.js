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
  const electron = {
    app: {getPath: () => dir, getVersion: () => "1.0.0"},
    autoUpdater: updater,
    dialog: {
      showMessageBox: options => calls.push(options.message),
      showMessageBoxSync: options => { calls.push(options.message); return 0; },
    },
    shell: {openExternal: url => calls.push(url)},
  };
  const release = {tag_name:"v1.1.0", assets:[{name:base+".json"}, {name:base+".zip"}]};
  const menu = () => updates(electron, () => calls.push("restart"), () => calls.push("changed"), () => signed, async () => {
    calls.push("request");
    return {ok:true, json:async () => release};
  });
  return {calls, updater, menu, release, base};
}

test("automatic downloads use the exact release and wait for restart", async t => {
  const {calls, updater, menu, base} = fixture(t,true);
  const {manual, checkbox: automatic} = menu();
  assert.equal(automatic.checked,true);
  automatic.click({checked:true});
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls, ["request", "changed", {
    url:"https://github.com/ReflexioAI/reflexio-agent/releases/download/v1.1.0/"+base+".json",
    serverType:"json",
  }, "download"]);
  await manual.click();
  assert.equal(calls.filter(c => c === "request").length,1);
  updater.emit("update-downloaded", {}, "", "1.1.0");
  assert.equal(calls.at(-1),"restart");
});

test("disabled setting persists and a manual preview check only opens GitHub", async t => {
  const {calls, menu, release} = fixture(t,false);
  menu().automatic(false);
  const {manual, checkbox: automatic} = menu();
  assert.equal(automatic.checked,false);
  assert.deepEqual(calls,[]);
  await manual.click();
  assert.equal(calls.at(-1),"https://github.com/ReflexioAI/reflexio-agent/releases/tag/v1.1.0");
  release.draft = true;
  await manual.click();
  assert.match(calls.at(-1),/No newer/);
  assert.ok(!calls.includes("download"));
});

test("application menu shares the tray check and preserves native actions", async t => {
  const {menu, calls} = fixture(t, true);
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
  await submenu.items[1].click();
  await manual.click();
  assert.equal(calls.filter(c => c === "request").length, 1);
  assert.match(calls.at(-1), /already in progress/);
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
