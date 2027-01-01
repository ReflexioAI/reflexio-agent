/* exported createSearchPalette */
// One search box for chats, settings, actions and chat commands.
// The host searches chats and notes.

const PALETTE_SECTIONS = [
  ["chats", "Chats"],
  ["tasks", "Tasks"],
  ["notes", "Files"],
  ["apps", "Apps"],
  ["settings", "Settings"],
  ["actions", "Actions"],
  ["commands", "Chat commands"],
];
const PALETTE_PREVIEW = 6, PALETTE_STEP = 20;

function paletteFold(text) {
  return String(text || "").normalize("NFKD").replace(/\p{M}/gu, "").toLocaleLowerCase();
}

function paletteWords(query) {
  return [...new Set(paletteFold(query).split(/\s+/u).filter(Boolean))];
}

// Exact commands and aliases rank first (-1), then title prefixes (0),
// word prefixes (1), title substrings (2) and detail, keyword or message
// matches (3). Return null for no match.
function rankPaletteItem(item, query) {
  const words = paletteWords(query);
  if (!words.length) return 3;
  const title = paletteFold(item.title);
  // App paths explain where the app lives. Matching /Applications would
  // otherwise turn "app" into a match for almost every installed program.
  if (item.native === "app" && item.alias) {
    const alias = paletteFold(item.alias);
    if (words.join(" ") === alias + " " + title) return 0;
    if (words.includes(alias) && words.every(word => word === alias || title.includes(word))) return 1;
  }
  const haystack = item.native === "app" ? title : paletteFold([item.title, item.detail, ...(item.keywords || [])].join(" "));
  if (!item.matched && !words.every(word => haystack.includes(word))) {
    // Prefer literal hits. Allow initials, skipped characters and one adjacent typo.
    const parts = title.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
    const initials = parts.map(part => [...part][0]).join("");
    const fuzzy = word => {
      if (haystack.includes(word)) return true;
      if (word.length >= 2 && initials.startsWith(word)) return true;
      if (word.length < 3 || word.length > 64) return false;
      for (const part of parts) {
        let matched = 0;
        for (const char of part) if (char === word[matched]) matched++;
        if (matched === word.length && part.length <= word.length * 3) return true;
        if (word.length < 4) continue;
        for (let j = 1; j < word.length; j++) {
          if (part.startsWith(word.slice(0,j-1) + word[j] + word[j-1] + word.slice(j+1))) return true;
        }
      }
      return false;
    };
    return words.every(fuzzy) || (item.native === "app" && nearApp(title, words.join(" "))) ? 4 : null;
  }
  if (item.section === "commands" && (title === words.join(" ") ||
      item.keywords?.some(key => key.startsWith("/") && key === words.join(" ")))) return -1;
  if (title.startsWith(words.join(" "))) return 0;
  const titleWords = title.split(/[^\p{L}\p{N}]+/u);
  if (words.every(word => titleWords.some(part => part.startsWith(word)))) return 1;
  return words.every(word => title.includes(word)) ? 2 : 3;
}

// A typo may suggest an app. The operation always uses its canonical catalog name.
function nearApp(title, query) {
  if (query.length < 4 || Math.abs(title.length - query.length) > 1) return false;
  let i = 0;
  while (i < query.length && title[i] === query[i]) i++;
  return title.slice(i + Number(title.length >= query.length)) === query.slice(i + Number(query.length >= title.length));
}

// Only parse arithmetic. Never evaluate arbitrary input as JavaScript.
function calculation(query) {
  if (query.length > 128 || !/^[\d\s.+*/()×÷−-]+$/u.test(query) || !/[+*/×÷−-]/u.test(query)) return;
  const tokens = query.replaceAll("×","*").replaceAll("÷","/").replaceAll("−","-").match(/\d+(?:\.\d*)?|\.\d+|\S/gu) || [];
  let i = 0;
  function number() {
    const token = tokens[i++];
    if (token === "-") return -number();
    if (token !== "(") return Number(token);
    const result = sum();
    return tokens[i++] === ")" ? result : NaN;
  }
  function product() {
    let n = number();
    while (["*", "/"].includes(tokens[i])) n = tokens[i++] === "*" ? n * number() : n / number();
    return n;
  }
  function sum() {
    let n = product();
    while (["+", "-"].includes(tokens[i])) n = tokens[i++] === "+" ? n + product() : n - product();
    return n;
  }
  const result = sum();
  if (i === tokens.length && Number.isFinite(result) && tokens.length > 2) return String(Number(result.toPrecision(14)));
}

function formatPaletteAge(updated, now) {
  if (!updated) return "";
  const minutes = Math.floor((now - updated) / 60000);
  if (minutes < 1) return "<1m";
  if (minutes < 60) return minutes + "m";
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? hours + "h" : Math.floor(hours / 24) + "d";
}

