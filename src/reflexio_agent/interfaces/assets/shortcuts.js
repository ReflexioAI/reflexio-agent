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
  // Turn a keydown into an Electron accelerator. The physical key keeps Option and Shift from
  // changing the character, and at least one modifier other than Shift is required so a
  // system-wide shortcut never swallows ordinary typing.
  const codeKeys = {Space: "Space", Enter: "Enter", Tab: "Tab", Backspace: "Backspace", Delete: "Delete",
    Home: "Home", End: "End", PageUp: "PageUp", PageDown: "PageDown", ArrowUp: "Up", ArrowDown: "Down",
    ArrowLeft: "Left", ArrowRight: "Right", Minus: "-", Equal: "=", BracketLeft: "[", BracketRight: "]",
    Semicolon: ";", Quote: "'", Comma: ",", Period: ".", Slash: "/", Backquote: "`", Backslash: "\\"};
  function acceleratorFor(event) {
    const code = event.code;
    const key = /^Key[A-Z]$/.test(code) ? code.slice(3) : /^Digit\d$/.test(code) ? code.slice(5)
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
    ["search", "Navigation", "Open search", "K", "Find chats, settings and actions while Reflexio is in front."],
    ["sidebar", "Navigation", "Toggle sidebar", "Shift+S", "Show or hide the sidebar."],
    ["sessions", "Navigation", "View all chats", "Shift+H", "All chats, including archived"],
    ["tasks", "Navigation", "Tasks", "Shift+T", "Open your task list."],
    ["settings", "Navigation", "Open settings", ",", "Manage your preferences."],
    ["dictation", "Voice", "Dictate to Reflexio", "Shift+Space", "Press once to start recording and again to send. The shortcut works while Reflexio Desktop is open, even when another app is active. If you have a draft or a reply is in progress, the transcript stays in the composer for review."],
  ];
  const items = [];
  for (const [id, group, title, suffix, hint] of definitions) {
    if (id === "dictation" ? !bridge || !dictation : !actions[id]) continue;
    const storage = id === "dictation" ? "dictationShortcut" : "shortcut." + id;
    const initial = primary + suffix;
    // Keep existing single dictation shortcuts and the empty (disabled) preference.
    const saved = bridge ? localStorage.getItem(storage) : null;
    const keys = saved === null ? [initial] : saved.split(" ").filter(Boolean);
    items.push({id, group, title, hint, storage, initial, keys});
  }
  const voice = items.find(item => item.id === "dictation");
  // A dictation binding saved before these app defaults existed takes precedence.
  if (voice) {
    for (const item of items) {
      if (item !== voice) item.keys = item.keys.filter(key => !voice.keys.includes(key));
    }
  }
  let group = "All", recording = null, saving = false;
  function matches(item) {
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
      reset.onclick = () => save(item, [item.initial]);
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

  const register = keys => bridge.setDictation(keys.length > 1 ? keys : keys[0] || "").catch(() => false);
  async function save(item, keys, restore = false) {
    if (saving) return;
    saving = true;
    const conflict = new Set(keys).size !== keys.length ||
      items.some(other => other !== item && keys.some(key => other.keys.includes(key)));
    const accepted = !conflict && (item !== voice || await register(keys));
    if (accepted) {
      item.keys = keys;
      if (keys.length === 1 && keys[0] === item.initial) localStorage.removeItem(item.storage);
      else localStorage.setItem(item.storage, keys.join(" "));
    }
    const restored = !restore || (item === voice && accepted) || await register(voice.keys);
    saving = false;
    status.textContent = localize(!restored ? unavailable : accepted ? "Shortcut saved." : conflict ? "Shortcut already in use." : unavailable);
    renderItem(item);
    filter();
    (item.row.hidden ? search : item.row.querySelector("button")).focus({preventScroll: true});
  }
  function record(item, index, button) {
    if (saving || recording) return;
    // Release system bindings while listening, so even a conflicting key reaches the editor.
    if (voice) void register([]);
    recording = {item, index, button};
    status.textContent = "";
    button.classList.add("recording");
    button.textContent = localize("Press keys…");
    button.focus();
    button.onblur = cancel;
  }
  function cancel() {
    if (!recording) return;
    const {item, button} = recording;
    recording = null;
    button.onblur = null;
    if (voice) void register(voice.keys).then(ok => { if (!ok) status.textContent = localize(unavailable); });
    const focused = document.activeElement === button;
    renderItem(item);
    if (focused) item.row.querySelector("button").focus();
  }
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
      void save(item, next, Boolean(voice));
      return;
    }
    if (!key || document.querySelector("dialog[open]:not(#chatSearch), :popover-open")) return;
    const binding = bridge ? key : key.replace(/^(Control|Super)\+/, primary);
    const item = items.find(item => item.keys.includes(binding));
    if (!item || item === voice || (el("#chatSearch").open && item.id !== "search")) return;
    if (!bridge && !["find", "search"].includes(item.id)) return;
    if (["find", "attach"].includes(item.id) && el("#chat").hidden) return;
    if (item.id === "find" && !el("#chat article").childElementCount) return;
    event.preventDefault();
    if (!event.repeat) actions[item.id]();
  }, true);
  if (bridge) {
    el("#shortcutsNav").hidden = false;
    search.oninput = filter;
    el("#shortcutsNav").addEventListener("click", () => {
      search.value = "";
      group = "All";
      filter();
      el("#shortcutsPage").scrollTop = 0;
    });
    render();
    document.addEventListener("interface-language-change", () => { cancel(); render(); });
    if (voice) {
      void register(voice.keys).then(ok => { if (!ok) status.textContent = localize(unavailable); });
      bridge.onDictation(() => {
        if (!recording && !document.querySelector("dialog[open]")) dictation();
      });
    }
  }
  return {showKeys, dictationKey: () => voice?.keys[0]};
}
