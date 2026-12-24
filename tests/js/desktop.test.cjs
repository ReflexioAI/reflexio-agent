const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const { Readable } = require("node:stream");
const { after, mock, test } = require("node:test");
const { setImmediate: nextTick } = require("node:timers/promises");
const { compileFunction } = require("node:vm");

const root = process.env.REFLEXIO_JS_ROOT || path.resolve(__dirname, "../..");
const picker = "http://127.0.0.1:6789";
const agent = "http://127.0.0.1:8765";
const chatKey = "c".repeat(43);
const pickerKey = "p".repeat(43);
const launch = agent + "/?client=desktop&picker=6789#" + chatKey + "." + pickerKey;
const target = agent + "/?client=desktop#" + chatKey;

after(() => {
  if (process.env.REFLEXIO_JS_DATA) {
    assert.ok(global.__coverage__, "The coverage run must load the instrumented desktop entry");
    fs.writeFileSync(
      path.join(process.env.REFLEXIO_JS_DATA, "desktop-" + randomUUID() + ".json"),
      JSON.stringify(global.__coverage__),
    );
  }
});

// Load the actual CommonJS entry with a private stdin and an in-memory Electron app.
// Keeping these boundaries local allows each test to start with a fresh main process.
async function start(url, { platform = "linux", reflexioLauncher, failWindow = false, failPicker = false, notify = true } = {}) {
  const windows = [], views = [], notifications = [];
  let startup;
  const folder = fs.mkdtempSync(path.join(require("node:os").tmpdir(),"reflexio-desktop-"));
  after(() => fs.rmSync(folder,{recursive:true,force:true}));
  const app = Object.assign(new EventEmitter(), {
    getPath: () => folder,
    reflexioLauncher,
    configureWebAuthn: mock.fn(),
    focus: mock.fn(),
    getLocaleCountryCode: () => "US",
    setName: mock.fn(), exit: mock.fn(), quit: mock.fn(), dock: { setIcon: mock.fn() },
    commandLine: { appendSwitch: mock.fn() },
    whenReady: () => ({ then: callback => { startup = callback(); } }),
  });
  const dialog = { showErrorBox: mock.fn(), showOpenDialog: mock.fn() };
  const shell = { openExternal: mock.fn() };
  const handlers = new Map(), registeredKeys = new Map();
  const ipcMain = Object.assign(new EventEmitter(), {
    handle: (name, callback) => handlers.set(name, callback),
    removeHandler: name => handlers.delete(name),
  });
  const ipcRenderer = Object.assign(new EventEmitter(), { send: mock.fn(), invoke: mock.fn() });
  const globalShortcut = {
    register: mock.fn((key, callback) => { registeredKeys.set(key, callback); return true; }),
    unregister: key => registeredKeys.delete(key),
  };
  const contextBridge = { exposeInMainWorld: mock.fn() };
  let microphone = "not-determined";
  const systemPreferences = {
    getMediaAccessStatus: mock.fn(() => microphone),
    askForMediaAccess: mock.fn(async () => { microphone = "granted"; return true; }),
  };
  class Notification extends EventEmitter {
    static isSupported() { return notify; }
    constructor(options) {
      super();
      this.options = options;
      this.show = mock.fn();
      notifications.push(this);
    }
  }

  class Contents extends EventEmitter {
    constructor(fail) {
      super();
      this.focus = mock.fn();
      this.send = mock.fn();
      this.mainFrame = {};
      this.session = {protocol:{handle:mock.fn()}};
      this.insertCSS = mock.fn(async () => "blur-key");
      this.removeInsertedCSS = mock.fn();
      this.isDestroyed = () => Boolean(this.destroyed);
      this.close = () => { this.destroyed = true; this.emit("destroyed"); };
      this.loadURL = async url => {
        if (fail) throw new Error("Could not load fixture URL");
        this.url = url;
        this.mainFrame.url = url;
      };
    }
    getURL() { return this.url; }
    setWindowOpenHandler(handler) { this.openWindow = handler; }
  }
  class BrowserWindow extends EventEmitter {
    constructor(options) {
      super();
      this.options = options;
      this.show = mock.fn();
      for (const name of ["setIgnoreMouseEvents", "setAlwaysOnTop", "showInactive", "destroy", "setPosition"]) this[name] = mock.fn();
      this.focus = mock.fn();
      this.isDestroyed = () => false;
      this.isMinimized = () => false;
      this.isVisible = () => true;
      this.webContents = new Contents(failWindow);
      this.contentView = { addChildView: mock.fn(), removeChildView: mock.fn() };
      this.size = [1120, 780];
      windows.push(this);
    }
    getContentSize() { return this.size; }
    loadURL(url) { return this.webContents.loadURL(url); }
  }
  class WebContentsView {
    constructor(options) {
      this.options = options;
      this.webContents = new Contents(failPicker);
      this.setBounds = mock.fn();
      this.setBackgroundColor = mock.fn();
      views.push(this);
    }
  }
  const powerMonitor = new EventEmitter();
  const electron = { powerMonitor, screen: { getDisplayMatching() { return this.getDisplayNearestPoint(); }, getCursorScreenPoint: () => ({}), getDisplayNearestPoint: () => ({ workArea: { x: 0, y: 0, width: 900, height: 800 } }) }, app, BrowserWindow, WebContentsView, Notification, dialog, globalShortcut, ipcMain, ipcRenderer, contextBridge, shell, systemPreferences };
  const execFile = mock.fn();
  const location = { start: mock.fn(), read: mock.fn(), cancel: mock.fn() };
  const mainProcess = { pid: 1234, resourcesPath: "/app", stdin: Readable.from([url]), platform, execPath: "/runtime/mac/App/Contents/MacOS/Electron" };
  function load(filename) {
    function importModule(id) {
      if (id === "/app/location.node") return location;
      if (id === "electron") return electron;
      if (id === "node:child_process") return { execFile };
      if (id.startsWith(".")) return load(path.resolve(path.dirname(filename), id));
      return require(id);
    }
    const run = compileFunction(fs.readFileSync(filename, "utf8"), ["require", "process", "__dirname"], { filename });
    if (filename.endsWith("/desktop_preload.cjs")) mainProcess.argv = windows[0].options.webPreferences.additionalArguments;
    run(importModule, mainProcess, path.dirname(filename));
  }
  load(path.join(root, "src/reflexio_agent/interfaces/desktop_window.cjs"));
  await startup;
  return { app, powerMonitor, dialog, shell, location, execFile, systemPreferences, windows, views, notifications, ipcMain, ipcRenderer, contextBridge, load, handlers, globalShortcut, registeredKeys };
}

function navigate(contents, url, kind = "will-navigate") {
  const event = { url, preventDefault: mock.fn() };
  contents.emit(kind, event);
  return event.preventDefault.mock.callCount() > 0;
}

test("a private launch link opens a sandboxed macOS window and closes with the app", async () => {
  const { windows: [win], app } = await start(launch, { platform: "darwin" });
  assert.equal(app.setName.mock.calls[0].arguments[0], "reflexio agent");
  assert.equal(app.dock.setIcon.mock.calls[0].arguments[0], win.options.icon);
  assert.equal(win.options.titleBarStyle, "hiddenInset");
  assert.deepEqual(win.options.webPreferences, {
    sandbox: true, contextIsolation: true, nodeIntegration: false,
    preload: path.join(root, "src/reflexio_agent/interfaces/desktop_preload.cjs"),
    backgroundThrottling: false,
    additionalArguments: ["--reflexio-notifications", "--reflexio-privacy"],
  });
  assert.equal(win.webContents.getURL(), launch);
  win.emit("ready-to-show");
  assert.equal(win.show.mock.callCount(), 1);
  win.emit("resize");
  win.emit("close");
  app.emit("window-all-closed");
  assert.equal(app.quit.mock.callCount(), 1);
});

