// macOS owns the login item. Never register it just because the app started.
function loginItem({app, dialog}, changed) {
  function read() {
    const {openAtLogin, status} = app.getLoginItemSettings();
    return status === "requires-approval" ? status : openAtLogin;
  }
  function refresh(item) {
    try {
      const value = read();
      item.checked = value === true;
      item.enabled = value !== "requires-approval";
      return value;
    } catch (error) {
      item.enabled = false;
      throw error;
    }
  }
  function sync(item) {
    try { refresh(item); } catch { /* Retry when the menu reopens. */ }
  }
  function preference(item, enabled) {
    if (enabled === undefined) return refresh(item);
    try {
      app.setLoginItemSettings({openAtLogin:enabled});
    } catch (error) {
      sync(item);
      throw error;
    }
    return refresh(item);
  }
  const checkbox = {
    id:"login", label:"Start at Login", type:"checkbox",
    click(item) {
      const desired = item.checked;
      try {
        const actual = preference(item, desired);
        if (actual !== desired) throw Error();
      } catch {
        dialog.showErrorBox("Check Login Items", "Open System Settings → General → Login Items and check Reflexio Agent.");
      }
      changed();
    },
  };
  sync(checkbox);
  function bind(tray, menu) {
    const item = menu.getMenuItemById("login");
    // Electron copies the model into the native menu before menu-will-show.
    // Refresh before opening, including secondary clicks and VoiceOver.
    const show = () => {
      sync(item);
      tray.popUpContextMenu(menu);
    };
    tray.setIgnoreDoubleClickEvents(true);
    tray.on("click", show);
    tray.on("right-click", show);
    return enabled => preference(item, enabled);
  }
  return {checkbox, bind};
}
module.exports = {loginItem};