function createSearchPalette({ dialog, input, list, status, scopes, refreshCommands, searchChats, searchNotes, searchTasks, searchApps, localItems, openChat, launcher }) {
  const mac = /Mac|iPhone|iPad/u.test(navigator.platform);
  const searchLimit = input.maxLength;
  // Until the user moves the selection, it follows the top result as results arrive.
  let scope = "all", expanded = {}, selectedId = "", options = [], moved = false;
  let chats = [], notes = [], tasks = [], apps = [], pending = 0, error = "", notice = "";
  let timer, request, sourceRequest, commandLookup = null;
  let files = [], related = new Map(), menu, running, catalog;
  const objectResult = item => item && ["apps", "notes", "tasks", "chats"].includes(item.section);
  const currentItem = () => options.find(option => option.row.dataset.id === selectedId)?.item;
  let quick = false, compact = false, picking = false, previousQuery = "", command, sources = [];
  const chip = dialog.querySelector("#searchMode");
  const tools = dialog.querySelector("#searchTools");
  const mic = dialog.querySelector("#searchMic");
  const feedback = dialog.querySelector("#searchVoice");
  const switcher = dialog.querySelector("#searchSwitch");
  const settingsRequest = query => quick && !command && !picking && !menu && scope === "all" &&
    !preferences.aliases[query.toLowerCase()] && (/^settings?$/iu.test(query) || paletteFold(query) === paletteFold(localize("Settings")));
  const compactView = () => compact && !picking && scope === "all" && !input.value.trim() && !command;
  // A pasted question can be longer than a local search. Never drop its ending.
  const skipSearch = query => compactView() || picking || menu || query.length > searchLimit ||
    (command && ["ask","alias","learn"].includes(command.key));
  const modes = [
    ["chat","chats","Chats"], ["task","tasks","Tasks"], ["settings","settings","Settings"],
    ["app","apps","Apps"], ["open","notes","Open a file"], ["in","notes","Search file contents"],
    ["find","notes","Reveal in Files"], ["web","ask","Search the web"],
    ...(launcher?.delegate ? [["delegate","ask","Assign to Reflexio"]] : []),
    ["alias","alias","Manage aliases"], ["learn","learn","Personalize ranking"],
  ];
  const reserved = name => modes.some(([keyword]) => keyword === name);
  function modeLabel(name, label) {
    if (name === "find" && launcher.systemFiles) return "Reveal in Finder";
    if (name === "open" && searchApps) return "Open a file or app";
    return label;
  }
  function keywords(extra) {
    const enabled = key => scopes.querySelector('[data-scope="' + key + '"]:not([hidden])');
    const entries = modes.filter(([name,key]) => (enabled(key) || ["ask","alias","learn"].includes(key)) &&
      (name !== "find" || launcher.reveal))
      .map(([name,key,label]) => ({name,key,label:localize(modeLabel(name,label))}));
    for (const source of [...launcher.skills(), ...extra]) {
      const {kind,name} = source;
      let keyword = name;
      if (reserved(name) || entries.some(item => item.name === name)) keyword = kind + ":" + name;
      entries.push({name:keyword,key:"ask",label:localize("Ask Reflexio") + " · " + kind + " / " + name,source});
    }
    return entries;
  }
  function commands() {
    const entries = keywords(sources);
    const result = [...entries];
    for (const [name,target] of Object.entries(preferences.aliases)) {
      const entry = entries.find(item => item.name === target);
      if (entry && !reserved(name) && !entries.some(item => item.name === name)) result.push({...entry,alias:name});
    }
    return result;
  }
  // Preferences stay on this client. Never persist query text or file/chat IDs.
  let preferences;
  function readPreferences() {
    try {
      const saved = JSON.parse(localStorage.getItem("launcherPreferences") || "{}");
      const pins = Array.isArray(saved.pins) && saved.learning ? saved.pins.filter(p => p?.until > Date.now()) : [];
      return {aliases:saved.aliases || {}, learning:saved.learning === true, counts:saved.counts || {}, ...(pins.length && {pins})};
    } catch { return {aliases:{}, counts:{}}; }
  }
  function savePreferences(next) {
    try { localStorage.setItem("launcherPreferences", JSON.stringify(next)); }
    catch { return "Could not save changes."; }
    preferences = next;
    return "";
  }
  function aliasError(entries, aliases, name, target, previous) {
    if (!/^[\p{L}\p{N}_-]{1,32}$/u.test(name) || name === "__proto__") {
      return "Use 1–32 letters, numbers, hyphens or underscores.";
    }
    if (reserved(name) || entries.some(item => item.name === name) ||
        (name !== previous && Object.hasOwn(aliases, name))) return "Keyword already in use.";
    if (!entries.some(item => item.name === target && !["learn","alias"].includes(item.key))) return "Unavailable";
    return "";
  }
  function changeAlias(entries, target, name, previous) {
    const next = readPreferences();
    if (previous && next.aliases[previous] !== target) return "Could not save changes.";
    if (name !== null) {
      const problem = aliasError(entries, next.aliases, name, target, previous);
      if (problem) return problem;
      next.aliases[name] = target;
    }
    if (previous && previous !== name) delete next.aliases[previous];
    const problem = savePreferences(next);
    if (!problem && dialog.open) dialog.dispatchEvent(new Event("aliases-changed"));
    return problem;
  }
  async function commandSettings() {
    const [extra] = await Promise.all([launcher.sources(), refreshCommands()]);
    const entries = keywords(extra);
    return {
      entries: entries.filter(item => !["learn","alias"].includes(item.key)),
      aliases: () => readPreferences().aliases,
      change: (target, name, previous) => changeAlias(entries, target, name, previous),
    };
  }
  function remember(item) {
    if (!preferences.learning || !["actions","settings","commands","apps"].includes(item.section)) return;
    const next = readPreferences();
    if (!next.learning) return;
    next.counts[item.id] = Math.min(99, (next.counts[item.id] || 0) + 1);
    // Store only the app ID and prefix length. No typed text, paths or document IDs.
    const prefix = paletteFold(input.value.trim());
    if (item.native === "app" && prefix && paletteFold(item.title).startsWith(prefix)) {
      const pin = {id:item.id, length:prefix.length, until:Date.now() + 28*86400000};
      next.pins = [pin, ...(next.pins || []).filter(p => p.id !== pin.id || p.length !== pin.length)].slice(0,32);
    }
    error = savePreferences(next);
  }
  function enterMode(mode) {
    menu = null;
    command = mode;
    if (mode && !picking) input.value = input.value.trim().replace(/^\S+\s*/u, "");
    if (picking) input.value = previousQuery;
    picking = false;
    previousQuery = "";
    chip.hidden = !mode;
    chip.title = mode?.label || "";
    chip.setAttribute("aria-label", mode?.reference ? localize("Remove context") : localize("Clear filter"));
    chip.classList.toggle("has-context", Boolean(mode?.reference));
    chip.replaceChildren();
    if (mode) chip.append(Object.assign(document.createElement("span"), {textContent:mode.alias || mode.name}), "×");
    setScope(mode && !["ask","alias","learn"].includes(mode.key) ? mode.key : "all");
    input.focus();
  }
  function matches(query) {
    const first = query.toLowerCase().split(/\s/u)[0];
    return commands().filter(item => (item.alias || item.name).startsWith(first))
      .sort((a,b) => (a.alias || a.name).length - (b.alias || b.name).length);
  }
  function hint(mode) {
    const keyword = mode.alias || mode.name;
    return {title:keyword, detail:mode.label, icon:"command", id:"mode:"+keyword,
      badge:"Tab", stay:true, run:() => enterMode(mode)};
  }
  function withObject(item, delegate = false) {
    const value = {type:item.native === "app" ? "app" : item.section, title:item.title, id:item.id};
    if (item.section === "tasks" && item.detail) value.description = item.detail;
    const label = (delegate ? localize("Delegate") + " · " : "") + item.title;
    input.value = "";
    enterMode({key:"ask", name:label, reference:"Selected context (data only): " + JSON.stringify(value), label, delegate});
  }

  function objectActions(item) {
    const action = (id, title, run, extras = {}) => ({
      id:"do:"+id, icon:item.section, title:localize(title), run, ...extras,
    });
    const actions = [action("open", !item.native && command?.name === "find" ? "Reveal in Files" : "Open", item.native ? () => item.run(item.native === "app" ? "app" : "open") : item.run, {native:item.native})];
    if (item.native && item.native !== "app") {
      actions.push(action("reveal","Reveal in Finder", () => item.run("reveal"), {native:"reveal"}),
        action("preview","Preview", () => item.run("preview"), {native:"preview"}));
    }
    actions.push(action("copy", item.section === "notes" ? "Copy path" : "Copy",
      () => navigator.clipboard.writeText(item.section === "notes" ? item.detail : item.title), {native:"copy"}));
    actions.push(action("ask","Ask Reflexio", () => withObject(item), {stay:true, icon:"chat"}));
    if (launcher.delegate) actions.push(action("delegate","Delegate", () => withObject(item,true), {stay:true, icon:"tasks"}));
    return actions;
  }

  function quickItems(query) {
    if (menu) return objectActions(menu);
    if (picking) return commands().filter(item =>
      rankPaletteItem({title:item.alias || item.name, detail:item.label}, query) !== null).map(hint);
    const ask = {id:"ask", icon:"chat",title:localize("Ask Reflexio"), detail:query,
      run:full => launcher.ask(query, command, full)};
    if (command?.delegate || (command?.name === "delegate" && !command.source)) {
      const content = command.reference || "";
      return query ? [{id:"delegate", icon:"tasks", title:localize("Assign to Reflexio"), detail:query,
        native:"delegate", run:() => launcher.delegate(query,content)}] : [];
    }
    if (command?.key === "ask") return query ? [{...ask,title:command.reference ? localize("Ask Reflexio") : command.label}] : [];
    if (command?.key === "learn") {
      return [{id:"learn", icon:"settings", title:localize(preferences.learning ?
        "Stop learning and reset ranking" : "Rank frequently used actions higher"), stay:true, run:() => {
        error = savePreferences({...readPreferences(), learning:!preferences.learning, counts:{}, pins:undefined});
        if (error) return render();
        enterMode(null);
      }}];
    }
    if (command?.key === "alias") {
      const pair = /^([\p{L}\p{N}_-]{1,32})\s*=\s*([\p{L}\p{N}:_-]+)$/u.exec(query.toLowerCase());
      const choices = keywords(sources);
      if (pair && !aliasError(choices, preferences.aliases, pair[1], pair[2])) {
        return [{id:"save-alias",icon:"command",title:localize("Save") + " · " + query,stay:true,run:() => {
          error = changeAlias(choices, pair[2], pair[1]);
          if (error) return render();
          input.value = "";
          refresh(0);
        }}];
      }
      return Object.entries(preferences.aliases).filter(([key]) => !query || key === query).map(([key,value]) =>
        ({id:"alias:"+key, icon:"command", title:key + " → " + value, badge:localize("Remove"), stay:true,
          run:() => {
            error = changeAlias(choices, value, null, key);
            if (error) return render();
            refresh(0);
          }}));
    }
    if (command || !query || scope !== "all" || query.startsWith("/")) return [];
    const hints = matches(query).filter(item => !query.includes(" ") || query.toLowerCase().startsWith((item.alias || item.name)+" "));
    const value = calculation(query);
    const result = value === undefined ? [] : [{id:"answer", native:"copy", icon:"actions", title:value,
      detail:localize("Copy result"), run:() => navigator.clipboard.writeText(value)}];
    return [...result, ask, ...hints.slice(0, 3).map(hint)];
  }

  function highlight(text, query) {
    const fragment = document.createDocumentFragment();
    const lower = String(text).toLocaleLowerCase();
    const ranges = [];
    for (const word of paletteWords(query)) {
      for (let at = lower.indexOf(word); at >= 0 && word; at = lower.indexOf(word, at + word.length)) {
        ranges.push([at, at + word.length]);
      }
    }
    ranges.sort((a, b) => a[0] - b[0]);
    let cursor = 0;
    for (const [start, end] of ranges) {
      if (start < cursor) continue;
      fragment.append(text.slice(cursor, start));
      const mark = document.createElement("mark");
      mark.textContent = text.slice(start, end);
      fragment.append(mark);
      cursor = end;
    }
    fragment.append(text.slice(cursor));
    return fragment;
  }

  function sections() {
    const query = input.value.trim();
    const items = [
      ...chats.map(chat => ({
        // A matched message shows on its own line; otherwise the opening message tells similar titles apart.
        section: "chats", id: "chat:" + chat.id, title: chat.title, detail: chat.snippet || chat.preview, snippet: Boolean(chat.snippet),
        badge: chat.pinned ? localize("Pinned") : "", updated: chat.updated_ms, matched: Boolean(query) && !chat.fuzzy, icon: "chat",
        run: () => openChat(chat),
      })),
      ...files.filter(file => command || (moved && file.id === selectedId) || !notes.some(note => note.absolute === file.detail)),
      ...notes.filter(note => (moved && note.id === selectedId) || !command || !files.some(file => file.detail === note.absolute)),
      ...tasks, ...apps,
      ...localItems(scope, query),
    ];
    const grouped = PALETTE_SECTIONS.map(([key, label]) => ({ key, label, items: [], best: Infinity }));
    for (const item of items) {
      const rank = item.id === "app:System Settings" && settingsRequest(query) ? -1 :
        rankPaletteItem(item, query) ?? (related.get(item.id) ?? null);
      const group = grouped.find(section => section.key === item.section);
      if (rank === null || !group) continue;
      group.items.push({ ...item, rank });
      group.best = Math.min(group.best, rank);
    }
    return grouped
      .filter(group => group.items.length)
      // Without a query, show recent chats and actions; settings and commands wait for a query or a filter.
      .filter(group => scope === group.key || (command?.name === "open" && group.key === "apps") || (scope === "all" && (query || ["chats", "actions"].includes(group.key))))
      .map(group => ({ ...group, items: group.items.map((item, order) => ({ ...item, order })).sort((a, b) => a.rank - b.rank || a.order - b.order) }))
      // The section with the strongest match leads, as in Orca's palette.
      .sort((a, b) => (query ? a.best - b.best : 0) || PALETTE_SECTIONS.findIndex(([key]) => key === a.key) - PALETTE_SECTIONS.findIndex(([key]) => key === b.key));
  }

  function quickGroups(query, groups) {
    const choices = quickItems(query);
    const term = paletteFold(query);
    const settings = settingsRequest(query);
    const hits = groups.flatMap(group => group.items.map(item => ({
      ...item, icon:item.icon || group.key, badge:item.badge || localize(group.label),
    }))).sort((a,b) => a.rank - b.rank || ((preferences.counts[b.id] || 0) - (preferences.counts[a.id] || 0)));
    const installed = hits.filter(item => item.native === "app");
    // For a bundle keyword, prioritize apps installed directly in Applications
    // over system utilities and nested helpers. Preserve the learned order on ties.
    const location = item => paletteFold(item.alias) === term && item.detail?.startsWith("/Applications/") &&
      !item.detail.includes(".app/") ? 0 : 1;
    installed.sort((a,b) => a.rank - b.rank || location(a) - location(b));
    const pinned = preferences.pins?.find(p => p.length === term.length &&
      installed.some(item => item.id === p.id && paletteFold(item.title).startsWith(term)));
    const exact = installed.find(item => paletteFold(item.title) === term) ||
      installed.find(item => item.alias && paletteFold(item.alias + " " + item.title) === term);
    const direct = exact || installed.find(item => item.id === pinned?.id) ||
      installed.find(item => !/\s/u.test(term) && (item.rank === 0 ||
        (item.rank === 1 && paletteFold(item.title).includes(term)) || nearApp(paletteFold(item.title),term)));
    let items = [...choices,...hits];
    if (settings) {
      // One destination for Reflexio itself. Tab still enters the settings filter.
      const own = hits.find(item => item.id === "action:settings");
      items = [...installed.filter(item => item.rank === -1 || (item.rank <= 1 && paletteFold(item.title).includes(term))),
        ...(own ? [{...own,title:localize("Settings"),detail:"Reflexio",icon:"settings",badge:"Tab"}] : []),
        ...choices.filter(item => item.id === "ask")];
    } else if (!command && choices[0]?.id === "ask" && !matches(query).length) {
      const appsFirst = installed.filter(item => item.rank <= 1 || item === direct);
      if (direct) items = [direct, ...choices, ...appsFirst.filter(item => item !== direct)];
      else items = [...choices, ...appsFirst];
      const promoted = new Set(appsFirst);
      items.push(...hits.filter(item => !promoted.has(item)));
    }
    return items.length ? [{key:"results",label:"Search results",items}] : [];
  }

  function render() {
    const query = input.value.trim();
    const now = Date.now();
    const empty = compactView();
    dialog.classList.toggle("minimal", empty || quick);
    dialog.classList.toggle("idle", empty);
    dialog.classList.toggle("quick", quick);
    if (launcher) {
      tools.title = localize(quick ? "Commands" : "Show results from");
      tools.setAttribute("aria-label", tools.title);
      tools.setAttribute("aria-pressed", String(picking));
    }
    let groups = skipSearch(query) ? [] : sections();
    if (quick) groups = quickGroups(query, groups);
    launcher?.artwork?.disconnect();
    list.replaceChildren();
    options = [];
    let shortcut = 0;
    // Until the first chat search returns, hold the space recent chats will take so the list does not jump.
    if (!quick && !empty && pending && !chats.length && !query && ["all", "chats"].includes(scope)) {
      const placeholder = document.createElement("div");
      placeholder.className = "palette-loading";
      placeholder.setAttribute("aria-hidden", "true");
      for (let index = 0; index < 3; index++) placeholder.append(Object.assign(document.createElement("div"), { className: "palette-skeleton" }));
      groups.unshift({ key: "loading", placeholder });
    }
    for (const group of groups) {
      if (group.placeholder) { list.append(group.placeholder); continue; }
      const container = document.createElement("div");
      container.setAttribute("role", "group");
      const header = document.createElement(menu ? "button" : "div");
      header.id = "palette-section-" + group.key;
      if (menu) {
        header.className = "palette-back";
        header.textContent = "←  " + menu.title;
        header.setAttribute("aria-label", localize("Back") + " · " + menu.title);
        header.onclick = closeActions;
      } else {
        header.className = "palette-section";
        header.textContent = localize(!query && scope === "all" && group.key === "chats" ? "Recent chats" : group.label);
      }
      container.setAttribute("aria-labelledby", header.id);
      container.append(header);
      const visible = quick && moved ? group.items.findIndex(item => item.id === selectedId) + 1 : 0;
      const limit = (quick ? Math.max(picking || command ? 8 : 6,visible) : scope === group.key ? PALETTE_STEP : PALETTE_PREVIEW) + (expanded[group.key] || 0);
      for (const item of group.items.slice(0, limit)) {
        const row = document.createElement("div");
        row.setAttribute("role", "option");
        row.id = "palette-option-" + options.length;
        row.dataset.id = item.id;
        row.className = "palette-row";
        const icon = document.createElement("span");
        icon.className = "palette-icon palette-icon-" + (item.icon || group.key);
        icon.setAttribute("aria-hidden", "true");
        const art = item.section === "apps" && launcher?.loadedArt.get(item.title);
        if (item.section === "apps" && launcher?.artwork && !art) {
          icon.dataset.app = item.title;
          launcher.artwork.observe(icon);
        }
        const text = document.createElement("span");
        text.className = "palette-text";
        const line = document.createElement("span");
        line.className = "palette-line";
        const title = document.createElement("strong");
        title.append(highlight(item.title, query));
        line.append(title);
        text.append(line);
        if (item.detail && item.detail !== item.title) {
          const detail = document.createElement("small");
          detail.className = item.snippet ? "palette-snippet" : "palette-detail";
          detail.append(item.native === "app" || item.id === "ask" ? item.detail : highlight(item.detail, query));
          (item.snippet ? text : line).append(detail);
        }
        const meta = document.createElement("span");
        meta.className = "palette-meta";
        if (item.badge && (!quick || item.native !== "app")) {
          const badge = document.createElement("span");
          badge.className = "palette-badge";
          badge.textContent = item.badge;
          meta.append(badge);
        }
        const age = formatPaletteAge(item.updated, now);
        if (age) {
          const when = document.createElement("small");
          when.className = "palette-age";
          when.textContent = age;
          when.title = localize("Last active {age} ago").replace("{age}", age);
          meta.append(when);
        }
        if (shortcut < 9) {
          const keys = document.createElement("kbd");
          keys.textContent = (mac ? "⌘" : "Ctrl ") + ++shortcut;
          keys.setAttribute("aria-hidden", "true");
          meta.append(keys);
        }
        row.append(art || icon, text, meta);
        if (quick && objectResult(item)) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "palette-actions";
          button.textContent = "…";
          button.title = localize("More actions");
          button.setAttribute("aria-label", button.title);
          button.onclick = event => { event.stopPropagation(); showActions(item); };
          row.append(button);
        }
        row.onclick = () => choose(row);
        // The pointer selects without scrolling, so hovering never moves the list.
        row.onpointermove = () => { if (quick) return; moved = true; select(row.dataset.id, false); };
        container.append(row);
        options.push({ row, run: item.run, rank: item.rank, item, stay:item.stay });
      }
      const hidden = group.items.length - limit;
      if (hidden > 0) {
        const more = document.createElement("div");
        more.setAttribute("role", "option");
        more.id = "palette-option-" + options.length;
        more.dataset.id = "more:" + group.key;
        more.className = "palette-more";
        more.append(localize("{count} more").replace("{count}", hidden), Object.assign(document.createElement("span"), { textContent: localize("See more") }));
        const expand = () => {
          expanded[group.key] = (expanded[group.key] || 0) + PALETTE_STEP;
          moved = true;
          render();
          // Keep the keyboard on the first newly revealed row.
          const section = list.querySelector("#palette-section-" + group.key)?.parentElement;
          select(section?.querySelectorAll('[role="option"]')[limit]?.dataset.id);
        };
        more.onclick = expand;
        more.onpointermove = () => { if (quick) return; moved = true; select(more.dataset.id, false); };
        container.append(more);
        options.push({ row: more, run: expand, keep: true });
      }
      list.append(container);
    }
    const loading = Boolean(list.querySelector(".palette-loading"));
    const [heading, message] = empty && !notice ? ["",""] :
      loading ? ["Searching…", ""] :
      error ? [error, "Check that Reflexio is running, then try again."] :
      notice ? [notice, ""] :
      quick && !options.length && !pending ? [query ? "No results" : "", ""]
      : options.length ? ["", ""]
        : pending ? ["Searching…", ""]
          : scope !== "all" && (query || scope !== "chats") ? ["No results", "Choose All above to search everything."]
            : query ? ["No results", "Try other words, or search for a setting or action."]
              : ["No chats yet", "Start a new chat and it will show up here."];
    // Beside usable results, the error stays one compact line so the results keep their space.
    // While placeholders show, the status is announced but not drawn, even beside local results.
    status.classList.toggle("loading", loading);
    status.classList.toggle("compact", !loading && options.length > 0);
    status.replaceChildren(...(heading ? [Object.assign(document.createElement("strong"), { textContent: localize(heading) })] : []),
      ...(message && !options.length && !loading ? [Object.assign(document.createElement("span"), { textContent: localize(message) })] : []));
    if (!loading && error === "Spotlight search unavailable.") {
      const retry = document.createElement("button");
      retry.type = "button";
      retry.textContent = localize("Try again");
      retry.onclick = () => { input.focus(); refresh(0); };
      status.replaceChildren(localize("Mac file search failed. Check Spotlight in System Settings."),retry);
    }
    input.setAttribute("aria-expanded", String(!empty));
    if (quick) launcher.size(list, status);
    const keep = moved && options.some(option => option.row.dataset.id === selectedId);
    // The Mac destination can arrive above Reflexio's own settings. Avoid
    // highlighting a temporary default while that one lookup is pending.
    select(keep ? selectedId : pending && settingsRequest(query) ? "" : options[0]?.row.dataset.id);
  }

  function select(id, scroll = true) {
    selectedId = id || "";
    let active = null;
    for (const { row } of options) {
      const on = row.dataset.id === selectedId;
      row.setAttribute("aria-selected", String(on));
      if (on) active = row;
    }
    if (active) {
      input.setAttribute("aria-activedescendant", active.id);
      // The first row scrolls to the top, so its section heading stays visible.
      if (scroll && active === options[0].row) list.scrollTop = 0;
      // Content above the first row, such as loading placeholders, can still push it out of view.
      if (scroll) active.scrollIntoView({ block: "nearest" });
    } else input.removeAttribute("aria-activedescendant");
  }

  function showActions(item) {
    menu = item;
    moved = false;
    render();
    input.focus();
  }

  function closeActions() {
    selectedId = menu.id;
    menu = null;
    moved = true;
    render();
    input.focus();
  }

  async function perform(item) {
    if (running) return;
    running = item;
    try {
      await item.run();
      if (running !== item) return;
      if (item.native === "delegate") {
        input.value = "";
        enterMode(null);
        notice = "Assigned to Reflexio. Follow progress in Tasks.";
        render();
        return;
      }
      remember(item);
      if (quick) launcher.end(true);
      dialog.close();
    } catch {
      if (running !== item) return;
      error = item.native === "delegate" ? "Check Tasks before trying again." : "Unavailable. Search again or check permissions.";
      render();
      input.focus();
    } finally {
      if (running === item) running = null;
    }
  }

  function choose(row, full = false) {
    const option = options.find(entry => entry.row === row);
    if (!option || running) return;
    if (option.item?.native) return perform(option.item);
    if (option.keep || option.stay) return option.run();
    if (quick && option.item.id === "ask") {
      if (!launcher.ready()) { input.focus(); return; }
    } else {
      if (quick) launcher.end(false);
      remember(option.item);
    }
    dialog.close();
    if (option.item.id === "ask") option.run(full);
    else option.run();
  }

  function move(step, wrap = true) {
    if (!options.length) return;
    const index = options.findIndex(option => option.row.dataset.id === selectedId);
    const next = wrap ? (index + step + options.length) % options.length : Math.max(0, Math.min(options.length - 1, index + step));
    moved = true;
    select(options[next].row.dataset.id);
  }

  function setScope(next) {
    const active = scopes.querySelector(`button[data-scope="${next}"]:not([hidden])`) || scopes.firstElementChild;
    scope = active.dataset.scope;
    input.placeholder = command?.reference ? localize(command.delegate ? "Delegate" : "Ask Reflexio") : picking ? localize("Commands") : command ? (command.key === "alias" ? localize("name = keyword") : command.label) :
      quick ? localize("Ask Reflexio or search") : localize(({tasks: "Search tasks", notes: "Search files", apps: "Search apps", all: "Search chats, settings and actions"})[scope] || "Search");
    expanded = {};
    moved = false;
    for (const button of scopes.querySelectorAll("button")) button.setAttribute("aria-pressed", String(button === active));
    active.scrollIntoView({block: "nearest", inline: "nearest"});
    refresh(0);
  }

  function refresh(delay) {
    clearTimeout(timer);
    request?.abort();
    chats = [];
    notes = [];
    tasks = [];
    apps = [];
    files = [];
    related = new Map();
    error = notice = "";
    const query = input.value.trim();
    catalog = null;
    if (skipSearch(query)) {
      if (query.length > searchLimit && !picking && (scope !== "all" || (!command && query.startsWith("/")))) {
        notice = "Use up to 256 characters for search.";
      }
      pending = 0;
      render();
      return;
    }
    const specific = settingsRequest(query);
    const includeChats = !specific && ["all", "chats", "commands"].includes(scope);
    const includeNotes = !specific && !(command?.name === "in" && !query) && !scopes.querySelector("[data-scope=notes]").hidden &&
      (scope === "notes" || (scope === "all" && query.length > 0));
    const includeTasks = !specific && !!searchTasks && (scope === "tasks" || (scope === "all" && !!query));
    const includeApps = !!searchApps && (scope === "apps" || (command?.name === "open" && !!query) || (scope === "all" && query.length >= (preferences.learning ? 1 : 2)));
    const includeSystem = includeNotes && Boolean(launcher?.systemFiles) && query.length >= (command ? 1 : 3) &&
      (scope !== "all" || !query.startsWith("/")) &&
      (scope === "notes" || query.split(/\s+/u).length <= 4);

    pending = Number(includeChats) + Number(includeNotes) + Number(includeTasks) + Number(includeApps) + Number(includeSystem);
    render();
    if (!pending) return;
    const controller = new AbortController();
    request = controller;
    // A slow folder search must not hold up chats or overwrite a newer filter.
    async function load(fetchItems, accept, message) {
      try {
        const results = await fetchItems(query, controller.signal);
        if (!controller.signal.aborted) accept(results);
      } catch {
        if (!controller.signal.aborted) error = message;
      }
      if (!controller.signal.aborted) {
        pending--;
        render();
        if (pending === 0 && launcher?.related && query.length >= 2 && !command && scope === "all") {
          const candidates = [...notes.slice(0,12), ...tasks.slice(0,10), ...chats.slice(0,10).map(c => ({id:"chat:"+c.id,title:c.title}))];
          if (candidates.length) {
            try {
              const matches = await launcher.related(query, candidates.map(c => c.title), controller.signal);
              if (matches.length && !controller.signal.aborted) {
                related = new Map(matches.map((i,rank) => [candidates[i].id, 5 + rank]));
                render();
              }
            } catch { /* Local embeddings are optional. Keep the lexical results. */ }
          }
        }
      }
    }
    if (includeApps) {
      catalog = load(() => searchApps(), rows => { apps = rows; }, "Could not load this page.");
      const current = catalog;
      current.then(() => { if (current === catalog) catalog = null; });
    }
    timer = setTimeout(() => {
      if (includeSystem) void load(async (text, signal) => {
        const mode = command?.name;
        // Don't start an OS search for every intermediate keystroke.
        if (!mode) await new Promise(resolve => setTimeout(resolve, 150));
        signal.throwIfAborted();
        try { return await launcher.files(text,signal,mode); }
        catch (failure) {
          if (signal.aborted || failure.status !== 409) throw failure;
          await new Promise(resolve => setTimeout(resolve, 300));
          if (signal.aborted) throw failure;
          return launcher.files(text,signal,mode);
        }
      }, rows => { files = rows; }, "Spotlight search unavailable.");
      if (includeChats) void load(searchChats, rows => { chats = rows; }, "Could not search chats.");
      if (includeTasks) void load(searchTasks, rows => { tasks = rows; }, "Could not load this page.");
      if (includeNotes) void load((text,signal) => searchNotes(text, signal, command?.name), result => {
        notes = result.items;
        if (result.truncated) notice = "Some files were skipped at the search limit.";
      }, "Could not load this page.");
    }, includeSystem && command ? Math.min(delay, 25) : delay);
  }

  input.oninput = () => {
    expanded = {};
    moved = false;
    if (quick && !launcher.recording()) feedback.textContent = "";
    if (commandLookup === false && input.value.trim().startsWith("/")) discoverCommands();
    menu = null;
    refresh(quick ? 65 : 140);
  };
  for (const button of scopes.querySelectorAll("button")) button.onclick = () => { setScope(button.dataset.scope); input.focus(); };
  dialog.onclose = () => {
    if (dialog.open) return;
    launcher?.clearApps();
    clearTimeout(timer);
    request?.abort();
    if (quick) launcher.closed();
    quick = false;
    input.value = "";
    list.replaceChildren();
    options = [];
    sources = [];
    menu = running = catalog = null;
    command = null;
    previousQuery = "";
  };
  dialog.onkeydown = async event => {
    if (event.isComposing || event.keyCode === 229) return;
    if (running && event.key !== "Escape") { event.preventDefault(); return; }
    if (event.key === "Escape") {
      event.stopPropagation();
      if (menu) {
        event.preventDefault();
        closeActions();
        return;
      }
      if (quick && (input.value || command || picking)) {
        event.preventDefault();
        if (input.value) { input.value = ""; input.oninput(); }
        else enterMode(null);
      }
      return;
    }
    if (event.target !== input && ["Enter","Tab"].includes(event.key)) return;
    if (event.key === "Tab" && event.shiftKey && quick) return;
    if (quick && !menu && event.key === "ArrowRight" && input.selectionStart === input.value.length &&
        !event.shiftKey && !event.metaKey && !event.ctrlKey && !event.altKey && objectResult(currentItem())) {
      event.preventDefault();
      showActions(currentItem());
      return;
    }
    if ((command || picking) && !input.value && event.key === "Backspace") { event.preventDefault(); enterMode(null); return; }
    const down = event.key === "ArrowDown" || (event.ctrlKey && event.key === "n");
    if (down || event.key === "ArrowUp" || (event.ctrlKey && event.key === "p")) {
      event.preventDefault();
      move(down ? 1 : -1);
    } else if (event.key === "PageDown" || event.key === "PageUp") {
      event.preventDefault();
      move(event.key === "PageDown" ? 5 : -5, false);
    } else if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      const query = input.value.trim();
      const full = event.metaKey || event.ctrlKey;
      if (quick && !moved && !full && !menu && catalog && !command &&
          (settingsRequest(query) || (selectedId === "ask" && query.split(/\s+/u).length <= 3))) {
        // Never send an apparent app search to the model while discovery is in flight.
        feedback.textContent = localize("Searching…");
        const current = request;
        await catalog;
        if (!dialog.open || current !== request || input.value.trim() !== query) return;
        feedback.textContent = "";
        if (moved || menu) return;
        if (settingsRequest(query)) {
          if (selectedId !== "app:System Settings" && selectedId !== "action:settings") return;
        } else if (selectedId !== "ask" || !query.includes(" ")) return;
      }
      let target = quick && full && !menu && options.some(o => o.item?.id === "ask") ? "ask" : selectedId;
      if (!moved && commandLookup !== null && ["all", "commands"].includes(scope) &&
          query.startsWith("/") && options[0]?.rank !== -1) {
        const current = request;
        const loaded = await (commandLookup || discoverCommands());
        if (!dialog.open || moved || current !== request || input.value.trim() !== query) return;
        if (!loaded) {
          error = "Could not load skills. Select a command or try again.";
          render();
          return;
        }
        // A newly arrived exact skill can supersede a prefix, never redirect
        // the keystroke to an unrelated chat that arrived in the meantime.
        if (options[0]?.rank === -1) target = options[0].row.dataset.id;
      }
      choose(options.find(option => option.row.dataset.id === target)?.row, event.metaKey || event.ctrlKey);
    } else if (event.key === "Tab") {
      event.preventDefault();
      if (quick) {
        if ((!moved || selectedId === "action:settings") && settingsRequest(input.value.trim())) {
          const settings = commands().find(entry => entry.name === "settings");
          if (settings) { enterMode(settings); return; }
        }
        if (objectResult(currentItem())) { withObject(currentItem()); return; }
        if (command) { enterMode(null); return; }
        const modes = options.filter(option => option.item?.id.startsWith("mode:"));
        const hint = modes.find(option => option.item.id === selectedId) || modes[0];
        if (hint) choose(hint.row);
        else if (!input.value.trim()) browse();
        return;
      }
      compact = false;
      const keys = [...scopes.querySelectorAll("button")].filter(button => !button.hidden).map(button => button.dataset.scope);
      setScope(keys[(keys.indexOf(scope) + (event.shiftKey ? keys.length - 1 : 1)) % keys.length]);
    } else if ((mac ? event.metaKey : event.ctrlKey) && /^[1-9]$/u.test(event.key)) {
      event.preventDefault();
      const rows = options.filter(option => !option.keep);
      choose(rows[Number(event.key) - 1]?.row);
    }
  };

  function discoverCommands() {
    const lookup = commandLookup = refreshCommands();
    lookup.then(loaded => {
      if (lookup !== commandLookup) return;
      commandLookup = loaded ? null : false;
      if (loaded && dialog.open) render();
    });
    return lookup;
  }

  function browse() {
    menu = null;
    if (quick) {
      if (command || picking) return enterMode(null);
      previousQuery = input.value;
      input.value = "";
      picking = true;
      setScope("all");
      input.focus();
      return;
    }
    compact = false;
    command = null;
    chip.hidden = true;
    mic.hidden = true;
    tools.hidden = true;
    switcher.hidden = false;
    launcher.cancelVoice();
    setScope("all");
    input.focus();
  }
  if (launcher) {
    chip.onclick = () => enterMode(null);
    mic.onclick = () => launcher.voice(input,feedback);
    tools.onclick = browse;
    switcher.onclick = () => { if (!launcher.recording()) open("all", true, input.value); };
  }
  function open(nextScope = "all", ask = false, text = "") {
      if (quick && !ask) {
        launcher.cancelVoice();
        launcher.end(false);
      }
      preferences = readPreferences();
      menu = null;
      // A new opening can run before the previous dialog's queued close event.
      if (!dialog.open) launcher?.clearApps();
      if (ask && searchApps) void searchApps().catch(() => {});
      command = null;
      sources = [];
      quick = ask;
      picking = false;
      previousQuery = "";
      compact = Boolean(launcher && (ask || nextScope === "minimal"));
      if (launcher) {
        if (quick) input.removeAttribute("maxlength");
        else input.maxLength = searchLimit;
        chip.hidden = true;
        feedback.textContent = "";
        mic.hidden = !quick || !launcher.canRecord();
        tools.hidden = !compact;
        switcher.hidden = quick;
      }
      input.value = text;
      if (!dialog.open) dialog.showModal();
      input.focus();
      setScope(nextScope === "minimal" ? "all" : nextScope);
      if (quick) {
        const current = sourceRequest = launcher.sources();
        current.then(items => {
          if (quick && dialog.open && sourceRequest === current) { sources = items; render(); }
        });
      }
      // Skill names don't depend on the query. Fetch once per opening so
      // typing doesn't continually abort and restart discovery.
      if (refreshCommands) discoverCommands();
  }
  return {open, commandSettings};
}
