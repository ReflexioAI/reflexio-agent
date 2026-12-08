const { app, BrowserWindow, dialog, shell } = require("electron");
const icon = require("node:path").join(__dirname, "assets", "app-icon.png");
app.setName("reflexio agent");

app.whenReady().then(async () => {
  // The launcher passes the private connection-screen URL via stdin.
  process.stdin.setEncoding("utf8");
  let url = "";
  for await (const chunk of process.stdin) url += chunk;
  if (!/^http:\/\/127\.0\.0\.1:\d+\/(?:\?client=desktop&picker=\d+)?#[-_A-Za-z0-9]{43}(?:\.[-_A-Za-z0-9]{43})?$/.test(url)) {
    dialog.showErrorBox("reflexio agent", "Start the desktop app with reflexio desktop.");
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
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url === "https://github.com/ReflexioAI/reflexio-agent") void shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-redirect", event => event.preventDefault());
  win.webContents.on("will-navigate", event => {
    const next = new URL(event.url);
    if (next.origin === picker && next.pathname === "/") return;
    if (new URL(win.webContents.getURL()).origin === picker &&
        next.protocol === "http:" && next.pathname === "/" &&
        next.searchParams.get("client") === "desktop" && /^#[-_A-Za-z0-9]{43}$/.test(next.hash)) return;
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
