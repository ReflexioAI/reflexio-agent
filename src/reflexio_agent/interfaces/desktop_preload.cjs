const { contextBridge, ipcRenderer } = require("electron");

if (process.argv.includes("--reflexio-passkeys")) {
  contextBridge.exposeInMainWorld("reflexioCreatePasskey", options => ipcRenderer.invoke("reflexio:passkey", options));
}

if (process.argv.includes("--reflexio-login")) {
  contextBridge.exposeInMainWorld("reflexioLogin", {
    startAtLogin: enabled => ipcRenderer.invoke("reflexio:login", enabled),
    onChange: callback => { ipcRenderer.on("reflexio:login-changed", () => callback()); },
  });
}

if (process.argv.includes("--reflexio-updates")) {
  contextBridge.exposeInMainWorld("reflexioUpdates", {
    automatic: enabled => ipcRenderer.invoke("reflexio:updates", enabled),
    onChange: callback => { ipcRenderer.on("reflexio:updates-changed", () => callback()); },
  });
}

if (process.argv.includes("--reflexio-notifications")) {
  // The renderer cannot mint an automatic review by replaying a stored card.
  const requests = new Set();
  let sending = false;
  function arm(event) {
    if (!event.isTrusted) return;
    if (event.type === "click" ? !event.target.closest?.("#chat button[type=submit]")
        : event.key !== "Enter" || event.shiftKey || event.isComposing || !event.target.matches?.("#chat textarea")) return;
    sending = true;
    setTimeout(()=>{ sending = false; },0);
  }
  globalThis.addEventListener?.("click",arm,true);
  globalThis.addEventListener?.("keydown",arm,true);
  contextBridge.exposeInMainWorld("reflexioNotifications", {
    platform: process.platform === "darwin" ? "Mac" : "Linux",
    installation: () => ipcRenderer.invoke("reflexio:alert-id"),
    alertRequest: () => {
      if (!sending) return "";
      sending = false;
      const key = crypto.randomUUID().replaceAll("-","");
      requests.add(key);
      setTimeout(()=>requests.delete(key),180000).unref?.();
      return key;
    },
    review: async (item,automatic=false) => {
      if (automatic && !requests.delete(item.handoff)) return false;
      try { return await ipcRenderer.invoke("reflexio:review-alert",item,automatic); }
      catch (error) {
        const message = error.message.replace(/^Error invoking remote method 'reflexio:review-alert': (?:Error: )?/, "");
        throw Error(message, { cause: error });
      }
    },
    schedule: item => ipcRenderer.invoke("reflexio:schedule",item),
    show: (session, kind, options) => ipcRenderer.send("reflexio:notify", session, kind, options),
    onAssistance: callback => ipcRenderer.on("reflexio:open-assistance", () => callback()),
    onOpen: callback => {
      ipcRenderer.on("reflexio:open-chat", (_event, session) => callback(session));
    },
    onMinimized: callback => {
      ipcRenderer.on("reflexio:minimized", (_event, minimized) => callback(minimized));
    },
  });
}

contextBridge.exposeInMainWorld("reflexioShortcuts", {
  setLauncher: key => ipcRenderer.invoke("reflexio:dictation-shortcut", key, "launcher"),
  onLauncher: callback => { ipcRenderer.on("reflexio:launcher", () => callback()); },
  panel: (mode, height) => ipcRenderer.invoke("reflexio:launcher-panel", mode, height),
  setCompanion: key => ipcRenderer.invoke("reflexio:dictation-shortcut", key, "companion"),
  setVoiceChat: key => ipcRenderer.invoke("reflexio:dictation-shortcut", key, true),
  onVoiceChat: callback => { ipcRenderer.on("reflexio:voice-chat", () => callback()); },
  setDictation: key => ipcRenderer.invoke("reflexio:dictation-shortcut", key),
  onDictation: callback => { ipcRenderer.on("reflexio:toggle-dictation", (_, target) => callback(target)); },
});

contextBridge.exposeInMainWorld("reflexioNotes", {
  chooseFolder: () => ipcRenderer.invoke("reflexio:choose-notes-folder"),
});

contextBridge.exposeInMainWorld("reflexioRegion", () => ipcRenderer.invoke("reflexio:region"));

if (process.argv.includes("--reflexio-privacy")) {
  contextBridge.exposeInMainWorld("reflexioInsert", (action, value) => ipcRenderer.invoke("reflexio:insert", action, value));
  contextBridge.exposeInMainWorld("reflexioCompanion", {
    request: (action, ...args) => ipcRenderer.invoke("reflexio:companion", action, ...args),
    onPanelAction: callback => { ipcRenderer.on("reflexio:panel-action", (_, action) => callback(action)); },
    onHidden: callback => { ipcRenderer.on("reflexio:companion-hidden", () => callback()); },
    onScreenLock: callback => { ipcRenderer.on("reflexio:screen-lock", () => callback()); },
    onOverlay: callback => { ipcRenderer.on("reflexio:companion-overlay", (_, shown) => callback(shown)); },
    onToggle: callback => { ipcRenderer.on("reflexio:companion-toggle", () => callback()); },
  });
  contextBridge.exposeInMainWorld("reflexioPrivacy", {
    profileLocationMode: mode => ipcRenderer.invoke("reflexio:profile-location-mode", mode),
    profilePosition: mode => ipcRenderer.invoke("reflexio:profile-position", mode),
    microphone: () => ipcRenderer.invoke("reflexio:microphone-access", false),
    requestMicrophone: () => ipcRenderer.invoke("reflexio:microphone-access", true),
  });
}