test("macOS posts a sounded native notification and clicking it opens the chat", async () => {
  const { windows: [win], notifications, ipcMain, ipcRenderer, contextBridge, load } =
    await start(launch, { platform: "darwin" });
  load(win.options.webPreferences.preload);
  const [name, bridge] = contextBridge.exposeInMainWorld.mock.calls[0].arguments;
  assert.equal(name, "reflexioNotifications");
  const session = randomUUID();
  const frame = win.webContents.mainFrame;
  bridge.show(session, "finished");
  const [channel, ...payload] = ipcRenderer.send.mock.calls[0].arguments;
  ipcMain.emit(channel, { sender: win.webContents, senderFrame: {} }, ...payload);
  ipcMain.emit(channel, { sender: win.webContents, senderFrame: frame }, "invalid", "finished");
  assert.equal(notifications.length, 0);

  ipcMain.emit(channel, { sender: win.webContents, senderFrame: frame }, ...payload);
  const [notice] = notifications;
  assert.equal(notice.options.title, "Task finished");
  assert.equal(notice.options.silent, false);
  assert.equal(notice.show.mock.callCount(), 1);
  notice.emit("click");
  assert.equal(win.focus.mock.callCount(), 1);
  const onOpen = mock.fn();
  bridge.onOpen(onOpen);
  const [open, selected] = win.webContents.send.mock.calls[0].arguments;
  assert.equal(selected, session);
  ipcRenderer.emit(open, {}, selected);
  assert.deepEqual(onOpen.mock.calls[0].arguments, [session]);
  const review = mock.fn();
  bridge.onAssistance(review);
  for (const kind of ["urgent", "briefing"]) {
    ipcMain.emit(channel, { sender: win.webContents, senderFrame: frame }, "", kind, {sound:false});
    assert.equal(notifications.at(-1).options.silent, true);
    notifications.at(-1).emit("click");
    ipcRenderer.emit(win.webContents.send.mock.calls.at(-1).arguments[0], {});
  }
  assert.equal(review.mock.callCount(), 2);
  const onMinimized = mock.fn();
  bridge.onMinimized(onMinimized);
  ipcRenderer.emit("reflexio:minimized", {}, true);
  assert.deepEqual(onMinimized.mock.calls[0].arguments, [true]);
  win.emit("closed");
  assert.equal(ipcMain.listenerCount(channel), 0);
});

test("invalid startup input and a failed initial load report an error and exit", async () => {
  const invalid = await start(agent + "/");
  assert.equal(invalid.windows.length, 0);
  assert.match(invalid.dialog.showErrorBox.mock.calls[0].arguments[1], /Start the desktop app/);
  assert.deepEqual(invalid.app.exit.mock.calls[0].arguments, [1]);
  const failed = await start(launch, { failWindow: true });
  assert.match(failed.dialog.showErrorBox.mock.calls[0].arguments[1], /conversation window/);
  assert.deepEqual(failed.app.exit.mock.calls[0].arguments, [1]);
});

test("the local desktop chat can choose one folder or cancel", async () => {
  const { windows: [win], dialog, handlers, contextBridge, ipcRenderer, load } = await start(launch);
  const chat = win.webContents;
  const event = { sender: chat, senderFrame: chat.mainFrame };
  const channel = "reflexio:choose-notes-folder";
  const choose = handlers.get(channel);
  assert.equal(await choose({ ...event, sender: {} }), null);
  assert.equal(await choose({ ...event, senderFrame: { url: launch } }), null);
  await chat.loadURL("http://192.168.1.2:8765/?client=desktop#" + chatKey);
  assert.equal(await choose(event), null);
  assert.equal(dialog.showOpenDialog.mock.callCount(), 0);

  await chat.loadURL(target);
  load(win.options.webPreferences.preload);
  const [, bridge] = contextBridge.exposeInMainWorld.mock.calls.map(call => call.arguments)
    .find(([name]) => name === "reflexioNotes");
  ipcRenderer.invoke.mock.mockImplementation(name => handlers.get(name)(event));
  dialog.showOpenDialog.mock.mockImplementation(async () => ({ canceled: false, filePaths: ["/my notes"] }));
  assert.equal(await bridge.chooseFolder(), "/my notes");
  assert.deepEqual(dialog.showOpenDialog.mock.calls[0].arguments, [win, { properties: ["openDirectory"] }]);
  dialog.showOpenDialog.mock.mockImplementation(async () => ({ canceled: true, filePaths: [] }));
  assert.equal(await bridge.chooseFolder(), null);
  win.emit("closed");
  assert.equal(handlers.has(channel), false);
});

test("only local desktop chat gets the device region", async () => {
  const { windows: [win], handlers, contextBridge, ipcRenderer, load } = await start(launch);
  const chat = win.webContents;
  const event = { sender: chat, senderFrame: chat.mainFrame };
  load(win.options.webPreferences.preload);
  const [, region] = contextBridge.exposeInMainWorld.mock.calls.map(call => call.arguments)
    .find(([name]) => name === "reflexioRegion");
  ipcRenderer.invoke.mock.mockImplementation(name => handlers.get(name)(event));
  assert.equal(await region(), "US");
  await chat.loadURL("http://192.168.1.2:8765/?client=desktop#" + chatKey);
  assert.equal(await region(), "");
  win.emit("closed");
  assert.equal(handlers.has("reflexio:region"), false);
});

test("the macOS chat reads its microphone access and asks only before a decision", async () => {
  const { windows: [win], handlers, systemPreferences, contextBridge, ipcRenderer, load } =
    await start(launch, { platform: "darwin" });
  const chat = win.webContents;
  const event = { sender: chat, senderFrame: chat.mainFrame };
  const channel = "reflexio:microphone-access";
  const access = handlers.get(channel);
  assert.equal(await access({ ...event, sender: {} }, true), "unsupported");
  await chat.loadURL("http://192.168.1.2:8765/?client=desktop#" + chatKey);
  assert.equal(await access(event, true), "unsupported");
  assert.equal(systemPreferences.askForMediaAccess.mock.callCount(), 0);

  await chat.loadURL(target);
  load(win.options.webPreferences.preload);
  const [, bridge] = contextBridge.exposeInMainWorld.mock.calls.map(call => call.arguments)
    .find(([name]) => name === "reflexioPrivacy");
  ipcRenderer.invoke.mock.mockImplementation((name, request) => handlers.get(name)(event, request));
  assert.equal(await bridge.microphone(), "not-determined");
  assert.equal(systemPreferences.askForMediaAccess.mock.callCount(), 0);
  assert.equal(await bridge.requestMicrophone(), "granted");
  assert.equal(await bridge.requestMicrophone(), "granted");
  assert.equal(systemPreferences.askForMediaAccess.mock.callCount(), 1);
  win.emit("closed");
  assert.equal(handlers.has(channel), false);
});

test("Linux turns on device voices, portal shortcuts and desktop notifications", async () => {
  const { windows: [win], app, notifications, ipcMain } = await start(launch);
  assert.deepEqual(app.commandLine.appendSwitch.mock.calls.map(call => call.arguments),
    [["enable-speech-dispatcher"], ["enable-features", "GlobalShortcutsPortal"]]);
  assert.equal(win.options.titleBarStyle, undefined);
  assert.deepEqual(win.options.webPreferences.additionalArguments, ["--reflexio-notifications"]);
  assert.equal(win.options.webPreferences.backgroundThrottling, false);
  ipcMain.emit("reflexio:notify", { sender: win.webContents, senderFrame: win.webContents.mainFrame }, "", "test");
  assert.equal(notifications[0].options.title, "Reflexio Agent");
  assert.equal(notifications[0].show.mock.callCount(), 1);

  // Without a notification service the chat hides Notifications instead of offering silent alerts.
  const quiet = await start(launch, { notify: false });
  assert.deepEqual(quiet.windows[0].options.webPreferences.additionalArguments, []);
  const mac = await start(launch, { platform: "darwin" });
  assert.equal(mac.app.commandLine.appendSwitch.mock.callCount(), 0);
});

