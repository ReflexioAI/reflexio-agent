const { app, BrowserWindow, dialog } = require("electron");
const icon = require("node:path").join(__dirname, "assets", "app-icon.png");
app.setName("reflexio agent");

app.whenReady().then(async () => {
  // The Python launcher owns the server and passes its private URL via stdin.
  process.stdin.setEncoding("utf8");
  let url = "";
  for await (const chunk of process.stdin) url += chunk;
  if (!/^http:\/\/127\.0\.0\.1:\d+\/#[-_A-Za-z0-9]+$/.test(url)) {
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
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (event) => event.preventDefault());
  win.once("ready-to-show", () => win.show());
  try {
    await win.loadURL(url);
  } catch {
    dialog.showErrorBox("reflexio agent", "Could not open the local conversation window.");
    app.exit(1);
  }
});
app.on("window-all-closed", () => app.quit());
