import test from "node:test";
import {EventEmitter} from "node:events";
import assert from "node:assert/strict";
import {loginItem} from "../../../packaging/macos/login.cjs";

test("Mac startup follows system changes without registering on launch", () => {
  let state = {openAtLogin:true}, changes = 0, errors = 0;
  const writes = [];
  const app = {
    getLoginItemSettings() {
      if (!state) throw Error();
      return state;
    },
    setLoginItemSettings(settings) {
      writes.push(settings);
      if (state.reject) throw Error();
      if (!state.status) state = settings;
    },
  };
  const {checkbox, bind} = loginItem({app, dialog:{showErrorBox(){errors++;}}}, () => changes++);
  const tray = new EventEmitter();
  const menu = {getMenuItemById:id => id === "login" ? checkbox : null};
  tray.setContextMenu = current => assert.equal(current,menu);
  const preference = bind(tray,menu);
  assert.equal(checkbox.checked,true);
  assert.deepEqual(writes,[]);
  assert.equal(preference(false),false);
  assert.equal(checkbox.checked,false);
  checkbox.checked = true;
  checkbox.click(checkbox);
  assert.deepEqual(writes,[{openAtLogin:false},{openAtLogin:true}]);
  assert.equal(changes,1);
  state = {openAtLogin:false};
  tray.emit("mouse-down");
  assert.equal(checkbox.checked,false);
  assert.equal(checkbox.enabled,true);
  state = {openAtLogin:false, status:"requires-approval"};
  tray.emit("mouse-down");
  assert.equal(checkbox.checked,false);
  assert.equal(checkbox.enabled,false);
  assert.match(checkbox.label,/System Settings/);
  assert.equal(preference(true),"requires-approval");
  checkbox.checked = true;
  checkbox.click(checkbox);
  assert.equal(errors,1);
  assert.equal(checkbox.checked,false);
  state = {openAtLogin:true, reject:true};
  assert.throws(() => preference(false));
  assert.equal(checkbox.checked,true);
  state = null;
  tray.emit("mouse-down");
  assert.equal(checkbox.enabled,false);
  assert.match(checkbox.label,/Unable to Read/);
  state = {openAtLogin:false};
  tray.emit("mouse-down");
  assert.equal(checkbox.enabled,true);
  assert.equal(checkbox.label,"Start at Login");
  assert.equal(checkbox.checked,false);
});
