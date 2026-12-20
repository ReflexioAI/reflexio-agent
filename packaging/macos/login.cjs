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
      item.enabled = true;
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
  return {checkbox, preference, sync};
}
module.exports = {loginItem};
