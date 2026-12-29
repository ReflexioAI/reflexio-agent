import assert from "node:assert/strict";
import { test } from "node:test";
import { setImmediate } from "node:timers/promises";
import { chatDocument } from "../dom.js";

test("the badge loads without fetching memories and editing the name uses its revision", async t => {
  const { window } = chatDocument("profile.js");
  t.after(() => window.close());
  const profile = { name: "", revision: "absent", avatar: "", seed: "343478" };
  const post = t.mock.fn(async (_path, changes) => ({ ...profile, ...changes }));
  const el = selector => window.document.querySelector(selector);
  const api = t.mock.fn(async () => Response.json(profile));
  window.setupProfile(el, api, post, () => {});
  await setImmediate();
  assert.equal(api.mock.calls[0].arguments[0], "/profile?badge=1");
  assert.equal(el("#profileFields").disabled, true);
  el("#profileNav").click();
  await setImmediate();
  assert.equal(el("#profileFields").disabled, false);
  const name = el("#profileName");
  name.value = "Avery Example";
  name.dispatchEvent(new window.Event("input"));
  el("#profileCancel").click();
  assert.equal(name.value, "");
  name.value = "Avery Example";
  name.dispatchEvent(new window.Event("input"));
  el("#profileForm").dispatchEvent(new window.Event("submit", { cancelable: true }));
  await setImmediate();
  assert.match(el("#greeting").textContent, /Hey Avery,/);
  assert.equal(post.mock.callCount(), 1);
  const [path, changes] = post.mock.calls[0].arguments;
  assert.equal(path, "/profile");
  assert.deepEqual({ ...changes }, { action:"identity", revision:"absent", name: "Avery Example" });
  assert.equal(el("#editProfile strong").textContent, "Avery Example");
});

test("a late profile response cannot restore private fields after access is revoked", async t => {
  const { window } = chatDocument("profile.js");
  t.after(() => window.close());
  const el = selector => window.document.querySelector(selector);
  const pending = Promise.withResolvers();
  const badge = { name: "Remi", avatar: "" };
  const api = async path => {
    if (path === "/profile") await pending.promise;
    return Response.json(badge);
  };
  window.setupProfile(el, api, () => {}, () => {});
  await setImmediate();
  assert.equal(el("#editProfile strong").textContent, "Remi");
  el("#profileNav").click();
  window.document.dispatchEvent(new window.CustomEvent("workspace-access", {detail:false}));
  pending.resolve();
  await setImmediate();
  assert.equal(el("#profileName").value, "");
  assert.equal(el("#profileNav").hidden, true);
  assert.equal(el("#profileFields").disabled, true);
  assert.equal(el("#editProfile strong").textContent, "Your profile");
  // Active dictation may prevent navigation away from Profile.
  el("#profilePage").hidden = false;
  window.document.dispatchEvent(new window.CustomEvent("workspace-access", {detail:true}));
  await setImmediate();
  assert.equal(el("#profileNav").hidden, false);
  assert.equal(el("#profileFields").disabled, false);
  assert.equal(el("#profileName").value, "Remi");
  assert.equal(el("#editProfile strong").textContent, "Remi");
});

test("a slow name save keeps later typing, queues the latest value and respects revocation", async t => {
  const { window } = chatDocument("profile.js");
  t.after(() => window.close());
  const el = selector => window.document.querySelector(selector);
  const original = {name:"Jo", revision:"one", avatar:""};
  const hold = Promise.withResolvers();
  const post = t.mock.fn(async (_path, changes) => {
    if (changes.revision === "one") await hold.promise;
    return {...original, name:changes.name, revision:"two"};
  });
  window.setupProfile(el, async () => Response.json(original), post, () => {});
  await setImmediate();
  el("#profileNav").click();
  await setImmediate();
  const name = el("#profileName");
  function type(text) {
    name.value = text;
    name.dispatchEvent(new window.Event("input"));
    window.dispatchEvent(new window.Event("pagehide"));
  }
  name.dispatchEvent(new window.Event("compositionstart"));
  type("Z");
  assert.equal(post.mock.callCount(), 0);
  name.value = "Zoe";
  name.dispatchEvent(new window.Event("compositionend"));
  window.dispatchEvent(new window.Event("pagehide"));
  assert.equal(name.disabled, false);
  // Matching the last saved value again cannot unlock a memory editor:
  // the in-flight response still needs to redraw the memory list.
  type("Jo");
  assert.equal(el("#profileMemories").inert, true);
  type("Zoe R");
  type("Zoe Rose");
  assert.equal(post.mock.callCount(), 1);
  hold.resolve();
  await setImmediate();
  assert.equal(post.mock.callCount(), 2);
  assert.deepEqual({...post.mock.calls[1].arguments[1]}, {action:"identity", name:"Zoe Rose", revision:"two"});
  assert.equal(name.value, "Zoe Rose");
  assert.equal(el("#profileMemories").inert, false);
  assert.equal(el("#editProfile strong").textContent, "Zoe Rose");
  name.value = "Private";
  name.dispatchEvent(new window.Event("input"));
  window.document.dispatchEvent(new window.CustomEvent("workspace-access", {detail:false}));
  window.dispatchEvent(new window.Event("pagehide"));
  assert.equal(post.mock.callCount(), 2);
  assert.equal(name.value, "");
});