test("other platforms expose no microphone access bridge", async () => {
  const { windows: [win], handlers, contextBridge, load } = await start(launch);
  const chat = win.webContents;
  assert.equal(await handlers.get("reflexio:microphone-access")({ sender: chat, senderFrame: chat.mainFrame }, true), "unsupported");
  load(win.options.webPreferences.preload);
  assert.ok(!contextBridge.exposeInMainWorld.mock.calls.some(call => call.arguments[0] === "reflexioPrivacy"));
});

test("desktop dictation registers recorded keys and brings the chat forward", async () => {
  const { windows: [win], handlers, globalShortcut, registeredKeys, contextBridge, ipcRenderer, load } = await start(launch);
  const chat = win.webContents;
  win.isMinimized = () => true;
  win.restore = mock.fn();
  const event = { sender: chat, senderFrame: chat.mainFrame };
  const primary = "CommandOrControl+Shift+Space", alternate = "CommandOrControl+Alt+Shift+D";
  const channel = "reflexio:dictation-shortcut";
  const change = handlers.get(channel);
  assert.equal(registeredKeys.size, 0);
  assert.equal(change({ ...event, senderFrame: {url: launch} }, primary), false);
  // Recorded combinations need a modifier besides Shift and may not take over system keys.
  for (const key of ["CommandOrControl+Q", "CommandOrControl+C", "Shift+A", "Space",
    "CommandOrControl+CommandOrControl+K", "CommandOrControl+Plus", 42]) {
    assert.equal(change(event, key), false, String(key));
  }
  load(win.options.webPreferences.preload);
  const [, bridge] = contextBridge.exposeInMainWorld.mock.calls.map(call => call.arguments)
    .find(([name]) => name === "reflexioShortcuts");
  ipcRenderer.invoke.mock.mockImplementation((channel, key) => handlers.get(channel)(event, key));
  assert.equal(await bridge.setDictation(primary), true);
  assert.equal(change(event, primary), true);
  assert.equal(globalShortcut.register.mock.callCount(), 1);
  const receive = mock.fn();
  bridge.onDictation(receive);
  const press = registeredKeys.get(primary);
  press();
  press();
  assert.equal(win.restore.mock.callCount(), 1);
  assert.equal(win.focus.mock.callCount(), 1);
  assert.equal(chat.send.mock.callCount(), 1);
  ipcRenderer.emit(chat.send.mock.calls[0].arguments[0], {});
  assert.equal(receive.mock.callCount(), 1);
  globalShortcut.register.mock.mockImplementationOnce(() => false);
  assert.equal(change(event, alternate), false);
  assert.ok(registeredKeys.has(primary));
  assert.equal(change(event, [primary, primary]), false);
  assert.equal(change(event, [alternate, primary]), true);
  assert.deepEqual([...registeredKeys.keys()], [primary, alternate]);
  globalShortcut.register.mock.mockImplementationOnce(() => false, globalShortcut.register.mock.callCount() + 1);
  assert.equal(change(event, ["Alt+Shift+B", "Alt+Shift+T"]), false);
  assert.deepEqual([...registeredKeys.keys()], [primary, alternate]);
  assert.equal(change(event, alternate), true);
  assert.deepEqual([...registeredKeys.keys()], [alternate]);
  assert.equal(change(event, ""), true);
  assert.equal(registeredKeys.size, 0);
  const recorded = "Control+Alt+Shift+F13";
  globalShortcut.register.mock.mockImplementationOnce(() => { throw Error("Accelerator is taken"); });
  assert.equal(change(event, recorded), false);
  assert.equal(change(event, recorded), true);
  assert.deepEqual([...registeredKeys.keys()], [recorded]);
  assert.equal(change(event, primary), true);
  await chat.loadURL("http://127.0.0.1:8766/?client=desktop");
  chat.emit("did-navigate");
  assert.equal(registeredKeys.size, 0);
  assert.equal(change(event, ""), true);
  await chat.loadURL("http://192.0.2.1/?client=desktop");
  assert.equal(change(event, primary), false);
  await chat.loadURL(launch);
  assert.equal(change(event, alternate), true);
  win.emit("closed");
  assert.equal(handlers.has(channel), false);
  assert.equal(registeredKeys.size, 0);
});

test("the chat window opens its project, plan and extension links in the system browser", async () => {
  const { windows: [win], shell } = await start(picker + "/#" + pickerKey);
  const urls = ["https://github.com/ReflexioAI/reflexio-agent", "https://chatgpt.com/settings/usage",
    "https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm"];
  for (const url of [...urls, "https://example.org/"]) {
    assert.equal(win.webContents.openWindow({ url }).action, "deny");
  }
  assert.deepEqual(shell.openExternal.mock.calls.map(call => call.arguments[0]), urls);
  assert.equal(navigate(win.webContents, target), false);
  assert.equal(navigate(win.webContents, agent + "/docs"), true);
  assert.equal(navigate(win.webContents, target, "will-redirect"), true);
});

test("host chat can refresh its pages without navigating away", async () => {
  const { windows: [win] } = await start(launch);
  const current = launch.split("#")[0];
  win.webContents.url = current;
  assert.equal(navigate(win.webContents, current), false);
  assert.equal(navigate(win.webContents, current + "&unexpected"), true);
  assert.equal(navigate(win.webContents, current, "will-redirect"), true);
});

test("the picker tracks window geometry and restores the chat after dismissal or selection", async () => {
  const { windows: [win], views } = await start(launch);
  const chat = win.webContents;
  assert.ok(navigate(chat, picker + "/?theme=dark&language=es"));
  await nextTick();
  const view = views[0];
  assert.equal(view.webContents.getURL(), picker + "/?overlay&theme=dark&language=es#" + pickerKey);
  assert.equal(view.webContents.focus.mock.callCount(), 1);
  assert.equal(view.options.webPreferences.transparent, true);
  assert.equal(view.setBackgroundColor.mock.calls[0].arguments[0], "#00000000");
  assert.deepEqual(win.contentView.addChildView.mock.calls[0].arguments, [view]);
  assert.match(chat.insertCSS.mock.calls[0].arguments[0], /blur/);
  assert.ok(navigate(chat, picker + "/"));
  assert.equal(views.length, 1);
  win.size = [900, 600];
  win.emit("resize");
  assert.deepEqual(view.setBounds.mock.calls.at(-1).arguments[0], { x: 0, y: 0, width: 900, height: 600 });
  assert.equal(view.webContents.openWindow({ url: target }).action, "deny");
  assert.ok(navigate(view.webContents, target, "will-redirect"));
  assert.ok(navigate(view.webContents, picker + "/unsupported"));
  assert.ok(navigate(view.webContents, picker + "/dismiss"));
  await nextTick();
  assert.deepEqual(win.contentView.removeChildView.mock.calls[0].arguments, [view]);
  assert.deepEqual(chat.removeInsertedCSS.mock.calls[0].arguments, ["blur-key"]);
  assert.equal(chat.focus.mock.callCount(), 1);
  assert.equal(chat.getURL(), launch);

  navigate(chat, picker + "/?language=zh-Hant");
  await nextTick();
  assert.equal(views[1].webContents.getURL(), picker + "/?overlay&theme=system&language=zh-Hant#" + pickerKey);
  assert.ok(navigate(views[1].webContents, target));
  const localizedTarget = new URL(target);
  localizedTarget.searchParams.set("language", "zh-Hant");
  assert.equal(chat.getURL(), localizedTarget.href);
  assert.ok(views[1].webContents.isDestroyed());
});

