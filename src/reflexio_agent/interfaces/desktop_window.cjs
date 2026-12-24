const { app, BrowserWindow, WebContentsView, Notification, dialog, globalShortcut, ipcMain, shell, systemPreferences } = require("electron");
const { join } = require("node:path");
const { execFile } = require("node:child_process");
const icon = join(__dirname, "assets", "app-icon.png");
const insertScript = `ObjC.import("AppKit");
ObjC.import("ApplicationServices");
ObjC.bindFunction("AXUIElementCopyAttributeValue", ["int", ["id", "id", "id*"]]);
ObjC.bindFunction("AXUIElementCreateApplication", ["id", ["int"]]);
ObjC.bindFunction("AXUIElementSetAttributeValue", ["int", ["id", "id", "id"]]);
ObjC.bindFunction("CFEqual", ["bool", ["id","id"]]);
function run(argv) {
  const app = $.NSWorkspace.sharedWorkspace.frontmostApplication;
  if (!$.AXIsProcessTrusted() || app.processIdentifier === Number(argv[0])) throw Error("Unavailable");
  function read(item, key) {
    const result = Ref();
    if ($.AXUIElementCopyAttributeValue(item, $(key), result) !== 0) throw Error("Unsupported field");
    return result[0];
  }
  const target = $.AXUIElementCreateApplication(app.processIdentifier);
  const field = read(target, "AXFocusedUIElement");
  const role = ObjC.unwrap(read(field, "AXRole"));
  if (role !== "AXTextArea" && role !== "AXTextField") throw Error("Unsupported field");
  if (role === "AXTextField" && ObjC.unwrap(read(field, "AXSubrole")) === "AXSecureTextField") throw Error("Private field");
  const selection = read(field, "AXSelectedTextRange");
  const output = $.NSFileHandle.fileHandleWithStandardOutput;
  output.writeData($(JSON.stringify(ObjC.unwrap(app.localizedName))+"\\n").dataUsingEncoding($.NSUTF8StringEncoding));
  const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
  if (!data.length || app.terminated) return;
  const text = $.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding);
  if (!$.CFEqual(field, read(target, "AXFocusedUIElement")) ||
      !$.CFEqual(selection, read(field, "AXSelectedTextRange"))) throw Error("Selection moved");
  if ($.AXUIElementSetAttributeValue(field, $("AXSelectedText"), text) !== 0) throw Error("Cannot insert");
}`;
app.setName(app.reflexioLauncher ? "Reflexio Agent" : "reflexio agent");
if (process.platform === "linux") {
  // Chromium leaves speech-dispatcher off unless asked, so device voices never load without it.
  app.commandLine.appendSwitch("enable-speech-dispatcher");
  // Wayland desktops grant system-wide shortcuts through the desktop portal.
  app.commandLine.appendSwitch("enable-features", "GlobalShortcutsPortal");
}

