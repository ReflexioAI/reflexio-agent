// One retry clock per page. Callers supply a read or silent session renewal,
// never a message, approval, passkey prompt or remote input.
window.connectionRecovery = function ({probe, changed, restored, local = false, detached = () => false}) {
  let since, timer, attempt = 0, running = false, minimized = false;
  const waiting = () => !local && !navigator.onLine;
  const paused = () => waiting() || ((document.hidden || minimized) && !detached());
  function schedule() {
    clearTimeout(timer);
    if (since === undefined) return;
    changed(waiting() ? "Waiting for a connection" : "Reconnecting…");
    if (paused() || running) return;
    const age = Date.now() - since;
    const seconds = age >= 1800000 ? 300 : age >= 300000 ? 120 : Math.min(30, 2 ** attempt);
    timer = setTimeout(retry, seconds * (900 + Math.random() * 200));
  }
  function lost() {
    if (since !== undefined) return;
    since = Date.now();
    schedule();
  }
  async function retry() {
    clearTimeout(timer);
    if (since === undefined || running || paused()) return;
    running = true;
    attempt++;
    let recovered = false;
    try { recovered = await probe(); }
    catch { /* Transport is still unavailable. */ }
    running = false;
    if (!recovered || paused()) return schedule();
    since = undefined;
    attempt = 0;
    changed("");
    restored();
  }
  function wake() {
    if (paused()) schedule();
    else void retry();
  }
  window.addEventListener("offline", () => {
    if (local) return;
    lost();
    schedule();
  });
  window.addEventListener("online", wake);
  window.addEventListener("reflexio-network", wake);
  navigator.connection?.addEventListener("change", wake);
  document.addEventListener("visibilitychange", wake);
  return {
    lost, retry, wake,
    get offline() { return since !== undefined; },
    minimize(value) { minimized = value; wake(); },
  };
};