test("a failed picker load releases the overlay and leaves the chat open", async () => {
  const { dialog, windows: [win], views } = await start(launch, { platform: "darwin", failPicker: true });
  const last = () => win.webContents.send.mock.calls.at(-1).arguments;
  dialog.showErrorBox.mock.mockImplementation(() => {
    assert.deepEqual(last(), ["reflexio:companion-overlay", true]);
  });
  navigate(win.webContents, picker + "/");
  await nextTick();
  assert.deepEqual(last(), ["reflexio:companion-overlay", false]);
  assert.ok(views[0].webContents.isDestroyed());
  assert.deepEqual(win.webContents.removeInsertedCSS.mock.calls[0].arguments, ["blur-key"]);
  assert.match(dialog.showErrorBox.mock.calls[0].arguments[1], /agent switcher/);
  assert.equal(win.webContents.getURL(), launch);
});

test("macOS reports minimizing to the chat and forgets notifications that close or fail", async () => {
  const { windows: [win], notifications, ipcMain, ipcRenderer, contextBridge, load } =
    await start(launch, { platform: "darwin" });
  load(win.options.webPreferences.preload);
  const [, bridge] = contextBridge.exposeInMainWorld.mock.calls[0].arguments;
  const minimized = mock.fn();
  bridge.onMinimized(minimized);
  let isMinimized = true;
  win.isMinimized = () => isMinimized;
  win.restore = mock.fn();
  win.emit("minimize");
  isMinimized = false;
  win.emit("restore");
  win.webContents.emit("did-finish-load");
  const reports = win.webContents.send.mock.calls.filter(call => call.arguments[0] === "reflexio:minimized");
  assert.deepEqual(reports.map(call => call.arguments[1]), [true, false, false]);
  for (const call of reports) ipcRenderer.emit(call.arguments[0], {}, call.arguments[1]);
  assert.deepEqual(minimized.mock.calls.map(call => call.arguments[0]), [true, false, false]);

  const event = { sender: win.webContents, senderFrame: win.webContents.mainFrame };
  const error = mock.method(console, "error", () => {});
  for (const kind of ["stopped", "notice", "attention"]) ipcMain.emit("reflexio:notify", event, randomUUID(), kind);
  assert.deepEqual(notifications.map(notice => notice.options.title),
    ["Task stopped", "Reflexio Agent update", "Task needs your attention"]);
  notifications[0].emit("close");
  notifications[1].emit("failed");
  assert.match(error.mock.calls[0].arguments[0], /could not deliver/);
  error.mock.restore();

  // A notification for a minimized window restores it; one from another origin only raises it.
  isMinimized = true;
  notifications[2].emit("click");
  assert.equal(win.restore.mock.callCount(), 1);
  assert.equal(win.show.mock.callCount(), 1);
  const opened = () => win.webContents.send.mock.calls.filter(call => call.arguments[0] === "reflexio:open-chat").length;
  assert.equal(opened(), 1);
  ipcMain.emit("reflexio:notify", event, randomUUID(), "finished");
  ipcMain.emit("reflexio:notify", event, randomUUID(), "finished");
  await win.webContents.loadURL(picker + "/#" + pickerKey);
  notifications[3].emit("click");
  assert.equal(win.show.mock.callCount(), 2);
  assert.equal(opened(), 1);
  win.isDestroyed = () => true;
  notifications[4].emit("click");
  assert.equal(win.show.mock.callCount(), 2);
});

test("local scheduled alerts support private or silent previews and open history", async () => {
  const { windows: [win], notifications, ipcMain } = await start(launch, { platform: "darwin" });
  const event = { sender: win.webContents, senderFrame: win.webContents.mainFrame };
  ipcMain.emit("reflexio:notify", event, "", "brief", { sound: false, preview: "One deadline" });
  assert.deepEqual(notifications[0].options, { title: "Morning brief", body: "One deadline", silent: true });
  notifications[0].emit("click");
  assert.deepEqual(win.webContents.send.mock.calls[0].arguments, ["reflexio:open-chat", ""]);
  ipcMain.emit("reflexio:notify", event, randomUUID(), "reminder", {preview: ""});
  assert.equal(notifications[1].options.body, "Open Reflexio Agent for details.");
});

test("Mac profile location mode follows the app across local ports", async () => {
  const { windows: [win], handlers, contextBridge, ipcRenderer, load, app, location } =
    await start(launch, { platform: "darwin" });
  const chat = win.webContents;
  const event = { sender: chat, senderFrame: chat.mainFrame };
  const channel = "reflexio:profile-location-mode";
  load(win.options.webPreferences.preload);
  const [, bridge] = contextBridge.exposeInMainWorld.mock.calls.map(call => call.arguments)
    .find(([name]) => name === "reflexioPrivacy");
  ipcRenderer.invoke.mock.mockImplementation((name, value) => handlers.get(name)(event, value));
  const mode = bridge.profileLocationMode;
  assert.equal(await mode(), null);
  assert.equal(await mode("weather"), "weather");
  await chat.loadURL(target.replace("8765", "50316"));
  assert.equal(await mode(), "weather");
  const file = path.join(app.getPath("userData"), "profile-location-mode");
  assert.equal(fs.readFileSync(file, "utf8"), "weather");
  assert.throws(() => handlers.get(channel)({...event, senderFrame: {}}, "off"));
  assert.throws(() => mode("unknown"));
  assert.equal(await mode("city"), "city");
  assert.deepEqual(await bridge.profilePosition(), {code: 1});
  assert.deepEqual(await bridge.profilePosition("weather"), {code: 1});
  location.start.mock.mockImplementation(() => { throw Error("Location should stay off"); });
  assert.equal(await mode("off"), "off");
  await chat.loadURL(target);
  assert.deepEqual(await bridge.profilePosition(), {code: 1});
  assert.equal(location.start.mock.callCount(), 0);
  fs.writeFileSync(file, "invalid");
  assert.equal(await mode(), "off");
  await chat.loadURL("http://192.168.1.2:8765/?client=desktop#" + chatKey);
  assert.throws(() => mode());
  assert.throws(() => mode("weather"));
  win.emit("closed");
  assert.equal(handlers.has(channel), false);
});

