const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("reflexioNotifications", {
  show: (session, kind) => ipcRenderer.send("reflexio:notify", session, kind),
  onOpen: callback => {
    ipcRenderer.on("reflexio:open-chat", (_event, session) => callback(session));
  },
  onMinimized: callback => {
    ipcRenderer.on("reflexio:minimized", (_event, minimized) => callback(minimized));
  },
});
