// A browser preference can narrow an existing grant. It cannot delegate command access.
window.setupTerminalPermissions = function ({localize, local, enabled, chat, revision, current, save, refresh}) {
  const labels = new Map([
    ["ask", "Ask for approval"], ["chat", "AI review for this chat"],
    ["review", "AI review for all chats"], ["workspace", "Workspace only"],
  ]);
  // A topic hint may display the picker even for an old reply. Only a human can apply it.
  function request(question) {
    const relevant = question.length <= 300 &&
      /\b(cli|terminal|shell|host commands?)\b|终端|終端|命令行|命令列/i.test(question) &&
      /approv|permission|ai (?:review|judge)|ask me|权限|權限|批准|审批|審批|审核|審核|确认|確認/i.test(question) &&
      !/action review|操作审核|操作審核/i.test(question);
    if (!relevant) return;
    return "/settings terminal";
  }
  function available(mode) {
    if (!enabled()) return mode === "workspace";
    return mode === "ask" || mode === "workspace" ||
      (!!revision() && (mode === "review" || (mode === "chat" && !!chat())));
  }
  function description(mode, compact = false) {
    if (!enabled()) return localize("Host commands are disabled on this agent.");
    if (!revision() && mode !== "workspace") {
      if (!window.resumeOwner) return localize("Open this setting on the host computer.");
      return localize("Open this setting on the host computer.") + " " +
        ["Devices","This device","Manage connection","Allow terminal approvals"].map(key => localize(key)).join(" → ");
    }
    const detail = mode === "workspace" ? "Keep terminal commands in the isolated Docker workspace." :
      mode === "ask" ? "Review each batch before it runs on the agent host." :
      "AI can run future commands on this device’s behalf without asking. It may also ask or block.";
    if (compact && mode === "review") return localize(detail);
    return localize(detail) + " " + localize(mode === "chat" ? "Applies to this chat until you close this tab." :
      "This preference is saved in this browser and applies to new messages and regenerated replies.");
  }
  function snapshot() {
    return {chat: chat(), previous: current(), revision: revision()};
  }
  async function apply(mode, before = snapshot(), active = () => true) {
    if (!local && (mode === "chat" || mode === "review") && !(await refresh())) return false;
    if (!enabled() || !available(mode) || before.chat !== chat() || before.revision !== revision() ||
        before.previous !== current() || !active()) return false;
    save(mode);
    return true;
  }
  return {request, labels, current, available, description, snapshot, apply};
};

