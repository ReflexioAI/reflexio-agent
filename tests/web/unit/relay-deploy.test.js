import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { test } from "node:test";
import { mkdtempSync, writeFileSync, unlinkSync, rmdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";
import { deploy } from "../../../cloud/apps/relay/lightsail.cjs";

test("Lightsail pilot refuses unsafe plans and only creates on explicit request", async t => {
  const dir = mkdtempSync(join(tmpdir(), "relay-plan-"));
  const file = join(dir, "admissions");
  t.after(() => { unlinkSync(file); rmdirSync(dir); });
  const fingerprint = "a".repeat(64);
  writeFileSync(file, fingerprint);
  const changes = [];
  const account = "123456789012";
  let fail;
  const polls = [];
  let price = 7;
  let occupied = false;
  const options = {
    account, file, check: async () => {}, sleep: async () => {},
    call(service, action, ...args) {
      if (service === "sts") return { Account: account };
      assert.equal(service, "lightsail");
      switch (action) {
        case "get-instances": return { instances: occupied ? [{ name: "reflexio-voice-relay" }] : [] };
        case "get-static-ips": return { staticIps: [] };
        case "get-blueprints": return { blueprints: [
          { isActive: true, blueprintId: "ubuntu_24_04", minPower: 1 },
        ] };
        case "get-bundles": return { bundles: [
          { isActive: true, bundleId: "small", supportedPlatforms: ["LINUX_UNIX"],
            publicIpv4AddressCount: 1, ramSizeInGb: 1, power: 2, price },
        ] };
        case "get-instance": return { instance: {
          state: { name: "running" }, isStaticIp: true, publicIpAddress: "192.0.2.1",
        } };
        case "get-instance-port-states": return { portStates: [
          { state: "open", fromPort: 443, toPort: 443, protocol: "tcp", cidrs: ["0.0.0.0/0"] },
        ] };
        case "get-operation": {
          const id = args.at(-1);
          polls.push(id);
          return { operation: { id, status: fail === id ? "Failed" : "Succeeded" } };
        }
        default: {
          changes.push([action, ...args]);
          const operation = { id: action, status: "Started" };
          return action === "put-instance-public-ports" ? { operation } : { operations: [operation] };
        }
      }
    },
  };
  await deploy(options);
  await assert.rejects(deploy({ ...options, account: "000000000000", create: true }), /account/);
  price = 8;
  await assert.rejects(deploy({ ...options, create: true }), /price/);
  price = 7;
  occupied = true;
  await assert.rejects(deploy({ ...options, create: true }), /already exists/);
  occupied = false;
  assert.deepEqual(changes, []);
  fail = "put-instance-public-ports";
  await assert.rejects(deploy({ ...options, create: true }), /public-ports failed/);
  assert.deepEqual(changes.map(c => c[0]), ["create-instances", fail]);
  changes.length = 0;
  polls.length = 0;
  fail = undefined;
  await deploy({ ...options, create: true });
  assert.deepEqual(polls, changes.map(c => c[0]));
  assert.deepEqual(changes.map(c => c[0]), [
    "create-instances", "put-instance-public-ports", "allocate-static-ip", "attach-static-ip",
  ]);
  const launch = changes[0].at(-1);
  assert.match(launch, /RELAY_HOST=relay.reflexio.ai/);
  // Lightsail runs user data after a /bin/sh prologue. Exercise only the
  // interpreter boundary, without running the package installer.
  const probe = launch.replace(/export DEBIAN_FRONTEND=[\s\S]*\nREFLEXIO_BOOTSTRAP\n$/,
    'echo "$BASH_VERSION"\nfalse | true\nREFLEXIO_BOOTSTRAP\n');
  assert.ok(!probe.includes("apt-get"));
  const result = spawnSync("/bin/sh", { input: "#!/bin/sh\n:\n" + probe, encoding: "utf8" });
  assert.match(result.stdout, /^\d+\./);
  assert.equal(result.status, 1);
  const payloads = Array.from(launch.matchAll(/echo '([^']+)'/g), match =>
    gunzipSync(Buffer.from(match[1], "base64")).toString());
  assert.equal(payloads.length, 4);
  assert.equal(payloads.at(-1), fingerprint);
  assert.match(changes[1].at(-1), /fromPort=443,toPort=443/);
});