test("only local Mac chat can request a profile position", async () => {
  const { windows: [win], handlers, contextBridge, ipcRenderer, load, location } =
    await start(launch, { platform: "darwin" });
  const chat = win.webContents;
  const event = { sender: chat, senderFrame: chat.mainFrame };
  const channel = "reflexio:profile-position";
  load(win.options.webPreferences.preload);
  const [, bridge] = contextBridge.exposeInMainWorld.mock.calls.map(call => call.arguments)
    .find(([name]) => name === "reflexioPrivacy");
  ipcRenderer.invoke.mock.mockImplementation(name => handlers.get(name)(event));
  assert.deepEqual(await handlers.get(channel)({...event, senderFrame: {}}), {code: 1});
  assert.equal(location.start.mock.callCount(), 0);
  const result = {coords: {latitude: 37.37, longitude: -122.04, accuracy: 500}};
  location.read.mock.mockImplementation(() => JSON.stringify(result));
  assert.deepEqual(await bridge.profilePosition(), result);
  assert.equal(location.cancel.mock.callCount(), 1);
  location.read.mock.mockImplementation(() => undefined);
  const pending = bridge.profilePosition();
  win.webContents.emit("did-start-navigation", {}, "", false, true);
  assert.deepEqual(await pending, {cancelled: true});
  for (const event of ["close", "hide"]) {
    const hiding = bridge.profilePosition();
    win.emit(event);
    assert.deepEqual(await hiding, {cancelled: true});
    assert.deepEqual(await bridge.profilePosition(), {cancelled: true});
    if (event === "close") win.webContents.emit("will-prevent-unload");
    else win.emit("show");
    location.read.mock.mockImplementationOnce(() => JSON.stringify(result));
    assert.deepEqual(await bridge.profilePosition(), result);
  }
  const closing = bridge.profilePosition();
  handlers.get("reflexio:profile-location-mode")(event, "off");
  assert.deepEqual(await closing, {cancelled: true});
  handlers.get("reflexio:profile-location-mode")(event, "weather");
  location.read.mock.mockImplementation(() => "invalid");
  assert.deepEqual(await bridge.profilePosition(), {code: 2});
  location.start.mock.mockImplementation(() => { throw Error("Module unavailable"); });
  assert.deepEqual(await bridge.profilePosition(), {code: 2});
  await chat.loadURL("http://192.168.1.2:8765/?client=desktop#" + chatKey);
  assert.deepEqual(await bridge.profilePosition(), {code: 1});
  win.emit("closed");
  assert.equal(handlers.has(channel), false);
});

test("Mac Companion scopes selection to the local floating chat and restores bounds", async () => {
  const { windows, views, handlers, registeredKeys, execFile, app, powerMonitor, contextBridge, load, ipcRenderer } =
    await start(launch, { platform: "darwin" });
  const [win] = windows;
  const invoke = handlers.get("reflexio:companion");
  const sender = win.webContents, event = { sender, senderFrame: sender.mainFrame };
  app.getPath = () => require("node:os").tmpdir();
  const bounds = { x: 30, y: 40, width: 900, height: 800 };
  Object.assign(win, {
    hide: mock.fn(), getBounds: () => bounds, setBounds: mock.fn(), isFullScreen: () => false,
    setAlwaysOnTop: mock.fn(), setWindowButtonVisibility: mock.fn(),
  });
  assert.equal(await invoke(event, "fit", 200), false);
  assert.equal(await invoke({ sender, senderFrame: { url: target } }, "open"), false);
  await sender.loadURL(target.replace("127.0.0.1", "remote"));
  const register = () => handlers.get("reflexio:dictation-shortcut")(event, "CommandOrControl+Shift+J", "companion");
  assert.equal(await register(), false);
  await sender.loadURL(target);
  assert.equal(await register(), true);
  const key = "CommandOrControl+Shift+J";
  registeredKeys.get(key)();
  assert.deepEqual(sender.send.mock.calls.at(-1).arguments, ["reflexio:companion-toggle"]);
  assert.equal(await invoke(event, "capture"), false);
  assert.equal(await invoke(event, "open"), true);
  assert.deepEqual(win.setAlwaysOnTop.mock.calls[0].arguments, [true, "floating"]);
  assert.deepEqual(win.setBounds.mock.calls[0].arguments[0], {x:195, y:716, width:510, height:60});
  assert.equal(win.setWindowButtonVisibility.mock.calls[0].arguments[0], false);
  assert.equal(await invoke(event, "fit", NaN), false);
  assert.equal(await invoke(event, "fit", 160), true);
  assert.deepEqual(win.setBounds.mock.calls.at(-1).arguments[0], {...bounds, y:640, height:160});
  win.isVisible = () => false;
  assert.equal(await invoke(event, "visible"), false);
  win.isVisible = win.isFocused = () => true;
  assert.equal(await invoke(event, "visible"), true);
  assert.deepEqual(await invoke(event, "panel"), [30, 40, 900, 800, 1234]);
  win.getBounds = () => ({x:200, y:10, width:400, height:420});
  assert.equal(await invoke(event, "avoid", [0, 0, 500, 600]), true);
  assert.deepEqual(win.setBounds.mock.calls.at(-1).arguments[0], {x:500, y:10, width:400, height:420});
  assert.equal(await invoke(event, "avoid", [0, 0, 900, 800]), false);
  assert.equal(await invoke(event, "avoid", [0, 0, 180, 120]), true);
  assert.equal(await invoke(event, "avoid", []), false);
  win.getBounds = () => bounds;
  assert.equal(await invoke(event, "point", -100, 60), true);
  const tip = windows.at(-1);
  assert.equal(tip.options.focusable, false);
  assert.deepEqual(tip.setIgnoreMouseEvents.mock.calls[0].arguments, [true]);
  assert.deepEqual(tip.setPosition.mock.calls[0].arguments, [-129, 31]);
  await invoke(event, "clear");
  assert.equal(tip.destroy.mock.calls.length, 1);
  assert.equal(await invoke(event, "point", 200, 140, -1, 50), false);
  assert.equal(await invoke(event, "point", 200, 140, 100, 50), true);
  const ring = windows.at(-1);
  assert.equal(ring.options.focusable, false);
  assert.deepEqual(ring.setPosition.mock.calls[0].arguments, [144, 109]);
  assert.equal(await invoke(event, "point", 200, 140, 70, 40), true);
  assert.equal(ring.destroy.mock.calls.length, 1);
  await invoke(event, "clear");
  let file;
  execFile.mock.mockImplementation((cmd, args, options, done) => {
    assert.equal(cmd, "/usr/sbin/screencapture");
    assert.ok(args.includes("-i"));
    file = args.at(-1);
    fs.writeFileSync(file, "selection");
    done(null);
  });
  assert.equal((await invoke(event, "capture")).toString(), "selection");
  assert.ok(!fs.existsSync(file));
  execFile.mock.mockImplementation((...args) => args.at(-1)(Error()));
  assert.equal(await invoke(event, "capture"), null);
  const selection = invoke(event, "capture");
  assert.equal(await invoke(event, "open"), false);
  assert.equal(await invoke(event, "fit", 60), true);
  assert.equal(await selection, null);
  assert.equal(await invoke(event, "close"), true);
  assert.equal(win.setWindowButtonVisibility.mock.calls.at(-1).arguments[0], true);
  assert.deepEqual(win.setBounds.mock.calls.at(-1).arguments, [bounds]);
  const sizes = win.setBounds.mock.callCount();
  const count = windows.length;
  const shows = win.show.mock.callCount();
  assert.equal(await invoke(event, "present"), true);
  assert.equal(windows.length, count);
  assert.equal(win.show.mock.callCount(), shows + 1);
  assert.equal(win.setBounds.mock.callCount(), sizes);
  assert.equal(await invoke(event, "present", "companion"), "detached");
  const bar = windows.at(-1);
  assert.equal(bar.options.webPreferences.sandbox, true);
  assert.equal(bar.showInactive.mock.callCount(), 1);
  assert.equal(win.setBounds.mock.callCount(), sizes);
  assert.equal(await invoke(event, "present", "companion"), false);
  win.isVisible = () => false;
  assert.equal(await invoke(event, "visible"), true);
  assert.equal(await invoke(event, "status", {state:"starting"}), true);
  assert.deepEqual(bar.webContents.send.mock.calls.at(-1).arguments, ["reflexio:status", {state:"starting"}]);
  win.isVisible = () => true;
  assert.equal(win.show.mock.callCount(), shows + 1);
  assert.equal(await invoke(event, "restore"), true);
  assert.equal(bar.destroy.mock.callCount(), 1);
  assert.ok(navigate(sender, picker + "/?theme=dark"));
  assert.deepEqual(sender.send.mock.calls.at(-1).arguments, ["reflexio:companion-overlay", true]);
  assert.equal(await invoke(event, "present"), false);
  await nextTick();
  assert.ok(navigate(views[0].webContents, picker + "/dismiss"));
  assert.deepEqual(sender.send.mock.calls.at(-1).arguments, ["reflexio:companion-overlay", false]);
  load(win.options.webPreferences.preload);
  const bridge = contextBridge.exposeInMainWorld.mock.calls.find(c => c.arguments[0] === "reflexioCompanion").arguments[1];
  const toggle = mock.fn();
  const interrupt = mock.fn();
  bridge.onHidden(interrupt);
  const locked = mock.fn();
  bridge.onScreenLock(locked);
  for (const event of ["lock-screen", "unlock-screen", "suspend", "user-did-resign-active"]) {
    powerMonitor.emit(event);
    const [channel] = sender.send.mock.calls.at(-1).arguments;
    ipcRenderer.emit(channel);
    if (event === "lock-screen") {
      const count = sender.send.mock.callCount();
      win.emit("hide");
      assert.equal(sender.send.mock.callCount(), count);
      assert.equal(locked.mock.callCount(), 1);
    }
  }
  assert.equal(interrupt.mock.callCount(), 3);
  interrupt.mock.resetCalls();
  const overlay = mock.fn();
  bridge.onOverlay(overlay);
  ipcRenderer.emit("reflexio:companion-overlay", {}, true);
  assert.deepEqual(overlay.mock.calls[0].arguments, [true]);
  for (const name of ["hide", "minimize"]) {
    await invoke(event, "open");
    const before = sender.send.mock.callCount();
    win.emit(name);
    const [channel] = sender.send.mock.calls[before].arguments;
    assert.equal(channel, "reflexio:companion-hidden");
    ipcRenderer.emit(channel);
    await invoke(event, "close");
  }
  assert.equal(interrupt.mock.callCount(), 2);
  bridge.onToggle(toggle);
  ipcRenderer.emit("reflexio:companion-toggle");
  assert.equal(toggle.mock.callCount(), 1);
  bridge.request("open");
  assert.deepEqual(ipcRenderer.invoke.mock.calls.at(-1).arguments, ["reflexio:companion", "open"]);
  sender.emit("did-navigate");
  assert.ok(!registeredKeys.has(key));
  win.emit("closed");
  assert.ok(!handlers.has("reflexio:companion"));
  assert.equal(powerMonitor.listenerCount("lock-screen"), 0);
});