// Reply text may describe a choice. Only these controls can resolve and submit it.
// Never interpolate a model-provided selector, URL, label, or request body.
window.setupSettingCards = function ({el, node, localize, post, requestAlerts, openChatAlerts,
  terminal, assistance, features, settings, local, localSetup, allowed, privateDesktop, devicePermissions}) {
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
  // Replayed replies can offer setup, but only a click reads the current device's grants.
  const access = node("section"), list = node("ul"), status = node("p");
  const title = node("strong"), hint = node("p"), refresh = node("button");
  list.id = "setupPermissionList";
  status.setAttribute("role", "status");
  access.className = "setup-access";
  access.append(title, hint, list, status, refresh);
  const panel = devicePermissions.panel({list, status, refresh,
    visible: () => dialog.open && dialog.contains(access)});
  function check(topic) {
    title.textContent = localize(topic.label);
    hint.textContent = localize(topic.description);
    refresh.textContent = localize("Check again");
    show(access);
    panel.open(topic.kinds);
  }
  const topics = new Map();
  const assisted = localSetup && window.assistedSetup({el,node,localize,post,show,allowed,settings});
  const goals = new Map([
    ["calendar",["Calendar","Sync a read-only calendar with Tasks."]],
    ["availability",["Calendar availability","Keep busy times without event titles."]],
    ["gmail",["Gmail","Connect and check Gmail for local chats."]],
    ["google",["Gmail and Google Calendar","Review Google access and connect your calendar."]],
    ["browser",["Browser","Prepare a private browser for new tasks."]],
    ["notes",["Notes folder","Find an Obsidian vault or connect a notes folder."]],
    ["dictation",["Speech model","Prepare local dictation for chat and Companion."]],
  ]);
  if (local && features.computer_use) topics.set("computer", {
    label:"Computer Use", kinds:["accessibility","capture"],
    description:"Accessibility lets me click and type. Screen Recording lets me see windows. Your AI provider may receive screenshots. You can revoke access in System Settings.",
  });
  if (local && devicePermissions.voice) topics.set("voice", {
    label:"Voice", kinds:["microphone"],
    description:"Microphone access lets you dictate messages and talk to me. Checking access doesn’t start a conversation.",
  });
  if (local && features.alert_host) topics.set("notifications", {
    label:"Notifications", description:"Alerts when a task finishes, stops or needs your attention.",
    open:openChatAlerts,
  });
  if (!assisted && local && features.personal_access) topics.set("calendar", {
    label:"Calendar", description:"Review whether to ask before reading your calendar.",
    open:() => show(card("/settings read.calendar ask", true)),
  });
  if (local && assistance) topics.set("assistance", {
    label:"Proactive assistance", description:"Review sources and timing before enabling desktop checks.",
    open:assistance.open,
  });

  if (local && features.computer_use) topics.set("remote",{
    label:"Remote desktop",description:"Check device access and choose which phone can control this Mac.",
    open:privateDesktop.open,
  });
  if (localSetup) topics.set("local", {
    label:"Set up local AI", description:"Choose a model for this computer. Review downloads before installing.",
    open:localSetup,
  });

  if (assisted) for (const [id,[label,description]] of goals) {
    topics.set(id,{label,description,open:() => assisted(id)});
  }
  const remoteChoice = el("#remoteSetup");
  if (remoteChoice) remoteChoice.onclick = () => {
    const id = remoteChoice.dataset.topic;
    if (assisted && goals.has(id)) assisted(id);
  };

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

  // Small models sometimes explain permissions without including the card.
  // Only offer a check for a named feature. Never infer a change or read grants.
  function setupHint(question, paragraphs) {
    const picker = terminal.request(question);
    if (picker) return card(picker);
    if (!topics.size && !window.resumeOwner) return;
    const text = question.toLowerCase();
    const mentions = label => [label, localize(label)].some(name => text.includes(name.toLowerCase()));
    if (question.length <= 240 && /^(?:(?:please|help me|can you) )*(?:set up|connect|install|configure)\b|^(?:请|帮我)*(?:设置|安装|配置|连接)/.test(text)) {
      const matches = [...goals].filter(([, [name]]) => mentions(name)).map(([key]) => key);
      if (matches.includes("gmail") && matches.includes("calendar")) return card("/settings setup google");
      if (matches.length === 1) return card("/settings setup " + matches[0]);
    }
    if (!topics.size || !paragraphs.length) return;
    if (mentions("Permissions")) {
      for (const [key, topic] of topics) {
        if (topic.kinds && mentions(topic.label)) return card("/settings setup " + key);
      }
    }
    if (mentions("Set up Reflexio") || (/\breflexio\b/.test(text) && /\bget(?:ting)? started\b/.test(text)) ||
        paragraphs.some(p => /\s\/(?:settings )?setup(?=\s|[.,!?]|$)/.test(p))) return card("/setup");
  }

  function card(command, reviewNow = false) {
    if (command === "/setup") command = "/settings setup";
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
      if (key === "action-review") {
        row.append(node("strong", ["Settings","General","Action review"].map(name => localize(name)).join(" → ")));
      }
      row.append(node("small", localize(remote ? "Manage this setting on the host computer with Remote desktop." :
        "Open this setting on the host computer.")));
      if (remote) button("Remote desktop",open(privateDesktop.open));
    }
    if (key === "terminal") {
      if (value && !terminal.labels.has(value)) return;
      row.classList.add("terminal-setting");
      function render(message = "") {
        const before = terminal.snapshot();
        const title = node("strong",localize("Terminal permissions"));
        const status = node("small");
        const current = [message || localize("Current"),localize(terminal.labels.get(before.previous))].join(" · ");
        status.textContent = current;
        status.setAttribute("role","status");
        const choice = node("select");
        choice.setAttribute("aria-label",title.textContent);
        for (const [mode,label] of terminal.labels) {
          if (terminal.available(mode)) choice.add(new Option(localize(label), mode));
        }
        const detail = node("small");
        row.replaceChildren(title,status);
        if (choice.length > 1) {
          choice.value = !message && value && terminal.available(value) ? value : before.previous;
          const apply = node("button",localize("Apply"));
          apply.type = "button";
          apply.className = "primary";
          choice.onchange = () => {
            detail.textContent = terminal.description(choice.value, true);
            apply.disabled = choice.value === before.previous;
            status.textContent = apply.disabled ? current : current + " · " + localize("Awaiting confirmation");
          };
          choice.onchange();
          apply.onclick = async () => {
            apply.disabled = choice.disabled = true;
            const mode = choice.value;
            const active = () => choice.isConnected && (!dialog.contains(row) || dialog.open);
            status.textContent = localize("Saving preference…");
            if (!await terminal.apply(mode, before, active)) {
              render(localize("Review expired. Try again."));
              return;
            }
            render(localize("Saved"));
          };
          row.append(detail,choice,apply);
        } else row.append(node("small",terminal.description("workspace")));
      }
      row.addEventListener("access-changed", () => render());
      render();
      return row;
    }
    if (key === "setup") {
      const priority = /^local-(fast|balanced|quality)$/.exec(value)?.[1];
      if (value && !priority && !goals.has(value) && !["remote","local","computer","voice","notifications","calendar","assistance"].includes(value)) return;
      const topic = topics.get(priority ? "local" : value);
      if (!topics.size || (value && !topic)) {
        if (local) row.append(node("small",localize("This feature isn’t available on this device.")));
        else if (window.resumeOwner && goals.has(value)) {
          row.append(node("strong",localize(goals.get(value)[0])),
            node("small",localize("Open Reflexio on your Mac, then choose Review setup. Sign in privately on the desktop.")));
          button("Take control", open(() => privateDesktop.open(value)));
        } else fallback();
        return row;
      }
      row.classList.add("setup-guide");
      row.append(node("strong",localize(topic?.label || "Set up Reflexio")),
        node("small",localize(topic?.description || "What would you like to use? Everything here is optional.")));
      for (const choice of topic ? [topic] : topics.values()) {
        if (!topic && ["google","availability"].some(id => topics.get(id) === choice)) continue;
        let run = open(choice.open);
        if (choice.kinds) run = () => check(choice);
        if (choice === topics.get("local")) run = () => localSetup(priority);
        button(topic && choice.kinds ? "Check access" : choice.label, run, !!topic);
      }
      return row;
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
    if (reviewNow) void review();
    else button("Review change",review);
    return row;
  }
  function show(row) {
    el("#settingBody").replaceChildren(row);
    if (!dialog.open) dialog.showModal();
    else dialog.querySelector("header button").focus();
  }
  dialog.onclose = () => { if (!dialog.open) el("#settingBody").replaceChildren(); };
  return {card, show, localSetup, assisted, sources, providers, setupHint, available:topics.size > 0};
};
