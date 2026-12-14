import assert from "node:assert/strict";
import { test } from "node:test";
import { setImmediate } from "node:timers/promises";
import { chatDocument } from "../dom.js";

test("saving a profile updates the greeting and account menu", async t => {
  const { window } = chatDocument("profile.js");
  t.after(() => window.close());
  const profile = { name: "", email: "", about: "", avatar: "" };
  const post = t.mock.fn(async (_path, changes) => ({ ...profile, ...changes }));
  const el = selector => window.document.querySelector(selector);
  window.setupProfile(el, async () => Response.json(profile), post, () => {});
  await setImmediate();
  assert.equal(el("#profileFields").disabled, false);
  el("#profileName").value = "Avery Example";
  el("#profileForm").dispatchEvent(new window.Event("submit", { cancelable: true }));
  await setImmediate();
  assert.match(el("#greeting").textContent, /Hey Avery,/);
  assert.equal(post.mock.callCount(), 1);
  const [path, changes] = post.mock.calls[0].arguments;
  assert.equal(path, "/profile");
  assert.deepEqual({ ...changes }, { name: "Avery Example" });
  assert.equal(el("#editProfile strong").textContent, "Avery Example");
});

test("profile saves both addresses and clears one without overwriting the other", async t => {
  const { window } = chatDocument("profile.js");
  t.after(() => window.close());
  const el = selector => window.document.querySelector(selector);
  const profile = { name: "Sam", email: "", about: "", avatar: "" };
  const post = t.mock.fn(async (_path, changes) => Object.assign(profile, changes));
  window.setupProfile(el, async () => Response.json(profile), post, () => {});
  await setImmediate();
  const home = el("#profileHomeAddress"), work = el("#profileWorkAddress");
  const save = el("#profileForm button[type=submit]");
  assert.equal(save.hidden, true);
  home.value = "1 Main St\nUnit 2";
  work.value = "3 Park Rd";
  work.dispatchEvent(new window.Event("input", { bubbles: true }));
  assert.equal(save.hidden, false);
  save.click();
  await setImmediate();
  assert.deepEqual({ ...post.mock.calls[0].arguments[1] }, {
    home_address: "1 Main St\nUnit 2", work_address: "3 Park Rd",
  });
  assert.equal(save.hidden, true);
  home.value = "";
  home.dispatchEvent(new window.Event("input", { bubbles: true }));
  save.click();
  await setImmediate();
  assert.deepEqual({ ...post.mock.calls[1].arguments[1] }, { home_address: "" });
  assert.equal(work.value, "3 Park Rd");
});
