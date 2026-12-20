import test from "node:test";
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
  const {checkbox, preference, sync} = loginItem({app, dialog:{showErrorBox(){errors++;}}}, () => changes++);
  assert.equal(checkbox.checked,true);
  assert.deepEqual(writes,[]);
  assert.equal(preference(checkbox,false),false);
  assert.equal(checkbox.checked,false);
  checkbox.checked = true;
  checkbox.click(checkbox);
  assert.deepEqual(writes,[{openAtLogin:false},{openAtLogin:true}]);
  assert.equal(changes,1);
  state = {openAtLogin:false, status:"requires-approval"};
  sync(checkbox);
  assert.equal(checkbox.checked,false);
  assert.equal(preference(checkbox,true),"requires-approval");
  checkbox.checked = true;
  checkbox.click(checkbox);
  assert.equal(errors,1);
  assert.equal(checkbox.checked,false);
  state = {openAtLogin:true, reject:true};
  assert.throws(() => preference(checkbox,false));
  assert.equal(checkbox.checked,true);
  state = null;
  sync(checkbox);
  assert.equal(checkbox.enabled,false);
  state = {openAtLogin:false};
  sync(checkbox);
  assert.equal(checkbox.enabled,true);
  assert.equal(checkbox.checked,false);
});
