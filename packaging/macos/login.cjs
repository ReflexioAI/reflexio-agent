// macOS owns the login item. Never register it just because the app started.
function loginItem({app, dialog}, changed) {
  const title = "Start at Login";
  function read() {
    const {openAtLogin, status} = app.getLoginItemSettings();
    return status === "requires-approval" ? status : openAtLogin;
  }
  function refresh(item) {
    try {
      const value = read();
      item.checked = value === true;
      item.enabled = value !== "requires-approval";
      item.label = item.enabled ? title : title + " — Allow in System Settings → Login Items";
      return value;
    } catch (error) {
      item.enabled = false;
      item.label = title + " — Unable to Read Setting";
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
    id:"login", label:title, type:"checkbox",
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
    // The native menu copies checkmarks before menu-will-show. Refresh on
    // mouse-down and keep the attached menu for press-and-drag selection.
    tray.on("mouse-down", () => sync(item));
    tray.setContextMenu(menu);
    return enabled => preference(item, enabled);
  }
  return {checkbox, bind};
}
module.exports = {loginItem};