app.whenReady().then(async () => {
  // The launcher passes the private connection-screen URL via stdin.
  let url = "";
  if (app.reflexioLauncher) {
    url = await app.reflexioLauncher.start();
    if (!url) return;
  } else {
    process.stdin.setEncoding("utf8");
    for await (const chunk of process.stdin) url += chunk;
  }
  if (!/^http:\/\/127\.0\.0\.1:\d+\/(?:\?client=desktop&picker=\d+)?#[-_A-Za-z0-9]{43}(?:\.[-_A-Za-z0-9]{43})?$/.test(url)) {
    dialog.showErrorBox("reflexio agent", "Start the desktop app with reflexio-agent desktop.");
    app.exit(1);
    return;
  }
  const mac = process.platform === "darwin";
  if (mac) app.dock.setIcon(icon);
  let passkeys = false;
  if (mac && app.reflexioLauncher?.passkeys && app.configureWebAuthn) {
    try {
      app.configureWebAuthn({platformPasskeys: true});
      passkeys = true;
    } catch { /* Older runtimes can still use browser enrollment. */ }
  }
  // Linux delivers through the desktop's freedesktop notification service.
  const notificationsSupported = (mac || process.platform === "linux") && Notification.isSupported();
  const win = new BrowserWindow({
    icon,
    ...(mac && { titleBarStyle: "hiddenInset", trafficLightPosition: { x: 14, y: 17 } }),
    width: 1120, height: 780, show: false, autoHideMenuBar: true,
    webPreferences: {
      sandbox: true, contextIsolation: true, nodeIntegration: false,
      preload: join(__dirname, "desktop_preload.cjs"),
      ...((mac || notificationsSupported) && { backgroundThrottling: false }),
      additionalArguments: [
        ...(notificationsSupported ? ["--reflexio-notifications"] : []),
        ...(mac ? ["--reflexio-privacy"] : []),
        ...(passkeys ? ["--reflexio-passkeys"] : []),
        ...(mac && app.reflexioLauncher?.startAtLogin ? ["--reflexio-login"] : []),
        ...(app.reflexioLauncher?.automaticUpdates ? ["--reflexio-updates"] : []),
      ],
    }
  });
  const initial = new URL(url);
  const pickerPort = initial.searchParams.get("picker");
  const picker = pickerPort ? "http://127.0.0.1:" + pickerPort : initial.origin;
  const pickerKey = initial.hash.slice(1).split(".").at(-1);
  let overlay, panel, toggleCompanion, selecting = false;
  function sizeOverlay() {
    if (!overlay) return;
    const [width, height] = win.getContentSize();
    overlay.setBounds({ x: 0, y: 0, width, height });
  }
  function closeOverlay(resume = true) {
    if (!overlay) return;
    win.contentView.removeChildView(overlay);
    overlay.webContents.close();
    overlay = null;
    win.webContents.focus();
    if (resume && mac && isLocalChat(win.webContents.getURL())) {
      win.webContents.send("reflexio:companion-overlay", false);
    }
  }
  function isChatTarget(next) {
    return next.protocol === "http:" && next.pathname === "/" &&
      next.searchParams.get("client") === "desktop" && /^#[-_A-Za-z0-9]{43}$/.test(next.hash);
  }
  function isLocalChat(url) {
    if (!URL.canParse(url)) return false;
    const page = new URL(url);
    return page.protocol === "http:" && page.hostname === "127.0.0.1" &&
      page.pathname === "/" && page.searchParams.get("client") === "desktop";
  }
  if (mac) {
    // Only the verified main chat may resize the window or start the native selection UI.
    let original, voicePanel;
    const fromChat = event => event.sender === win.webContents &&
      event.senderFrame === win.webContents.mainFrame && isLocalChat(event.senderFrame.url);
    const trusted = event => fromChat(event) && !overlay;
    // The pointer is a non-interactive native surface. No web or model content is loaded.
    let pointer, timeout, shape;
    function clearPointer() {
      clearTimeout(timeout);
      if (pointer && !pointer.isDestroyed()) pointer.destroy();
      pointer = null;
    }
    async function pointAt(x, y, w, h) {
      if (!Number.isSafeInteger(x) || !Number.isSafeInteger(y)) return false;
      const region = w !== undefined || h !== undefined;
      if (region && ![w,h].every(n => Number.isSafeInteger(n) && n > 0 && n <= 8192)) return false;
      const width = region ? w + 12 : 58, height = region ? h + 12 : 58;
      const key = region ? width + "x" + height : "point";
      if (shape !== key) clearPointer();
      shape = key;
      if (!pointer) {
        const tip = pointer = new BrowserWindow({
          width, height, transparent: true, frame: false, show: false,
          focusable: false, hasShadow: false, skipTaskbar: true,
          webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false, javascript: false },
        });
        tip.setIgnoreMouseEvents(true);
        tip.setAlwaysOnTop(true, "floating");
        const svg = region ?
          `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">` +
          `<rect x="4" y="4" width="${w+4}" height="${h+4}" rx="16" fill="none" stroke="white" stroke-width="6"/>` +
          `<rect x="4" y="4" width="${w+4}" height="${h+4}" rx="16" fill="none" stroke="#235aff" stroke-width="3"/></svg>` :
          '<svg xmlns="http://www.w3.org/2000/svg" width="58" height="58">' +
          '<circle cx="29" cy="29" r="17" fill="none" stroke="white" stroke-width="6"/>' +
          '<circle cx="29" cy="29" r="17" fill="none" stroke="#235aff" stroke-width="3"/>' +
          '<path d="M29 29l6 26 6-7 7 8 5-5-8-7 8-5z" fill="#235aff" stroke="white" stroke-width="2"/></svg>';
        await tip.loadURL("data:image/svg+xml," + encodeURIComponent(svg));
        if (pointer !== tip) return false;
      }
      pointer.setPosition(x - Math.round(width / 2), y - Math.round(height / 2));
      pointer.showInactive();
      clearTimeout(timeout);
      timeout = setTimeout(clearPointer, 1200);
      return true;
    }
    // Voice stays in the chat renderer. Losing its visible controls ends capture.
    function closeVoicePanel() {
      const previous = voicePanel;
      voicePanel = null;
      if (previous && !previous.isDestroyed()) previous.destroy();
    }
    async function presentVoice() {
      if (voicePanel || original || screenLocked) return false;
      const { screen } = require("electron");
      const area = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea;
      const width = Math.min(404, area.width), height = 56;
      const bar = voicePanel = new BrowserWindow({
        type: "panel", frame: false, show: false, resizable: false, fullscreenable: false,
        title: "Companion", width, height, alwaysOnTop: true,
        x: area.x + Math.floor((area.width-width)/2), y: area.y + area.height-height-24,
        webPreferences: {sandbox:true, contextIsolation:true, nodeIntegration:false,
          preload:join(__dirname, "companion_panel.cjs")},
      });
      bar.webContents.setWindowOpenHandler(() => ({action:"deny"}));
      bar.webContents.on("will-navigate", event => event.preventDefault());
      const lost = () => { if (voicePanel === bar && !screenLocked) interrupt(); };
      bar.on("hide", lost);
      bar.on("closed", lost);
      bar.webContents.on("render-process-gone", lost);
      try {
        await bar.loadURL(`data:text/html,<meta http-equiv=Content-Security-Policy content="default-src 'none'; style-src 'unsafe-inline'"><body>`);
        if (voicePanel !== bar) return false;
        bar.showInactive();
        return "detached";
      } catch {
        if (voicePanel === bar) closeVoicePanel();
        return false;
      }
    }
    function panelAction(event, action) {
      if (voicePanel && event.sender === voicePanel.webContents &&
          event.senderFrame === event.sender.mainFrame && ["end","stop"].includes(action))
        win.webContents.send("reflexio:panel-action", action);
    }
    ipcMain.on("reflexio:panel-action", panelAction);
    function interrupt() {
      closeVoicePanel();
      clearPointer();
      if (!win.webContents.isDestroyed()) win.webContents.send("reflexio:companion-hidden");
    }
    // macOS hides windows just after lock-screen. That hide belongs to the
    // lock transition, which the renderer must confirm with the local service.
    const {powerMonitor} = require("electron");
    let screenLocked = false;
    function locking() {
      screenLocked = true;
      clearPointer();
      win.webContents.send("reflexio:screen-lock");
    }
    function unlocking() {
      screenLocked = false;
      interrupt();
    }
    win.on("hide", () => { if (!screenLocked && !voicePanel) interrupt(); });
    win.on("minimize", () => { if (!voicePanel) interrupt(); });
    powerMonitor?.on("lock-screen", locking);
    powerMonitor?.on("unlock-screen", unlocking);
    powerMonitor?.on("suspend", interrupt);
    powerMonitor?.on("user-did-resign-active", interrupt);
    win.once("closed", () => {
      powerMonitor?.removeListener("lock-screen", locking);
      powerMonitor?.removeListener("unlock-screen", unlocking);
      powerMonitor?.removeListener("suspend", interrupt);
      powerMonitor?.removeListener("user-did-resign-active", interrupt);
    });
    function restore() {
      clearPointer();
      if (!original) return;
      win.setAlwaysOnTop(false);
      win.setWindowButtonVisibility(true);
      win.setBounds(original);
      original = null;
    }
    toggleCompanion = () => {
      if (panel || overlay || selecting || win.isDestroyed() || !isLocalChat(win.webContents.getURL())) return;
      win.webContents.send("reflexio:companion-toggle");
    };
    ipcMain.handle("reflexio:companion", async (event, action, x, y, w, h) => {
      if (action === "visible") return fromChat(event) && (voicePanel ? voicePanel.isVisible() : win.isVisible() && !win.isMinimized());
      if (action === "end-panel" && fromChat(event)) { closeVoicePanel(); return true; }
      if (action === "restore" && fromChat(event)) { closeVoicePanel(); restore(); return true; }
      if (action === "status" && voicePanel && fromChat(event)) {
        voicePanel.webContents.send("reflexio:status", x);
        return true;
      }
      // Dismissing the share picker can resize the hidden window while the
      // native area selector is still running, including when Escape cancels.
      if (!trusted(event) || (selecting && action !== "fit")) return false;
      // The voice shortcut belongs to the current app and its selection. Show
      // the controls above it without activating Reflexio or its composer.
      if (action === "present" && x === "companion") return presentVoice();
      if (action === "present") {
        if (win.isMinimized()) win.restore();
        win.show();
        return true;
      }
      if (action === "clear") { clearPointer(); return true; }
      if (action === "fit") {
        if (!original || !Number.isFinite(x) || win.isFullScreen()) return false;
        const box = win.getBounds();
        const area = require("electron").screen.getDisplayMatching(box).workArea;
        const height = Math.min(Math.max(60, Math.ceil(x)), area.height, 600);
        // Grow upwards so the controls stay under the pointer, even after a drag.
        const y = Math.max(area.y, Math.min(box.y + box.height - height, area.y + area.height - height));
        if (height !== box.height || y !== box.y) win.setBounds({...box, height, y});
        return true;
      }
      if (action === "avoid") {
        const floating = voicePanel || (original && win);
        if (!floating || !Array.isArray(x) || x.length !== 4 || !x.every(Number.isFinite)) return false;
        const box = floating.getBounds();
        const [left, top, width, height] = x;
        const clear = (a, b) => a + box.width <= left || a >= left + width ||
          b + box.height <= top || b >= top + height;
        if (clear(box.x, box.y)) return true;
        const area = require("electron").screen.getDisplayNearestPoint({x: box.x, y: box.y}).workArea;
        // Move once, within this display, only if the whole target can stay visible.
        const right = area.x + area.width - box.width;
        const bottom = area.y + area.height - box.height;
        if (area.x > right || area.y > bottom) return false;
        for (const [a, b] of [[right, box.y], [area.x, box.y], [box.x, bottom], [box.x, area.y]]) {
          if (a >= area.x && a <= right && b >= area.y && b <= bottom && clear(a, b)) {
            floating.setBounds({...box, x:a, y:b});
            return true;
          }
        }
        return false;
      }
      if (action === "point" || action === "panel") {
        if (!original || !win.isVisible() || win.isMinimized()) return false;
        if (action === "point") return pointAt(x, y, w, h);
        const box = win.getBounds();
        return [box.x, box.y, box.width, box.height, win.isFocused() ? process.pid : 0];
      }
      if ((action === "capture" && original) || action === "dictate-area") {
        const { mkdtemp, readFile, rm } = require("node:fs/promises");
        selecting = true;
        let dir;
        try {
          dir = await mkdtemp(join(app.getPath("temp"), "reflexio-selection-"));
          const path = join(dir, "selection.png");
          if ((!original && action !== "dictate-area") || win.isDestroyed() || !trusted(event)) return null;
          win.hide();
          const captured = await new Promise(resolve => {
            execFile("/usr/sbin/screencapture", ["-i", "-s", "-x", "-t", "png", path],
              {timeout: 60000}, error => resolve(!error));
          });
          if (!captured || (!original && action !== "dictate-area") || win.isDestroyed() || !trusted(event)) return null;
          try {
            return await readFile(path);
          } catch (error) {
            if (error.code === "ENOENT") return null; // Escape can exit successfully without a file.
            throw error;
          }
        } finally {
          selecting = false;
          if (!win.isDestroyed()) win.show();
          if (dir) await rm(dir, {recursive: true, force: true});
        }
      }
      if (voicePanel || (action !== "open" && action !== "close")) return false;
      if (win.isFullScreen()) return false;
      if (win.isMinimized()) win.restore();
      // Only the caller that creates a floating window owns its restoration.
      if (action === "open" && !original) {
        const { screen } = require("electron");
        const area = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea;
        const width = Math.min(510, area.width), height = Math.min(60, area.height);
        original = win.getBounds();
        win.setWindowButtonVisibility(false);
        win.setBounds({x: area.x + Math.floor((area.width - width) / 2),
          y: area.y + Math.max(0, area.height - height - 24), width, height});
        win.setAlwaysOnTop(true, "floating");
      } else if (action === "close") restore();
      win.show();
      win.focus();
      return true;
    });
    win.webContents.on("did-navigate", () => { closeVoicePanel(); restore(); });
    win.webContents.on("render-process-gone", closeVoicePanel);
    win.once("closed", () => {
      clearPointer();
      closeVoicePanel();
      ipcMain.removeListener("reflexio:panel-action", panelAction);
      ipcMain.removeHandler("reflexio:companion");
    });
  }
  // A recorded accelerator: distinct modifiers, at least one besides Shift, then one key.
  const dictationAccelerator = /^(?:(?:CommandOrControl|Control|Super|Alt|Shift)\+){1,4}(?:[A-Z0-9]|F(?:[1-9]|1\d|2[0-4])|Space|Enter|Tab|Backspace|Delete|Home|End|PageUp|PageDown|Up|Down|Left|Right|[-=[\];',./`\\])$/;
  // Taking these system-wide would break copy, paste, undo, quit or app switching everywhere.
  const reservedKeys = new Set(["A", "C", "V", "X", "Z", "Q", "W", "Tab", "Space"]
    .map(key => "CommandOrControl+" + key));
  const validDictationKey = key => {
    if (typeof key !== "string" || !dictationAccelerator.test(key) || reservedKeys.has(key)) return false;
    const modifiers = key.split("+").slice(0, -1);
    return new Set(modifiers).size === modifiers.length && modifiers.some(part => part !== "Shift");
  };
  // Reuse the authenticated window. No second renderer, session or credential.
  const bindings = {companion: [], dictation: [], voiceChat: [], launcher: []};
  let lastLaunch = -Infinity;
  function toggleLauncher() {
    const now = performance.now();
    if (now - lastLaunch < 300 || overlay || selecting || win.isDestroyed() ||
        !isLocalChat(win.webContents.getURL())) return;
    lastLaunch = now;
    win.webContents.send("reflexio:launcher");
  }
  function restoreLauncher(dismiss) {
    if (!panel || win.isDestroyed()) return;
    const previous = panel;
    panel = null;
    win.setAlwaysOnTop(false);
    if (mac) win.setWindowButtonVisibility(true);
    win.setBounds(previous.bounds);
    if (dismiss && previous.minimized) win.minimize();
    else if (dismiss && !previous.visible) win.hide();
    else if (dismiss && !previous.focused) win.blur();
  }
  function bringForward() {
    // Only activate the app in response to the user's global shortcut.
    if (mac) app.focus({steal:true});
    win.show();
    win.focus();
  }
  ipcMain.handle("reflexio:launcher-panel", (event, mode, requestedHeight) => {
    if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
        !isLocalChat(event.senderFrame.url)) return false;
    if (mode === "restore" || mode === "dismiss") {
      restoreLauncher(mode === "dismiss");
      return true;
    }
    if (overlay || selecting || !["bar", "results", "chat"].includes(mode)) return false;
    const openingPanel = !panel;
    if (openingPanel) {
      if (mode !== "bar") return false;
      if (win.isFullScreen() || win.isMaximized() || win.isAlwaysOnTop()) {
        bringForward();
        return false;
      }
      const {screen} = require("electron");
      const area = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea;
      panel = {area, bounds:win.getBounds(), visible:win.isVisible(), focused:win.isFocused(), minimized:win.isMinimized()};
      if (mac) win.setWindowButtonVisibility(false);
    }
    const {area} = panel;
    const width = Math.min(680, area.width);
    const top = Math.min(160, Math.floor(area.height / 6));
    const results = Number.isInteger(requestedHeight) ? Math.min(460, Math.max(66, requestedHeight)) : 410;
    win.setContentBounds({x:area.x + Math.floor((area.width - width) / 2), y:area.y + top,
      width, height:Math.min({bar:66, results, chat:560}[mode], area.height - top - 36)});
    if (openingPanel) {
      const current = panel;
      const present = () => {
        if (panel !== current || win.isDestroyed()) return;
        win.setAlwaysOnTop(true, "floating");
        bringForward();
      };
      // macOS resets the window level at the end of the restore animation.
      if (current.minimized) {
        win.once("restore", present);
        win.restore();
      } else present();
    }
    return true;
  });
  win.webContents.on("did-navigate", () => restoreLauncher(false));
  win.once("closed", () => ipcMain.removeHandler("reflexio:launcher-panel"));
  let lastPress = -Infinity, lastVoice = -Infinity;
  function toggleVoiceChat() {
    const now = performance.now(), interval = now - lastVoice;
    lastVoice = now;
    if (interval < 600 || panel || overlay || selecting || win.isDestroyed() || !isLocalChat(win.webContents.getURL())) return;
    win.webContents.send("reflexio:voice-chat");
  }
  // Bind to the focused control at shortcut time. Keep text out of argv and
  // the clipboard. A single-use helper rechecks the field and caret on insert.
  let offerInsertion = false, recording = false, destination, opening = false;
  let pendingCapture;
  function forgetDestination() {
    pendingCapture?.kill();
    pendingCapture = undefined;
    destination?.child.kill();
    destination = undefined;
  }
  function captureDestination() {
    forgetDestination();
    return new Promise(resolve => {
      const child = execFile("/usr/bin/osascript", ["-l", "JavaScript", "-e", insertScript, String(process.pid)],
        {timeout: 180000}, error => {
          if (pendingCapture === child) pendingCapture = undefined;
          if (destination?.child === child) destination = undefined;
          complete(!error);
          resolve("");
        });
      pendingCapture = child;
      let complete;
      const result = new Promise(done => { complete = done; });
      child.stdin.on("error", () => child.kill());
      const timer = setTimeout(() => { child.kill(); resolve(""); }, 2000);
      child.stdout.once("data", data => {
        clearTimeout(timer);
        if (pendingCapture !== child) return resolve("");
        pendingCapture = undefined;
        try {
          const name = JSON.parse(String(data));
          if (!child.killed && name) {
            destination = {child, result, name};
            resolve(name);
          }
        } catch { child.kill(); resolve(""); }
      });
    });
  }
  if (mac) {
    ipcMain.handle("reflexio:insert", async (event, action, value) => {
      if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
          !isLocalChat(event.senderFrame.url) || overlay) return false;
      if (action === "recording") {
        recording = value === true;
        return true;
      }
      if (action === "enable") {
        offerInsertion = value === true;
        if (!offerInsertion) forgetDestination();
        return true;
      }
      if (action === "cancel") { forgetDestination(); return true; }
      if (!destination || action !== "insert") return false;
      const target = destination;
      try {
        if (typeof value !== "string" || !value.trim() || value.length > 16000) return false;
        const choice = await dialog.showMessageBox(win, {
          message: "Insert text into " + target.name + "?", detail: value, buttons: ["Insert", "Cancel"], cancelId: 1
        });
        if (target !== destination || choice.response !== 0) return false;
        target.child.stdin.end(value);
        destination = undefined;
        return target.result;
      } finally {
        if (target === destination) forgetDestination();
      }
    });
    win.once("closed", () => { forgetDestination(); ipcMain.removeHandler("reflexio:insert"); });
  }
  async function toggleDictation() {
    const now = performance.now(), interval = now - lastPress;
    lastPress = now;
    if (opening || interval < 600 || panel || overlay || win.isDestroyed() || !isLocalChat(win.webContents.getURL())) return;
    let target;
    // Stopping from a different foreground app must preserve the original AX selection.
    if (offerInsertion && !recording && !win.isFocused()) {
      if (destination) return;
      opening = true;
      try { target = await captureDestination(); }
      catch { target = ""; }
      finally { opening = false; }
      if (panel || overlay || win.isDestroyed() || !isLocalChat(win.webContents.getURL())) return forgetDestination();
    }
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
    win.webContents.send("reflexio:toggle-dictation", target);
  }
  ipcMain.handle("reflexio:dictation-shortcut", (event, key, voiceChat = false) => {
    if (voiceChat && voiceChat !== "launcher" && !mac) return false;
    const kind = voiceChat === "launcher" || voiceChat === "companion" ? voiceChat : voiceChat ? "voiceChat" : "dictation";
    const toggle = {companion:toggleCompanion, launcher:toggleLauncher, voiceChat:toggleVoiceChat, dictation:toggleDictation}[kind];
    const dictationKeys = bindings[kind];
    if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
        !isLocalChat(event.senderFrame.url)) return false;
    const keys = Array.isArray(key) ? key : key === "" ? [] : [key];
    if (!keys.every(validDictationKey) || new Set(keys).size !== keys.length) return false;
    // Keep previous bindings intact if any new accelerator is unavailable.
    const added = [];
    try {
      for (const next of keys) {
        if (dictationKeys.includes(next)) continue;
        if (!globalShortcut.register(next, toggle)) throw Error("Shortcut unavailable");
        added.push(next);
      }
    } catch {
      for (const next of added) globalShortcut.unregister(next);
      return false;
    }
    for (const old of dictationKeys) if (!keys.includes(old)) globalShortcut.unregister(old);
    bindings[kind] = keys;
    return true;
  });
  function clearDictationShortcut() {
    recording = offerInsertion = false;
    forgetDestination();
    for (const keys of Object.values(bindings)) {
      for (const key of keys) globalShortcut.unregister(key);
      keys.length = 0;
    }
  }
  win.webContents.on("did-navigate", clearDictationShortcut);
  if (passkeys) {
    let enrolling = false, registrationProtocol;
    ipcMain.handle("reflexio:passkey", async (event, options) => {
      if (enrolling || event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
          !isLocalChat(event.senderFrame.url) || options?.rp?.id !== "relay.reflexio.ai") return null;
      // Give WebAuthn a top-level HTTPS origin in this window. The view has
      // neither the desktop preload nor any of the user's cookies or tickets.
      const view = new WebContentsView({webPreferences: {
        sandbox: true, contextIsolation: true, nodeIntegration: false, partition: "reflexio-passkey",
      }});
      const contents = view.webContents;
      const page = "https://relay.reflexio.ai/owner/register";
      enrolling = true;
      const destroyed = new Promise(resolve => contents.once("destroyed", resolve));
      const cancelled = new Promise(resolve => {
        app.reflexioLauncher.cancelEnrollment = () => {
          resolve(null);
          return destroyed;
        };
      });
      let timer;
      try {
        // Intercept only this isolated in-memory session. No remote page,
        // even with a valid TLS certificate, may supply registration scripts.
        const protocol = contents.session.protocol;
        if (registrationProtocol !== protocol) {
          protocol.handle("https", request => request.url === page
            ? new Response("<!doctype html><title>Reflexio</title>", {headers: {
              "Content-Type":"text/html", "Content-Security-Policy":"default-src 'none'",
            }})
            : Response.error());
          registrationProtocol = protocol;
        }
        contents.setWindowOpenHandler(() => ({action:"deny"}));
        contents.on("will-redirect", event => event.preventDefault());
        contents.on("will-navigate", event => event.preventDefault());
        win.contentView.addChildView(view);
        view.setBounds({x:0, y:0, width:1, height:1});
        const create = async () => {
          await contents.loadURL(page);
          if (contents.getURL() !== page) return null;
          contents.focus();
          const encoded = JSON.stringify({...options, authenticatorSelection: {
            ...options.authenticatorSelection, authenticatorAttachment:"platform",
            userVerification:"required", residentKey:"required",
          }});
          return contents.executeJavaScript(`(async () => {
            const publicKey = PublicKeyCredential.parseCreationOptionsFromJSON(${encoded});
            try { return (await navigator.credentials.create({publicKey})).toJSON(); }
            catch { return null; }
          })()`, true);
        };
        return await Promise.race([create(), cancelled, new Promise(resolve => {
          timer = setTimeout(() => resolve(null), 110000);
        })]);
      } catch { return null; }
      finally {
        clearTimeout(timer);
        if (!win.isDestroyed()) {
          win.contentView.removeChildView(view);
          win.webContents.focus();
        }
        if (!contents.isDestroyed()) contents.close();
        await destroyed;
        enrolling = false;
        delete app.reflexioLauncher.cancelEnrollment;
      }
    });
    win.once("closed", () => {
      app.reflexioLauncher.cancelEnrollment?.();
      ipcMain.removeHandler("reflexio:passkey");
    });
  }
  function desktopPreference(channel, preference, valid = value => typeof value === "boolean") {
    if (!preference) return;
    ipcMain.handle(channel, (event, enabled) => {
      if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
          !isLocalChat(event.senderFrame.url) || (enabled !== undefined && !valid(enabled))) {
        throw Error("Invalid desktop preference request");
      }
      return preference(enabled);
    });
    win.once("closed", () => ipcMain.removeHandler(channel));
  }
  desktopPreference("reflexio:updates", app.reflexioLauncher?.automaticUpdates);
  const fs = require("node:fs");
  let cancelPosition, locationHidden = false;
  const locationFile = join(app.getPath("userData"), "profile-location-mode");
  const validMode = value => ["off", "city", "weather"].includes(value);
  function locationMode() {
    if (!fs.existsSync(locationFile)) return null;
    const saved = fs.readFileSync(locationFile, "utf8");
    return validMode(saved) ? saved : "off";
  }
  if (mac) {
    desktopPreference("reflexio:login", app.reflexioLauncher?.startAtLogin);
    desktopPreference("reflexio:profile-location-mode", mode => {
      if (mode === undefined) return locationMode();
      cancelPosition?.();
      fs.writeFileSync(locationFile, mode, {mode: 0o600});
      return mode;
    }, validMode);
  }
  ipcMain.handle("reflexio:choose-notes-folder", async event => {
    if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
        !isLocalChat(event.senderFrame.url)) return null;
    const { canceled, filePaths } = await dialog.showOpenDialog(win, { properties: ["openDirectory"] });
    return canceled ? null : filePaths[0];
  });
  ipcMain.handle("reflexio:profile-position", (event, requested) => {
    if (!mac || event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
        !isLocalChat(event.senderFrame.url)) return {code: 1};
    // An older service may still request weather using a port-specific opt-in.
    const mode = locationMode();
    if (mode === "off" || (mode === "city" && requested !== "city")) return {code: 1};
    if (locationHidden || !win.isVisible()) return {cancelled: true};
    cancelPosition?.();
    return new Promise(resolve => {
      let native, timer;
      function finish(result) {
        clearInterval(timer);
        cancelPosition = undefined;
        native?.cancel();
        resolve(result);
      }
      try {
        const bundled = join(process.resourcesPath, "location.node");
        native = require(process.defaultApp && !fs.existsSync(bundled)
          ? join(process.resourcesPath, "../../..") + ".node" : bundled);
        native.start();
        cancelPosition = () => finish({cancelled: true});
        const deadline = Date.now() + 60000;
        timer = setInterval(() => {
          try {
            const result = native.read();
            if (result) finish(JSON.parse(result));
            else if (Date.now() >= deadline) finish({code: 3});
          } catch { finish({code: 2}); }
        }, 150);
      } catch { finish({code: 2}); }
    });
  });
  win.webContents.on("did-start-navigation", (_event, _url, inPlace, mainFrame) => {
    if (mainFrame && !inPlace) cancelPosition?.();
  });
  // The packaged app intercepts close and animates the window into hiding.
  function hidePosition() {
    locationHidden = true;
    cancelPosition?.();
  }
  win.on("close", hidePosition);
  win.on("hide", hidePosition);
  const restorePosition = () => { locationHidden = false; };
  win.on("show", restorePosition);
  // Unsaved notes can veto close without a subsequent show event.
  win.webContents.on("will-prevent-unload", restorePosition);
  win.once("closed", () => cancelPosition?.());
  ipcMain.handle("reflexio:region", event => {
    if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
        !isLocalChat(event.senderFrame.url)) return "";
    return app.getLocaleCountryCode();
  });
  // Dictation records in this window, so macOS checks this app's microphone access.
  ipcMain.handle("reflexio:microphone-access", async (event, request) => {
    if (!mac || event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
        !isLocalChat(event.senderFrame.url)) return "unsupported";
    if (request === true && systemPreferences.getMediaAccessStatus("microphone") === "not-determined") {
      await systemPreferences.askForMediaAccess("microphone");
    }
    return systemPreferences.getMediaAccessStatus("microphone");
  });
  win.once("closed", () => {
    ipcMain.removeHandler("reflexio:profile-position");
    ipcMain.removeHandler("reflexio:region");
    ipcMain.removeHandler("reflexio:microphone-access");
    ipcMain.removeHandler("reflexio:dictation-shortcut");
    ipcMain.removeHandler("reflexio:choose-notes-folder");
    clearDictationShortcut();
  });
  if (notificationsSupported) {
    const reportMinimized = () => win.webContents.send("reflexio:minimized", win.isMinimized());
    win.on("minimize", reportMinimized);
    win.on("restore", reportMinimized);
    win.webContents.on("did-finish-load", reportMinimized);
    const notifications = new Set();
    // Desktop schedules live outside the renderer. The network and the visible
    // chat may disappear after approval. A closed app or sleeping OS cannot ring.
    const destination = join(app.getPath("userData"), "device-alerts.json");
    // A local service can start on a different loopback port after a restart.
    const installation = join(app.getPath("userData"), "local-alerts-id");
    ipcMain.handle("reflexio:alert-id", event => {
      if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
          !isLocalChat(event.senderFrame.url)) return "";
      if (!fs.existsSync(installation)) fs.writeFileSync(installation,
        require("node:crypto").randomBytes(32).toString("hex"),{mode:0o600,flag:"wx"});
      return fs.readFileSync(installation,"utf8");
    });
    const pending = {};
    let unavailable = false;
    try {
      if (fs.existsSync(destination)) Object.assign(pending,JSON.parse(fs.readFileSync(destination,"utf8")));
    } catch {
      unavailable = true;
      dialog.showErrorBox("Device alerts unavailable","Could not read saved alerts. Check " + destination);
    }
    const save = value => {
      fs.writeFileSync(destination+".tmp",JSON.stringify(value),{mode:0o600});
      fs.renameSync(destination+".tmp",destination);
      for (const key of Object.keys(pending)) delete pending[key];
      Object.assign(pending,value);
    };
    function deliver() {
      for (const [key,item] of Object.entries(pending)) {
        const late = Date.now() - item.time * 1000;
        if (late < 0) continue;
        const next = {...pending};
        delete next[key];
        try { save(next); } catch {
          delete pending[key];
          dialog.showErrorBox("Check saved alerts","Could not update " + destination);
        }
        const alarm = item.kind === "alarm";
        const notification = new Notification({
          title: alarm ? "Alarm" : "Reminder", body: "Open Reflexio Agent for details.",
          silent: !alarm && !item.sound,
        });
        notification.show();
        if (alarm && late < 300000) {
          shell.beep();
          const ring = setInterval(() => shell.beep(),2000);
          const stop = () => clearInterval(ring);
          setTimeout(stop,60000).unref();
          void dialog.showMessageBox({type:"info",message:item.title,buttons:["Stop alarm"]}).finally(stop);
        }
      }
    }
    const clock = setInterval(deliver,1000);
    clock.unref();
    let deciding = false;
    const approvals = new Map();
    const matches = (a,b) => ["id","action","title","kind","revision","time"].every(k => a[k] === b[k]);
    ipcMain.handle("reflexio:review-alert", async (event,item,automatic=false) => {
      if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame) return false;
      const frame = event.senderFrame, page = new URL(frame.url);
      if (page.protocol !== "http:" || page.pathname !== "/" || page.searchParams.get("client") !== "desktop" ||
          deciding || !item || !/^[a-f0-9-]{36}$/.test(item.id) || !/^[a-f0-9-]{36}$/.test(item.revision) ||
          !["set","cancel"].includes(item.action) || !["alarm","reminder"].includes(item.kind) ||
          typeof item.title !== "string" || item.title.length > 240 || !Number.isSafeInteger(item.time)) return false;
      if (unavailable) throw Error("Device alerts unavailable.");
      const key = (isLocalChat(frame.url) ? "local" : page.origin) + "/" + item.id;
      const old = pending[key], cancel = item.action === "cancel";
      for (const [id,review] of approvals) {
        if (Date.now()-review.start > 60000) approvals.delete(id);
      }
      approvals.delete(item.id);
      const approve = () => {
        approvals.set(item.id,{frame, href:page.href, key, item, start:Date.now(), old});
        return true;
      };
      if (!cancel && old?.revision === item.revision) {
        if (old.time !== item.time || old.title !== item.title || old.kind !== item.kind) return false;
        return approve();
      }
      if (!cancel && !old && Object.keys(pending).length >= 64) throw Error("Too many pending alerts.");
      if (automatic) {
        if (!isLocalChat(frame.url) || cancel || old || !item.ownRequest || item.confirmed ||
            !/^[a-f0-9]{32}$/.test(item.handoff) || item.time*1000<=Date.now()) return false;
        return approve();
      }
      const current = cancel && old || item;
      const what = current.kind === "alarm" ? "alarm" : "reminder";
      const action = (cancel ? "Cancel " : "Set ") + what;
      const start = Date.now();
      deciding = true;
      try {
        const {response} = await dialog.showMessageBox(win,{
          type:"question", message:action+" on this computer?",
          detail:current.title+"\n"+new Date(current.time*1000).toLocaleString()+"\n"+page.host+
            "\nKeep Reflexio running and this computer awake.",
          buttons:[action,"Back"], defaultId:0, cancelId:1,
        });
        if (response !== 0 || frame !== win.webContents.mainFrame || frame.url !== page.href) return false;
        if (Date.now()-start > 60000 || (!cancel && item.time*1000<=Date.now())) throw Error("Review expired. Try again.");
        return approve();
      } finally { deciding = false; }
    });
    // The renderer rechecks the current revision and grant with the server
    // after native review. Only the action shown to the user may be committed.
    ipcMain.handle("reflexio:schedule", (event,item) => {
      const review = approvals.get(item?.id);
      approvals.delete(item?.id);
      if (!review || event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
          event.senderFrame !== review.frame || event.senderFrame.url !== review.href ||
          !item || !matches(item,review.item) || Date.now()-review.start > 60000 ||
          (item.action !== "cancel" && item.time*1000<=Date.now())) return false;
      // Retrying an acknowledged revision may only verify the original schedule.
      if (pending[review.key] !== review.old) return false;
      if (item.action==="set" && review.old?.revision === item.revision) return item.sound === review.old.sound;
      if (item.action==="set" && !review.old && Object.keys(pending).length >= 64) return false;
      const next = {...pending};
      if (item.action === "cancel") delete next[review.key];
      else next[review.key] = {revision:item.revision, time:item.time, title:item.title, kind:item.kind, sound:item.sound};
      save(next);
      return true;
    });
    win.once("closed", () => {
      clearInterval(clock);
      ipcMain.removeHandler("reflexio:alert-id");
      ipcMain.removeHandler("reflexio:review-alert");
      ipcMain.removeHandler("reflexio:schedule");
    });
    const messages = new Map([
      ["urgent", ["Urgent · Review now", "Open proactive assistance to check the source."]],
      ["briefing", ["Your personal brief", "Open proactive assistance to review your updates."]],
      ["brief", ["Morning brief", "Open Reflexio Agent for today's plan."]],
      ["check", ["Check-in", "Open Tasks to review your deadlines."]],
      ["reminder", ["Reminder", "Open Reflexio Agent for details."]],
      ["watch", ["Watch update", "Open Reflexio Agent for details."]],
      ["update", ["Reflexio Agent", "Open Reflexio Agent for details."]],
      ["digest", ["Reflexio Agent", "Open Notifications to review your updates."]],
      ["test", ["Reflexio Agent", "Test notification"]],
      ["finished", ["Task finished", "Open Reflexio Agent to see the result."]],
      ["stopped", ["Task stopped", "Open Reflexio Agent to see what happened."]],
      ["notice", ["Reflexio Agent update", "Open Reflexio Agent to see the update."]],
      ["attention", ["Task needs your attention", "Open Reflexio Agent to respond."]],
    ]);
    const notify = (event, session, kind, options) => {
      if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame) return;
      const page = new URL(event.senderFrame.url);
      if (page.protocol !== "http:" || page.pathname !== "/" ||
          page.searchParams.get("client") !== "desktop" ||
          typeof session !== "string" ||
          (session !== "" && !/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(session)) ||
          !messages.has(kind)) return;
      const [title, body] = messages.get(kind);
      const local = page.hostname === "127.0.0.1";
      const preview = local && typeof options?.preview === "string" && options.preview.slice(0, 300);
      const notification = new Notification({ title, body: preview || body, silent: local && options?.sound === false });
      notifications.add(notification);
      notification.once("click", () => {
        notifications.delete(notification);
        if (win.isDestroyed()) return;
        if (win.isMinimized()) win.restore();
        win.show();
        win.focus();
        if (new URL(win.webContents.getURL()).origin !== page.origin) return;
        closeOverlay();
        if (kind === "urgent" || kind === "briefing") win.webContents.send("reflexio:open-assistance");
        else win.webContents.send("reflexio:open-chat", session);
      });
      notification.once("close", () => notifications.delete(notification));
      notification.once("failed", () => {
        notifications.delete(notification);
        console.error("The system could not deliver a Reflexio Agent notification.");
      });
      notification.show();
    };
    ipcMain.on("reflexio:notify", notify);
    win.once("closed", () => ipcMain.removeListener("reflexio:notify", notify));
  }
  async function showPicker(theme, language) {
    if (panel || overlay) return;
    const view = new WebContentsView({
      webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false, transparent: true }
    });
    const chat = win.webContents;
    if (mac && isLocalChat(chat.getURL())) chat.send("reflexio:companion-overlay", true);
    const blur = chat.insertCSS("html { filter: var(--popup-blur, blur(3px)); }");
    view.webContents.once("destroyed", () => {
      void blur.then(key => {
        if (!chat.isDestroyed()) return chat.removeInsertedCSS(key);
      }).catch(() => {});
    });
    overlay = view;
    win.contentView.addChildView(view);
    sizeOverlay();
    view.setBackgroundColor("#00000000");
    view.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    view.webContents.on("will-redirect", event => event.preventDefault());
    view.webContents.on("will-navigate", event => {
      event.preventDefault();
      const next = new URL(event.url);
      if (next.origin === picker && next.pathname === "/dismiss") closeOverlay();
      else if (isChatTarget(next) && new URL(view.webContents.getURL()).origin === picker) {
        // The receiving page validates the preference against its locale catalogs.
        if (language) next.searchParams.set("language", language);
        closeOverlay(false);
        void win.loadURL(next.href);
      }
    });
    try {
      const preferences = new URLSearchParams({theme});
      if (language && language !== "system") preferences.set("language", language);
      await view.webContents.loadURL(picker + "/?overlay&" + preferences + "#" + pickerKey);
      if (view === overlay) view.webContents.focus();
    } catch {
      if (view === overlay) {
        dialog.showErrorBox("reflexio agent", "Could not open the agent switcher.");
        closeOverlay();
      }
    }
  }
  win.on("resize", sizeOverlay);
  win.on("close", () => closeOverlay(false));
  win.webContents.setWindowOpenHandler(({ url }) => {
    if ([
      "https://open-meteo.com/",
      "https://github.com/ReflexioAI/reflexio-agent",
      "https://chatgpt.com/settings/usage",
      "https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm",
    ].includes(url) || /^https:\/\/relay\.reflexio\.ai:9443\/owner#[A-Za-z0-9_-]{43}$/.test(url) || /^https:\/\/mail\.google\.com\/mail\/\?authuser=[^&#]+#all\/[a-f0-9]{8,32}$/.test(url)) {
      void shell.openExternal(url);
    }
    return { action: "deny" };
  });
  win.webContents.on("will-redirect", event => event.preventDefault());
  win.webContents.on("will-navigate", event => {
    const next = new URL(event.url);
    // Applying a page change reloads the current host chat after its launch hash is gone.
    if (next.href === win.webContents.getURL() && next.pathname === "/" && !next.hash &&
        next.protocol === "http:" && next.hostname === "127.0.0.1") return;
    if (next.origin === picker && next.pathname === "/") {
      event.preventDefault();
      void showPicker(next.searchParams.get("theme") || "system", next.searchParams.get("language"));
      return;
    }
    if (new URL(win.webContents.getURL()).origin === picker &&
        isChatTarget(next)) return;
    event.preventDefault();
  });
  app.reflexioLauncher?.attach(win);
  win.once("ready-to-show", () => win.show());
  try {
    await win.loadURL(url);
  } catch {
    dialog.showErrorBox("reflexio agent", "Could not open the local conversation window.");
    app.exit(1);
  }
});
app.on("window-all-closed", () => app.quit());
