import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { relay } from "../../../cloud/apps/relay/server.cjs";

test("relay matches a single outstanding packet, retries and replies", async t => {
  const server = relay({ wait: 800 });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => {
    server.close();
    server.closeAllConnections();
  });
  const url = "http://127.0.0.1:" + server.address().port + "/v1/";
  const auth = "Bearer " + "a".repeat(64);
  const post = (path, body, headers) => fetch(url + path, {
    method: "POST", headers: { authorization: auth, ...headers }, body,
  });
  const packet = "x".repeat(50);
  const id = createHash("sha256").update(packet).digest("hex");
  assert.equal((await post("send", packet)).status, 503);
  assert.equal((await post("receive", "", { authorization: "invalid" })).status, 403);
  assert.equal((await post("send", "x".repeat(8193))).status, 400);
  const received = once(server, "request");
  const listener = post("receive");
  await received;
  const first = post("send", packet);
  assert.equal(await (await listener).text(), packet);
  assert.equal((await post("send", packet + "y")).status, 409);
  assert.equal((await post("reply", "bad")).status, 404);
  assert.equal((await first).status, 202);
  assert.equal(await (await post("receive")).text(), packet);
  assert.equal((await post("reply", "sealed", { "x-request": id })).status, 204);
  assert.equal(await (await post("send", packet)).text(), "sealed");
  const next = once(server, "request");
  const waiting = post("receive");
  await next;
  const other = packet + "2";
  const pending = post("send", other);
  assert.equal(await (await waiting).text(), other);
  const digest = createHash("sha256").update(other).digest("hex");
  assert.equal((await post("reply", "", { "x-request": digest })).status, 204);
  assert.equal((await pending).status, 503);
  assert.equal((await post("send", other)).status, 503);
});
