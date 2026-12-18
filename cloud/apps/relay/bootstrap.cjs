// Render a Lightsail launch script locally. Only admission fingerprints go into user data.
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { gzipSync } = require("node:zlib");
const { pilot } = require("./server.cjs");

function bootstrap(file) {
  const admissions = readFileSync(file);
  pilot(admissions);
  const files = ["compose.yaml", "Caddyfile", "server.cjs"].map(name =>
    [name, readFileSync(join(__dirname, name))]);
  files.push(["admissions", admissions]);
  const writes = files.map(([name, bytes]) =>
    `echo '${gzipSync(bytes).toString("base64")}' | base64 -d | gzip -d > ${name}`);
  const script = [
    // Lightsail prepends its own /bin/sh setup, so the shebang can be ignored.
    "#!/bin/sh",
    "set -eu",
    "/bin/bash <<'REFLEXIO_BOOTSTRAP'",
    "set -euo pipefail",
    "export DEBIAN_FRONTEND=noninteractive",
    "apt-get -o Acquire::Retries=3 update",
    "apt-get -o Acquire::Retries=3 install -y docker.io docker-compose-v2",
    "systemctl enable --now docker",
    "install -d -m 0700 /opt/reflexio-relay",
    "cd /opt/reflexio-relay",
    "umask 022",
    ...writes,
    "chmod 644 admissions",
    "cat > .env <<'ENV'",
    "RELAY_HOST=relay.reflexio.ai",
    "RELAY_BIND=0.0.0.0:443",
    "RELAY_ADMISSIONS_FILE=/opt/reflexio-relay/admissions",
    "ENV",
    "docker compose up -d --wait --wait-timeout 120",
    "REFLEXIO_BOOTSTRAP",
    "",
  ].join("\n");
  if (Buffer.byteLength(script) > 16384) throw new Error("Pilot launch script too large");
  return script;
}

module.exports = { bootstrap };
if (require.main === module) process.stdout.write(bootstrap(process.argv[2]));
