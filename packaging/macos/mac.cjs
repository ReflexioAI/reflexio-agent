const electron = require("electron");
const { app, dialog, Menu, Tray, nativeImage } = electron;
const { spawn } = require("node:child_process");
const { join } = require("node:path");
const { createInterface } = require("node:readline");

let installing = false, updateDeferred, requestUpdate, restartAccepted, interruptUpdate;
let child, window, tray, quitting, restarting, setup;
function show() {
  if (!window) return;
  if (window.isMinimized()) window.restore();
  window.show();
  window.focus();
}

function start() {
  return new Promise(resolve => {
    child = spawn(join(process.resourcesPath, "python/bin/python3"), ["-I", "-B", "-u", join(__dirname, "host.py")], {
      cwd: app.getPath("home"), stdio: ["pipe", "pipe", "ignore"],
    });
    const timeout = setTimeout(() => child.kill(), 60000);
    child.stdin.on("error", () => {}); // A closed pipe is handled by the close event.
    child.on("error", () => {});
    child.once("close", async () => {
      clearTimeout(timeout);
      child = null;
      resolve(null);
      if (!quitting) {
        restarting = dialog.showMessageBoxSync({
          type: "warning", message: "Reflexio could not stay connected to the local service.",
          detail: "Try reopening Reflexio. If this keeps happening, check disk space and whether another service is starting.",
          buttons: ["Reopen", "Quit"], cancelId: 1,
        }) === 0;
      }
      await app.reflexioLauncher.cancelEnrollment?.();
      if (installing) {
        restartAccepted();
        return electron.autoUpdater.quitAndInstall();
      }
      if (restarting) app.relaunch();
      app.exit(0);
    });
    createInterface({ input: child.stdout }).on("line", line => {
      const message = JSON.parse(line);
      if (message.error) {
        const wasInstalling = installing;
        quitting = restarting = installing = false;
        if (wasInstalling) updateDeferred(message.error);
        else dialog.showErrorBox("Could not quit Reflexio", message.error);
        return;
      }
      clearTimeout(timeout);
      setup = message.setup;
      tray = new Tray(nativeImage.createFromPath(join(__dirname, "assets/app-icon.png")).resize({width: 18}));
      tray.setToolTip("Reflexio Agent");
      // Only builds with a verified Squirrel launcher include the helper.
      if (process.versions.electron === "45.7.0") {
        try { require("./installer.node"); }
        catch { console.warn("Reflexio: using standard installer scheduling"); }
      }
      const {updates, addUpdateCheck} = require("./updates.cjs");
      const updater = updates(electron, () => {
        installing = true;
        app.quit();
      }, () => window?.webContents.send("reflexio:updates-changed"));
      const {manual, checkbox, automatic, deferred, restartPrepared} = updater;
      updateDeferred = deferred;
      restartAccepted = updater.restartAccepted;
      interruptUpdate = updater.interrupt;
      if (message.managed) requestUpdate = updater.command;
      addUpdateCheck(electron, manual);
      const login = require("./login.cjs").loginItem(electron, () => {
        if (window && !window.isDestroyed()) window.webContents.send("reflexio:login-changed");
      });
      const menu = Menu.buildFromTemplate([
        {label: "Open Reflexio", click: show},
        {label: message.managed ? "Running on this Mac" : "Connected to existing service", enabled: false},
        login.checkbox,
        {type: "separator"},
        manual,
        checkbox,
        {type: "separator"},
        {label: "Restart Reflexio", click: () => { if (restartPrepared()) return; restarting = true; app.quit(); }},
        {label: "Quit Reflexio", click: () => app.quit()},
      ]);
      app.reflexioLauncher.startAtLogin = login.bind(tray, menu);
      app.reflexioLauncher.automaticUpdates = enabled => {
        const checked = automatic(enabled);
        menu.getMenuItemById("automatic").checked = checked;
        return checked;
      };
      resolve(message.url);
    });
  });
}

const { build, revision } = require("./package.json");

function attach(win) {
  window = win;
  win.on("close", event => {
    if (!quitting) {
      event.preventDefault();
      win.hide();
    }
  });
  win.webContents.on("did-finish-load", () => {
    const identity = app.getVersion() + " (" + build + ") · " + revision.slice(0, 12);
    void win.webContents.executeJavaScript(`{
      const about = document.createElement("details");
      about.className = "settings-card";
      const summary = document.createElement("summary");
      summary.textContent = "About Reflexio for Mac";
      about.append(summary, ${JSON.stringify(identity)});
      document.querySelector("#generalPage .settings-content")?.append(about);
    }`);
  });
  if (setup) win.webContents.once("did-finish-load", () => {
    void win.webContents.executeJavaScript('document.getElementById("connectionNav")?.click()');
  });
}

if (require("./update-command.cjs").singleInstance(app, show, reply => {
  if (!requestUpdate || quitting) return reply(false, "Reflexio must be running its own server and ready.");
  requestUpdate(reply);
})) {
  app.on("activate", show);
  app.on("before-quit", event => {
    if (!installing) interruptUpdate?.();
    if (!child) return;
    event.preventDefault();
    if (!quitting) child.stdin.write("q");
    quitting = true;
  });
  app.whenReady().then(() => app.setAboutPanelOptions({
    applicationVersion: app.getVersion(), version: build, credits: "Git " + revision.slice(0, 12),
  }));
  const passkeys = require("node:fs").existsSync(join(process.resourcesPath, "../embedded.provisionprofile"));
  app.reflexioLauncher = { start, attach, passkeys };
  require("./desktop_window.cjs");
}
