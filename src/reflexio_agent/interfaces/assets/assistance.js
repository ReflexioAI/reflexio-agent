// Chat owns this dialog even when Settings and Tasks have been removed.
window.setupAssistance = function ({post, el, node, localize, desktop, remote}) {
  const dialog = el("#assistance"), link = el("#assistanceLink");
  const part = selector => dialog.querySelector(selector);
  const setup = part("[data-setup]"), review = part("[data-review]");
  const mode = part("[data-mode]"), status = part("[role=status]");
  const stop = part("[data-stop]"), retry = part("[data-retry]");
  const field = name => setup.elements.namedItem(name);
  const labels = {alert:"Urgent alert", brief:"Daily brief", quiet:"Review only", ignore:"Ignore"};
  let state, generation = 0, pending = false, next = 0, intent = 0;

  function button(label, click) {
    const control = node("button", localize(label));
    control.onclick = click;
    return control;
  }
  const phone = part("#assistancePhone"), submit = part("[type=submit]");
  const cancel = part("[data-cancel]"), editButton = part("[data-edit]");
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
    field("local_match").closest("label").hidden = status === "delegated";
    field("follow").checked = !!state.config.reference;
    calendars(state.sources);
    if (empty && !state.revision) connected.checked = false;
    part("[data-connected]").hidden = empty && !connected.checked;
    part("[data-zone]").textContent = "· " + (state.zone || localize("host time"));
    part("[data-quiet]").hidden = !state.quiet;
    part("[data-hours]").textContent = state.quiet;
    options.open = false;
    cancel.hidden = stop.hidden = state.mode === "off";
    setup.hidden = submit.hidden = false;
    updateChoice();
  }
  function updateChoice() {
    const account = selected("account"), google = selected("google");
    part("[data-mail]").hidden = !account;
    part("[data-follow]").hidden = !google || !account;
    const details = part("[data-details]");
    details.disabled = details.hidden = !google || !account || !field("follow").checked;
    const allow = google || (account && !state.accounts.includes(account));
    part("[data-consent]").hidden = !allow;
    const live = state.mode === "live";
    submit.disabled = !account && !google && !field("tasks").checked && !field("calendar").checked;
    part("[data-empty]").hidden = !submit.disabled;
    submit.textContent = localize(allow ?
      (live ? "Pause, allow and preview" : "Allow and preview") : (live ? "Pause and preview" : "Preview"));
  }
  field("follow").onchange = field("calendar").onchange = field("tasks").onchange = updateChoice;
  setup.onsubmit = event => {
    event.preventDefault();
    const changes = {};
    for (const [name, value] of Object.entries(state.config)) {
      changes[name] = typeof value === "boolean" ? field(name).checked : selected(name).trim();
    }
    if (!changes.account) changes.local_match = false;
    if (part("[data-details]").disabled) Object.assign(changes, {reference:"", sender:"", note:""});
    void request(part("[data-consent]").hidden ? "preview" : "allow", {changes});
  };
  const persist = part("[data-persist]"), remember = persist.querySelector("input");
  remember.onchange = async () => {
    const before = state;
    remember.disabled = true;
    try {
      const result = await post("/assistance-push", {remember:remember.checked, registration:before.registration});
      if (state === before) state.remembered = result.remembered;
    } catch {
      if (state === before) status.textContent = localize("Refresh to check iPhone delivery.");
    } finally {
      if (state === before) remember.checked = !!state.remembered;
      remember.disabled = false;
    }
  };
  function delivery(enabled) {
    phone.hidden = !phone.dataset.native || typeof enabled !== "boolean";
    phone.disabled = !enabled && !state.pushConfigured;
    persist.hidden = phone.hidden || !enabled || !state.registration;
    remember.checked = !!state.remembered;
    phone.querySelector("span").textContent = localize(!state.pushConfigured ? "Host setup needed" : enabled ? "On" : "Off");
  }
  let phoneRequest = 0;
  phone.addEventListener("push-status", async () => {
    const requestId = ++phoneRequest;
    if (!state) return;
    const before = state;
    state.phoneEnabled = phone.dataset.enabled === "true";
    state.registration = "";
    delivery(state.phoneEnabled);
    try {
      const result = await post("/assistance-push", {});
      if (state === before && requestId === phoneRequest) {
        state.pushConfigured = result.configured;
        state.phoneEnabled = result.enabled;
        state.registration = result.registration;
        state.remembered = result.remembered;
        delivery(result.enabled);
      }
    } catch {
      if (state === before && requestId === phoneRequest) {
        status.textContent = localize("Refresh to check iPhone delivery.");
      }
    }
  });
  function card(item) {
    const row = node("details"), summary = node("summary"), title = node("strong", item.title);
    row.className = "watchItem";
    row.setAttribute("name", "assistance-item");
    title.translate = false;
    const reason = node("small", [item.source, item.reason, item.correction, item.hidden,
      item.attempted && localize("Notification attempted")].filter(Boolean).join(" · "));
    reason.translate = false;
    summary.append(title, reason);
    row.append(summary);
    const correct = (kind, similar = false) => request("correct", {id:item.id, kind, similar, scope:item.scope});
    if (!item.hidden) {
      if (item.step) {
        const urgent = item.level === "alert" && state.mode === "live";
        (urgent ? summary : row).append(node(urgent ? "small" : "p", localize(item.step)));
      }
      // Installed iPhones skip refreshing on a notification tap while
      // "section details[open]" matches. Protect only the delivery editor.
      const editor = node("section"), change = node("details"), choice = node("select");
      choice.setAttribute("aria-label", localize("Delivery"));
      for (const [kind, label] of Object.entries(labels)) choice.add(new Option(localize(label), kind));
      choice.value = item.level;
      const scope = node("label"), similar = node("input");
      similar.type = "checkbox";
      scope.append(similar, localize("Set group default") + " · " + item.scope);
      const note = node("small", localize("Other items keep their individual settings."));
      note.hidden = true;
      const apply = button("Apply", () => correct(choice.value, similar.checked));
      // Applying the current automatic level pins it as the event approaches.
      similar.onchange = () => {
        note.hidden = !similar.checked;
        apply.textContent = localize(similar.checked ? "Save rule" : "Apply");
      };
      row.ontoggle = () => {
        if (!row.open) change.open = false;
      };
      change.append(node("summary", localize("Change delivery")), choice, scope, note, apply);
      editor.append(change);
      row.append(editor, button("Snooze 1 hour", () => correct("snooze")), button("Dismiss", () => correct("dismiss")));
    }
    if (item.hidden || item.correction === "Just this item") row.append(button("Undo", () => correct("reset")));
    if (!item.offer || item.hidden || item.level === "ignore" || state.errors.length) return row;
    const {id, sender, reference, end} = item.offer;
    const match = node("div");
    const scope = node("small", localize("From") + " " + sender + " · " + reference);
    const inbox = node("small", localize("Inbox") + " · " + state.config.account);
    const until = localize("Until") + " " + end.slice(0, 16).replace("T", " ") + " " + (state.zone || localize("host time"));
    scope.translate = inbox.translate = false;
    match.append(row, node("p", localize("Read matching emails on the event day?")), scope, inbox,
      node("small", until), button("Follow updates", () => request("follow", {id})));
    return match;
  }
  function moreItems(label, items) {
    const list = node("details");
    list.append(node("summary", localize(label) + " · " + items.length));
    list.ontoggle = () => {
      if (list.open && list.childElementCount === 1) list.append(...items.map(card));
      if (!list.open) list.querySelector(".watchItem[open]")?.removeAttribute("open");
    };
    review.append(list);
  }
  function render() {
    const live = state.mode === "live";
    enable.hidden = live || !!state.errors.length || !state.enabled;
    check.hidden = !enable.hidden;
    check.classList.toggle("primary", state.enabled || !!state.errors.length);
    editButton.hidden = false;
    stop.hidden = !live;
    review.replaceChildren();
    if (state.config.reference) {
      const {reference, sender, note} = state.config;
      const scope = node("details"), label = node("summary", localize("Event updates") + " · " + reference);
      const sources = node("small", [sender, note].filter(Boolean).join(" · "));
      sources.translate = false;
      scope.append(label, sources);
      if (state.followEnd) scope.append(node("small", localize("Until") + " " + state.followEnd + " " + (state.zone || localize("host time"))));
      scope.append(button("Stop following", () => request("unfollow")));
      review.append(scope);
    }
    if (live && state.enabled && state.errors.length) mode.textContent = localize(state.health?.some(row => !row.issue) ? "Partial" : "Unavailable");
    const health = node("details");
    const checks = state.health || [];
    const issue = checks.filter(row => row.issue);
    const count = checks.length - issue.length;
    const label = localize("Sources") + " · " + count + "/" + checks.length + " " + localize("checked");
    health.append(node("summary", label));
    for (const row of checks) {
      const last = row.last ? localize("Last success") + " " + row.last.replace("T", " ") : localize("No successful check yet");
      const detail = row.issue ? localize("Unavailable") : row.count + " " + localize("to review");
      health.append(node("small", [localize(row.source), detail, last].join(" · ")));
    }
    if (checks.length) review.append(health);
    const problems = new Map();
    for (const row of issue) {
      if (!problems.has(row.issue)) problems.set(row.issue, []);
      problems.get(row.issue).push(localize(row.source));
    }
    for (const [hint, names] of problems) {
      review.append(node("p", names.join(", ") + " " + localize("unavailable.") + " " + localize(hint)));
    }
    if (!checks.length) for (const error of state.errors) review.append(node("p", localize(error)));
    if (live && state.enabled && issue.length) review.append(node("small", localize("Retrying automatically.")));
    if (state.matching) review.append(node("small", localize(state.matching)));
    if (!state.enabled) review.append(node("p", localize("Checks paused. Turn on notifications and reminders to resume.")));
    const target = state.hasPhones == null ? "Checks on Desktop" :
      state.pushConfigured === false ? "Desktop only · iPhone push needs host setup" :
        state.hasPhones ? "Desktop + iPhone" : "Desktop only · Enable alerts on iPhone";
    const urgent = state.items.filter(i => i.level === "alert" && !i.hidden);
    const daily = state.items.filter(i => i.level === "brief" && !i.hidden);
    const quiet = state.items.filter(i => i.level === "quiet" && !i.hidden);
    const hidden = state.items.filter(i => i.hidden || i.level === "ignore");
    const alerts = state.quiet && !state.config.interrupt
      ? localize("Urgent alerts") + " · " + localize("Quiet hours") + " " + state.quiet
      : localize("Urgent alerts anytime");
    const brief = localize("Daily brief") + " · " + [state.brief_time, state.zone].filter(Boolean).join(" ");
    review.append(node(urgent.length ? "h3" : "p", alerts), ...urgent.map(card));
    review.append(node(daily.length ? "h3" : "p", brief));
    if (state.brief_time !== state.config.brief) review.append(node("small",
      localize("Brief moved to the end of quiet hours") + " · " + state.quiet));
    if (daily.length) {
      const limit = live ? daily.length : 3;
      review.append(...daily.slice(0, limit).map(card));
      if (daily.length > limit) moreItems("More in your brief", daily.slice(limit));
    }
    if (!urgent.length && !daily.length && !quiet.length && !state.errors.length) review.append(node("p", localize("Nothing needs your attention right now.")));
    if (quiet.length) moreItems("Review only", quiet);
    if (hidden.length) moreItems("Ignored, snoozed or dismissed", hidden);
    const rules = node("details");
    rules.append(node("summary", localize("Saved rules")));
    for (const [scope, level] of Object.entries(state.rules)) {
      const row = node("div", scope + " · " + localize(labels[level]) + " ");
      row.append(button("Remove", () => request("forget", {id:scope})));
      rules.append(row);
    }
    if (rules.childElementCount > 1) review.append(rules);
    review.append(node("small", localize(live ? target : "Checks run while Reflexio Desktop is open.")));
    review.hidden = false;
  }
  let saving;
  async function send(action, args) {
    const body = {action, grant:state?.grant, revision:state?.revision, ...args};
    const prior = saving;
    const response = post("/assistance", body);
    if (["allow", "preview", "enable", "correct", "forget", "follow", "unfollow"].includes(action)) saving = response;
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
    submit.hidden = cancel.hidden = enable.hidden = check.hidden = editButton.hidden = true;
    stop.hidden = !state || state.mode === "off" || action === "stop";
    part(".watchBody").scrollTop = 0;
    status.textContent = localize("Checking…");
    try {
      const data = await send(action, args);
      if (expired()) return;
      state = data;
      delivery(state.phoneEnabled);
      mode.textContent = localize({live:state.enabled ? "Enabled" : "Paused", preview:"Preview", off:"Off"}[state.mode]);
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
      stop.hidden = !state || state.mode === "off";
      if (error.status === 403) {
        stop.hidden = true;
        mode.textContent = "";
        review.replaceChildren();
        state = null;
      } else if (action === "preview" || action === "allow") {
        setup.hidden = submit.hidden = false;
        cancel.hidden = state.mode === "off";
      }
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
  editButton.onclick = () => request("sources");
  retry.onclick = cancel.onclick = open;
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
