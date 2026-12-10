const { app, BrowserWindow, WebContentsView, dialog, shell } = require("electron");
const icon = require("node:path").join(__dirname, "assets", "app-icon.png");
app.setName("reflexio agent");

app.whenReady().then(async () => {
  // The launcher passes the private connection-screen URL via stdin.
  process.stdin.setEncoding("utf8");
  let url = "";
  for await (const chunk of process.stdin) url += chunk;
  if (!/^http:\/\/127\.0\.0\.1:\d+\/(?:\?client=desktop&picker=\d+)?#[-_A-Za-z0-9]{43}(?:\.[-_A-Za-z0-9]{43})?$/.test(url)) {
    dialog.showErrorBox("reflexio agent", "Start the desktop app with reflexio-agent desktop.");
    app.exit(1);
    return;
  }
  if (process.platform === "darwin") app.dock.setIcon(icon);
  const win = new BrowserWindow({
    icon,
    ...(process.platform === "darwin" && { titleBarStyle: "hiddenInset", trafficLightPosition: { x: 14, y: 17 } }),
    width: 1120, height: 780, show: false, autoHideMenuBar: true,
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false }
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
  async function showPicker(theme) {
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
        closeOverlay();
        void win.loadURL(next.href);
      }
    });
    try {
      await view.webContents.loadURL(picker + "/?overlay&theme=" + encodeURIComponent(theme) + "#" + pickerKey);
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
      "https://github.com/ReflexioAI/reflexio-agent",
      "https://chatgpt.com/settings/usage",
      "https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm",
    ].includes(url)) {
      void shell.openExternal(url);
    }
    return { action: "deny" };
  });
  win.webContents.on("will-redirect", event => event.preventDefault());
  win.webContents.on("will-navigate", event => {
    const next = new URL(event.url);
    if (next.origin === picker && next.pathname === "/") {
      event.preventDefault();
      void showPicker(next.searchParams.get("theme") || "system");
      return;
    }
    if (new URL(win.webContents.getURL()).origin === picker &&
        isChatTarget(next)) return;
    event.preventDefault();
  });
  win.once("ready-to-show", () => win.show());
  try {
    await win.loadURL(url);
  } catch {
    dialog.showErrorBox("reflexio agent", "Could not open the local conversation window.");
    app.exit(1);
  }
});
app.on("window-all-closed", () => app.quit());
