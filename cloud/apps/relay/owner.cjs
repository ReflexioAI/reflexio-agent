// One owner per dedicated endpoint. Forward the client's TLS stream verbatim.
// Only hosts with an admission certificate from this private CA can reserve a slot.
const tls = require("node:tls");
const net = require("node:net");
const fs = require("node:fs");
const path = require("node:path");

function gateway(directory) {
  const read = name => fs.readFileSync(path.join(directory, name + ".pem"));
  const idle = new Set();
  // A single page load can consume several slots before the host replenishes
  // its pool. Keep pending TLS streams paused, bounded by maxConnections.
  const waiting = new Map();
  function match() {
    while (waiting.size && idle.size) {
      const host = idle.values().next().value;
      idle.delete(host);
      if (host.destroyed) continue;
      const [client, timer] = waiting.entries().next().value;
      waiting.delete(client);
      clearTimeout(timer);
      if (client.destroyed) {
        idle.add(host);
        continue;
      }
      host.once("close", () => client.destroy());
      client.once("close", () => host.destroy());
      client.setTimeout(120000, () => client.destroy());
      host.setTimeout(120000);
      host.write("C");
      host.pipe(client);
      client.pipe(host);
    }
  }
  const hosts = tls.createServer({
    key: read("key"), cert: read("cert"), ca: read("admission-ca"),
    requestCert: true, rejectUnauthorized: true, minVersion: "TLSv1.3",
    handshakeTimeout: 5000,
  }, host => {
    host.on("error", () => host.destroy());
    host.once("close", () => idle.delete(host));
    host.setTimeout(60000, () => host.destroy());
    host.setKeepAlive(true, 15000);
    idle.add(host);
    host.write("R");
    match();
  });
  const clients = net.createServer({pauseOnConnect: true}, client => {
    client.on("error", () => client.destroy());
    const timer = setTimeout(() => client.destroy(), 5000);
    waiting.set(client, timer);
    client.once("close", () => {
      clearTimeout(timer);
      waiting.delete(client);
    });
    match();
  });
  hosts.maxConnections = 48;
  clients.maxConnections = 32;
  return {hosts, clients};
}

if (require.main === module) {
  const {hosts, clients} = gateway(process.env.OWNER_TLS);
  const bind = process.env.OWNER_BIND || "127.0.0.1";
  hosts.listen(Number(process.env.OWNER_UPLINK || 9444),bind);
  clients.listen(Number(process.env.OWNER_PORT || 9443),bind);
}
module.exports = {gateway};
