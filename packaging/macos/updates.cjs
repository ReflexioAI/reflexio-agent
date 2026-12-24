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

function updates({app, autoUpdater, BrowserWindow, dialog, shell, powerMonitor}, restart, changed, verify = signed, request = fetch, writable = writableInstall, checkVersion = verifyVersion) {
  const disabled = join(app.getPath("userData"), "disable-auto-updates");
  const reminder = join(app.getPath("userData"), "update-reminder.json");
  const checkInterval = 6 * 3600000, remindAfter = 24 * 3600000;
  const installed = app.getVersion();
  const base = "Reflexio-Agent-" + (process.arch === "x64" ? "x86_64" : process.arch);
  let panel, state, tag, phase = "idle";
  const dir = join(app.getPath("userData"), "update-cache");
  const log = join(app.getPath("userData"), "last-update.json");
  let assets, server, timer, legacy, started;
  let dismissed;
  try { dismissed = JSON.parse(readFileSync(reminder, "utf8")); }
  catch { /* Missing or damaged reminders should never hide an update. */ }

  let reply, preparation, expiry, deadline;
  function finish(ok, message) {
    const send = reply;
    reply = undefined;
    clearTimeout(expiry);
    preparation?.abort();
    preparation = undefined;
    send?.(ok, message);
  }
  async function latest() {
    const response = await request("https://api.github.com/repos/" + repo + "/releases/latest",
      {signal: AbortSignal.timeout(15000)});
    if (!response.ok && response.status !== 404) throw new Error();
    return response.ok ? response.json() : null;
  }
  function expire() {
    if (reply && phase !== "installing")
      finish(false, "Update timed out. Check for Updates to see whether a restart is ready.");
  }
  function interrupt() {
    if (reply && phase !== "installing") finish(false, "Update interrupted by shutdown.");
  }
  async function command(send) {
    if (reply || !["idle", "ready", "available", "authorization"].includes(phase))
      return send(false, "An update is already in progress. Try again later.");
    if (!writable()) return send(false, "Use Check for Updates. Administrator approval may be required.");
    reply = send;
    preparation = new AbortController();
    // Leave time for the second instance to read its result before exiting.
    deadline = Date.now() + 29 * 60_000;
    expiry = setTimeout(expire, deadline - Date.now());
    expiry.unref();
    if (phase === "ready") {
      // Squirrel owns the staged archive. Never substitute a different release.
      try {
        const release = await latest();
        if (reply !== send) return;
        if (release?.tag_name && release.tag_name !== tag)
          return finish(false, "The prepared version differs from the latest release. Use the latest disk image from GitHub Releases.");
        const zip = list => list?.find(asset => asset.name === base + ".zip");
        const published = zip(release?.assets);
        if (phase === "ready" && !legacy && release?.tag_name === tag &&
            !release.draft && !release.prerelease && usable(published) &&
            published.digest === zip(assets).digest && writable()) return install(send);
      } catch { /* Keep the prepared update available to the app menu. */ }
      if (reply === send) finish(false, "Cannot verify the prepared release. Retry later or use the latest disk image.");
      return;
    }
    // Refresh the stable release even if an older offer is still open.
    phase = "idle";
    panel?.close();
    void check(false);
  }

  function canOffer() {
    if (reply) return true;
    // A manual check can join a scheduled one, or close while verification runs.
    if (phase === "checking") return Boolean(panel);
    if (existsSync(disabled) || locked()) return false;
    if (dismissed?.tag !== tag || !Number.isFinite(dismissed.at)) return true;
    const age = Date.now() - dismissed.at;
    return age < 0 || age >= remindAfter;
  }

  function later() {
    dismissed = {tag, at: Date.now()};
    try { writeFileSync(reminder, JSON.stringify(dismissed)); }
    catch { /* Still remember the choice until quit. */ }
  }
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
    server = null;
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
      secondary: phase === "available" && !existsSync(disabled) ? "Remind Me Later" :
        phase === "available" || phase === "ready" ? "Later" :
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
      win.on("closed", () => {
        panel = null;
        if (phase === "available") {
          later();
          phase = "idle";
        }
      });
      win.webContents.setWindowOpenHandler(() => ({action: "deny"}));
      win.webContents.on("will-navigate", event => event.preventDefault());
      win.webContents.ipc.on("update-action", (_, action) => {
        if (panel !== win) return;
        if (action === "details" && state.notes) return openRelease();
        if (!state.action || action !== state.action) return;
        if (action === "Download Update" || action === "Update and Restart") void download();
        else if (action === "Continue") void download(true);
        else if (action === "Restart Now") install();
        else if (action === "Try Again") void check(true);
        else if (action === "View Release") openRelease();
        else if (action === "Download Installer") openRelease(true);
        else win.close();
      });
      win.webContents.once("did-finish-load", () => {
        if (panel !== win) return;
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

  function installerName() {
    return base + "-" + tag.slice(1) + ".dmg";
  }
  function openRelease(installer = false) {
    const path = installer ? "/download/" + tag + "/" + installerName() : "/tag/" + tag;
    void shell.openExternal(releases + path).catch(() => notify("Could not open GitHub. Check your default browser."));
  }
  function failed() {
    const downloadFailed = phase === "downloading";
    cleanup();
    if (downloadFailed) mark("failed");
    phase = "idle";
    render(downloadFailed ? "Couldn’t download or verify the update" : "Couldn’t check for updates",
      "You’re still using Reflexio " + installed + ". Check your connection and try again.", "Try Again", downloadFailed);
    if (reply) return finish(false, state.title);
    if (downloadFailed && !panel) show(true);
  }
  function current() {
    cleanup();
    phase = "idle";
    finish(true, "Already up to date. Running Reflexio " + installed);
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
  async function download(authorized = false) {
    phase = "downloading";
    const caller = reply;
    function interrupted() {
      if (caller && caller === reply && Date.now() >= deadline) expire();
      if (!caller || caller === reply) return false;
      cleanup();
      phase = "idle";
      render("Update interrupted", "Check for updates to try again.", "Try Again");
      return true;
    }
    const url = releases + "/download/" + tag + "/";
    const version = tag.slice(1);
    let feed = url + base + ".json";
    render("Preparing update…", legacy ? "Reflexio will restart automatically after updating." :
      "You can keep working. Reflexio won’t restart automatically.");
    try {
      if (!legacy) {
        const path = await prepare({signal:preparation?.signal, dir, base, installed, tag, assets, url, request, report});
        if (interrupted()) return;
        await checkVersion(path, version);
        if (interrupted()) return;
        mark("verified");
        render("Verifying update…", "Checking the app signature. You can keep working.");
        if (!authorized && !writable()) {
          cleanup();
          if (reply) {
            phase = "idle";
            return finish(false, "Use Check for Updates. Administrator approval may be required.");
          }
          phase = "authorization";
          render("Download verified", "Preparing this update may require administrator approval. Continue when you’re ready.", "Continue", true);
          if (!panel) show(true);
          return;
        }
        server = await serveArchive(path, version, assets.find(a => a.name === base + ".zip"));
        if (interrupted()) return;
        feed = server.url;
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
    } catch { if (!interrupted()) failed(); }
  }
  function install(confirmed) {
    if (phase === "ready" && reply && confirmed !== reply)
      finish(false, "A separate restart was requested in the app.");
    if (reply && Date.now() >= deadline) {
      expire();
      return deferred("Restart when you’re ready.", true);
    }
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
    if (reply) return finish(false, reason);
    if (!panel) show(inactive);
  }
  autoUpdater.on("error", () => { if (phase === "downloading") failed(); });
  autoUpdater.on("update-not-available", () => { if (phase === "downloading") reply ? failed() : current(); });
  autoUpdater.on("update-available", () => {
    if (phase === "downloading" && legacy) render("Downloading Reflexio " + tag.slice(1) + "…", "Reflexio will verify the update and restart automatically. Reopening may take a minute.");
  });
  autoUpdater.on("update-downloaded", () => {
    if (phase !== "downloading") return;
    cleanup();
    mark("ready");
    if (legacy || reply) install();
    else deferred("Restart when you’re ready. You can also quit normally to apply the update.", true);
  });

  async function check(interactive) {
    // Reopen a recent pending confirmation offline. Refresh older releases
    // on the next check, without interrupting an open dialog.
    if (phase === "authorization" && !panel && Date.now() - started >= checkInterval &&
        (interactive || !existsSync(disabled))) phase = "idle";
    if (phase !== "idle") {
      if (interactive && phase === "polling") phase = "checking";
      if (interactive) show();
      return;
    }
    if (!reply && !interactive && (panel || existsSync(disabled))) return;
    started = Date.now();
    stages = [];
    phase = interactive ? "checking" : "polling";
    render("Checking for updates…", "Currently installed: Reflexio " + installed);
    if (interactive) show();
    try {
      const caller = reply;
      const release = await latest();
      if (caller && caller !== reply) return;
      tag = release?.tag_name || "";
      mark("checked");
      if (reply && (!tag.startsWith("v") || !version.test(tag.slice(1)) ||
          release.prerelease || release.draft)) return failed();
      if (!tag.startsWith("v") || release.prerelease || release.draft || !newer(tag.slice(1), installed)) {
        current();
        return;
      }
      if (!canOffer()) return;
      assets = release.assets;
      const has = name => assets.some(asset => asset.name === name);
      const hasFeed = has(base + ".json") && has(base + ".zip");
      const native = hasFeed && await verify();
      if (caller && caller !== reply) return;
      const title = "Reflexio " + tag.slice(1) + " is available";
      const detail = "You’re using version " + installed + ". ";
      legacy = !usable(assets.find(a => a.name === base + ".zip"));
      if (!canOffer()) return;
      if (reply) {
        if (native && !legacy) return download();
        phase = "idle";
        return finish(false, "A verified in-app update is unavailable. Use Check for Updates.");
      }
      phase = "available";
      if (native && !legacy) {
        render(title, detail + "Download now and restart when you’re ready.", "Download Update", true);
      } else if (native) {
        render(title, detail + "Reflexio will download the update and restart automatically.", "Update and Restart", true);
      } else {
        const installer = has(installerName());
        const reason = hasFeed ? "This copy of Reflexio couldn’t be verified." :
          "An in-app update isn’t available for this Mac.";
        const next = installer ? "Quit Reflexio and replace it in Applications using the disk image. Your chats and settings are kept." :
          "Check GitHub for a compatible installer.";
        render(title, reason + " " + next, installer ? "Download Installer" : "View Release", installer);
      }
      if (!panel) show(true);
    } catch { failed(); }
    finally { if (phase === "checking" || phase === "polling") phase = "idle"; }
  }
  function manualCheck() {
    if (reply) return notify("An update was requested from the command line.");
    if (panel) return show();
    return check(true);
  }
  let nextCheck, scheduleTimer;
  function locked() {
    if (powerMonitor.getSystemIdleState(60) !== "locked") return false;
    nextCheck = 0; // Wait for unlock, including when the Mac locked during a request.
    return true;
  }
  function schedule(delay) {
    clearTimeout(scheduleTimer);
    nextCheck = Date.now() + delay;
    scheduleTimer = setTimeout(scheduled, delay);
    scheduleTimer.unref();
  }
  function scheduled() {
    if (existsSync(disabled)) return;
    schedule(checkInterval);
    if (!locked()) void check(false);
  }
  function catchUp() {
    if (Date.now() >= nextCheck) scheduled();
  }
  powerMonitor.on("resume", catchUp);
  powerMonitor.on("unlock-screen", catchUp);
  if (!existsSync(disabled)) schedule(15000);
  function automatic(enabled) {
    if (enabled === undefined) return !existsSync(disabled);
    if (enabled) {
      rmSync(disabled, {force:true});
      scheduled();
    } else {
      writeFileSync(disabled, "");
      clearTimeout(scheduleTimer);
    }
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
  function restartAccepted() {
    finish(true, "Restart requested for Reflexio " + tag.slice(1) + ". Verify the version after reopening.");
  }
  return {checkbox, command, interrupt, restartAccepted, restartPrepared, manual: {label: "Check for Updates…", click: manualCheck}, automatic, deferred};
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
