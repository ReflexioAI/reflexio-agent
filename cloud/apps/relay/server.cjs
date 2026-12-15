// One bounded, in-memory rendezvous per opaque device route. The relay
// never receives the pairing key, a Reflexio session ID or a plaintext turn.
const http = require("node:http");
const { createHash } = require("node:crypto");

// Hash the route again so the operator never needs a usable bearer token.
function pilot(contents, now = Date.now) {
  const ids = contents.toString("utf8").trim().split(/\s+/);
  if (ids.length > 512 || ids.some(id => !/^[a-f0-9]{64}$/.test(id))) {
    throw new Error("Expected 1–512 relay admission fingerprints");
  }
  const approved = new Map(ids.map(id => [id, { tokens: 30, updated: now() }]));
  return route => {
    const id = createHash("sha256").update(route).digest("hex");
    const bucket = approved.get(id);
    if (!bucket) return 403;
    const time = now();
    bucket.tokens = Math.min(30, bucket.tokens + Math.max(0, time - bucket.updated) / 1000);
    bucket.updated = time;
    if (bucket.tokens < 1) return 429;
    bucket.tokens--;
    return 0;
  };
}

function relay({ admit, wait = 18000, ttl = 300000, capacity = 512 } = {}) {
  const slots = new Map();
  const server = http.createServer({ requestTimeout: 10000, headersTimeout: 5000 }, async (req, res) => {
    res.setHeader("Cache-Control", "no-store");
    res.setHeader("Content-Type", "application/octet-stream");
    function end(status, data) {
      res.writeHead(status);
      res.end(data);
    }
    if (req.method === "GET" && req.url === "/ready") return end(204);
    const route = req.headers.authorization;
    if (req.method !== "POST" || !/^Bearer [a-f0-9]{64}$/.test(route)) return end(403);
    const denial = admit?.(route.slice(7));
    if (denial) return end(denial);
    const parts = [];
    let size = 0;
    try {
      for await (const part of req) {
        size += part.length;
        if (size > 65536) return end(413);
        parts.push(part);
      }
    } catch { return end(400); }
    const data = Buffer.concat(parts);
    const slot = slots.get(route);
    if (req.url === "/v1/receive") {
      if (slot?.listener) return end(409);
      if (slot?.packet && !slot.answer) return end(200, slot.packet);
      if (!slot && slots.size >= capacity) return end(503);
      const entry = slot || {};
      slots.set(route, entry);
      entry.listener = res;
      const timer = setTimeout(() => end(204), wait);
      res.once("close", () => {
        clearTimeout(timer);
        if (entry.listener === res) delete entry.listener;
        if (!entry.packet && !entry.listener) slots.delete(route);
      });
      return;
    }
    if (req.url === "/v1/reply") {
      if (!slot?.packet || slot.answer || req.headers["x-request"] !== slot.id) return end(404);
      if (!size) {
        clearTimeout(slot.expiry);
        slots.delete(route);
        slot.notify?.(503);
        return end(204);
      }
      slot.answer = data;
      slot.notify?.();
      return end(204);
    }
    if (req.url !== "/v1/send" || size < 28 || size > 8192) return end(400);
    if (!slot) return end(503);
    const id = createHash("sha256").update(data).digest("hex");
    if (slot.id !== id) {
      if (slot.packet && !slot.answer) return end(409);
      if (!slot.listener) return end(503);
      clearTimeout(slot.expiry);
      slot.packet = data;
      slot.id = id;
      delete slot.answer;
      slot.expiry = setTimeout(() => {
        delete slot.packet;
        delete slot.id;
        delete slot.answer;
        if (!slot.listener) slots.delete(route);
      }, ttl).unref();
      slot.listener.end(data);
      delete slot.listener;
    }
    if (slot.answer) return end(200, slot.answer);
    if (slot.notify) return end(409);
    const timer = setTimeout(() => end(202), wait);
    slot.notify = (status = 200) => end(status, slot.answer);
    res.once("close", () => {
      clearTimeout(timer);
      delete slot.notify;
    });
  });
  server.maxConnections = capacity * 3;
  return server;
}
module.exports = { relay, pilot };
if (require.main === module) {
  const file = process.env.RELAY_ADMISSIONS;
  const admit = file === undefined ? undefined : pilot(require("node:fs").readFileSync(file));
  const server = relay({ admit });
  server.listen(Number(process.env.PORT || 8787), "127.0.0.1", () => {
    console.log("Relay listening on 127.0.0.1:" + server.address().port);
  });
}
