import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { pilot, relay } from "../../../cloud/apps/relay/server.cjs";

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

test("pilot rejects missing or malformed approvals and budgets each pairing independently", () => {
  let now = 100;
  const a = "a".repeat(64);
  const b = "b".repeat(64);
  const fingerprint = route => createHash("sha256").update(route).digest("hex");
  for (const invalid of ["", " ", "bad", a + "\ninvalid", (a + "\n").repeat(513)]) {
    assert.throws(() => pilot(invalid));
  }
  const admit = pilot(Buffer.from([fingerprint(a), fingerprint(b)].join("\n")), () => now);
  assert.equal(admit(fingerprint(a)), 403);
  for (let i = 0; i < 30; i++) assert.equal(admit(a), 0);
  assert.equal(admit(a), 429);
  assert.equal(admit(b), 0);
  now += 1000;
  assert.equal(admit(a), 0);
  assert.equal(admit(a), 429);
  assert.equal(pilot(fingerprint(b))(a), 403);
});

test("pilot readiness exposes no data and admission precedes delivery", async t => {
  const route = "c".repeat(64);
  const admit = pilot(createHash("sha256").update(route).digest("hex"));
  const server = relay({ admit, wait: 25 });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => {
    server.close();
    server.closeAllConnections();
  });
  const origin = "http://127.0.0.1:" + server.address().port;
  const ready = await fetch(origin + "/ready");
  assert.equal(ready.status, 204);
  assert.equal(await ready.text(), "");
  for (const [token, status] of [["b".repeat(64), 403], [route, 204]]) {
    const response = await fetch(origin + "/v1/receive", {
      method: "POST", headers: { authorization: "Bearer " + token },
    });
    assert.equal(response.status, status);
  }
});

test("watch invitations expire, require host approval and pin one key per side", async t => {
  let now = 0;
  const host = "a".repeat(64), watch = "b".repeat(64), peer = "c".repeat(64);
  const digest = value => createHash("sha256").update(value).digest("hex");
  const commitment = digest(Buffer.from(peer, "hex"));
  const server = relay({ admit: pilot(digest(host), () => now), now: () => now, wait: 200 });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => { server.close(); server.closeAllConnections(); });
  const post = (route, path, body, extra = {}) => fetch("http://127.0.0.1:" + server.address().port + "/v1/" + path, {
    method: "POST", headers: { Authorization: "Bearer " + route, ...extra }, body,
  });
  const code = await (await post(watch, "pair/open", commitment)).text();
  assert.match(code, /^\d{6}$/);
  assert.equal((await post(peer, "pair/claim", code)).status, 403);
  assert.equal((await post(host, "pair/finish", code + ":" + peer)).status, 404);
  assert.equal(await (await post(host, "pair/claim", code)).text(), commitment);
  assert.equal((await post(host, "pair/claim", code)).status, 429);
  now += 11000;
  assert.equal((await post(host, "pair/claim", code)).status, 404);
  assert.equal((await post(host, "pair/offer", code + ":" + peer)).status, 200);
  assert.equal((await post(host, "pair/offer", code + ":" + watch)).status, 409);
  assert.equal((await post(peer, "pair/poll", code)).status, 404);
  assert.equal(await (await post(watch, "pair/poll", code)).text(), peer);
  assert.equal((await post(watch, "pair/allow", code + ":" + watch + peer)).status, 400);
  assert.equal((await post(watch, "pair/allow", code + ":" + peer + peer)).status, 200);
  assert.equal(await (await post(host, "pair/check", code)).text(), peer + peer);
  assert.equal((await post(host, "pair/finish", code + ":" + watch)).status, 200);
  assert.equal(await (await post(watch, "pair/allow", code + ":" + peer + peer)).text(), watch);
  const other = await (await post(watch, "pair/open", commitment)).text();
  assert.equal((await post(watch, "pair/cancel", other)).status, 204);
  assert.equal((await post(watch, "pair/poll", other)).status, 404);
  now += 300000;
  assert.equal((await post(watch, "pair/poll", code)).status, 404);
  assert.equal((await post(peer, "receive", "", {"X-Admission": watch})).status, 403);
  assert.equal((await post(peer, "send", peer, {"X-Admission": host})).status, 403);
  const ready = once(server, "request");
  const listener = post(peer, "receive", "", {"X-Admission": host});
  await ready;
  const delivery = post(peer, "send", peer);
  assert.equal(await (await listener).text(), peer);
  await post(peer, "reply", "sealed", {"X-Admission": host, "X-Request": digest(peer)});
  assert.equal(await (await delivery).text(), "sealed");
});