test("Mac insertion requires an opted-in shortcut, an editable target and native confirmation", async () => {
  const {windows:[win], handlers, registeredKeys, execFile, dialog} = await start(launch, {platform:"darwin"});
  const frame = win.webContents.mainFrame;
  const event = {sender:win.webContents, senderFrame:frame};
  const insert = handlers.get("reflexio:insert");
  assert.equal(await insert({...event, senderFrame:{}}, "enable", true), false);
  assert.equal(await insert(event, "insert", "unbound"), false);
  win.isFocused = () => false;
  const key = "Alt+Shift+R";
  assert.equal(handlers.get("reflexio:dictation-shortcut")(event, key), true);
  const child = {stdout:new EventEmitter(),stdin:new EventEmitter(),kill:mock.fn()};
  const press = registeredKeys.get(key);
  let inserted;
  execFile.mock.mockImplementation((file, args, options, done) => {
    assert.equal(file, "/usr/bin/osascript");
    assert.ok(options.timeout);
    child.stdin.end = text => { inserted = text; done(null); };
    setImmediate(() => child.stdout.emit("data", '"TextEdit"\n'));
    return child;
  });
  await insert(event, "enable", true);
  await press();
  assert.deepEqual(win.webContents.send.mock.calls.at(-1).arguments, ["reflexio:toggle-dictation","TextEdit"]);
  await insert(event, "recording", true);
  const captures = execFile.mock.callCount();
  await new Promise(resolve => setTimeout(resolve, 610));
  await press();
  assert.deepEqual(win.webContents.send.mock.calls.at(-1).arguments, ["reflexio:toggle-dictation",undefined]);
  assert.equal(execFile.mock.callCount(), captures);
  assert.equal(child.kill.mock.callCount(), 0);
  await insert(event, "recording", false);
  dialog.showMessageBox = async () => ({response:1});
  assert.equal(await insert(event, "insert", "hold"), false);
  assert.equal(inserted, undefined);
  assert.equal(child.kill.mock.callCount(), 1);
  assert.equal(await insert(event, "insert", "stale"), false);
  await new Promise(resolve => setTimeout(resolve, 610));
  await press();
  assert.equal(execFile.mock.callCount(), captures + 1);
  assert.deepEqual(win.webContents.send.mock.calls.at(-1).arguments, ["reflexio:toggle-dictation","TextEdit"]);
  dialog.showMessageBox = async () => ({response:0});
  assert.equal(await insert(event, "insert", "reviewed"), true);
  assert.equal(inserted, "reviewed");
  assert.equal(await insert(event, "insert", "duplicate"), false);
  assert.equal(await insert(event, "cancel"), true);
  await new Promise(resolve => setTimeout(resolve, 610));
  const pending = press();
  await insert(event,"enable",false);
  await pending;
  assert.equal(await insert(event, "insert", "late"), false);
  assert.equal(inserted, "reviewed");
  win.emit("closed");
  assert.ok(!handlers.has("reflexio:insert"));
});
test("only the local packaged main frame can manage automatic updates", async () => {
  const automaticUpdates = mock.fn(value => value ?? true);
  const { windows: [win], handlers, load, contextBridge, ipcRenderer } = await start(launch, {
    platform: "darwin", reflexioLauncher: { start: () => launch, attach() {}, automaticUpdates },
  });
  const sender = win.webContents;
  const event = { sender, senderFrame: sender.mainFrame };
  const channel = "reflexio:updates";
  const preference = handlers.get(channel);
  assert.throws(() => preference({ ...event, senderFrame: {} }, false));
  assert.throws(() => preference(event, "false"));
  await sender.loadURL("http://192.168.1.2:8765/?client=desktop#" + chatKey);
  assert.throws(() => preference(event, false));
  assert.equal(automaticUpdates.mock.callCount(), 0);
  await sender.loadURL(target);
  assert.equal(preference(event), true);
  assert.equal(preference(event, false), false);
  load(win.options.webPreferences.preload);
  const [, bridge] = contextBridge.exposeInMainWorld.mock.calls.map(call => call.arguments)
    .find(([name]) => name === "reflexioUpdates");
  bridge.automatic(true);
  assert.deepEqual(ipcRenderer.invoke.mock.calls.at(-1).arguments, [channel, true]);
  const change = mock.fn();
  bridge.onChange(change);
  ipcRenderer.emit("reflexio:updates-changed");
  assert.equal(change.mock.callCount(), 1);
  win.emit("closed");
  assert.equal(handlers.has(channel), false);
});

test("global voice chat is independent of dictation and never captures another app", async () => {
  const {windows:[win], handlers, registeredKeys, execFile, contextBridge, ipcRenderer, load} =
    await start(launch, {platform:"darwin"});
  const event = {sender:win.webContents, senderFrame:win.webContents.mainFrame};
  load(win.options.webPreferences.preload);
  const [, bridge] = contextBridge.exposeInMainWorld.mock.calls.map(call => call.arguments)
    .find(([name]) => name === "reflexioShortcuts");
  ipcRenderer.invoke.mock.mockImplementation((channel, ...args) => handlers.get(channel)(event, ...args));
  const key = "CommandOrControl+Shift+K";
  assert.equal(await bridge.setDictation("Alt+Shift+D"), true);
  assert.equal(await bridge.setVoiceChat(key), true);
  await handlers.get("reflexio:insert")(event, "enable", true);
  win.isFocused = () => false;
  const before = execFile.mock.callCount();
  registeredKeys.get(key)();
  const calls = win.webContents.send.mock.calls.length;
  assert.deepEqual(win.webContents.send.mock.calls.at(-1).arguments, ["reflexio:voice-chat"]);
  registeredKeys.get(key)();
  assert.equal(win.webContents.send.mock.calls.length, calls);
  assert.equal(execFile.mock.callCount(), before);
  assert.equal(await bridge.setVoiceChat(""), true);
  assert.deepEqual([...registeredKeys.keys()], ["Alt+Shift+D"]);
  win.emit("closed");
  assert.equal(registeredKeys.size, 0);
});

