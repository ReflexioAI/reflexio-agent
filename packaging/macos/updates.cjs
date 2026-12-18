const { accessSync, constants, existsSync, readFileSync, writeFileSync, rmSync } = require("node:fs");
const {usable, prepare, serveArchive} = require("./staging.cjs");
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

async function verifyVersion(path, version) {
  const {stdout} = await execFile("/usr/bin/unzip",
    ["-p", path, "Reflexio Agent.app/Contents/Info.plist"], {encoding:"buffer", timeout:15000});
  const parsed = execFile("/usr/bin/plutil",
    ["-extract", "CFBundleShortVersionString", "raw", "-"], {timeout:5000});
  parsed.child.stdin.on("error", () => {}); // plutil reports invalid input on exit.
  parsed.child.stdin.end(stdout);
  if ((await parsed).stdout.trim() !== version) throw Error("Unexpected app version");
}

function writableInstall() {
  try {
    const bundle = join(process.resourcesPath, "../..");
    accessSync(bundle, constants.W_OK);
    accessSync(join(bundle, ".."), constants.W_OK);
    return true;
  } catch { return false; }
}

function updates({app, autoUpdater, BrowserWindow, dialog, shell}, restart, changed, verify = signed, request = fetch, writable = writableInstall, checkVersion = verifyVersion) {
  const disabled = join(app.getPath("userData"), "disable-auto-updates");
  const installed = app.getVersion();
  const base = "Reflexio-Agent-" + (process.arch === "x64" ? "x86_64" : process.arch);
  let panel, state, tag, notified, authorizationShown, phase = "idle";
  const dir = join(app.getPath("userData"), "update-cache");
  const log = join(app.getPath("userData"), "last-update.json");
  let assets, controller, server, timer, legacy, started, backgroundTransfer;
  let stages = [];
  function mark(stage, bytes) {
    stages.push({stage, bytes, elapsedMs: Date.now() - started});
    if (stage === "checked") return; // Keep the last installation across routine checks.
    try {
      writeFileSync(log, JSON.stringify({installed, tag, started, stages}));
    } catch { /* Diagnostics must never prevent an update. */ }
  }
  function cleanup() {
    clearTimeout(timer);
    server?.close();
    server = controller = null;
  }
  if (existsSync(log)) {
    try {
      const last = JSON.parse(readFileSync(log, "utf8"));
      if (last.tag === "v" + installed && last.stages.at(-1)?.stage === "restart") {
        started = last.started;
        stages = last.stages;
        stages.push({stage:"reopened", elapsedMs:Date.now() - started});
        writeFileSync(log, JSON.stringify({...last, stages}));
      }
    } catch { /* Ignore stale diagnostics. */ }
  }
  const notify = message => dialog.showMessageBox({message, buttons: ["OK"]});

  function render(title, detail, action, notes = false, progress) {
    state = {title, detail, action, notes, progress,
      secondary: phase === "ready" ? "Later" :
        phase === "downloading" && !legacy ? "Continue in Background" : ""};
    panel?.webContents.send("update-state", state);
  }

  function show(inactive = false) {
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
        if (action === "Download Update" || action === "Update and Restart") void download();
        else if (action === "Continue") void download(false, true);
        else if (action === "Restart Now") install();
        else if (action === "Try Again") void check(true);
        else if (action === "View Release") openRelease();
        else win.close();
      });
      win.webContents.once("did-finish-load", () => {
        win.webContents.send("update-state", state);
        if (inactive) win.showInactive();
        else win.show();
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
    cleanup();
    if (downloadFailed) mark("failed");
    phase = "idle";
    render(downloadFailed ? "Couldn’t download or verify the update" : "Couldn’t check for updates",
      "You’re still using Reflexio " + installed + ". Check your connection and try again.", "Try Again", downloadFailed);
    if (downloadFailed && !backgroundTransfer && !panel) show(true);
  }
  function current() {
    cleanup();
    phase = "idle";
    render("You’re up to date", "You’re using Reflexio " + installed + ". No newer stable version was found.", "Done");
  }
  function report(stage, done, total) {
    if (stage !== "transfer") mark(stage, total);
    if (total) {
      const mb = n => (n / 1e6).toFixed(1);
      render("Downloading Reflexio " + tag.slice(1) + "…",
        mb(done) + " of " + mb(total) + " MB · " + Math.floor(done / total * 100) + "%",
        null, false, done / total);
    } else {
      render(stage === "rebuild" ? "Applying changes…" : "Verifying update…",
        "You can keep working. Reflexio won’t restart automatically.");
    }
  }
  async function download(background = false, authorized = false) {
    phase = "downloading";
    backgroundTransfer = background;
    const url = releases + "/download/" + tag + "/";
    const version = tag.slice(1);
    let feed = url + base + ".json";
    render("Preparing update…", legacy ? "Reflexio will restart automatically after updating." :
      "You can keep working. Reflexio won’t restart automatically.");
    try {
      if (!legacy) {
        controller = new AbortController();
        const signal = controller.signal;
        const path = await prepare({dir, base, installed, tag, assets, url, request, signal, report});
        signal.throwIfAborted();
        await checkVersion(path, version);
        signal.throwIfAborted();
        mark("verified");
        render("Verifying update…", "Checking the app signature. You can keep working.");
        if (!authorized && !writable()) {
          cleanup();
          phase = "authorization";
          render("Download verified", "Preparing this update may require administrator approval. Continue when you’re ready.", "Continue", true);
          if (!panel && (!background || authorizationShown !== tag)) show(true);
          authorizationShown = tag;
          return;
        }
        server = await serveArchive(path, version, assets.find(a => a.name === base + ".zip"));
        signal.throwIfAborted();
        feed = server.url;
        controller = null;
      }
      mark("native");
      // Native work cannot be cancelled or identified by attempt. Keep sole
      // ownership until Squirrel reports a terminal event, even on a slow disk.
      timer = setTimeout(() => {
        render("Still preparing the update…", "You can keep working. If this persists, quit and reopen Reflexio.");
      }, 30 * 60 * 1000);
      timer.unref();
      autoUpdater.setFeedURL({url:feed, serverType:"json"});
      autoUpdater.checkForUpdates();
    } catch {
      if (controller?.signal.aborted) {
        cleanup();
        phase = "idle";
        mark("cancelled");
        render("Background download stopped", "You can still download this update manually.", "Download Update", true);
      } else failed();
    }
  }
  function install() {
    phase = "installing";
    mark("restart");
    render("Restarting Reflexio…", "Applying version " + tag.slice(1) + ". Reflexio will reopen automatically.");
    restart();
  }
  function deferred(reason, inactive = false) {
    if (phase === "installing") mark("deferred");
    if (reason.includes("The service is busy.")) reason = "Reflexio is still working. Restart after your current tasks finish.";
    phase = "ready";
    render("Reflexio " + tag.slice(1) + " is ready", reason, "Restart Now", true);
    if (!panel) show(inactive);
  }
  autoUpdater.on("error", () => { if (phase === "downloading") failed(); });
  autoUpdater.on("update-not-available", () => { if (phase === "downloading") current(); });
  autoUpdater.on("update-available", () => {
    if (phase === "downloading" && legacy) render("Downloading Reflexio " + tag.slice(1) + "…", "Reflexio will verify the update and restart automatically. Reopening may take a minute.");
  });
  autoUpdater.on("update-downloaded", () => {
    if (phase !== "downloading") return;
    cleanup();
    mark("ready");
    if (legacy) install();
    else deferred("Restart when you’re ready. You can also quit normally to apply the update.", true);
  });

  const checkInterval = 6 * 3600000;
  async function check(interactive) {
    // Reopen a recent pending confirmation offline. Refresh older releases
    // on the next check, without interrupting an open dialog.
    if (phase === "authorization" && !panel && Date.now() - started >= checkInterval &&
        (interactive || !existsSync(disabled))) phase = "idle";
    if (phase !== "idle") {
      if (interactive) show();
      return;
    }
    if (!interactive && (panel || existsSync(disabled))) return;
    started = Date.now();
    stages = [];
    phase = "checking";
    render("Checking for updates…", "Currently installed: Reflexio " + installed);
    if (interactive) show();
    try {
      const response = await request("https://api.github.com/repos/" + repo + "/releases/latest",
        {signal: AbortSignal.timeout(15000)});
      if (!response.ok && response.status !== 404) throw new Error();
      const release = response.ok ? await response.json() : null;
      tag = release?.tag_name || "";
      mark("checked");
      if (!tag.startsWith("v") || release.prerelease || release.draft || !newer(tag.slice(1), installed)) {
        current();
        return;
      }
      assets = release.assets;
      const has = name => assets.some(asset => asset.name === name);
      const native = has(base + ".json") && has(base + ".zip") && await verify();
      const title = "Reflexio " + tag.slice(1) + " is available";
      const detail = "You’re using version " + installed + ". ";
      legacy = !usable(assets.find(a => a.name === base + ".zip"));
      if (!interactive && existsSync(disabled) && !panel) return;
      if (!interactive && panel) interactive = true;
      if (native && !legacy) {
        if (!interactive) {
          await download(true);
          return;
        }
        render(title, detail + "Download now and restart when you’re ready.", "Download Update", true);
      } else if (native) {
        render(title, detail + "Reflexio will download the update and restart automatically.", "Update and Restart", true);
      } else {
        render(title, detail + "This build requires a manual update. Download the installer from GitHub, quit Reflexio and replace it in Applications.", "View Release");
      }
      if (!interactive && !panel && notified !== tag && !existsSync(disabled)) show();
      notified = tag;
    } catch { failed(); }
    finally { if (phase === "checking") phase = "idle"; }
  }
  function manualCheck() {
    if (panel) return show();
    return check(true);
  }
  setTimeout(() => void check(false), 15000).unref();
  setInterval(() => void check(false), checkInterval).unref();
  function automatic(enabled) {
    if (enabled === undefined) return !existsSync(disabled);
    if (enabled) rmSync(disabled, {force:true});
    else {
      writeFileSync(disabled, "");
      if (backgroundTransfer) controller?.abort();
    }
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
  function restartPrepared() {
    if (phase === "ready") install();
    else if (phase !== "installing") return false;
    return true;
  }
  return {checkbox, restartPrepared, manual: {label: "Check for Updates…", click: manualCheck}, automatic, deferred};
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

module.exports = {verifyVersion, updates, newer, addUpdateCheck};
