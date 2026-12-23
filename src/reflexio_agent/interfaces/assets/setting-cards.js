// Reply text may describe a choice. Only these controls can resolve and submit it.
// Never interpolate a model-provided selector, URL, label, or request body.
window.setupSettingCards = function ({el, node, localize, post, requestAlerts, openChatAlerts,
  assistance, features, settings, local, privateDesktop}) {
  const dialog = el("#settingReview");
  const flags = {
    enabled:"Allow notifications", tasks:"Your tasks", brief:"Morning brief", checks:"Check-ins",
    reminders:"Reminders and watches", quiet:"Quiet hours", sound:"Play sound",
    previews:"Show message previews", active:"Notify while viewing the conversation",
  };
  const sources = {contacts:"Contacts", calendar:"Calendar", tasks:"Tasks", region:"Region and units",
    location:"Current location", finance:"Finance", health:"Health"};
  const providers = {files:"Local files", system:"System", shortcuts:"Apple Shortcuts",
    browser:"Browser", integration:"Custom integration"};
  const decisions = {block:"Off", ask:"Ask every time", allow:"Allow reading"};
  const state = value => localize(value ? "On" : "Off");

  function preference(key, value) {
    const hours = key === "quiet" && /^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$/.test(value);
    if (!Object.hasOwn(flags,key) || (!hours && !["on","off"].includes(value))) return;
    const [start,end] = value.split("-");
    if (hours && start === end) return;
    const changes = hours ? {quiet:true, start, end} : {[key]:value === "on"};
    const display = prefs => key === "quiet" && prefs.quiet
      ? prefs.start + "–" + prefs.end : state(prefs[key]);
    return {
      title: localize(flags[key]), next: hours ? display(changes) : state(changes[key]),
      async review() {
        const {prefs,grant,zone} = await requestAlerts({action:"read"});
        const detail = [localize("Reflexio Desktop"), zone];
        if (key === "previews" && changes.previews) detail.push(localize("Task results and reminders may appear on your lock screen."));
        if (hours && prefs.brief) detail.push(localize("Also sets the morning brief time."));
        if (!prefs.enabled && key !== "enabled") detail.push(localize("Notifications are off."));
        return {current:display(prefs), next:display({...prefs,...changes}), scope:detail.filter(Boolean).join(" · "),
          apply:() => requestAlerts({action:"save", changes, base:prefs, grant})};
      }
    };
  }

  function permission(key, decision) {
    const [op,source] = key.split(".");
    if (!["read","update"].includes(op) || !Object.hasOwn(sources,source) ||
        !Object.hasOwn(decisions,decision) || (op === "update" && decision === "allow")) return;
    const target = op + ":" + source;
    const label = level => localize(level === "allow" && source === "region" ? "Use in every chat" : decisions[level]);
    return {
      title:localize(sources[source]) + " · " + localize(op === "read" ? "Read" : "Changes"),
      next:label(decision),
      async review() {
        const data = await post("/personal-settings",{});
        const {provider, operations} = data.sources[source];
        const previous = data.rules[target] || "block";
        if (!operations.includes(op) || (decision === "allow" &&
            !(provider === "system" || (provider === "files" && !["health","finance"].includes(source))))) {
          throw Error(localize("Choose an available personal permission."));
        }
        const scope = [localize("Access from local chats"), localize(providers[provider]),
          decision !== "block" && localize("Your AI provider receives the results.")].filter(Boolean).join(" · ");
        return {current:label(previous), scope,
          apply:() => post("/personal-settings",{target, decision, provider, previous})};
      }
    };
  }

  function card(command) {
    const match = /^\/settings ([a-z][a-z-]*(?:\.[a-z]+)?)(?: ([a-z0-9:-]+))?$/.exec(command);
    if (!match) return;
    const [,key,value] = match;
    const item = settings()?.items().find(row => row.id === "settings:" + key);
    const row = node("div");
    row.className = "device-alert setting-card";
    row.setAttribute("role","group");
    function button(label, click, primary = true) {
      const control = node("button", localize(label));
      control.type = "button";
      if (primary) control.className = "primary";
      control.onclick = click;
      row.append(control);
    }
    function open(run) {
      return () => { dialog.close(); run(); };
    }
    function fallback() {
      const remote = !local && window.resumeOwner;
      row.append(node("small", localize(remote ? "Manage this setting on the host computer with Remote desktop." :
        "Open this setting on the host computer.")));
      if (remote) button("Remote desktop",open(privateDesktop.open));
    }
    if (!value) {
      if (key === "assistance" && assistance) {
        row.append(node("strong",localize("Proactive assistance")),
          node("small",localize("Review sources and timing before enabling desktop checks.")));
        button("Review assistance",open(assistance.open));
      } else if (key === "notifications" && features.alert_host) {
        button("Notifications",open(item?.run || openChatAlerts));
      } else if (item) {
        row.append(node("small",localize("Settings")));
        button(item.title,open(item.run));
      } else if (["action-review","login","updates","diagnostics","awake","personal","tasks","browser",
        "permissions","shortcuts","dictation","notes","computer","model","accounts"].includes(key)) {
        fallback();
      } else return;
      return row;
    }
    const choice = preference(key,value) || permission(key,value);
    if (!choice) return;
    const title = node("strong",choice.title);
    const status = node("span",choice.next);
    status.setAttribute("role","status");
    const reset = () => row.replaceChildren(title,status);
    const finish = label => {
      reset();
      status.textContent = localize(label);
      if (dialog.open && dialog.contains(row)) button("Done", () => dialog.close());
    };
    async function review() {
      reset();
      status.textContent = localize("Loading…");
      try {
        const {current,next = choice.next,scope,apply} = await choice.review();
        status.textContent = current === next ? current : current + " → " + next;
        row.append(node("small",scope));
        if (current === next) {
          button("Done", () => dialog.contains(row) ? dialog.close() : finish("Already set."), false);
          return;
        }
        button("Allow and apply",async () => {
          reset();
          status.textContent = localize("Saving preference…");
          try {
            await apply();
            finish(localize("Saved") + " · " + next);
          } catch (error) {
            failed(error);
          }
        });
        button("Cancel",() => finish("Cancelled"),false);
      } catch (error) {
        failed(error);
      }
    }
    function failed(error) {
      reset();
      status.textContent = error.message;
      if (error.status === 403 && el("#devicesNav")) button("Devices",open(() => el("#devicesNav").click()));
      else button("Review again",review);
    }
    reset();
    button("Review change",review);
    return row;
  }
  function show(row) {
    el("#settingBody").replaceChildren(row);
    dialog.showModal();
  }
  dialog.onclose = () => { if (!dialog.open) el("#settingBody").replaceChildren(); };
  return {card, show, sources, providers};
};