test("native enrollment is limited to the Mac host and uses an isolated origin", async () => {
  const {app, windows:[win], handlers, views, load, contextBridge, ipcRenderer, shell} =
    await start(launch, {platform:"darwin", reflexioLauncher:{start:async()=>launch, attach:mock.fn(), passkeys:true}});
  assert.deepEqual(app.configureWebAuthn.mock.calls[0].arguments, [{platformPasskeys:true}]);
  load(win.options.webPreferences.preload);
  const invoke = contextBridge.exposeInMainWorld.mock.calls.find(call => call.arguments[0] === "reflexioCreatePasskey").arguments[1];
  const options = {rp:{id:"relay.reflexio.ai"}};
  invoke(options);
  const [channel] = ipcRenderer.invoke.mock.calls[0].arguments;
  const create = handlers.get(channel);
  const event = {sender: win.webContents, senderFrame:win.webContents.mainFrame};
  assert.equal(await create({...event,senderFrame:{}}, options),null);
  assert.equal(await create(event, {rp:{id:"other.example"}}),null);
  assert.equal(views.length,0);
  const result = create(event, options);
  const view = views[0];
  assert.equal(view.options.webPreferences.preload,undefined);
  assert.equal(view.options.webPreferences.sandbox,true);
  assert.equal(view.webContents.getURL(),"https://relay.reflexio.ai/owner/register");
  assert.equal(view.webContents.openWindow({}).action,"deny");
  view.webContents.executeJavaScript = mock.fn(async () => ({id:"credential"}));
  assert.equal(await create(event, options),null);
  assert.deepEqual(await result,{id:"credential"});
  const [scheme, serve] = view.webContents.session.protocol.handle.mock.calls[0].arguments;
  assert.equal(scheme,"https");
  assert.equal(serve({url:"https://other.example"}).type,"error");
  assert.equal(serve({url:view.webContents.getURL()}).headers.get("Content-Security-Policy"),"default-src 'none'");
  assert.equal(view.webContents.executeJavaScript.mock.calls[0].arguments[1],true);
  assert.ok(view.webContents.isDestroyed());
  assert.equal(await create(event,options),null);
  assert.ok(views[1].webContents.isDestroyed());
  const pending = create(event, options);
  views[2].webContents.executeJavaScript = mock.fn(() => new Promise(() => {}));
  await nextTick();
  await app.reflexioLauncher.cancelEnrollment();
  assert.ok(views[2].webContents.isDestroyed());
  assert.equal(await pending,null);
  assert.equal(shell.openExternal.mock.callCount(),0);
  win.emit("closed");
  assert.equal(handlers.has(channel),false);
});

test("only the packaged Mac main chat can change start at login", async () => {
  const startAtLogin = mock.fn(value => value ?? true);
  const {windows:[win],handlers,load,contextBridge,ipcRenderer} = await start(launch, {
    platform:"darwin", reflexioLauncher:{start:()=>launch,attach(){},startAtLogin},
  });
  const sender = win.webContents, event = {sender,senderFrame:sender.mainFrame};
  const preference = handlers.get("reflexio:login");
  assert.throws(() => preference({...event,senderFrame:{}}, true));
  assert.throws(() => preference(event,"yes"));
  await sender.loadURL("https://relay.reflexio.ai:9443/");
  assert.throws(() => preference(event,true));
  assert.equal(startAtLogin.mock.callCount(),0);
  await sender.loadURL(target);
  assert.equal(preference(event),true);
  assert.equal(preference(event,false),false);
  load(win.options.webPreferences.preload);
  const [,bridge] = contextBridge.exposeInMainWorld.mock.calls.find(call => call.arguments[0] === "reflexioLogin").arguments;
  bridge.startAtLogin(false);
  assert.deepEqual(ipcRenderer.invoke.mock.calls.at(-1).arguments,["reflexio:login",false]);
  const change = mock.fn();
  bridge.onChange(change);
  ipcRenderer.emit("reflexio:login-changed");
  assert.equal(change.mock.callCount(),1);
  win.emit("closed");
  assert.equal(handlers.has("reflexio:login"),false);
});

test("native alerts belong to a verified main frame and fire once, including after navigation", async () => {
  const { windows:[win], handlers, notifications, shell, dialog, ipcRenderer, contextBridge, load } =
    await start(launch);
  const events = {};
  globalThis.addEventListener = (name,handler) => {events[name] = handler;};
  try { load(win.options.webPreferences.preload); }
  finally { delete globalThis.addEventListener; }
  const [,bridge] = contextBridge.exposeInMainWorld.mock.calls[0].arguments;
  const sender = win.webContents;
  const event = {sender,senderFrame:sender.mainFrame};
  const commit = handlers.get("reflexio:schedule"), review = handlers.get("reflexio:review-alert");
  const schedule = async (event,item) => await review(event,item) && commit(event,item);
  const installation = handlers.get("reflexio:alert-id");
  sender.mainFrame.url = target;
  ipcRenderer.invoke.mock.mockImplementation((name,...args) => handlers.get(name)(event,...args));
  const key = await bridge.installation();
  assert.match(key,/^[0-9a-f]{64}$/);
  assert.equal(installation(event),key);
  assert.equal(installation({}),"");
  const item = {id:randomUUID(),revision:randomUUID(),kind:"reminder",action:"set",
    title:"Private",time:Math.ceil(Date.now()/1000)+100,sound:true};
  assert.equal(bridge.alertRequest(),"");
  assert.equal(await bridge.review({...item,handoff:"a".repeat(32)},true),false);
  {
    const target = {closest:()=>true};
    events.click({type:"click",target,isTrusted:false});
    assert.equal(bridge.alertRequest(),"");
    events.click({type:"click",target,isTrusted:true});
    const handoff = bridge.alertRequest();
    assert.equal(bridge.alertRequest(),"");
    const local = {...item,id:randomUUID(),ownRequest:true,handoff};
    assert.equal(await bridge.review(local,true),true);
    events.keydown({type:"keydown",target:{matches:()=>true},key:"Enter",isTrusted:true});
    const other = {...local,id:randomUUID(),revision:randomUUID(),handoff:bridge.alertRequest()};
    assert.equal(await bridge.review(other,true),true);
    assert.equal(await bridge.schedule(local),true);
    assert.equal(await bridge.schedule(other),true);
    assert.equal(await bridge.schedule(other),false);
    assert.equal(await bridge.review(local,true),false);
    assert.equal(await review(event,{...local,action:"cancel"},true),false);
    assert.equal(await review(event,{...local,id:randomUUID(),ownRequest:false},true),false);
    assert.equal(await review(event,{...local,id:randomUUID(),confirmed:{}},true),false);
    assert.equal(await review(event,{...local,id:randomUUID(),handoff:"bad"},true),false);
  }
  assert.equal(await schedule({},item),false);
  assert.equal(await schedule(event,{...item,kind:"bad"}),false);
  dialog.showMessageBox = mock.fn(async () => ({response:1}));
  assert.equal(await schedule(event,item),false);
  dialog.showMessageBox = mock.fn(async () => ({response:0}));
  shell.beep = mock.fn();
  assert.equal(commit(event,item),false);
  assert.equal(await review(event,item),true);
  assert.equal(commit(event,{...item,title:"Changed after approval"}),false);
  dialog.showMessageBox.mock.resetCalls();
  assert.equal(await bridge.review(item),true);
  assert.equal(await bridge.schedule(item),true);
  assert.equal(await schedule(event,item),true);
  assert.equal(await schedule(event,{...item,title:"Different alert"}),false);
  assert.equal(await schedule(event,{...item,sound:false}),false);
  assert.equal(dialog.showMessageBox.mock.callCount(),1);
  ipcRenderer.invoke.mock.mockImplementationOnce(async () => {
    throw Error("Error invoking remote method 'reflexio:review-alert': Error: Review expired. Try again.");
  });
  await assert.rejects(bridge.review(item), {message:"Review expired. Try again."});
  assert.equal(await schedule(event,{...item,action:"cancel",revision:randomUUID()}),true);
  const time = Math.ceil(Date.now()/1000)+1;
  for (const kind of ["alarm","reminder"]) {
    assert.equal(await schedule(event,{...item,kind,id:randomUUID(),time}),true);
  }
  sender.mainFrame.url = "http://example.test/";
  assert.equal(await schedule(event,item),false);
  await new Promise(resolve => setTimeout(resolve,3100));
  assert.deepEqual(notifications.map(n => n.options.title).sort(),["Alarm","Reminder"]);
  assert.equal(shell.beep.mock.callCount(),1);
  assert.ok(notifications.every(n => !n.options.body.includes("Private")));
  win.emit("closed");
  assert.equal(handlers.has("reflexio:schedule"),false);
});

