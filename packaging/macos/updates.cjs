const { existsSync, writeFileSync, rmSync } = require("node:fs");
const { join } = require("node:path");
const execFile = require("node:util").promisify(require("node:child_process").execFile);

const repo = "ReflexioAI/reflexio-agent";
const releases = "https://github.com/" + repo + "/releases";
const version = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/;

function newer(candidate, installed) {
  if (!version.test(candidate) || !version.test(installed)) return false;
  const current = installed.split(".");
  for (const [i, part] of candidate.split(".").entries()) {
    const delta = Number(part) - Number(current[i]);
    if (delta) return delta > 0;
  }
  return false;
}

async function signed() {
  try {
    await execFile("/usr/bin/codesign", ["--verify", "-R=anchor apple generic and certificate leaf[field.1.2.840.113635.100.6.1.13] exists and identifier \"ai.reflexio.agent\"",
      join(process.resourcesPath, "../..")], {timeout: 60000});
    return true;
  } catch {
    return false;
  }
}

function updates({app, autoUpdater, dialog, shell}, restart, changed, verify = signed, request = fetch) {
  const disabled = join(app.getPath("userData"), "disable-auto-updates");
  const installed = app.getVersion();
  const arch = process.arch === "x64" ? "x86_64" : process.arch;
  let busy = false, manual = false, ready = "", notified = "";
  const notify = message => dialog.showMessageBox({message, buttons: ["OK"]});
  function failed() {
    busy = false;
    if (manual) void notify("Could not update Reflexio. Check your connection and try again later.");
  }
  function offer() {
    if (dialog.showMessageBoxSync({
      message: "Reflexio " + ready + " is ready",
      detail: "Restart now or install when you next quit Reflexio.",
      buttons: ["Restart and Update", "Later"], cancelId: 1,
    }) === 0) restart();
  }
  autoUpdater.on("error", failed);
  autoUpdater.on("update-not-available", () => {
    busy = false;
    if (manual) void notify("Reflexio " + installed + " is up to date.");
  });
  autoUpdater.on("update-downloaded", (_event, _notes, name) => {
    busy = false;
    ready = name || "update";
    if (manual || !existsSync(disabled)) offer();
  });

  async function check(interactive) {
    if (!interactive && existsSync(disabled)) return;
    if (ready) return interactive && offer();
    if (busy) return interactive && notify("An update check or download is already in progress.");
    busy = true;
    manual = interactive;
    try {
      const response = await request("https://api.github.com/repos/" + repo + "/releases/latest",
        {signal: AbortSignal.timeout(15000)});
      if (!response.ok && response.status !== 404) throw new Error();
      const release = response.ok ? await response.json() : null;
      const tag = release?.tag_name || "";
      if (!tag.startsWith("v") || release.prerelease || release.draft || !newer(tag.slice(1), installed)) {
        busy = false;
        if (manual) await notify("Reflexio " + installed + " · No newer stable release found.");
        return;
      }
      const has = name => release.assets.some(asset => asset.name === name);
      const base = "Reflexio-Agent-" + arch;
      const feed = base + ".json";
      const native = has(feed) && has(base + ".zip") && await verify();
      if (!manual && existsSync(disabled)) { busy = false; return; }
      if (native) {
        autoUpdater.setFeedURL({url: releases + "/download/" + tag + "/" + feed, serverType: "json"});
        autoUpdater.checkForUpdates();
        return;
      }
      if (!manual && notified === tag) { busy = false; return; }
      notified = tag;
      if (dialog.showMessageBoxSync({
        message: "Reflexio " + tag.slice(1) + " is available",
        detail: "This build requires a manual update. Download the Mac installer and replace Reflexio in Applications after quitting.",
        buttons: ["View Release", "Later"], cancelId: 1,
      }) === 0) await shell.openExternal(releases + "/tag/" + tag);
      busy = false;
    } catch { failed(); }
  }
  setTimeout(() => void check(false), 15000).unref();
  setInterval(() => void check(false), 6 * 3600000).unref();
  function automatic(enabled) {
    if (enabled === undefined) return !existsSync(disabled);
    if (enabled) rmSync(disabled, {force:true});
    else writeFileSync(disabled, "");
    if (enabled) void check(false);
    return enabled;
  }
  const checkbox = {
    id: "automatic", label: "Automatic Updates", type: "checkbox", checked: automatic(),
    click: item => {
      try {
        automatic(item.checked);
      } catch {
        item.checked = automatic();
        return notify("Could not save the update preference.");
      }
      changed();
    },
  };
  return {checkbox, manual: {label: "Check for Updates…", click: () => check(true)}, automatic};
}

// Preserve Electron's standard menus, shortcuts and native macOS roles.
function addUpdateCheck({Menu, MenuItem}, manual) {
  const menu = Menu.getApplicationMenu();
  const application = menu?.items.find(item => item.role === "appmenu")?.submenu;
  if (!application) return;
  const about = application.items.findIndex(item => item.role === "about");
  application.insert(about + 1, new MenuItem(manual));
  Menu.setApplicationMenu(menu);
}

module.exports = {updates, newer, addUpdateCheck};
