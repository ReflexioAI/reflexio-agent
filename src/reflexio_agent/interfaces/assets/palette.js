/* exported createSearchPalette, rankPaletteItem, formatPaletteAge */
// One search box for chats, settings, actions and chat commands.
// Chats come from the host's full-text search; the other sections are local.

const PALETTE_SECTIONS = [
  ["chats", "Chats"],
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

// Lower is better: 0 the title starts with the query, 1 every word starts a
// title word, 2 every word is in the title, 3 a word matched only the details,
// keywords or (for chats) the host's message search. null means no match.
function rankPaletteItem(item, query) {
  const words = paletteWords(query);
  if (!words.length) return 3;
  const title = paletteFold(item.title);
  const haystack = paletteFold([item.title, item.detail, ...(item.keywords || [])].join(" "));
  if (!item.matched && !words.every(word => haystack.includes(word))) return null;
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

function createSearchPalette({ dialog, input, list, status, scopes, searchChats, localItems, openChat }) {
  const mac = /Mac|iPhone|iPad/u.test(navigator.platform);
  // Until the user moves the selection, it follows the top result as results arrive.
  let scope = "all", chats = [], chatState = "idle", expanded = {}, selectedId = "", options = [], moved = false;
  let timer, request;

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
        section: "chats", id: "chat:" + chat.id, title: chat.title, detail: chat.snippet,
        badge: chat.pinned ? localize("Pinned") : "", updated: chat.updated_ms, matched: Boolean(query), icon: "chat",
        run: () => openChat(chat),
      })),
      ...localItems(),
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
    for (const group of groups) {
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
        const title = document.createElement("strong");
        title.append(highlight(item.title, query));
        text.append(title);
        const age = formatPaletteAge(item.updated, now);
        if (age) {
          const when = document.createElement("small");
          when.className = "palette-age";
          when.textContent = age;
          when.title = localize("Last active {age} ago").replace("{age}", age);
          title.after(when);
        }
        if (item.detail && item.detail !== item.title) {
          const detail = document.createElement("small");
          detail.className = "palette-detail";
          detail.append(highlight(item.detail, query));
          text.append(detail);
        }
        row.append(icon, text);
        if (item.badge) {
          const badge = document.createElement("span");
          badge.className = "palette-badge";
          badge.textContent = item.badge;
          row.append(badge);
        }
        if (shortcut < 9) {
          const keys = document.createElement("kbd");
          keys.textContent = (mac ? "⌘" : "Ctrl ") + ++shortcut;
          keys.setAttribute("aria-hidden", "true");
          row.append(keys);
        }
        row.onclick = () => choose(row);
        row.onpointermove = () => { moved = true; select(row.dataset.id); };
        container.append(row);
        options.push({ row, run: item.run });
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
        more.onpointermove = () => { moved = true; select(more.dataset.id); };
        container.append(more);
        options.push({ row: more, run: expand, keep: true });
      }
      list.append(container);
    }
    status.textContent = chatState === "error" ? localize("Could not search chats.")
      : options.length ? "" : chatState === "loading" ? localize("Searching…") : query ? localize("No results") : localize("No chats yet");
    const keep = moved && options.some(option => option.row.dataset.id === selectedId);
    select(keep ? selectedId : options[0]?.row.dataset.id);
  }

  function select(id) {
    selectedId = id || "";
    let active = null;
    for (const { row } of options) {
      const on = row.dataset.id === selectedId;
      row.setAttribute("aria-selected", String(on));
      if (on) active = row;
    }
    if (active) {
      input.setAttribute("aria-activedescendant", active.id);
      active.scrollIntoView({ block: "nearest" });
    } else input.removeAttribute("aria-activedescendant");
  }

  function choose(row) {
    const option = options.find(entry => entry.row === row);
    if (!option) return;
    if (!option.keep) dialog.close();
    option.run();
  }

  function move(step) {
    if (!options.length) return;
    const index = options.findIndex(option => option.row.dataset.id === selectedId);
    moved = true;
    select(options[(index + step + options.length) % options.length].row.dataset.id);
  }

  function setScope(next) {
    scope = next;
    expanded = {};
    moved = false;
    for (const button of scopes.querySelectorAll("button")) button.setAttribute("aria-pressed", String(button.dataset.scope === scope));
    render();
  }

  function refreshChats(delay) {
    clearTimeout(timer);
    request?.abort();
    chats = [];
    chatState = "loading";
    render();
    const controller = new AbortController();
    request = controller;
    timer = setTimeout(async () => {
      try {
        chats = await searchChats(input.value.trim(), controller.signal);
        chatState = "idle";
      } catch {
        if (controller.signal.aborted) return;
        chatState = "error";
      }
      if (!controller.signal.aborted) render();
    }, delay);
  }

  input.oninput = () => {
    expanded = {};
    moved = false;
    refreshChats(140);
  };
  for (const button of scopes.querySelectorAll("button")) button.onclick = () => { setScope(button.dataset.scope); input.focus(); };
  dialog.onclose = () => { clearTimeout(timer); request?.abort(); };
  dialog.onkeydown = event => {
    if (event.key === "Escape") { event.stopPropagation(); return; }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      move(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      choose(options.find(option => option.row.dataset.id === selectedId)?.row);
    } else if (event.key === "Tab") {
      event.preventDefault();
      const keys = ["all", ...PALETTE_SECTIONS.map(([key]) => key)];
      setScope(keys[(keys.indexOf(scope) + (event.shiftKey ? keys.length - 1 : 1)) % keys.length]);
    } else if ((mac ? event.metaKey : event.ctrlKey) && /^[1-9]$/u.test(event.key)) {
      event.preventDefault();
      const rows = options.filter(option => !option.keep);
      choose(rows[Number(event.key) - 1]?.row);
    }
  };

  return {
    open(nextScope = "all") {
      input.value = "";
      if (!dialog.open) dialog.showModal();
      input.focus();
      setScope(nextScope);
      refreshChats(0);
    },
  };
}