test("launcher accepts only the main chat and restores a hidden window", async () => {
  const {windows:[win], handlers, registeredKeys, contextBridge, ipcRenderer, load} = await start(launch);
  const chat = win.webContents;
  const event = {sender:chat, senderFrame:chat.mainFrame};
  const bounds = {x:32, y:42, width:820, height:620};
  Object.assign(win, {
    isFullScreen:()=>false, isMaximized:()=>false, isAlwaysOnTop:()=>false,
    getBounds:()=>bounds, isVisible:()=>false, isFocused:()=>false, hide:mock.fn(),
    setContentBounds:mock.fn(), setBounds:mock.fn(), setWindowButtonVisibility:mock.fn(),
  });
  load(win.options.webPreferences.preload);
  const [,bridge] = contextBridge.exposeInMainWorld.mock.calls.map(call => call.arguments)
    .find(([name]) => name === "reflexioShortcuts");
  ipcRenderer.invoke.mock.mockImplementation((channel,...args) => handlers.get(channel)(event,...args));
  const key = "CommandOrControl+Alt+K";
  assert.equal(await bridge.setLauncher(key), true);
  const receive = mock.fn();
  bridge.onLauncher(receive);
  registeredKeys.get(key)();
  assert.equal(chat.send.mock.calls.at(-1).arguments[0],"reflexio:launcher");
  ipcRenderer.emit("reflexio:launcher");
  assert.equal(receive.mock.callCount(),1);
  assert.equal(handlers.get("reflexio:launcher-panel")({...event,senderFrame:{url:launch}}, "bar"),false);
  assert.equal(await bridge.panel("results"),false);
  assert.equal(await bridge.panel("bar"),true);
  assert.equal(win.setContentBounds.mock.calls.at(-1).arguments[0].height,66);
  assert.equal(await bridge.panel("results",200),true);
  assert.equal(win.setContentBounds.mock.calls.at(-1).arguments[0].height,200);
  assert.equal(await bridge.panel("chat"),true);
  assert.equal(await bridge.panel("dismiss"),true);
  assert.deepEqual(win.setBounds.mock.calls.at(-1).arguments[0],bounds);
  assert.equal(win.hide.mock.callCount(),1);
  win.isMinimized = () => true;
  win.minimize = mock.fn();
  win.restore = mock.fn();
  const count = win.setAlwaysOnTop.mock.callCount();
  assert.equal(await bridge.panel("bar"),true);
  assert.equal(win.restore.mock.callCount(),1);
  assert.equal(win.setAlwaysOnTop.mock.callCount(),count);
  win.emit("restore");
  assert.equal(win.setAlwaysOnTop.mock.calls.at(-1).arguments[0],true);
  assert.equal(await bridge.panel("dismiss"),true);
  assert.equal(win.minimize.mock.callCount(),1);
  assert.equal(await bridge.setLauncher(""),true);
  assert.equal(registeredKeys.has(key),false);
});

test("Companion panel renders inert text and only its own controls reach chat", async () => {
  const {windows, handlers, ipcRenderer, ipcMain} = await start(launch, {platform:"darwin"});
  const sender = windows[0].webContents;
  const chat = {sender, senderFrame:sender.mainFrame};
  const request = handlers.get("reflexio:companion");
  assert.equal(await request(chat,"present","companion"),"detached");
  const bar = windows.at(-1);
  const {window} = new (require("jsdom").JSDOM)("<body>");
  const {document} = window;
  const filename = bar.options.webPreferences.preload;
  compileFunction(fs.readFileSync(filename,"utf8"),["require","window","document"],{filename})(
    () => ({ipcRenderer}), window, document);
  await nextTick();
  for (const running of [false,true]) {
    ipcRenderer.emit("reflexio:status",{}, {
      state:running?"working":"listening", label:"Working", target:"<b>Notion</b>",
      theme:running?"dark":"system", stop:"Stop", end:"End voice", running,
    });
    assert.equal(document.querySelector("#stop").hidden,!running);
    assert.equal(document.querySelector("b"),null);
    assert.equal(document.querySelector("span").textContent,"<b>Notion</b>"+(running?" · Working":""));
  }
  ipcRenderer.emit("reflexio:status", {}, {
    state:"listening", label:"Listening", target:"Files", notice:"Audio playback failed",
    theme:"dark", stop:"Stop", end:"End voice", running:false,
  });
  assert.equal(document.querySelector("span").textContent,"Audio playback failed");
  const panel = {sender:bar.webContents,senderFrame:bar.webContents.mainFrame};
  const count = sender.send.mock.callCount();
  ipcMain.emit("reflexio:panel-action",chat,"end");
  ipcMain.emit("reflexio:panel-action",panel,"approve");
  assert.equal(sender.send.mock.callCount(),count);
  for (const id of ["stop","end"]) {
    document.querySelector("#"+id).click();
    const [channel, action] = ipcRenderer.send.mock.calls.at(-1).arguments;
    ipcMain.emit(channel,panel,action);
    assert.deepEqual(sender.send.mock.calls.at(-1).arguments,["reflexio:panel-action",id]);
  }
  bar.emit("hide");
  assert.equal(bar.destroy.mock.callCount(),1);
  assert.equal(sender.send.mock.calls.at(-1).arguments[0],"reflexio:companion-hidden");
  window.close();
});

test("cancelling a loading Companion never closes a subsequent panel", async () => {
  const {windows, handlers} = await start(launch, {platform:"darwin"});
  const sender = windows[0].webContents;
  const chat = {sender, senderFrame:sender.mainFrame};
  const request = handlers.get("reflexio:companion");
  const pending = request(chat, "present", "companion");
  const first = windows.at(-1);
  assert.equal(await request(chat, "end-panel"), true);
  assert.equal(await request(chat, "present", "companion"), "detached");
  assert.equal(await pending, false);
  assert.equal(first.showInactive.mock.callCount(), 0);
  assert.equal(first.destroy.mock.callCount(), 1);
  assert.equal(windows.at(-1).destroy.mock.callCount(), 0);
  assert.equal(await request(chat, "restore"), true);
});
