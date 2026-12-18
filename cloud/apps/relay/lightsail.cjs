// Create one dedicated pilot. No updates to existing instances or DNS.
const { execFileSync } = require("node:child_process");
const { resolve4, resolve6 } = require("node:dns/promises");
const { setTimeout: delay } = require("node:timers/promises");
const { bootstrap } = require("./bootstrap.cjs");

const name = "reflexio-voice-relay";
const hostname = "relay.reflexio.ai";
const ipName = name + "-ip";
const region = "us-west-2";

function aws(service, action, ...args) {
  const profile = process.env.AWS_PROFILE;
  if (!profile) throw new Error("Set AWS_PROFILE explicitly");
  const result = execFileSync("aws", [
    "--profile", profile, "--region", region, "--output", "json", "--no-cli-pager",
    service, action, ...args,
  ], {
    encoding: "utf8",
    env: { ...process.env, AWS_REGION: region, AWS_DEFAULT_REGION: region },
    stdio: ["ignore", "pipe", "inherit"],
  });
  return JSON.parse(result);
}

async function unusedHost() {
  for (const resolve of [resolve4, resolve6]) {
    try {
      if ((await resolve(hostname)).length) throw new Error("Relay hostname already in use");
    } catch (error) {
      if (!["ENODATA", "ENOTFOUND"].includes(error.code)) throw error;
    }
  }
}

async function deploy({ account, file, create, call = aws, check = unusedHost, sleep = delay }) {
  if (!/^\d{12}$/.test(account) || call("sts", "get-caller-identity").Account !== account) {
    throw new Error("Set RELAY_AWS_ACCOUNT to the expected AWS account number");
  }
  const userData = bootstrap(file);
  const api = (...args) => call("lightsail", ...args);
  async function apply(action, ...args) {
    const result = api(action, ...args);
    const operations = result.operations ?? [result.operation];
    if (!operations.length || operations.some(op => !op?.id)) {
      throw new Error(action + " returned no operation ID");
    }
    for (let attempt = 0; attempt <= 60; attempt++) {
      const pending = operations.filter(op => !["Succeeded", "Completed"].includes(op.status));
      if (!pending.length) return;
      if (pending.some(op => op.status === "Failed" || op.isTerminal)) {
        throw new Error(action + " failed. Inspect the pilot in Lightsail.");
      }
      if (attempt === 60) throw new Error(action + " timed out");
      await sleep(5000);
      for (const op of pending) {
        const { operation } = api("get-operation", "--operation-id", op.id);
        if (operation?.id !== op.id) throw new Error("Unexpected Lightsail operation");
        operations[operations.indexOf(op)] = operation;
      }
    }
  }
  const inventory = () => {
    if (api("get-instances").instances.some(i => i.name === name) ||
        api("get-static-ips").staticIps.some(i => i.name === ipName)) {
      throw new Error("Pilot already exists or setup was interrupted. Inspect before continuing.");
    }
  };
  await check();
  inventory();
  const blueprint = api("get-blueprints").blueprints.find(b =>
    b.isActive && b.blueprintId === "ubuntu_24_04");
  if (!blueprint) throw new Error("Ubuntu 24.04 unavailable");
  const plan = api("get-bundles").bundles.filter(b =>
    b.isActive && b.power >= blueprint.minPower && b.ramSizeInGb >= 1 &&
    b.supportedPlatforms.includes("LINUX_UNIX") && b.publicIpv4AddressCount === 1 &&
    b.price > 0 && b.price <= 7).sort((a, b) => a.price - b.price)[0];
  if (!plan) throw new Error("No eligible IPv4 Linux plan within the $7 base price limit");
  console.log(region, name, plan.bundleId, "monthly base USD", plan.price);
  if (!create) return;
  inventory();
  await apply("create-instances", "--instance-names", name, "--availability-zone", region + "a",
    "--blueprint-id", blueprint.blueprintId, "--bundle-id", plan.bundleId,
    "--ip-address-type", "ipv4", "--user-data", userData);
  console.log("Creation requested. Inspect Lightsail if setup stops here.");
  const instance = () => api("get-instance", "--instance-name", name).instance;
  for (let i = 0; i < 60; i++) {
    await sleep(5000);
    if (instance().state.name !== "running") continue;
    await apply("put-instance-public-ports", "--instance-name", name,
      "--port-infos", "fromPort=443,toPort=443,protocol=tcp,cidrs=0.0.0.0/0");
    const { portStates } = api("get-instance-port-states", "--instance-name", name);
    const open = portStates.filter(port => port.state === "open");
    if (open.length !== 1 || open[0].fromPort !== 443 || open[0].toPort !== 443 ||
        open[0].protocol !== "tcp" || !open[0].cidrs?.includes("0.0.0.0/0")) {
      throw new Error("HTTPS-only firewall not confirmed");
    }
    await apply("allocate-static-ip", "--static-ip-name", ipName);
    await apply("attach-static-ip", "--static-ip-name", ipName, "--instance-name", name);
    for (let n = 0; n < 30; n++) {
      await sleep(2000);
      const current = instance();
      if (current.isStaticIp && current.publicIpAddress) {
        console.log("DNS A record", hostname, current.publicIpAddress);
        return;
      }
    }
    throw new Error("Static address pending. Check attachment before updating DNS.");
  }
  throw new Error("Instance startup timed out");
}

module.exports = { deploy };
if (require.main === module) {
  const [file, flag] = process.argv.slice(2);
  if (!file || (flag && flag !== "--create") || process.argv.length > 4) {
    throw new Error("Usage: node lightsail.cjs ADMISSIONS [--create]");
  }
  deploy({ account: process.env.RELAY_AWS_ACCOUNT, file, create: flag === "--create" })
    .catch(error => {
      console.error(error.status ? "AWS command failed. Check the error above." : error.message);
      process.exitCode = 1;
    });
}
