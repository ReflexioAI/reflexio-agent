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
window.setupSettingCards = function ({el, node, localize, post, requestAlerts, openChatAlerts, alertFailure,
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
  if (features.alert_host) topics.set("notifications", {
    label:"Notifications", description:"Alerts when a task finishes, stops or needs your attention.",
    open:openChatAlerts,
  });
  if (!assisted && local && features.personal_access) topics.set("calendar", {
    label:"Calendar", description:"Review whether to ask before reading your calendar.",
    open:() => show(card("/settings read.calendar ask", true)),
  });
  if (assistance) topics.set("assistance", {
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
  if (!local && window.resumeOwner) topics.set("remote", {
    label:"Remote desktop", description:"Manage this setting on the host computer with Remote desktop.",
    open:() => privateDesktop.open(),
  });
  topics.set("access", {
    label:"Permissions", description:"", open:() => show(card("/settings access")),
  });
  const remoteChoice = el("#remoteSetup");
  if (remoteChoice) remoteChoice.onclick = () => {
    const id = remoteChoice.dataset.topic;
    if (assisted && goals.has(id)) assisted(id);
  };

  // Settings and chat use the same source and choices. The model may name a
  // field and suggest a value. It cannot supply a route, label or grant.
  const canSetPersonal = () => features.personal_access || !!(window.resumeOwner && features.task_host);
  function personalChoices(source, provider, op) {
    const values = [["block", "Off"], ["ask", "Ask every time"]];
    const reusable = !["health","finance"].includes(source) &&
      (provider === "system" || provider === "files");
    if (op === "read" && (provider === "browser" || reusable)) values.unshift(["auto", "Automatic"]);
    if (op === "read" && reusable && source !== "location") {
      values.push(["allow", source === "region" ? "Use in every chat" : "Allow reading"]);
    }
    return values;
  }
  const toggle = [["off", "Off"], ["on", "On"]];
  const policies = new Map([
    ["action-review", {
      control:"reviewMode", group:"review", field:"mode", page:"General", title:"Action review",
      hint:"Automatic uses your AI provider when an action needs review. Permissions still apply. Changing this stops active turns on all devices.",
      values:[["automatic","Automatic"],["ask","Ask before acting"],["read","Read only"]],
    }],
    ["browsing", {
      control:"browserDefault", group:"sites", field:"browser_default", page:"Browser", title:"Default browsing policy",
      hint:"Applies to open websites in Computer Use and connected browser windows. Each rule covers one website, including its protocol and port.",
      values:[["ask","Ask for approval"],["allow","Always allow"],["block","Block"]],
    }],
    ["mac-apps", {
      control:"macAll", field:"mac_all", title:"Allow all Mac apps for all sessions",
      hint:"Chat and Companion can open and control unblocked apps and share results and screenshots with your AI provider.",
    }],
    ["window-previews", {
      control:"macPreview", field:"mac_preview", title:"Show window previews",
      hint:"Preview supported actions in chat. Requires Screen Recording.",
    }],
    ["locked-voice", {
      control:"macVoiceLocked", field:"mac_voice_locked", title:"Continue Companion when locked",
      hint:"For up to 15 minutes, nearby voices or audio from apps can continue this conversation and hear replies. Actions stay off. Unlocking ends the call.",
    }],
    ["background-browser", {
      control:"macBackground", field:"mac_background", title:"Use a separate background browser",
      hint:"New web tasks on this Mac and phones approved for Remote desktop use a fresh browser, even when locked. No saved sign-ins. Mac apps still wait for unlock.",
    }],
  ]);
  const path = (...labels) => labels.map(label => localize(label)).join(" → ");

  function policy(key, value) {
    const info = policies.get(key);
    if (!info) return;
    const {group = "apps", field, title, hint, page = "Computer Use", values = toggle} = info;
    if (value && !values.some(([id]) => id === value)) return;
    return {
      title:localize(title), value, values, path:path("Settings",page,title),
      unavailable:!local || (group === "apps" && !features.computer_use),
      async review() {
        const data = await post("/access-rules", {group, field});
        const previous = data[field];
        const current = group === "apps" ? (previous ? "on" : "off") : previous;
        const guard = group === "review" ? {revision:data.revision} : {previous};
        const extra = group === "review" && {observe:"Observe AI decisions only", standard:"Use existing permissions"}[current];
        return {current, extra, scope:() => localize(hint), apply:next => post("/access-rules",
          {group, ...guard, [field]:group === "apps" ? next === "on" : next})};
      },
    };
  }

  function preference(key, value) {
    if (key === "tasks" && !value) return;  // The existing Tasks settings page.
    if (key === "alerts.tasks") key = "tasks";
    const hours = key === "quiet" && /^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$/.test(value);
    if (!Object.hasOwn(flags,key) || (value && !hours && !["on","off"].includes(value))) return;
    const [start,end] = (value || "").split("-");
    if (hours && start === end) return;
    const changes = next => hours ? {quiet:true, start, end} : {[key]:next === "on"};
    const display = prefs => key === "quiet" && prefs.quiet ? prefs.start + "–" + prefs.end : state(prefs[key]);
    return {
      unavailable:!features.alert_host || (!features.task_host && ["checks","brief"].includes(key)),
      path:path("Settings","Notifications",flags[key]),
      title:path("Notifications",flags[key]), value, values:hours ? [[value, start + "–" + end]] : toggle,
      async review() {
        const {prefs,grant,zone} = await requestAlerts({action:"read"});
        return {current:prefs[key] ? "on" : "off", currentLabel:display(prefs),
          label:next => display({...prefs,...changes(next)}),
          scope(next) {
            const detail = [localize("Reflexio Desktop"), zone];
            if (key === "previews" && next === "on") detail.push(localize("Task results and reminders may appear on your lock screen."));
            if (hours && prefs.brief) detail.push(localize("Also sets the morning brief time."));
            if (!prefs.enabled && key !== "enabled") detail.push(localize("Notifications are off."));
            return detail.filter(Boolean).join(" · ");
          },
          apply:next => requestAlerts({action:"save", changes:changes(next), base:prefs, grant})};
      },
    };
  }

  function permission(key, value) {
    const [op,source] = key.split(".");
    if (!["read","update"].includes(op) || !Object.hasOwn(sources,source) ||
        (value && !["block","ask","allow","auto"].includes(value)) || (op === "update" && (["allow","auto"].includes(value) || ["location","region"].includes(source)))) return;
    const target = op + ":" + source;
    return {
      title:localize(sources[source]) + " · " + localize(op === "read" ? "Read" : "Changes"),
      value, values:personalChoices(source,"system",op),
      unavailable:!canSetPersonal(), path:path("Settings","Personal data",sources[source]),
      async review() {
        const data = await post("/personal-settings",{});
        const {provider, operations} = data.sources[source];
        const previous = data.rules[target] || "block";
        if (!operations.includes(op)) throw Error(localize("Choose an available personal permission."));
        return {current:previous, values:personalChoices(source,provider,op),
          scope:next => [localize("Access from local chats"),localize(providers[provider]),
            next !== "block" && localize("Your AI provider receives the results.")].filter(Boolean).join(" · "),
          apply:decision => post("/personal-settings",{target, decision, provider, previous})};
      },
    };
  }

  // When a model explains a setting but omits the card, offer a neutral
  // picker. A hint may identify a field, never a decision or grant.
  function permissionTopic(question) {
    if (!question || question.length > 300) return;
    if (terminal.request(question)) return "terminal";
    const text = question.toLowerCase();
    if (/\b(?:mute|unmute|turn|change|disable|enable|set up|configure)\b|开|開|关|關|静音|靜音|设置|設定/.test(text)) {
      if (/notification sounds?|alert sounds?|通知声|通知聲/.test(text)) return "sound";
      if (/\b(?:set up|configure) notifications\b|设置通知|設定通知/.test(text)) return "setup notifications";
    }
    if (!/permissions?|approv|ask (?:me |before)|action review|allow|configure|access settings|权限|權限|授权|授權|允许|允許|询问|詢問|禁止/.test(text)) return;
    if (/action review|操作审核|操作審核/.test(text)) return "action-review";
    if (/\b(?:browsing|websites|sites)\b|(?:default|默认|預設).*(?:website|网站|網站)/.test(text) &&
        !/https?:|\w\.\w/.test(text)) return "browsing";
    if (/all mac apps|所有 mac (?:应用|應用)/.test(text)) return "mac-apps";
    const matches = Object.keys(sources).filter(id =>
      [sources[id],localize(sources[id]),id].some(name => text.includes(name.toLowerCase())) ||
      (id === "location" && text.includes("位置")));
    if (!matches.length && /^(?:show|configure|manage|change|review) (?:me )?(?:(?:the|my|reflexio) )?permissions?(?:[.!?]| i can change| in (?:chat|reflexio)|$)|^(?:显示|管理|查看|设置)(?:我的)?权限[。？]?$/.test(text)) return "access";
    if (matches.length !== 1 || !/permissions?|read|edit|updat|writ|权限|權限|读取|讀取|修改/.test(text)) return;
    const update = /\b(?:edit|chang|updat|writ)\w* (?:to )?(?:my |the )?(?:contacts|calendar|tasks|health|finance)|修改|编辑|編輯/.test(text);
    return (update ? "update." : "read.") + matches[0];
  }

  function proposals(section, question, paragraphs) {
    const topic = permissionTopic(question);
    const seen = new Set();
    for (const p of section.querySelectorAll(":scope > p")) {
      if (p.childElementCount) continue;
      // Only standalone paragraphs can propose changes. Code examples stay inert.
      const command = p.textContent.trim().replace(/^.*→\s*(?=\/settings setup [a-z-]+$)/, "")
        .replace(/^→\s*(?=\/settings setup\b)/, "");
      if (!command.startsWith("/settings ") && command !== "/setup") continue;
      const generic = /^\/settings (?:terminal|permissions|personal|action-review|browser|access)(?: |$)/.test(command);
      const target = "/settings " + topic;
      const resolved = topic && (generic || topic === "access") && !command.startsWith(target + " ") ? target : command;
      if (seen.has(resolved)) {
        p.remove();
        continue;
      }
      const row = card(resolved);
      if (row) {
        seen.add(resolved);
        p.replaceWith(row);
      }
    }
    if (seen.size) return;
    const hint = setupHint(question, paragraphs);
    if (!hint) return;
    // A prose reply cannot certify a permission change. Lead with the real
    // control and retain the explanation, even if a provider claimed success.
    if (topic && paragraphs.length === 1 && section.children.length === 1) {
      const paragraph = section.firstElementChild;
      if (paragraphs[0].startsWith("/settings ")) paragraph.replaceWith(hint);
      else {
        const explanation = node("details");
        explanation.append(node("summary",localize("Assistant reply")),paragraph);
        section.append(hint,explanation);
      }
    } else section.append(hint);
  }

  // Small models sometimes explain permissions without including the card.
  // Only offer a check for a named feature. Never infer a change or read grants.
  function setupHint(question, paragraphs) {
    const topic = permissionTopic(question);
    if (topic) return card("/settings " + topic);
    const text = question.toLowerCase();
    const mentions = label => [label, localize(label)].some(name => text.includes(name.toLowerCase()));
    if (question.length <= 240 && /^(?:(?:please|help me|can you) )*(?:set up|connect|install|configure)\b|^(?:请|帮我)*(?:设置|安装|配置|连接)/.test(text)) {
      const matches = [...goals].filter(([, [name]]) => mentions(name)).map(([key]) => key);
      if (matches.includes("gmail") && matches.includes("calendar")) return card("/settings setup google");
      if (matches.length === 1) return card("/settings setup " + matches[0]);
    }
    if (!paragraphs.length) return;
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
      return control;
    }
    function open(run) {
      return () => { dialog.close(); run(); };
    }
    function fallback() {
      const remote = !local && window.resumeOwner;
      if (!row.childElementCount) {
        const destination = {permissions:"Permissions", computer:"Computer Use", browser:"Browser",
          personal:"Personal data", notes:"Notes folder", providers:"AI providers", shortcuts:"Keyboard shortcuts",
          notifications:"Notifications"}[key];
        if (destination) row.append(node("strong",path("Settings",destination)));
        else if (key === "setup" && ["voice","computer"].includes(value)) {
          row.append(node("strong",path("Settings","Permissions",value === "voice" ? "Microphone" : "Accessibility")));
          if (value === "computer") row.append(node("small",localize("Screen Recording")));
        }
      }
      row.append(node("small", localize(remote ? "Manage this setting on the host computer with Remote desktop." :
        "Open this setting on the host computer.")));
      if (remote) button("Remote desktop",open(privateDesktop.open));
    }
    if (key === "access" && !value) {
      const select = node("select");
      select.setAttribute("aria-label",localize("Permissions"));
      select.add(new Option(localize("Permissions"),""));
      select.options[0].disabled = true;
      select.add(new Option(localize("Terminal permissions"),"terminal"));
      if (canSetPersonal()) for (const [id,label] of Object.entries(sources)) {
        select.add(new Option(path(label,"Read"),"read." + id));
        if (id !== "location" && id !== "region") select.add(new Option(path(label,"Changes"),"update." + id));
      }
      if (features.alert_host) for (const [id,label] of Object.entries(flags)) {
        if (features.task_host || !["checks","brief"].includes(id)) select.add(new Option(path("Notifications",label),id === "tasks" ? "alerts.tasks" : id));
      }
      for (const [id,info] of policies) {
        if (info.group || features.computer_use || !local) select.add(new Option(localize(info.title),id));
      }
      select.value = "";
      select.onchange = () => {
        const next = card("/settings " + select.value,true);
        if (next) row.replaceWith(next);
      };
      row.append(select);
      return row;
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
      if (value && !priority && !topics.has(value) && !goals.has(value) && !["remote","local","computer","voice","notifications","calendar","assistance"].includes(value)) return;
      const topic = topics.get(priority ? "local" : value);
      if (value && !topic) {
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
    const choice = policy(key,value) || preference(key,value) || permission(key,value);
    if (choice?.unavailable) {
      row.append(node("strong",choice.path));
      if (local) row.append(node("small",localize("This feature isn’t available on this device.")));
      else fallback();
      return row;
    }
    if (choice) {
      const chooseAgain = () => row.replaceWith(card("/settings " + (key === "tasks" ? "alerts.tasks" : key),true));
      row.setAttribute("aria-label",choice.title);
      const title = node("strong",choice.title);
      const status = node("span");
      status.setAttribute("role","status");
      const reset = () => row.replaceChildren(title,status);
      const finish = label => {
        reset();
        status.textContent = label;
        if (dialog.open && dialog.contains(row)) button("Done", () => dialog.close());
        else button("Review again",chooseAgain,false);
      };
      const describe = (values,id) => localize(values.find(([v]) => id === v)?.[1] || "");
      async function review() {
        reset();
        status.textContent = localize("Loading…");
        try {
          const saved = await choice.review();
          const values = saved.values || choice.values;
          if (value && !values.some(([v]) => v === value)) {
            status.textContent = localize("Choose an available personal permission.");
            button("Review again",chooseAgain);
            return;
          }
          const select = node("select");
          select.setAttribute("aria-label",choice.title);
          const current = saved.currentLabel || describe(values,saved.current) || localize(saved.extra || "");
          if (!current) throw Error(localize("Review expired. Try again."));
          if (saved.extra) {
            const old = new Option(current,saved.current);
            old.disabled = true;
            select.add(old);
          }
          const label = next => saved.label ? saved.label(next) : describe(values,next);
          for (const [id] of values) select.add(new Option(label(id),id));
          select.value = value || saved.current;
          const detail = node("small");
          row.append(detail);
          if (values.length > 1) row.append(select);
          if (value && label(value) === current) {
            finish(localize("Already set.") + " · " + current);
            row.append(node("small",saved.scope(value)));
            return;
          }
          const apply = button("Apply", async () => {
            if (apply.disabled || !apply.isConnected || (dialog.contains(row) && !dialog.open)) return;
            const next = select.value;
            if (!values.some(([id]) => id === next)) return;
            apply.disabled = true;
            reset();
            status.textContent = localize("Saving preference…");
            try {
              await saved.apply(next);
              finish(localize("Saved") + " · " + label(next));
            } catch (error) {
              failed(error);
            }
          });
          button("Cancel",() => finish(localize("Cancelled")),false);
          select.onchange = () => {
            const next = select.value;
            const proposed = label(next);
            const same = current === proposed || (saved.extra && saved.current === next);
            status.textContent = same ? localize("Current") + " · " + current : current + " → " + proposed;
            detail.textContent = saved.scope(next);
            apply.disabled = !!same;
          };
          select.onchange();
        } catch (error) {
          failed(error);
        }
      }
      function failed(error) {
        reset();
        status.textContent = error.status === 403 && (key === "alerts.tasks" || Object.hasOwn(flags,key)) ?
          alertFailure(error).message : error.message;
        if (error.status === 403 && el("#devicesNav")) button("Devices",open(() => el("#devicesNav").click()));
        else button("Review again",review);
      }
      reset();
      if (reviewNow) {
        queueMicrotask(() => { if (row.isConnected) void review(); });
      } else {
        status.textContent = value ? describe(choice.values,value) : localize("Awaiting confirmation");
        button("Review change",review);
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
    return;
  }
  function show(row) {
    el("#settingBody").replaceChildren(row);
    if (!dialog.open) dialog.showModal();
    else dialog.querySelector("header button").focus();
  }
  dialog.onclose = () => { if (!dialog.open) el("#settingBody").replaceChildren(); };
  return {card, show, localSetup, assisted, sources, providers, personalChoices, policies,
    setupHint, proposals, available:topics.size > 0};
};
