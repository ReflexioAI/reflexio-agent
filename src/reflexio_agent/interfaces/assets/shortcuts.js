/* exported setupShortcuts */
function setupShortcuts({el, node, actions, dictation}) {
  const macKeys = navigator.platform.startsWith("Mac");
  const keyLabels = macKeys
    ? {CommandOrControl: "⌘", Control: "⌃", Alt: "⌥", Shift: "⇧", Super: "⌘"}
    : {CommandOrControl: "Ctrl", Control: "Ctrl", Alt: "Alt", Shift: "Shift",
      Super: navigator.platform.startsWith("Win") ? "Win" : "Super"};
  function showKeys(target, accelerator) {
    target.replaceChildren(...accelerator.split("+").map(key => {
      const cap = node("kbd", keyLabels[key] || {Up: "↑", Down: "↓", Left: "←", Right: "→", Plus: "+"}[key] || key);
      cap.title = key;
      return cap;
    }));
  }
  // Follow the keyboard layout for letters. Fall back to the physical key
  // when Option produces a symbol or the layout uses non-Latin characters.
  const codeKeys = {Space: "Space", Enter: "Enter", Tab: "Tab", Backspace: "Backspace", Delete: "Delete",
    Home: "Home", End: "End", PageUp: "PageUp", PageDown: "PageDown", ArrowUp: "Up", ArrowDown: "Down",
    ArrowLeft: "Left", ArrowRight: "Right", Minus: "-", Equal: "=", BracketLeft: "[", BracketRight: "]",
    Semicolon: ";", Quote: "'", Comma: ",", Period: ".", Slash: "/", Backquote: "`", Backslash: "\\"};
  function acceleratorFor(event) {
    const code = event.code;
    const key = /^[a-z]$/i.test(event.key) ? event.key.toUpperCase()
      : /^Key[A-Z]$/.test(code) ? code.slice(3) : /^Digit\d$/.test(code) ? code.slice(5)
      : /^F(?:[1-9]|1\d|2[0-4])$/.test(code) ? code : codeKeys[code];
    if (!key) return null;
    const parts = [];
    if (macKeys ? event.metaKey : event.ctrlKey) parts.push("CommandOrControl");
    if (macKeys && event.ctrlKey) parts.push("Control");
    if (!macKeys && event.metaKey) parts.push("Super");
    if (event.altKey) parts.push("Alt");
    if (!parts.length) return "";
    if (event.shiftKey) parts.push("Shift");
    return [...parts, key].join("+");
  }
  const bridge = window.reflexioShortcuts;
  const search = el("#shortcutSearch"), list = el("#shortcutList"), groups = el("#shortcutGroups");
  const status = el("#dictationShortcutStatus");
  const unavailable = "This shortcut is unavailable. Choose another combination.";
  const primary = "CommandOrControl+";
  const definitions = [
    ["newChat", "Chats", "New chat", "N", "Start a new chat."],
    ["focus", "Chats", "Focus message box", "Shift+O", "Return to the composer."],
    ["attach", "Chats", "Attach a file", "Shift+U", "Choose a file for this chat."],
    ["find", "Chats", "Find in this chat", "F", "Search the current conversation."],
    ["launcher", "Navigation", "Ask Reflexio or search", "Alt+K", bridge ? "Open from any app." : "Open in this tab."],
    ["search", "Navigation", "Open search", "K", "Find chats, settings and actions while Reflexio is in front."],
    ["sidebar", "Navigation", "Toggle sidebar", "Shift+S", "Show or hide the sidebar."],
    ["sessions", "Navigation", "View all chats", "Shift+H", "All chats, including archived"],
    ["newTask", "Navigation", "Add task", "Shift+A", "Tasks"],
    ["newNote", "Navigation", "New note", "Shift+N", "Files"],
    ["tasks", "Navigation", "Tasks", "Shift+T", "Open your task list."],
    ["settings", "Navigation", "Open settings", ",", "Manage your preferences."],
    ["companion", "Voice", "Companion", "Shift+J", "Start voice control"],
    ["voiceChat", "Voice", "New voice chat", "Shift+K", "From any Mac app, start a new chat and speak. Pause to send. Replies play aloud. Press again to end."],
    ["dictation", "Voice", "Dictate to Reflexio", "Shift+Space", "Press once to start recording and again to send. The shortcut works while Reflexio Desktop is open, even when another app is active. If you have a draft or a reply is in progress, the transcript stays in the composer for review."],
  ];
  const searchKeys = ["launcher", "search"];
  const items = [];
  for (const [id, group, title, suffix, hint] of definitions) {
    if (!bridge && id !== "find" && !searchKeys.includes(id)) continue;
    if (id === "dictation" ? !bridge || !dictation : !actions[id]) continue;
    if (id === "launcher" && bridge && !bridge.setLauncher) continue;
    if (id === "companion" && !bridge?.setCompanion) continue;
    if (id === "voiceChat" && !bridge?.setVoiceChat) continue;
    const storage = id === "dictation" ? "dictationShortcut" : "shortcut." + id;
    const initial = primary + suffix;
    // Keep existing single dictation shortcuts and the empty (disabled) preference.
    const saved = bridge || searchKeys.includes(id) ? localStorage.getItem(storage) : null;
    const keys = saved === null ? [initial] : saved.split(" ").filter(Boolean);
    items.push({id, group, title, hint, storage, initial, keys, custom: saved !== null});
  }
  const globals = items.filter(item => bridge && ["dictation", "voiceChat", "launcher", "companion"].includes(item.id));
  const voice = globals.find(item => item.id === "dictation");
  const chat = globals.find(item => item.id === "voiceChat");
  // Saved choices, including legacy dictation bindings, outrank new defaults.
  const claimed = new Set(items.filter(item => item.custom).flatMap(item => item.keys));
  for (const item of items) {
    if (!item.custom && claimed.has(item.initial)) item.keys = [];
  }
  const active = new Map(globals.map(item => [item, []]));
  let group = "All", recording = null, searchOnly = false;
  function busy(value) {
    list.inert = value;
    list.setAttribute("aria-busy", String(value));
  }
  function matches(item) {
    if (searchOnly) return searchKeys.includes(item.id);
    const text = [localize(item.title), localize(item.hint), localize(item.group), ...item.keys,
      ...item.keys.map(key => key.split("+").map(part => keyLabels[part] || part).join("+"))].join(" ");
    return (group === "All" || group === item.group) &&
      text.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase());
  }
  function filter() {
    for (const item of items) item.row.hidden = !matches(item);
    el("#noShortcuts").hidden = items.some(item => !item.row.hidden);
    for (const button of groups.children) button.setAttribute("aria-pressed", String(group === button.dataset.group));
  }
  function control(label, icon, action) {
    const button = node("button", "");
    button.type = "button";
    button.title = localize(label);
    button.setAttribute("aria-label", button.title);
    button.append(el("#shortcutIcons").content.children[icon].cloneNode(true));
    button.onclick = action;
    return button;
  }
  function renderItem(item) {
    const {row, keys, id} = item;
    const info = node("div", ""), bindings = node("div", "");
    const heading = node("h2", localize(item.title)), hint = node("p", localize(item.hint));
    hint.className = "settings-hint";
    info.append(heading, hint);
    for (let index = 0; index < Math.max(1, keys.length); index++) {
      const line = node("div", ""), caps = node("span", "");
      line.className = "shortcut-controls";
      const edit = control(keys.length ? "Edit shortcut" : "Add shortcut", keys.length ? 1 : 0,
        () => record(item, index, edit));
      edit.className = "shortcut-recorder";
      caps.className = "shortcut-keys";
      if (!index) {
        edit.id = id + "Shortcut";
        caps.id = id + "ShortcutKeys";
      }
      if (keys[index]) showKeys(caps, keys[index]);
      else caps.textContent = localize("Not set");
      if (active.has(item) && keys[index] && !active.get(item).includes(keys[index])) {
        caps.append(node("span", localize("Unavailable")));
      }
      edit.prepend(caps);
      edit.setAttribute("aria-label", [edit.title, localize(item.title), caps.textContent].join(" "));
      line.append(edit);
      if (keys.length) {
        if (!index) line.append(control("Add shortcut", 0, event => record(item, keys.length, event.currentTarget)));
        line.append(control("Clear shortcut", 2, () => save(item, keys.filter((_, i) => i !== index))));
      }
      bindings.append(line);
    }
    if (keys.length !== 1 || keys[0] !== item.initial) {
      const reset = node("button", localize("Reset to default"));
      reset.className = "text-button";
      reset.onclick = () => save(item, [item.initial], 0);
      bindings.append(reset);
    }
    row.replaceChildren(info, bindings);
  }
  function render() {
    groups.replaceChildren();
    for (const name of new Set(["All", ...items.map(item => item.group)])) {
      const button = node("button", localize(name));
      button.dataset.group = name;
      button.onclick = () => { group = name; filter(); };
      groups.append(button);
    }
    list.replaceChildren();
    for (const item of items) {
      item.row = node("section", "");
      item.row.className = "shortcut-row";
      item.row.setAttribute("aria-label", localize(item.title));
      renderItem(item);
      list.append(item.row);
    }
    const empty = node("p", localize("No results"));
    empty.id = "noShortcuts";
    list.append(empty);
    filter();
  }

  function register(item, keys) {
    const value = keys.length > 1 ? keys : keys[0] || "";
    if (item.id === "companion") return bridge.setCompanion(value).catch(() => false);
    if (item.id === "launcher") return bridge.setLauncher(value).catch(() => false);
    return (item === chat ? bridge.setVoiceChat(value) : bridge.setDictation(value)).catch(() => false);
  }
  // At launch or after recording, one busy system shortcut should not disable the rest.
  async function restoreGlobals() {
    if (list) busy(true);
    for (const item of globals) {
      const available = [];
      if (await register(item, item.keys)) available.push(...item.keys);
      else if (item.keys.length > 1) {
        for (const key of item.keys) {
          if (await register(item, [...available, key])) available.push(key);
        }
      }
      active.set(item, available);
      if (item.id === "companion") {
        const keys = available.map(key => key.split("+").map(k => keyLabels[k] || k).join(""));
        const button = el("#openCompanion");
        button.title = [localize("Companion"), ...keys, localize("Pausing sends your words to chat. Replies play aloud.")].join(" · ");
        if (item.keys.length && !keys.length && status) status.textContent = localize(unavailable);
      }
      if (list) renderItem(item);
    }
    if (list) busy(false);
  }
  async function save(item, keys, editedIndex = null) {
    if (list.inert) return;
    busy(true);
    const conflict = new Set(keys).size !== keys.length ||
      items.some(other => other !== item && keys.some(key => other.keys.includes(key)));
    // A saved, unavailable key can be removed or left alone during another edit.
    const requested = keys.filter((key, index) => index === editedIndex || !item.keys.includes(key) || active.get(item)?.includes(key));
    const accepted = !conflict && (!active.has(item) || await register(item, requested));
    let restore = item.id === "companion" || (editedIndex !== null && globals.some(other => other !== item || !accepted));
    if (accepted) {
      const custom = keys.length !== 1 || keys[0] !== item.initial;
      try {
        if (!custom) localStorage.removeItem(item.storage);
        else localStorage.setItem(item.storage, keys.join(" "));
      } catch {
        if (active.has(item) || editedIndex !== null) await restoreGlobals();
        busy(false);
        renderItem(item);
        status.textContent = localize("Couldn’t save. Try again.");
        return;
      }
      if (active.has(item)) active.set(item, requested);
      item.keys = keys;
      item.custom = custom;
      // A displaced default becomes available as soon as its owner releases it.
      for (const other of items) {
        if (other.custom || other.keys.length || items.some(entry => entry.keys.includes(other.initial))) continue;
        other.keys = [other.initial];
        if (active.has(other)) restore = true;
        else renderItem(other);
      }
    }
    status.textContent = localize(accepted ? "Shortcut saved." : conflict ? "Shortcut already in use." : unavailable);
    if (restore) await restoreGlobals();
    busy(false);
    renderItem(item);
    filter();
    (item.row.hidden ? search : item.row.querySelector("button")).focus({preventScroll: true});
  }
  function record(item, index, button) {
    if (list.inert || recording) return;
    // Release system bindings while listening, so even a conflicting key reaches the editor.
    for (const binding of globals) void register(binding, []);
    recording = {item, index, button};
    status.textContent = "";
    button.classList.add("recording");
    button.textContent = localize("Press keys…");
    button.focus();
    button.onblur = cancel;
  }
  async function cancel() {
    if (!recording) return;
    const {item, button} = recording;
    recording = null;
    button.onblur = null;
    const focused = document.activeElement === button;
    if (globals.length) await restoreGlobals();
    renderItem(item);
    if (focused) item.row.querySelector("button").focus();
  }
  // The inline task editor can remain open inside a hidden Tasks page.
  const blockingDialog = () => [...document.querySelectorAll("dialog[open]:not(#chatSearch)")]
    .some(dialog => dialog.getClientRects().length);
  document.addEventListener("keydown", event => {
    if (event.isComposing || event.defaultPrevented || event.getModifierState("AltGraph")) return;
    const key = acceleratorFor(event);
    if (recording) {
      event.preventDefault();
      event.stopPropagation();
      if (event.key === "Escape") return cancel();
      if (event.repeat || ["Meta", "Control", "Alt", "Shift", "CapsLock", "Fn"].includes(event.key)) return;
      if (!key) {
        status.textContent = localize(macKeys ? "Include a modifier key such as Command, Control or Alt."
          : "Include a modifier key such as Ctrl or Alt.");
        return;
      }
      if (/^CommandOrControl\+(?:[ACVXZQWR]|Tab|Space)$/.test(key)) {
        status.textContent = localize(unavailable);
        return;
      }
      const {item, index, button} = recording;
      recording = null;
      button.onblur = null;
      const next = item.keys.slice();
      next[index] = key;
      void save(item, next, index);
      return;
    }
    const slash = event.key === "/" && !event.ctrlKey && !event.metaKey && !event.altKey;
    if (slash && (el("#chatSearch").open || document.activeElement?.closest(
      "input, textarea, select, [contenteditable], [role=textbox], [role=combobox]"
    ))) return;
    if (!slash && !key && bridge) return;
    if (blockingDialog() || document.querySelector(":popover-open")) return;
    if (slash) {
      event.preventDefault();
      event.stopPropagation();
      if (!event.repeat) actions.search();
      return;
    }
    let item = items.find(item => item.keys.includes(key));
    // Retain Ctrl/Meta equivalents for default browser shortcuts on mixed keyboards.
    if (!bridge && !item && !event.shiftKey && (event.ctrlKey || event.metaKey)) {
      const fallback = primary + (event.altKey ? "Alt+" : "") + event.key.toUpperCase();
      item = items.find(item => !item.custom && item.keys.includes(fallback));
    }
    if (!item || active.has(item)) return;
    // Within the palette preserve its navigation keys, including numbered results.
    if (el("#chatSearch").open && (!searchKeys.includes(item.id) ||
        /^(?:Enter|Tab|Escape|ArrowUp|ArrowDown|[1-9])$/.test(event.key))) return;
    if (["find", "attach"].includes(item.id) && el("#chat").hidden) return;
    if (item.id === "find" && !el("#chat article").childElementCount) return;
    event.preventDefault();
    event.stopPropagation();
    if (!event.repeat) actions[item.id]();
  }, true);
  if (list) {
    el("#shortcutsNav").hidden = !bridge;
    search.oninput = filter;
    // Both pages use the same recorder, conflict checks and registration state.
    function showBindings(onlySearch) {
      searchOnly = onlySearch;
      const parent = el(searchOnly ? "#searchBindings" : "#allBindings");
      parent.append(status, list);
      status.textContent = "";
      search.value = "";
      group = "All";
      filter();
      parent.closest("main").scrollTop = 0;
    }
    el("#shortcutsNav").addEventListener("click", () => showBindings(false));
    el("#searchSettingsNav").addEventListener("click", () => showBindings(true));
    render();
    document.addEventListener("interface-language-change", () => { cancel(); render(); });
  }
  if (globals.length) void restoreGlobals();
  if (bridge?.onLauncher) bridge.onLauncher(() => {
    if (!recording && !blockingDialog() && !document.querySelector(":popover-open")) actions.launcher(true);
  });
  if (chat) bridge.onVoiceChat(() => {
    if (!recording) void actions.voiceChat();
  });
  if (bridge && voice) {
      bridge.onDictation(target => {
        if (!recording && !el("#chatSearch").open && !blockingDialog()) dictation(target);
        else if (target) void window.reflexioInsert("cancel");
      });
  }
  return {showKeys, dictationKey: () => active.get(voice)?.[0]};
}
