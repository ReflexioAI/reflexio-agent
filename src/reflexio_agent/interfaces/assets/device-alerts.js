/* global showMessagePopup */
// An installation key scopes receipts to one app at one server. It never grants
// workspace access. The authenticated connection is checked on every operation.
window.setupDeviceAlerts = function ({post, node, el, desktop}) {
  const dialog = el("#deviceAlerts"), list = el("#deviceAlertList"), badge = el("#pendingAlerts");
  const phone = () => document.documentElement.dataset.alertInstall;
  const receipts = new Map(), timers = new Map();
  const storage = desktop?.schedule ? localStorage : sessionStorage;
  const receiptKey = "pendingAlertReceipts";
  // A reload can interrupt a successful native confirmation. Persist just
  // the receipt, never the title or device credential. iOS owns its own queue.
  if (storage[receiptKey]) {
    try {
      for (const entry of JSON.parse(storage[receiptKey])) receipts.set(entry.item.id,entry);
    } catch { storage.removeItem(receiptKey); }
  }
  function saveReceipts() {
    if (phone()) return;
    if (receipts.size) storage[receiptKey] = JSON.stringify([...receipts.values()]);
    else storage.removeItem(receiptKey);
  }
  let state, loading, version = 0, editing, previous = "";
  const activity = () => { active = Date.now(); };
  let active = Date.now();
  document.addEventListener("pointerdown", activity, true);
  document.addEventListener("keydown", activity, true);
  let installation;
  async function header() {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (phone()) return "iPhone " + zone + " " + phone();
    // Older phone shells use the original review sheet.
    if (document.documentElement.hasAttribute("data-phone-alerts")) return "";
    if (desktop?.installation && location.hostname === "127.0.0.1") {
      installation ||= await desktop.installation();
      if (installation) return [desktop.platform, zone, installation].join(" ");
    }
    if (!storage.alertInstallation) {
      storage.alertInstallation = Array.from(crypto.getRandomValues(new Uint8Array(32)), b => b.toString(16).padStart(2,"0")).join("");
    }
    return [desktop?.platform || "Browser", zone, storage.alertInstallation].join(" ");
  }

  function apply(result, ticket) {
    // A poll consumes its notices even if a newer action supersedes its snapshot.
    if (ticket !== version && state?.me !== result.me) return;
    for (const kind of result.signals || []) {
      if (desktop) desktop.show("",kind);
      else {
        // Background updates must never steal focus from a confirmation or chat.
        el("#deviceUpdate")?.remove();
        const notice = node("div",localize({
          finished:"Task finished", attention:"A task needs your attention", brief:"Morning brief",
          check:"Check-in", reminder:"Reminder", stopped:"Task stopped",
        }[kind] || "Reflexio Agent update"));
        notice.id = "deviceUpdate";
        notice.setAttribute("role","status");
        notice.popover = "manual";
        document.body.append(notice);
        notice.showPopover();
        setTimeout(() => notice.remove(),6000);
      }
    }
    if (ticket !== version) return;
    state = result;
    el("#alertFeedback").textContent = "";
    if (result.devices[result.me]?.kind === "Browser") {
      for (const item of result.alerts) {
        if (item.target === result.me && item.confirmed && item.confirmed.time * 1000 > Date.now() && !timers.has(item.id))
          scheduleTab({...item,...item.confirmed,action:"set"});
      }
    }
    const signature = JSON.stringify([result.me,result.devices,result.alerts],(key,value) =>
      key === "sound" ? undefined : value);
    if (signature === previous) return;
    previous = signature;
    const pending = result.alerts.filter(a => a.target === result.me && a.action && a.status !== "Request expired");
    badge.hidden = !pending.length;
    badge.textContent = localize("Review alerts") + " · " + pending.length;
    if (dialog.open && !editing) drawList();
    document.querySelectorAll("[data-alert-id]").forEach(card => draw(card,card.dataset.alertId));
  }

  async function request(action, item, fields = {}) {
    const ticket = ++version;
    const result = await post("/device-alerts", {action, id:item?.id, revision:item?.revision, ...fields});
    apply(result,ticket);
    return result;
  }

  // A lost response must never cause a second local schedule.
  async function acknowledge(action, item) {
    receipts.set(item.id, {action,item:{id:item.id,revision:item.revision}});
    saveReceipts();
    try {
      await request(action,item);
      receipts.delete(item.id);
    } catch (error) {
      if (error.status === 409) receipts.delete(item.id);
      throw error;
    } finally { saveReceipts(); }
  }

  async function sync() {
    if (!await header() || loading) return loading;
    loading = (async () => {
      for (const {action,item} of receipts.values()) await acknowledge(action,item);
      const age = Math.max(0,Date.now()-active);
      await request("sync",null,{active: !document.hidden && document.hasFocus() && age < 90000,age});
    })().catch(error => {
      if (error.status === 401 || error.status === 403) {
        apply({alerts:[],devices:{}},++version);
        list.replaceChildren();
        dialog.close();
      }
      el("#alertFeedback").textContent = localize("Waiting for a connection");
    }).finally(() => { loading = null; });
    return loading;
  }

  function scheduleTab(item) {
    clearTimeout(timers.get(item.id));
    timers.delete(item.id);
    if (item.action === "cancel") return;
    const ring = () => {
      const delay = item.time*1000 - Date.now();
      if (delay > 0) return timers.set(item.id, setTimeout(ring,Math.min(delay,2147483647)));
      timers.delete(item.id);
      void showMessagePopup(item.title);
    };
    ring();
  }

  async function confirm(item) {
    if (desktop?.review && !await desktop.review(item)) return;
    const result = await request("begin",item);
    const current = result.alerts.find(a => a.id === item.id);
    if (!current || current.revision !== item.revision || current.target !== result.me) throw Error("Alert changed. Try again.");
    let saved;
    try {
      if (desktop?.schedule) {
        saved = await desktop.schedule(current);
        if (!saved) throw Error("Review expired. Try again.");
      }
      else {
        saved = current.action !== "cancel" || await showMessagePopup(current.title,localize("Cancel reminder"));
        if (saved) scheduleTab(current);
      }
    } finally {
      if (!saved) await request("release",item);
    }
    if (saved) await acknowledge("confirm",item);
  }

  function control(box, label, action, primary = false) {
    const button = node("button",localize(label));
    button.type = "button";
    button.classList.toggle("primary",primary);
    box.append(button);
    if (action) button.onclick = async () => {
      button.disabled = true;
      try { await action(); }
      catch (error) {
        if (dialog.open) el("#alertFeedback").textContent = localize(error.message);
        else {
          box.querySelector("[role=status]")?.remove();
          const message = node("small",localize(error.message));
          message.setAttribute("role","status");
          box.append(message);
        }
      } finally { button.disabled = false; }
    };
    return button;
  }

  function edit(item) {
    editing = item.id;
    const label = node("input"), when = node("input"), choices = node("select");
    label.setAttribute("aria-label",localize("Label"));
    label.value = item.title;
    label.maxLength = 120;
    when.type = "datetime-local";
    when.setAttribute("aria-label",localize("When"));
    when.value = item.at;
    list.replaceChildren(label,when);
    const kind = node("select");
    if (!item.confirmed) {
      kind.setAttribute("aria-label",localize("Alert type"));
      kind.add(new Option(localize("Reminder"),"reminder"));
      kind.add(new Option(localize("Alarm"),"alarm"));
      kind.value = item.kind;
      choices.setAttribute("aria-label",localize("Device"));
      for (const [key,d] of Object.entries(state.devices)) {
        choices.add(new Option(d.label+" · "+d.zone,key));
      }
      choices.value = item.target;
      const update = () => {
        const browser = state.devices[choices.value]?.kind === "Browser";
        kind.options[1].disabled = browser;
        if (browser) kind.value = "reminder";
      };
      choices.onchange = update;
      update();
      list.append(choices,kind);
    } else list.append(node("small",item.label+" · "+item.zone));
    control(list,"Request change",async () => {
      await request("edit",item,{message:label.value,at:when.value,
        ...(!item.confirmed && {target:choices.value,kind:kind.value})});
      editing = null;
      drawList();
    },true);
    control(list,"Back",() => { editing = null; drawList(); });
  }

  function draw(card, id, detail=false) {
    const item = state?.alerts.find(a=>a.id===id);
    card.replaceChildren();
    if (!item) {
      if (state) card.append(node("small",localize("Alert unavailable on this device")));
      else control(card,"Refresh alerts",sync);
      return;
    }
    const ours = item.target === state.me, pending = !!item.action;
    const alarm = item.kind==="alarm", cancel = item.action==="cancel";
    const kind = localize(alarm ? "Alarm" : "Reminder");
    const format = time => new Date(time*1000).toLocaleString(undefined,{
      timeZone:item.zone, weekday:"short", month:"short", day:"numeric", year:"numeric",
      hour:"numeric",minute:"2-digit",timeZoneName:"short",
    });
    const destination = ours ? localize("This device") : item.label;
    card.append(node("strong",kind+" · "+item.title),
      node("span",format(item.time)),
      node("small",destination+" · "+localize(item.status)));
    if (pending && item.confirmed) {
      card.append(node("small",localize("Last confirmed")+" · "+format(item.confirmed.time)));
    }
    if (pending && ours && !receipts.has(id) && item.status !== "Request expired") {
      const device = state.devices[state.me]?.kind;
      if (device!=="iPhone" && !cancel) card.append(node("small",localize(device==="Browser"
        ? "Keep this tab open. This reminder appears in the tab."
        : "Keep the app running and this computer awake.")));
      const title = cancel ? "Confirm cancellation" : (alarm?"Set alarm":"Set reminder");
      if (device==="iPhone") {
        const button = control(card,cancel ? title : (alarm?"Review alarm":"Review reminder"),null,true);
        button.dataset.phoneAlert = JSON.stringify({id,kind:item.kind,title:item.title,at:item.at,
          revision:item.revision,action:item.action,time:String(item.time)});
      } else control(card,title,() => confirm(item),true);
      if (detail && !item.awaitingSync && (item.confirmed || !item.ownRequest)) control(card,"Decline",() => request("decline",item));
    }
    if (["Cancelled","Declined","Scheduled time passed"].includes(item.status)) return;
    if (!detail) control(card,"Manage",() => show(id));
    else {
      if (!item.awaitingSync) control(card,"Edit",() => edit(item));
      const installed = item.confirmed || item.awaitingSync;
      if (!cancel && (installed || !ours || item.ownRequest || item.status==="Request expired"))
        control(card,installed ? "Request cancellation" : "Withdraw",() => request("cancel",item));
    }
  }

  function drawList(first) {
    list.replaceChildren();
    for (const item of [...state.alerts].reverse()) {
      const card = node("section");
      card.className = "device-alert";
      draw(card,item.id,true);
      if (item.id===first) list.prepend(card);
      else list.append(card);
    }
    if (!list.childElementCount) list.append(node("p",localize("No device alerts")));
  }
  async function show(id) {
    editing = null;
    el("#alertFeedback").textContent="";
    if (el("#hostDetails").matches(":popover-open")) el("#hostDetails").hidePopover();
    if (!dialog.open) dialog.showModal();
    await sync();
    if (state) drawList(id);
  }
  badge.onclick = el("#showDeviceAlerts").onclick = () => show();
  dialog.onclose = () => { editing = null; };
  const refresh = () => { if (!document.hidden) void sync(); };
  document.addEventListener("visibilitychange",refresh);
  document.addEventListener("interface-language-change",() => { previous = ""; refresh(); });
  window.addEventListener("online",refresh);
  window.addEventListener("focus",() => { activity(); refresh(); });
  window.addEventListener("blur",() => { if (phone() || desktop?.schedule) void sync(); });
  setInterval(() => { if (dialog.open || state?.alerts.length) refresh(); },6000);

  // The native sheet calls this immediately before the OS action and on completion.
  window.phoneAlertDecision = async (action,id,revision) => {
    if (action==="begin") await request(action,{id,revision});
    else {
      // Retry offline removals in this WebView, just like confirmations. Keep
      // the native receipt across restarts until the installed revision matches.
      try { await acknowledge(action,{id,revision}); }
      catch (error) { if (action==="removed" || error.status !== 409) throw error; }
    }
    return true;
  };
  return {header,sync,append(parent,rows) {
    for (const item of rows) {
      const card = node("section");
      card.className = "device-alert";
      card.dataset.alertId = item.id;
      parent.append(card);
      draw(card,item.id);
    }
    if (!state || rows.some(item=>!state.alerts.some(a=>a.id===item.id))) void sync();
  }};
};
