// Chat owns this dialog even when Settings and Tasks have been removed.
window.setupAssistance = function ({post, el, node, localize, desktop, remote}) {
  const dialog = el("#assistance"), link = el("#assistanceLink");
  const part = selector => dialog.querySelector(selector);
  const setup = part("[data-setup]"), review = part("[data-review]");
  const mode = part("[data-mode]"), status = part("[role=status]");
  const stop = part("[data-stop]"), retry = part("[data-retry]");
  const field = name => setup.elements.namedItem(name);
  const labels = {alert:"Alert now", brief:"Personal brief", quiet:"Quiet", ignore:"Ignore"};
  let state, generation = 0, pending = false, next = 0, intent = 0;

  function button(label, click, primary = false) {
    const control = node("button", localize(label));
    if (primary) control.className = "primary";
    control.onclick = click;
    return control;
  }
  function calendars({calendars, files, google}) {
    const box = part("#calendarSources");
    box.replaceChildren();
    for (const [provider, name] of [["google", "Google Calendar"], ["outlook", "Outlook"]]) {
      const rows = calendars.filter(row => row.provider === provider);
      if (!rows.length) box.append(node("small", localize(name) + " · " +
        localize(provider === "google" && google ? "Ready to connect" : "Not connected")));
      for (const row of rows) {
        box.append(node("small", [localize(name), row.selected + " " + localize("selected"),
          row.busy && localize("Availability only"), row.stale && localize("Refresh needed")].filter(Boolean).join(" · ")));
      }
    }
    box.append(node("small", localize("iCalendar files") + " · " + (files ?? localize("Check calendar setup"))));
    const tasks = el("#tasksNav");
    const local = tasks && !tasks.hidden;
    const info = node("details");
    if (!local) {
      info.append(node("summary", localize("Calendar setup")),
        node("small", localize("On the host, open Settings → Tasks → Connected calendars. Choose Read only for event titles.")));
      box.append(info);
    }
    if (local || remote) {
      const manage = button(local ? "Manage calendars" : "Remote desktop", () => {
        dialog.close();
        el("#chatAlerts").close();
        if (local) tasks.click();
        else remote();
      });
      manage.type = "button";
      manage.className = "text-button";
      (local ? box : info).append(manage);
    }
  }
  function edit() {
    review.hidden = true;
    setup.hidden = false;
    calendars(state.sources);
    const {mail, status} = state.sources;
    const account = field("account");
    account.length = 1;
    for (const name of mail) account.add(new Option(name, name));
    for (const [name, value] of Object.entries(state.config)) {
      field(name)[typeof value === "boolean" ? "checked" : "value"] = value;
    }
    const empty = !state.sources.calendars.length && state.sources.files === 0;
    const calendar = field("calendar");
    if (empty && !state.revision) calendar.checked = false;
    calendar.hidden = empty && !calendar.checked;
    const missing = state.config.account && !account.value;
    account.hidden = !mail.length;
    const hint = part("[data-mail-hint]");
    hint.hidden = !!mail.length && !missing;
    hint.textContent = localize(missing ? "Previous Gmail account unavailable. Continuing removes it." : {
      multiple:"Use one Gmail-enabled account in gog on the host.",
      unavailable:"Check the gog sign-in on the host, then reopen setup.",
      missing:"Connect Gmail with gog on the host, then reopen setup.",
      demo:"Gmail is unavailable in demo mode.",
      delegated:"Choose Gmail on the host or sign in with your passkey.",
    }[status] || "");
    part("[data-cancel]").hidden = state.mode === "off";
    updateChoice();
  }
  function updateChoice() {
    const account = field("account").value;
    part("[data-mail]").hidden = !account;
    const allow = account && !state.accounts.includes(account);
    part("[data-consent]").hidden = !allow;
    const live = state.mode === "live";
    part("[type=submit]").textContent = localize(allow ?
      (live ? "Pause, allow and preview" : "Allow and preview") : (live ? "Pause and preview" : "Preview"));
  }
  field("account").onchange = updateChoice;
  setup.onsubmit = event => {
    event.preventDefault();
    const changes = {};
    for (const [name, value] of Object.entries(state.config)) {
      changes[name] = typeof value === "boolean" ? field(name).checked : field(name).value.trim();
    }
    void request(part("[data-consent]").hidden ? "preview" : "allow", {changes});
  };
  function card(item) {
    const row = node("section"), title = node("strong", item.title);
    title.translate = false;
    const reason = node("small", [item.source, item.reason, item.correction, item.hidden,
      item.attempted && localize("Notification attempted")].filter(Boolean).join(" · "));
    reason.translate = false;
    row.append(title, reason);
    if (item.step && !item.hidden) row.append(node("p", localize(item.step)));
    const actions = node("details");
    actions.append(node("summary", localize("Adjust")));
    const correct = (kind, similar = false) => request("correct", {id:item.id, kind, similar, scope:item.scope});
    if (!item.hidden) {
      const choice = node("select");
      choice.setAttribute("aria-label", localize("Delivery"));
      for (const [kind, label] of Object.entries(labels)) choice.add(new Option(localize(label), kind));
      choice.value = item.level;
      const scope = node("label"), similar = node("input");
      similar.type = "checkbox";
      scope.append(similar, localize("Also apply to") + " " + item.scope);
      actions.append(choice, scope, button("Apply", () => correct(choice.value, similar.checked)),
        button("Snooze 1 hour", () => correct("snooze")), button("Dismiss", () => correct("dismiss")));
    }
    if (item.hidden || item.correction === "Just this item") actions.append(button("Undo", () => correct("reset")));
    row.append(actions);
    return row;
  }
  function render() {
    const live = state.mode === "live";
    const bar = node("div");
    bar.className = "watchBar";
    if (!live && !state.errors.length) bar.append(button("Enable assistance", () => request("enable"), true));
    bar.append(button("Check now", () => request("review"), live), button("Edit", () => request("sources")));
    const note = state.enabled ? localize("Keep Reflexio Desktop open for checks about once a minute.") :
      localize("Checks paused. Turn on notifications and reminders to resume.");
    review.replaceChildren(bar, node("p", note));
    for (const error of state.errors) review.append(node("p", localize(error)));
    if (state.quiet) review.append(node("small", localize("Quiet hours") + " · " + state.quiet + " · " +
      localize(state.config.interrupt ? "Urgent alerts allowed" : "Alerts wait until quiet hours end")));
    if (state.brief_time !== state.config.brief) review.append(node("small",
      localize("Brief moved to the end of quiet hours") + " · " + state.brief_time));
    const rules = node("details");
    rules.append(node("summary", localize("Saved rules")));
    for (const [scope, level] of Object.entries(state.rules)) {
      const row = node("div", scope + " · " + localize(labels[level]) + " ");
      row.append(button("Remove", () => request("forget", {id:scope})));
      rules.append(row);
    }
    if (rules.childElementCount > 1) review.append(rules);
    const hidden = node("details");
    let count = 0;
    for (const [kind, label] of Object.entries(labels)) {
      const group = state.items.filter(i => i.level === kind && !i.hidden && kind !== "ignore");
      if (!group.length) continue;
      count += group.length;
      review.append(node("h3", localize(label) + (kind === "brief" ? " · " + state.brief_time : "")));
      for (const item of group) review.append(card(item));
    }
    if (!count && !state.errors.length) review.append(node("p", localize("Nothing needs your attention right now.")));
    if (count < state.items.length) {
      hidden.append(node("summary", localize("Ignored, snoozed or dismissed") + " · " + (state.items.length - count)));
      hidden.ontoggle = () => {
        if (hidden.open && hidden.childElementCount === 1) {
          for (const item of state.items) if (item.hidden || item.level === "ignore") hidden.append(card(item));
        }
      };
      review.append(hidden);
    }
    review.hidden = false;
  }
  async function request(action, args = {}) {
    const version = ++generation;
    if (!["review","read","sources"].includes(action)) intent++;
    const expired = () => !dialog.open || version !== generation;
    retry.hidden = review.hidden = setup.hidden = true;
    status.textContent = localize("Checking…");
    try {
      const data = await post("/assistance", {action, grant:state?.grant, revision:state?.revision, ...args});
      if (expired()) return;
      state = data;
      part("[data-delivery]").hidden = !state.zone;
      if (state.zone) part("[data-delivery]").textContent =
        localize("Checks and alerts run in Reflexio Desktop") + " · " + state.zone;
      mode.textContent = localize({live:"Enabled", preview:"Preview · Alerts off", off:"Off"}[state.mode]);
      stop.hidden = state.mode === "off";
      status.textContent = "";
      if (state.mode === "off") link.hidden = true;
      if (state.sources) edit();
      else if (state.mode === "off") void request("sources");
      else if (state.items) render();
      else {
        if (action === "enable") void poll(true, true);
        void request("review");
      }
    } catch (error) {
      if (expired()) return;
      status.textContent = error.message;
      retry.hidden = false;
      if (error.status === 403) {
        stop.hidden = true;
        mode.textContent = "";
        review.replaceChildren();
        state = null;
      } else if (action === "preview" || action === "allow") setup.hidden = false;
    }
  }
  function open() {
    if (!dialog.open) {
      state = null;
      mode.textContent = "";
      stop.hidden = true;
      dialog.showModal();
    }
    void request("read");
  }
  retry.onclick = part("[data-cancel]").onclick = open;
  stop.onclick = () => request("stop");
  for (const entry of [el("#chatAssistance"), el("#settingsAssistance"), link]) {
    if (!entry) continue;
    entry.onclick = open;
    entry.hidden = entry === link || !desktop;
  }
  dialog.onclose = () => {
    if (dialog.open) return;
    generation++;
    review.replaceChildren();
  };
  desktop?.onAssistance?.(open);

  async function poll(watching, force = false) {
    if (!desktop || !watching) {
      link.hidden = true;
      return;
    }
    if (pending || (!force && Date.now() < next)) return;
    const previous = intent;
    pending = true;
    next = Date.now() + 55000;
    try {
      let data = await post("/assistance", {action:"poll"});
      if (!data.alerts || previous !== intent) return;
      if (data.id) {
        const id = data.id;
        data = await post("/assistance", {action:"confirm", id});
        if (!data.alerts) return;
        if (previous !== intent) {
          if (data.accepted) await post("/assistance", {action:"release", id});
          return;
        }
      }
      link.hidden = !data.count && !data.incomplete;
      link.textContent = localize("Proactive assistance") + " · " +
        (data.incomplete ? localize("Check sources") : data.count);
      for (const alert of data.alerts) desktop.show("", alert.kind, {preview:alert.body, sound:data.sound});
    } catch {
      link.textContent = localize("Check proactive assistance");
      link.hidden = previous !== intent;
    } finally { pending = false; }
  }
  return {poll, open};
};
