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

function updates({app, autoUpdater, BrowserWindow, dialog, shell}, restart, changed, verify = signed, request = fetch) {
  const disabled = join(app.getPath("userData"), "disable-auto-updates");
  const installed = app.getVersion();
  const base = "Reflexio-Agent-" + (process.arch === "x64" ? "x86_64" : process.arch);
  let panel, state, tag, notified, phase = "idle";
  const notify = message => dialog.showMessageBox({message, buttons: ["OK"]});

  function render(title, detail, action, notes = false) {
    state = {title, detail, action, notes};
    panel?.webContents.send("update-state", state);
  }

  function show() {
    if (!panel) {
      const win = panel = new BrowserWindow({
        width: 480, height: 228, resizable: false, fullscreenable: false,
        title: "Reflexio Agent Update", show: false,
        webPreferences: {preload: join(__dirname, "update-preload.cjs"), sandbox: true, contextIsolation: true},
      });
      win.on("closed", () => { panel = null; });
      win.webContents.setWindowOpenHandler(() => ({action: "deny"}));
      win.webContents.on("will-navigate", event => event.preventDefault());
      win.webContents.ipc.on("update-action", (_, action) => {
        if (panel !== win) return;
        if (action === "details" && state.notes) return openRelease();
        if (!state.action || action !== state.action) return;
        if (action === "Update and Restart") download();
        else if (action === "Restart Now") install();
        else if (action === "Try Again") void check(true);
        else if (action === "View Release") openRelease();
        else win.close();
      });
      win.webContents.once("did-finish-load", () => {
        win.webContents.send("update-state", state);
        win.show();
      });
      void win.loadFile(join(__dirname, "update.html"));
    } else {
      if (panel.isMinimized()) panel.restore();
      panel.show();
      panel.focus();
    }
  }

  function openRelease() {
    void shell.openExternal(releases + "/tag/" + tag).catch(() => notify("Could not open GitHub. Check your default browser."));
  }
  function failed() {
    const downloadFailed = phase === "downloading";
    phase = "idle";
    render(downloadFailed ? "Couldn’t download or verify the update" : "Couldn’t check for updates",
      "You’re still using Reflexio " + installed + ". Check your connection and try again.", "Try Again", downloadFailed);
    if (downloadFailed && !panel) show();
  }
  function current() {
    phase = "idle";
    render("You’re up to date", "You’re using Reflexio " + installed + ". No newer stable version was found.", "Done");
  }
  function download() {
    phase = "downloading";
    render("Preparing update…", "Reflexio will restart automatically after updating to " + tag.slice(1) + ".");
    try {
      autoUpdater.setFeedURL({url: releases + "/download/" + tag + "/" + base + ".json", serverType: "json"});
      autoUpdater.checkForUpdates();
    } catch { failed(); }
  }
  function install() {
    render("Restarting Reflexio…", "Applying version " + tag.slice(1) + ". Reflexio will reopen automatically. This may take a minute.");
    restart();
  }
  function deferred(reason) {
    render("Reflexio " + tag.slice(1) + " is ready", reason, "Restart Now", true);
    if (!panel) show();
  }
  autoUpdater.on("error", () => { if (phase === "downloading") failed(); });
  autoUpdater.on("update-not-available", () => { if (phase === "downloading") current(); });
  autoUpdater.on("update-available", () => {
    if (phase === "downloading") render("Downloading Reflexio " + tag.slice(1) + "…", "Reflexio will verify the update and restart automatically. Reopening may take a minute.");
  });
  autoUpdater.on("update-downloaded", () => {
    if (phase !== "downloading") return;
    phase = "ready";
    install();
  });

  async function check(interactive) {
    if (phase !== "idle") {
      if (interactive) show();
      return;
    }
    if (!interactive && (panel || existsSync(disabled))) return;
    phase = "checking";
    render("Checking for updates…", "Currently installed: Reflexio " + installed);
    if (interactive) show();
    try {
      const response = await request("https://api.github.com/repos/" + repo + "/releases/latest",
        {signal: AbortSignal.timeout(15000)});
      if (!response.ok && response.status !== 404) throw new Error();
      const release = response.ok ? await response.json() : null;
      tag = release?.tag_name || "";
      if (!tag.startsWith("v") || release.prerelease || release.draft || !newer(tag.slice(1), installed)) {
        current();
        return;
      }
      const has = name => release.assets.some(asset => asset.name === name);
      const native = has(base + ".json") && has(base + ".zip") && await verify();
      const title = "Reflexio " + tag.slice(1) + " is available";
      const detail = "You’re using version " + installed + ". ";
      if (native) {
        render(title, detail + "Reflexio will download the update and restart automatically.", "Update and Restart", true);
      } else {
        render(title, detail + "This build requires a manual update. Download the installer from GitHub, quit Reflexio and replace it in Applications.", "View Release");
      }
      if (!interactive && !panel && notified !== tag && !existsSync(disabled)) show();
      notified = tag;
    } catch { failed(); }
    finally { phase = "idle"; }
  }
  function manualCheck() {
    if (panel) return show();
    return check(true);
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
  return {checkbox, manual: {label: "Check for Updates…", click: manualCheck}, automatic, deferred};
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
