// Cache only ZIPs verified against GitHub release metadata. Squirrel still
// validates the signed application and owns the final swap and relaunch.
const {createHash, randomBytes} = require("node:crypto");
const {constants, createReadStream} = require("node:fs");
const {mkdir, open, readdir, rename, rm, stat} = require("node:fs/promises");
const {createServer} = require("node:http");
const {join} = require("node:path");
const {pipeline} = require("node:stream/promises");

function usable(asset) {
  return Number.isSafeInteger(asset?.size) && asset.size > 0 && asset.size < 2 ** 32 &&
    /^sha256:[0-9a-f]{64}$/.test(asset.digest);
}

async function verify(path, asset) {
  if ((await stat(path)).size !== asset.size) throw Error("Incomplete update");
  const hash = createHash("sha256");
  for await (const chunk of createReadStream(path)) hash.update(chunk);
  if ("sha256:" + hash.digest("hex") !== asset.digest) throw Error("Incorrect digest");
}

async function download(asset, path, url, request, progress, signal, report) {
  const stalled = new AbortController();
  const timer = setTimeout(() => stalled.abort(), 90000);
  timer.unref();
  let file;
  try {
    // A partial is keyed by the release digest. A server ignoring Range
    // returns 200, in which case start over. Always hash the complete ZIP.
    let bytes = (await stat(path).catch(() => null))?.size || 0;
    if (bytes >= asset.size) bytes = 0;
    const fetchAsset = () => request(url + asset.name, {
      signal: AbortSignal.any([signal, stalled.signal]),
      headers: bytes ? {Range:"bytes=" + bytes + "-"} : {},
    });
    let response = await fetchAsset();
    if (bytes && response.status === 416) {
      await response.body?.cancel();
      await rm(path, {force:true});
      bytes = 0;
      response = await fetchAsset();
    }
    if (!response.ok || !response.body) throw Error("Download failed");
    if (response.status === 206) {
      const range = "bytes " + bytes + "-" + (asset.size - 1) + "/" + asset.size;
      if (!bytes || response.headers.get("content-range") !== range) {
        await rm(path, {force:true});
        throw Error("Invalid partial download");
      }
    } else {
      bytes = 0;
      await rm(path, {force:true});
    }
    let last = 0;
    file = await open(path, bytes ? constants.O_WRONLY | constants.O_APPEND | constants.O_NOFOLLOW : "wx", 0o600);
    for await (const chunk of response.body) {
      timer.refresh();
      bytes += chunk.length;
      if (bytes > asset.size) throw Error("Oversized download");
      await file.writeFile(chunk);
      if (Date.now() - last >= 150 || bytes === asset.size) {
        progress(bytes, asset.size);
        last = Date.now();
      }
    }
  } finally {
    clearTimeout(timer);
    await file?.close();
  }
  report("hash");
  await verify(path, asset);
}

async function read(file, offset, size) {
  const data = Buffer.alloc(size);
  const {bytesRead} = await file.read(data, 0, size, offset);
  if (bytesRead !== size) throw Error("Truncated data");
  return data;
}

async function reconstruct(base, patch, output, expected, signal) {
  const files = [];
  try {
    files.push(await open(base, "r"));
    files.push(await open(patch, "r"));
    files.push(await open(output, "wx", 0o600));
    const [source, delta, target] = files;
    if ((await read(delta, 0, 4)).toString() !== "RXD1") throw Error("Unknown patch");
    const length = (await delta.stat()).size;
    let written = 0, records = 0;
    for (let pos = 4; pos < length;) {
      signal.throwIfAborted();
      const header = await read(delta, pos, 8);
      pos += 8;
      const offset = header.readUInt32BE(), size = header.readUInt32BE(4);
      written += size;
      if (!size || size > 1048576 || written > expected || ++records > 200000) throw Error("Invalid patch");
      const literal = offset === 0xffffffff;
      await target.writeFile(await read(literal ? delta : source, literal ? pos : offset, size));
      if (literal) pos += size;
    }
  } finally { await Promise.all(files.map(file => file.close())); }
}

async function prepare({dir, base, installed, tag, assets, url, request, signal, report}) {
  const full = assets.find(a => a.name === base + ".zip");
  const patch = assets.find(a => a.name === base + ".from-" + installed + ".rxd");
  const path = version => join(dir, base + "-" + version + ".zip");
  const current = path(installed), next = path(tag.slice(1));
  await mkdir(dir, {recursive:true, mode:0o700});
  const partial = next + "." + full.digest.slice(7) + ".part";
  const part = next + ".part", delta = next + ".delta";
  // A locked, obsolete file must not invalidate a verified release.
  const discard = file => rm(file, {force:true}).catch(() => {});
  for (const name of await readdir(dir)) {
    const file = join(dir, name);
    if (name.startsWith(base + "-") && file !== current && file !== next && file !== partial &&
        /\.zip(\.[a-f0-9]{64})?(\.part|\.delta)?$/.test(name)) await discard(file);
  }
  try {
    await verify(next, full);
    await discard(partial);
    report("cached");
    return next;
  } catch { /* Uncached or damaged. */ }
  const progress = (done, total) => report("transfer", done, total);
  try {
    if (usable(patch) && patch.size < full.size && await stat(current).catch(() => null)) {
      try {
        report("patch", 0, patch.size);
        await download(patch, delta, url, request, progress, signal, report);
        report("rebuild");
        await reconstruct(current, delta, part, full.size, signal);
        await verify(part, full);
        await rename(part, next);
        await discard(partial);
        return next;
      } catch {
        signal.throwIfAborted();
        report("fallback");
        await rm(part, {force:true});
      }
    }
    report("full", 0, full.size);
    await download(full, partial, url, request, progress, signal, report);
    await rename(partial, next);
    return next;
  } finally {
    await Promise.all([part,delta].map(file => rm(file, {force:true})));
  }
}

// Squirrel.Mac accepts HTTP feeds. Restrict its temporary origin to one
// random path on loopback and never serve arbitrary filesystem paths.
// Withhold the last chunk until the bytes going to Squirrel match the release.
// This also protects against mutation or replacement of a previously checked ZIP.
async function* authenticated(file, asset) {
  const hash = createHash("sha256");
  let bytes = 0, last;
  for await (const chunk of file) {
    bytes += chunk.length;
    if (bytes > asset.size) throw Error("Unexpected ZIP size");
    hash.update(chunk);
    if (last) yield last;
    last = chunk;
  }
  if (bytes !== asset.size || "sha256:" + hash.digest("hex") !== asset.digest) {
    throw Error("ZIP changed");
  }
  yield last;
}

async function serveArchive(path, version, asset) {
  const key = "/" + randomBytes(24).toString("hex");
  const size = asset.size;
  let origin;
  const server = createServer((req, res) => {
    if (req.method === "GET" && req.url === key + ".json") {
      const updateTo = {version, name:version, notes:"Reflexio Agent " + version,
        pub_date:new Date().toISOString(), url:origin + key + ".zip"};
      res.writeHead(200, {"Content-Type":"application/json"});
      res.end(JSON.stringify({currentRelease:version, releases:[{version, updateTo}]}));
    } else if (req.method === "GET" && req.url === key + ".zip") {
      res.writeHead(200, {"Content-Type":"application/zip","Content-Length":size});
      void pipeline(authenticated(createReadStream(path), asset), res).catch(() => res.destroy());
    } else res.writeHead(404).end();
  });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  origin = "http://127.0.0.1:" + server.address().port;
  return {url:origin + key + ".json", close() { server.close(); server.closeAllConnections(); }};
}

module.exports = {usable, prepare, serveArchive};
