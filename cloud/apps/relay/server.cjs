// One bounded, in-memory rendezvous per opaque device route. The relay
// never receives the pairing key, a Reflexio session ID or a plaintext turn.
const http = require("node:http");
const { createHash, randomInt } = require("node:crypto");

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

// Short codes only locate an invitation. Pin the Watch commitment BEFORE
// accepting the Mac public key. Neither code nor relay approval is a chat key.
function invitations(admit, capacity, now) {
  const pending = new Map();
  const claims = new Map();
  const hex = /^[a-f0-9]{64}$/;
  let nextOpen = 0;
  return (action, token, data, end) => {
    const time = now();
    for (const [code, entry] of pending) if (entry.until <= time) pending.delete(code);
    for (const [id, until] of claims) if (until <= time) claims.delete(id);
    const [code, value = "", extra] = data.toString("utf8").split(":");
    if (extra !== undefined) return end(400);
    if (action === "open") {
      if (!hex.test(code) || (value && !/^[a-f0-9]{256}$/.test(value))) return end(400);
      if (value && createHash("sha256").update(Buffer.from(value.slice(64, 128), "hex")).digest("hex") !== code) return end(400);
      if (time < nextOpen || pending.size >= capacity) return end(429);
      nextOpen = time + 250;
      let digits;
      do { digits = String(randomInt(1000000)).padStart(6, "0"); } while (pending.has(digits));
      pending.set(digits, { watch: token, signed: value, commitment: code, until: time + 300000 });
      return end(200, digits);
    }
    const entry = pending.get(code);
    if (["poll", "allow", "cancel"].includes(action)) {
      if (!entry || entry.watch !== token) return end(404);
      if (action === "cancel") {
        pending.delete(code);
        return end(204);
      }
      if (action === "allow") {
        if (!entry.offer || !/^[a-f0-9]{128}$/.test(value) ||
            createHash("sha256").update(Buffer.from(value.slice(0, 64), "hex")).digest("hex") !== entry.commitment ||
            (entry.answer && entry.answer !== value)) return end(400);
        entry.answer = value;
      }
      return end(200, entry.done || entry.offer || "");
    }
    const denial = admit?.(token);
    if (denial) return end(denial);
    // Discovery returns a signed public offer. Only the pinned Mac-side
    // verifier can decide which Watch is trusted.
    if (action === "discover" && hex.test(code)) {
      for (const [digits, candidate] of [...pending].reverse()) {
        if (!candidate.signed.startsWith(code)) continue;
        if (candidate.offer || (candidate.host && candidate.host !== token)) break;
        candidate.host = token;
        return end(200, digits + candidate.signed.slice(64));
      }
      return end(204);
    }
    if (action === "claim") {
      if (claims.has(token) || claims.size >= capacity) return end(429);
      claims.set(token, time + 10000);
      if (!entry || entry.host || entry.signed) return end(404);
      entry.host = token;
      return end(200, entry.commitment);
    }
    if (!entry || entry.host !== token) return end(404);
    if (action === "abort" && !entry.done) {
      pending.delete(code);
      return end(204);
    }
    if (action === "check" && entry.signed && !entry.answer) {
      for (const candidate of [...pending.values()].reverse()) {
        if (candidate === entry) break;
        if (candidate.signed.startsWith(entry.signed.slice(0, 64))) return end(200, "refresh");
      }
    }
    if (action === "offer" && (!entry.offer || entry.offer === value) && hex.test(value)) {
      entry.offer = value;
      // Retire older attempts only once the Mac has verified the new signature.
      if (entry.signed) {
        for (const [digits, previous] of pending) {
          if (previous === entry) break;
          if (!previous.done && previous.signed.startsWith(entry.signed.slice(0, 64))) pending.delete(digits);
        }
      }
    } else if (action === "finish" && entry.answer && hex.test(value) && (!entry.done || entry.done === value)) entry.done = value;
    else if (action !== "check") return end(409);
    return end(200, entry.answer || "");
  };
}

function relay({ admit, wait = 18000, ttl = 300000, capacity = 512, now = Date.now } = {}) {
  const slots = new Map();
  // Thirty seconds of mono PCM plus the encrypted envelope. Bound both
  // in-flight uploads and retained retry packets within the pilot budget.
  const maxVoice = 960040;
  let uploads = 0;
  const pair = invitations(admit, capacity, now);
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
    const pairing = req.url.startsWith("/v1/pair/");
    const sponsor = req.headers["x-admission"];
    if (sponsor && (!/^[a-f0-9]{64}$/.test(sponsor) || !["/v1/receive", "/v1/reply"].includes(req.url))) return end(403);
    if (!pairing) {
      // A child route exists only while its approved host is listening.
      const parent = req.url === "/v1/send" && slots.get(route)?.sponsor;
      const denial = admit?.(sponsor || parent || route.slice(7));
      if (denial) return end(denial);
    }
    const voice = req.url === "/v1/send" && req.headers["x-reflexio-voice"] === "1";
    if (voice && uploads >= 8) return end(503);
    if (voice) uploads++;
    const parts = [];
    let size = 0;
    try {
      for await (const part of req) {
        size += part.length;
        if (size > (voice ? maxVoice : 65536)) return end(413);
        parts.push(part);
      }
    } catch { return end(400); }
    finally { if (voice) uploads--; }
    const data = Buffer.concat(parts);
    if (pairing) return pair(req.url.slice(9), route.slice(7), data, end);
    const slot = slots.get(route);
    if (req.url === "/v1/receive") {
      if (slot?.listener) return end(409);
      if (slot?.packet && !slot.answer) return end(200, slot.packet);
      if (!slot && slots.size >= capacity) return end(503);
      const entry = slot || { sponsor };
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
    if (req.url !== "/v1/send" || size < 28 || (!voice && size > 8192)) return end(400);
    if (!slot) return end(503);
    const id = createHash("sha256").update(data).digest("hex");
    if (slot.id !== id) {
      if (slot.packet && !slot.answer) return end(409);
      if (!slot.listener) return end(503);
      if (voice && !slot.voice && [...slots.values()].filter(s => s.voice).length >= 16) return end(503);
      clearTimeout(slot.expiry);
      slot.voice = voice;
      slot.packet = data;
      slot.id = id;
      delete slot.answer;
      slot.expiry = setTimeout(() => {
        delete slot.voice;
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
