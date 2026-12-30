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
  const controls = part("[data-controls]"), phone = part("#assistancePhone");
  const enable = part("[data-enable]"), check = part("[data-check]");
  const options = part("[data-options]");
  function calendars({calendars, files}) {
    const box = part("#calendarSources"), other = part("[data-other]");
    box.replaceChildren();
    other.replaceChildren();
    for (const [provider, name] of [["google", "Google Calendar"], ["outlook", "Outlook"]]) {
      const rows = calendars.filter(row => row.provider === provider);
      if (!rows.length && provider !== "google") {
        other.append(node("small", localize(name) + " · " + localize("Not connected")));
      }
      for (const row of rows) {
        box.append(node("small", [localize(name), row.selected + " " + localize("selected"),
          row.busy && localize("Availability only"), row.stale && localize("Refresh needed")].filter(Boolean).join(" · ")));
      }
    }
    (files === 0 ? other : box).append(node("small", localize("iCalendar files") + " · " +
      (files ?? localize("Check calendar setup"))));
    const tasks = el("#tasksNav"), local = tasks && !tasks.hidden;
    if (!local) other.append(node("small", localize("Manage other calendars in Settings → Tasks on the host.")));
    if (local || remote) {
      const manage = button(local ? "Manage calendars" : "Remote desktop", () => {
        dialog.close();
        el("#chatAlerts").close();
        if (local) tasks.click();
        else remote();
      });
      manage.type = "button";
      manage.className = "text-button";
      other.append(manage);
    }
  }

  function source(name, label, choices, hint) {
    const box = part("[data-" + name + "]"), current = state.config[name];
    const row = node("label"), text = node("span", localize(label));
    row.className = "watchRow";
    const multiple = choices.length > 1;
    const control = node(multiple ? "select" : "input");
    control.name = name;
    if (multiple) {
      control.add(new Option(localize("Off"), ""));
      for (const login of choices) control.add(new Option(login, login));
      control.value = current;
    } else {
      control.type = "checkbox";
      control.className = "settings-switch";
      control.value = choices[0] || "";
      control.checked = !!current && current === control.value;
      control.hidden = !choices.length;
    }
    const info = node("small");
    info.translate = false;
    function describe() {
      const login = selected(name);
      const missing = current && !choices.includes(current) && !login;
      info.textContent = missing ? localize("Account unavailable. Continuing removes it.") :
        login ? login + " · " + localize(name === "google" ? "Primary, today and tomorrow" : "Senders and subjects, last 2 days") :
        !choices.length ? localize(hint) : "";
      info.hidden = !info.textContent;
    }
    text.append(info);
    row.append(text, control);
    box.replaceChildren(row);
    box.hidden = !current && !choices.length && !hint;
    control.onchange = () => { describe(); updateChoice(); };
    describe();
  }
  function selected(name) {
    const control = field(name);
    return control.type === "checkbox" && !control.checked ? "" : control.value;
  }
  function edit() {
    const {mail, status, google, calendars:linked, files} = state.sources;
    const connected = field("calendar"), empty = !linked.length && files === 0;
    source("google", "Google Calendar", google, linked.some(row => row.provider === "google") ? "" :
      status === "delegated" ? "Sign in with a passkey." : "Connect on the host in Settings → Tasks.");
    source("account", "Gmail", mail, {
      multiple:"Use one Gmail login on the host.",
      unavailable:"Check the host’s gog sign-in.",
      missing:"Sign in with gog on the host.",
      demo:"Gmail is unavailable in demo mode.",
      delegated:"Choose Gmail on the host or sign in with your passkey.",
    }[status]);
    for (const [name, value] of Object.entries(state.config)) {
      if (name !== "google" && name !== "account") field(name)[typeof value === "boolean" ? "checked" : "value"] = value;
    }
    calendars(state.sources);
    if (empty && !state.revision) connected.checked = false;
    part("[data-connected]").hidden = empty && !connected.checked;
    part("[data-zone]").textContent = state.zone || localize("host time");
    part("[data-quiet]").hidden = !state.quiet;
    part("[data-hours]").textContent = state.quiet;
    options.open = false;
    const cancel = part("[data-cancel]");
    cancel.hidden = state.mode === "off";
    if (!stop.hidden) cancel.after(stop);
    setup.hidden = false;
    updateChoice();
  }
  function updateChoice() {
    const account = selected("account");
    part("[data-mail]").hidden = !account;
    const allow = selected("google") || (account && !state.accounts.includes(account));
    part("[data-consent]").hidden = !allow;
    const live = state.mode === "live";
    part("[type=submit]").textContent = localize(allow ?
      (live ? "Pause, allow and preview" : "Allow and preview") : (live ? "Pause and preview" : "Preview"));
  }
  setup.onsubmit = event => {
    event.preventDefault();
    const changes = {};
    for (const [name, value] of Object.entries(state.config)) {
      changes[name] = typeof value === "boolean" ? field(name).checked : selected(name).trim();
    }
    void request(part("[data-consent]").hidden ? "preview" : "allow", {changes});
  };
  function delivery(enabled) {
    phone.hidden = !phone.dataset.native || typeof enabled !== "boolean";
    phone.disabled = !enabled && !state.pushConfigured;
    phone.querySelector("span").textContent = localize(enabled ? "On" : state.pushConfigured ? "Off" : "Host setup needed");
  }
  phone.addEventListener("push-status", () => {
    if (state) {
      state.phoneEnabled = phone.dataset.enabled === "true";
      delivery(state.phoneEnabled);
    }
  });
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
    controls.hidden = false;
    enable.hidden = live || !!state.errors.length || !state.enabled;
    check.hidden = !enable.hidden;
    check.classList.toggle("primary", state.enabled || !!state.errors.length);
    review.replaceChildren();
    for (const error of state.errors) review.append(node("p", localize(error)));
    if (!state.enabled) review.append(node("p", localize("Checks paused. Turn on notifications and reminders to resume.")));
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
    const target = state.hasPhones == null ? "Checks on Desktop" : state.hasPhones ? "Desktop + iPhone" : "Desktop";
    review.append(node("small", localize(live ? target : "Keep Reflexio Desktop open for checks.") +
      (live && state.zone ? " · " + state.zone : "")));
    review.hidden = false;
  }
  let saving;
  async function send(action, args) {
    const body = {action, grant:state?.grant, revision:state?.revision, ...args};
    const prior = saving;
    const response = post("/assistance", body);
    if (["allow", "preview", "enable", "correct", "forget"].includes(action)) saving = response;
    try {
      return await response;
    } catch (error) {
      // Stop immediately if the write is still pending. If it won the race,
      // only its exact receipt can authorize stopping the newer revision.
      if (action !== "stop" || !prior || error.status !== 400) throw error;
      const receipt = await prior;
      if (body.grant !== receipt.grant || receipt.revision === body.revision) throw error;
      return post("/assistance", {...body, revision:receipt.revision});
    } finally {
      if (saving === response) saving = null;
    }
  }
  async function request(action, args = {}) {
    const version = ++generation;
    if (!["review","read","sources"].includes(action)) intent++;
    const expired = () => !dialog.open || version !== generation;
    retry.hidden = review.hidden = setup.hidden = true;
    controls.append(stop);
    controls.hidden = stop.hidden || ["read", "stop"].includes(action);
    enable.hidden = check.hidden = part("[data-edit]").hidden = true;
    status.textContent = localize("Checking…");
    try {
      const data = await send(action, args);
      if (expired()) return;
      state = data;
      delivery(state.phoneEnabled);
      mode.textContent = localize({live:state.enabled ? "Enabled" : "Paused", preview:"Preview", off:"Off"}[state.mode]);
      stop.hidden = state.mode === "off";
      dialog.scrollTop = 0;
      status.textContent = "";
      if (state.mode === "off") link.hidden = true;
      controls.hidden = true;
      part("[data-edit]").hidden = false;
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
      controls.hidden = stop.hidden;
      part("[data-edit]").hidden = true;
      if (error.status === 403) {
        controls.hidden = stop.hidden = true;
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
  enable.onclick = () => request("enable");
  check.onclick = () => request("review");
  part("[data-edit]").onclick = () => request("sources");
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
      if (data.phone) void post("/assistance", {action:"push", id:data.phone}).catch(() => {});
    } catch {
      link.textContent = localize("Check proactive assistance");
      link.hidden = previous !== intent;
    } finally { pending = false; }
  }
  return {poll, open};
};