test("signed Watch discovery is host-only, scoped and single use", async t => {
  const host = "a".repeat(64), watch = "b".repeat(64), peer = "c".repeat(64);
  const digest = value => createHash("sha256").update(value).digest("hex");
  let now = 0;
  const server = relay({ admit: pilot(digest(host)), now: () => now });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => { server.close(); server.closeAllConnections(); });
  const post = (route, path, body) => fetch("http://127.0.0.1:" + server.address().port + "/v1/pair/" + path, {
    method: "POST", headers: { Authorization: "Bearer " + route }, body,
  });
  const tag = digest(watch);
  const signed = peer + "e".repeat(128);
  const commitment = digest(Buffer.from(peer, "hex"));
  assert.equal((await post(watch, "open", host + ":" + tag + signed)).status, 400);
  const code = await (await post(watch, "open", commitment + ":" + tag + signed)).text();
  assert.match(code, /^\d{6}$/);
  assert.equal((await post(watch, "discover", tag)).status, 403);
  assert.equal((await post(host, "discover", peer)).status, 204);
  assert.equal((await post(host, "claim", code)).status, 404);
  assert.equal(await (await post(host, "discover", tag)).text(), code + signed);
  // Interrupted discovery resumes for the same host, until it makes an offer.
  assert.equal(await (await post(host, "discover", tag)).text(), code + signed);
  assert.equal((await post(host, "offer", code + ":" + host)).status, 200);
  assert.equal((await post(host, "offer", code + ":" + host)).status, 200);
  assert.equal((await post(host, "discover", tag)).status, 204);
  now += 1000;
  const next = await (await post(watch, "open", commitment + ":" + tag + signed)).text();
  now += 1000;
  const latest = await (await post(watch, "open", commitment + ":" + tag + signed)).text();
  assert.equal(await (await post(host, "check", code)).text(), "refresh");
  assert.equal(await (await post(host, "discover", tag)).text(), latest + signed);
  assert.equal((await post(host, "offer", latest + ":" + host)).status, 200);
  assert.equal((await post(watch, "poll", code)).status, 404);
  assert.equal((await post(watch, "poll", next)).status, 404);
});

test("voice packets have a dedicated 30 second bound and preserve exact bytes", async t => {
  const server = relay({ wait: 1500 });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => { server.close(); server.closeAllConnections(); });
  const url = "http://127.0.0.1:" + server.address().port + "/v1/";
  const headers = { authorization: "Bearer " + "a".repeat(64) };
  const send = body => fetch(url + "send", { method: "POST", body, headers: { ...headers, "x-reflexio-voice": "1" } });
  const packet = Buffer.alloc(960040, 31);
  assert.equal((await send(Buffer.alloc(960041))).status, 413);
  const ready = once(server, "request");
  const receive = fetch(url + "receive", { method: "POST", headers });
  await ready;
  const pending = send(packet);
  assert.deepEqual(Buffer.from(await (await receive).arrayBuffer()), packet);
  const id = createHash("sha256").update(packet).digest("hex");
  await fetch(url + "reply", { method: "POST", headers: { ...headers, "x-request": id }, body: "ok" });
  assert.equal(await (await pending).text(), "ok");
});
