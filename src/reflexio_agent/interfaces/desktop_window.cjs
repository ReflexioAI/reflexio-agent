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
        ...(app.reflexioLauncher?.automaticUpdates ? ["--reflexio-updates"] : []),
      ],
    }
  });
  const initial = new URL(url);
  const pickerPort = initial.searchParams.get("picker");
  const picker = pickerPort ? "http://127.0.0.1:" + pickerPort : initial.origin;
  const pickerKey = initial.hash.slice(1).split(".").at(-1);
  let overlay;
  function sizeOverlay() {
    if (!overlay) return;
    const [width, height] = win.getContentSize();
    overlay.setBounds({ x: 0, y: 0, width, height });
  }
  function closeOverlay() {
    if (!overlay) return;
    win.contentView.removeChildView(overlay);
    overlay.webContents.close();
    overlay = null;
    win.webContents.focus();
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
    const key = "CommandOrControl+Shift+J";
    let original, registered = false, selecting = false;
    const trusted = event => event.sender === win.webContents &&
      event.senderFrame === win.webContents.mainFrame && isLocalChat(event.senderFrame.url) && !overlay;
    // The pointer is a non-interactive native surface. No web or model content is loaded.
    let pointer, timeout;
    function clearPointer() {
      clearTimeout(timeout);
      if (pointer && !pointer.isDestroyed()) pointer.destroy();
      pointer = null;
    }
    async function pointAt(x, y) {
      if (!Number.isSafeInteger(x) || !Number.isSafeInteger(y)) return false;
      if (!pointer) {
        const tip = pointer = new BrowserWindow({
          width: 58, height: 58, transparent: true, frame: false, show: false,
          focusable: false, hasShadow: false, skipTaskbar: true,
          webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false, javascript: false },
        });
        tip.setIgnoreMouseEvents(true);
        tip.setAlwaysOnTop(true, "floating");
        const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="58" height="58">' +
          '<circle cx="29" cy="29" r="17" fill="none" stroke="white" stroke-width="6"/>' +
          '<circle cx="29" cy="29" r="17" fill="none" stroke="#235aff" stroke-width="3"/>' +
          '<path d="M29 29l6 26 6-7 7 8 5-5-8-7 8-5z" fill="#235aff" stroke="white" stroke-width="2"/></svg>';
        await tip.loadURL("data:image/svg+xml," + encodeURIComponent(svg));
        if (pointer !== tip) return false;
      }
      pointer.setPosition(x - 29, y - 29);
      pointer.showInactive();
      clearTimeout(timeout);
      timeout = setTimeout(clearPointer, 1200);
      return true;
    }
    // A separate, sandboxed surface keeps the chat and its controls out of the way
    // without resizing the document or interrupting microphone capture.
    let orb, paint;
    function unfold(show = true) {
      const old = orb;
      orb = paint = null;
      if (!old) return;
      if (!old.isDestroyed()) old.destroy();
      if (show && !win.isDestroyed()) win.show();
    }
    async function showVoice(state) {
      if (!["starting", "listening", "working", "speaking"].includes(state)) return false;
      if (!orb) {
        if (win.isFullScreen()) return false;
        if (win.isMinimized()) win.restore();
        if (!win.isVisible()) win.show();
        const { screen } = require("electron");
        const area = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea;
        const mark = require("node:fs").readFileSync(join(__dirname, "assets", "logo-dark.svg"), "utf8");
        const bubble = orb = new BrowserWindow({
          width: 144, height: 144, x: Math.round(area.x + area.width / 2 - 72),
          y: area.y + area.height - 164, transparent: true, frame: false, resizable: false,
          show: false, hasShadow: false, skipTaskbar: true, title: "Reflexio Voice",
          webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false },
        });
        bubble.setAlwaysOnTop(true, "floating");
        function endVoice() {
          if (orb !== bubble) return;
          unfold();
          interrupt(true);
        }
        bubble.on("closed", endVoice);
        bubble.on("hide", endVoice);
        bubble.webContents.on("render-process-gone", endVoice);
        bubble.webContents.on("will-navigate", event => { event.preventDefault(); endVoice(); });
        bubble.webContents.setWindowOpenHandler(() => ({action: "deny"}));
        const html = `<!doctype html><meta charset="utf-8"><title>Reflexio Voice</title>
          <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline'"><style>
          body{margin:0;display:grid;place-items:center;height:100vh;-webkit-app-region:drag}
          button{padding:0;border:none;cursor:pointer;display:grid;place-items:center;width:102px;height:102px;border-radius:50%;
            -webkit-app-region:no-drag;position:relative;background:radial-gradient(at 42% 8%,#393835,#151412 78%);
            box-shadow:0 5px 14px #0005,inset 0 0 0 1px #ffffff30}
          svg{width:62px;pointer-events:none}
          .back, button:is(:hover,:focus-visible) .mark{display:none}
          button:is(:hover,:focus-visible) .back{display:block;width:46px;color:#fff}
          button::before{content:"";position:absolute;inset:-5px;border-radius:50%;
            border:3px solid var(--ring,#d7be96);border-top-color:var(--tip,#fff0cf);
            animation:var(--motion,breathe 2s ease-in-out infinite)}
          @keyframes breathe{50%{transform:scale(1.055);opacity:.65}}
          @keyframes turn{to{transform:rotate(360deg)}}
          @media(prefers-reduced-motion:reduce){button::before{animation:none}}
        </style><button onclick="window.close()" aria-label="Return to chat" title="Return to chat">
          <span class="mark" aria-hidden="true">${mark}</span>
          <svg class="back" aria-hidden="true" viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M13 6 4 15l9 9M4 15h16a7 7 0 0 1 7 7v4"/>
          </svg></button>
        <script>addEventListener("keydown",e=>{if(e.key==="Escape")window.close()})</script>`;
        await bubble.loadURL("data:text/html," + encodeURIComponent(html));
        if (bubble !== orb) return false;
        bubble.showInactive();
        win.hide();
      }
      const current = orb;
      const css = {
        starting: "--ring:#aaa9a544;--tip:#faf8f4;--motion:turn 1s linear infinite",
        listening: "",
        working: "--ring:#aaa9ff44;--tip:#aaa9ff;--motion:turn 1s linear infinite",
        speaking: "--ring:#85d9bc;--tip:#85d9bc;--motion:breathe .52s ease-in-out infinite",
      };
      if (paint) await current.webContents.removeInsertedCSS(paint);
      paint = await current.webContents.insertCSS("body{" + css[state] + "}");
      return current === orb;
    }
    function interrupt(voice = false) {
      clearPointer();
      if ((original || voice) && !win.webContents.isDestroyed()) win.webContents.send("reflexio:companion-hidden");
    }
    win.on("hide", () => { if (!orb) interrupt(); });
    win.on("show", () => { if (orb) { unfold(false); interrupt(true); } });
    win.webContents.on("render-process-gone", () => unfold());
    win.on("minimize", interrupt);
    function restore() {
      unfold();
      clearPointer();
      if (!original) return;
      win.setAlwaysOnTop(false);
      win.setBounds(original);
      original = null;
    }
    function toggle() {
      if (overlay || selecting || win.isDestroyed() || !isLocalChat(win.webContents.getURL())) return;
      win.webContents.send("reflexio:companion-toggle");
    }
    ipcMain.handle("reflexio:companion", async (event, action, x, y) => {
      if (!trusted(event) || selecting) return false;
      if (action === "voice") {
        if (x === "off") { unfold(); return true; }
        try { return await showVoice(x); } catch { unfold(); return false; }
      }
      if (action === "clear") { clearPointer(); return true; }
      if (action === "avoid") {
        if ((!original && !orb) || !Array.isArray(x) || x.length !== 4 || !x.every(Number.isFinite)) return false;
        const panel = orb || win;
        const box = panel.getBounds();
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
            panel.setBounds({...box, x:a, y:b});
            return true;
          }
        }
        return false;
      }
      if (action === "point" || action === "panel") {
        if (!original || !win.isVisible() || win.isMinimized()) return false;
        if (action === "point") return pointAt(x, y);
        const box = win.getBounds();
        return [box.x, box.y, box.width, box.height, win.isFocused() ? process.pid : 0];
      }
      if (action === "register") {
        if (!registered) registered = globalShortcut.register(key, toggle);
        return registered;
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
      if (action !== "open" && action !== "close") return false;
      if (win.isFullScreen()) return false;
      if (win.isMinimized()) win.restore();
      if (action === "open" && !original) {
        const { screen } = require("electron");
        const area = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea;
        const width = Math.min(490, area.width);
        original = win.getBounds();
        win.setBounds({x: area.x + Math.floor((area.width - width) / 2), y: area.y + 10,
          width, height: Math.min(420, area.height - 10)});
        win.setAlwaysOnTop(true, "floating");
      } else if (action === "close") restore();
      win.show();
      win.focus();
      return true;
    });
    function release() {
      if (registered) globalShortcut.unregister(key);
      registered = false;
    }
    win.webContents.on("did-navigate", () => { release(); restore(); });
    win.once("closed", () => { unfold(false); clearPointer(); release(); ipcMain.removeHandler("reflexio:companion"); });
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
  const bindings = {dictation: [], voiceChat: []};
  let lastPress = -Infinity, lastVoice = -Infinity;
  function toggleVoiceChat() {
    const now = performance.now(), interval = now - lastVoice;
    lastVoice = now;
    if (interval < 600 || overlay || win.isDestroyed() || !isLocalChat(win.webContents.getURL())) return;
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
    if (opening || interval < 600 || overlay || win.isDestroyed() || !isLocalChat(win.webContents.getURL())) return;
    let target;
    // Stopping from a different foreground app must preserve the original AX selection.
    if (offerInsertion && !recording && !win.isFocused()) {
      if (destination) return;
      opening = true;
      try { target = await captureDestination(); }
      catch { target = ""; }
      finally { opening = false; }
      if (overlay || win.isDestroyed() || !isLocalChat(win.webContents.getURL())) return forgetDestination();
    }
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
    win.webContents.send("reflexio:toggle-dictation", target);
  }
  ipcMain.handle("reflexio:dictation-shortcut", (event, key, voiceChat = false) => {
    if (voiceChat && !mac) return false;
    const kind = voiceChat ? "voiceChat" : "dictation";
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
        if (!globalShortcut.register(next, voiceChat ? toggleVoiceChat : toggleDictation)) throw Error("Shortcut unavailable");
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
  if (app.reflexioLauncher?.automaticUpdates) {
    ipcMain.handle("reflexio:updates", (event, enabled) => {
      if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
          !isLocalChat(event.senderFrame.url) || (enabled !== undefined && typeof enabled !== "boolean")) {
        throw Error("Invalid update preference request");
      }
      return app.reflexioLauncher.automaticUpdates(enabled);
    });
    win.once("closed", () => ipcMain.removeHandler("reflexio:updates"));
  }
  ipcMain.handle("reflexio:choose-notes-folder", async event => {
    if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
        !isLocalChat(event.senderFrame.url)) return null;
    const { canceled, filePaths } = await dialog.showOpenDialog(win, { properties: ["openDirectory"] });
    return canceled ? null : filePaths[0];
  });
  ipcMain.handle("reflexio:profile-position", event => {
    if (!mac || event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
        !isLocalChat(event.senderFrame.url)) return {code: 1};
    // The helper lives alongside the versioned Electron runtime directories.
    const helper = app.reflexioLauncher ? join(process.resourcesPath, "Reflexio Location.app/Contents/MacOS/applet") : join(process.execPath, "../../../../../Reflexio Location.app/Contents/MacOS/applet");
    return new Promise(resolve => {
      execFile(helper, [], {timeout: 65000, maxBuffer: 4096}, (error, output) => {
        if (error) return resolve({code: 2});
        try { resolve(JSON.parse(output)); } catch { resolve({code: 2}); }
      });
    });
  });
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
    const messages = new Map([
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
        win.webContents.send("reflexio:open-chat", session);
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
    if (overlay) return;
    const view = new WebContentsView({
      webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false, transparent: true }
    });
    const chat = win.webContents;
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
        closeOverlay();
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
        closeOverlay();
        dialog.showErrorBox("reflexio agent", "Could not open the agent switcher.");
      }
    }
  }
  win.on("resize", sizeOverlay);
  win.on("close", closeOverlay);
  win.webContents.setWindowOpenHandler(({ url }) => {
    if ([
      "https://open-meteo.com/",
      "https://github.com/ReflexioAI/reflexio-agent",
      "https://chatgpt.com/settings/usage",
      "https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm",
    ].includes(url) || /^https:\/\/mail\.google\.com\/mail\/\?authuser=[^&#]+#all\/[a-f0-9]{8,32}$/.test(url)) {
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
