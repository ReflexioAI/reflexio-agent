/* exported createSearchPalette, rankPaletteItem, formatPaletteAge */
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
  return String(text || "").normalize("NFKC").toLocaleLowerCase();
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
  const haystack = paletteFold([item.title, item.detail, ...(item.keywords || [])].join(" "));
  if (!item.matched && !words.every(word => haystack.includes(word))) return null;
  if (item.section === "commands" && (title === words.join(" ") ||
      item.keywords?.some(key => key.startsWith("/") && key === words.join(" ")))) return -1;
  if (title.startsWith(words.join(" "))) return 0;
  const titleWords = title.split(/[^\p{L}\p{N}]+/u);
  if (words.every(word => titleWords.some(part => part.startsWith(word)))) return 1;
  return words.every(word => title.includes(word)) ? 2 : 3;
}

function formatPaletteAge(updated, now) {
  if (!updated) return "";
  const minutes = Math.floor((now - updated) / 60000);
  if (minutes < 1) return "<1m";
  if (minutes < 60) return minutes + "m";
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? hours + "h" : Math.floor(hours / 24) + "d";
}

function createSearchPalette({ dialog, input, list, status, scopes, refreshCommands, searchChats, searchNotes, searchTasks, searchApps, localItems, openChat }) {
  const mac = /Mac|iPhone|iPad/u.test(navigator.platform);
  // Until the user moves the selection, it follows the top result as results arrive.
  let scope = "all", expanded = {}, selectedId = "", options = [], moved = false;
  let chats = [], notes = [], tasks = [], apps = [], pending = 0, error = "";
  let timer, request, commandLookup = null;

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
        badge: chat.pinned ? localize("Pinned") : "", updated: chat.updated_ms, matched: Boolean(query), icon: "chat",
        run: () => openChat(chat),
      })),
      ...notes, ...tasks, ...apps,
      ...localItems(scope, query),
    ];
    const grouped = PALETTE_SECTIONS.map(([key, label]) => ({ key, label, items: [], best: 4 }));
    for (const item of items) {
      const rank = rankPaletteItem(item, query);
      const group = grouped.find(section => section.key === item.section);
      if (rank === null || !group) continue;
      group.items.push({ ...item, rank });
      group.best = Math.min(group.best, rank);
    }
    return grouped
      .filter(group => group.items.length)
      // Without a query, show recent chats and actions; settings and commands wait for a query or a filter.
      .filter(group => scope === group.key || (scope === "all" && (query || ["chats", "actions"].includes(group.key))))
      .map(group => ({ ...group, items: group.items.map((item, order) => ({ ...item, order })).sort((a, b) => a.rank - b.rank || a.order - b.order) }))
      // The section with the strongest match leads, as in Orca's palette.
      .sort((a, b) => (query ? a.best - b.best : 0) || PALETTE_SECTIONS.findIndex(([key]) => key === a.key) - PALETTE_SECTIONS.findIndex(([key]) => key === b.key));
  }

  function render() {
    const query = input.value.trim();
    const now = Date.now();
    const groups = sections();
    list.replaceChildren();
    options = [];
    let shortcut = 0;
    // Until the first chat search returns, hold the space recent chats will take so the list does not jump.
    if (pending && !chats.length && !query && ["all", "chats"].includes(scope)) {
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
      const header = document.createElement("div");
      header.className = "palette-section";
      header.id = "palette-section-" + group.key;
      header.textContent = localize(!query && scope === "all" && group.key === "chats" ? "Recent chats" : group.label);
      container.setAttribute("aria-labelledby", header.id);
      container.append(header);
      const limit = (scope === group.key ? PALETTE_STEP : PALETTE_PREVIEW) + (expanded[group.key] || 0);
      for (const item of group.items.slice(0, limit)) {
        const row = document.createElement("div");
        row.setAttribute("role", "option");
        row.id = "palette-option-" + options.length;
        row.dataset.id = item.id;
        row.className = "palette-row";
        const icon = document.createElement("span");
        icon.className = "palette-icon palette-icon-" + (item.icon || group.key);
        icon.setAttribute("aria-hidden", "true");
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
          detail.append(highlight(item.detail, query));
          (item.snippet ? text : line).append(detail);
        }
        const meta = document.createElement("span");
        meta.className = "palette-meta";
        if (item.badge) {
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
        row.append(icon, text, meta);
        row.onclick = () => choose(row);
        // The pointer selects without scrolling, so hovering never moves the list.
        row.onpointermove = () => { moved = true; select(row.dataset.id, false); };
        container.append(row);
        options.push({ row, run: item.run, rank: item.rank });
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
        more.onpointermove = () => { moved = true; select(more.dataset.id, false); };
        container.append(more);
        options.push({ row: more, run: expand, keep: true });
      }
      list.append(container);
    }
    const loading = Boolean(list.querySelector(".palette-loading"));
    const [heading, hint] = loading ? ["Searching…", ""] : error ? [error, "Check that Reflexio is running, then try again."]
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
      ...(hint && !options.length && !loading ? [Object.assign(document.createElement("span"), { textContent: localize(hint) })] : []));
    const keep = moved && options.some(option => option.row.dataset.id === selectedId);
    select(keep ? selectedId : options[0]?.row.dataset.id);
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

  function choose(row) {
    const option = options.find(entry => entry.row === row);
    if (!option) return;
    if (!option.keep) dialog.close();
    option.run();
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
    input.placeholder = localize(({tasks: "Search tasks", notes: "Search files", apps: "Search apps", all: "Search chats, settings and actions"})[scope] || "Search");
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
    error = "";
    const query = input.value.trim();
    const includeChats = ["all", "chats", "commands"].includes(scope);
    const includeNotes = !scopes.querySelector("[data-scope=notes]").hidden &&
      (scope === "notes" || (scope === "all" && query.length > 0));
    const includeTasks = !!searchTasks && (scope === "tasks" || (scope === "all" && !!query));
    const includeApps = !!searchApps && (scope === "apps" || (scope === "all" && query.length >= 2));
    pending = Number(includeChats) + Number(includeNotes) + Number(includeTasks) + Number(includeApps);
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
      }
    }
    timer = setTimeout(() => {
      if (includeChats) void load(searchChats, rows => { chats = rows; }, "Could not search chats.");
      if (includeTasks) void load(searchTasks, rows => { tasks = rows; }, "Could not load this page.");
      if (includeApps) void load(searchApps, rows => { apps = rows; }, "Could not load this page.");
      if (includeNotes) void load(searchNotes, rows => { notes = rows; }, "Could not load this page.");
    }, delay);
  }

  input.oninput = () => {
    expanded = {};
    moved = false;
    if (commandLookup === false && input.value.trim().startsWith("/")) discoverCommands();
    refresh(140);
  };
  for (const button of scopes.querySelectorAll("button")) button.onclick = () => { setScope(button.dataset.scope); input.focus(); };
  dialog.onclose = () => {
    if (dialog.open) return;
    clearTimeout(timer);
    request?.abort();
  };
  dialog.onkeydown = async event => {
    if (event.key === "Escape") { event.stopPropagation(); return; }
    const down = event.key === "ArrowDown" || (event.ctrlKey && event.key === "n");
    if (down || event.key === "ArrowUp" || (event.ctrlKey && event.key === "p")) {
      event.preventDefault();
      move(down ? 1 : -1);
    } else if (event.key === "PageDown" || event.key === "PageUp") {
      event.preventDefault();
      move(event.key === "PageDown" ? 5 : -5, false);
    } else if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      let target = selectedId;
      const query = input.value.trim();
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
      choose(options.find(option => option.row.dataset.id === target)?.row);
    } else if (event.key === "Tab") {
      event.preventDefault();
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

  return {
    open(nextScope = "all") {
      input.value = "";
      if (!dialog.open) dialog.showModal();
      input.focus();
      setScope(nextScope);
      // Skill names don't depend on the query. Fetch once per opening so
      // typing doesn't continually abort and restart discovery.
      if (refreshCommands) discoverCommands();
    },
  };
}
