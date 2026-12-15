/* global localize, showMessagePopup */
window.mountNotes = function ({ el, node, openOptions, post, session, select, showChat, chatFind }) {
  const open = el("#openNotes"), page = el("#notesPage"), list = el("#noteList");
  const find = el("#findNotes"), folder = el("#noteFolder"), tag = el("#noteTag");
  const status = el("#notesStatus"), add = el("#newNote"), tabs = [...page.querySelectorAll("[aria-pressed]")];
  const editor = el("#noteEditor"), path = el("#notePath"), text = el("#noteText"), state = el("#noteState");
  const apply = el("#noteApply"), move = el("#noteMove"), source = el("#noteSource");
  const remove = el("#noteDelete"), discard = el("#noteDiscard");
  const filter = el("#noteFilter"), optionsPanel = el("#noteOptions"), search = el("#noteSearch");
  const reader = el("#noteReader"), editButton = el("#noteEdit"), readButton = el("#noteRead");
  let scope, items = [], generation = 0, tab = 0, searchTimer, timer, current;

  function access() {
    open.hidden = !session.workspace;
    if (!session.workspace) {
      generation++;
      clearTimeout(searchTimer);
      items = [];
      list.replaceChildren();
      find.value = "";
      folder.length = tag.length = 1;
      close();
      if (!page.hidden) showChat();
    }
  }
  access();
  new MutationObserver(() => {
    if (page.hidden) open.removeAttribute("aria-current");
    else open.setAttribute("aria-current", "page");
  })
    .observe(page, {attributes: true, attributeFilter: ["hidden"]});
  open.onclick = () => {
    showChat();
    chatFind.close();
    el("#chat").hidden = true;
    page.hidden = false;
    el("#notesTitle").focus();
    void load();
  };
  function options(control, values) {
    const selected = control.value;
    control.length = 1;
    for (const value of [...new Set(values)].sort()) control.add(new Option(value, value));
    if (values.includes(selected)) control.value = selected;
  }
  async function load() {
    clearTimeout(searchTimer);
    if (!session.workspace) return;
    const request = ++generation;
    status.textContent = localize("Loading…");
    add.disabled = true;
    list.replaceChildren();
    try {
      const data = await post("/notes", {op:"list", query:find.value});
      if (request !== generation) return;
      scope = data.scope;
      items = data.items;
      add.disabled = !scope;
      options(folder, items.flatMap(item => {
        const parts = item.path.split("/").slice(0,-1);
        return parts.map((_, i) => parts.slice(0,i+1).join("/"));
      }));
      options(tag, items.flatMap(item => item.tags));
      render();
    } catch (error) {
      if (request === generation) status.textContent = error.message;
    }
  }
  filter.onclick = () => openOptions(optionsPanel, filter);
  el("#noteReset").onclick = () => {
    folder.value = tag.value = "";
    optionsPanel.hidePopover();
    render();
  };
  search.onclick = () => {
    find.hidden = !find.hidden;
    search.setAttribute("aria-expanded", String(!find.hidden));
    if (!find.hidden) find.focus();
    else if (find.value) {
      find.value = "";
      void load();
    }
  };
  find.onkeydown = event => {
    if (event.key === "Escape") {
      event.preventDefault();
      search.click();
      search.focus();
    }
  };
  find.oninput = () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(load, 250);
  };
  tabs.forEach((button, index) => button.onclick = () => {
    tab = index;
    tabs.forEach(t => t.setAttribute("aria-pressed", String(t === button)));
    render();
  });
  folder.onchange = tag.onchange = render;
  function render() {
    filter.classList.toggle("active", !!(folder.value || tag.value));
    const visible = items.filter(item => (!folder.value || item.path.startsWith(folder.value + "/")) &&
      (!tag.value || item.tags.includes(tag.value)) && (tab !== 2 || item.starred));
    visible.sort((a,b) => tab === 1 ? b.modified - a.modified : a.title.localeCompare(b.title));
    status.textContent = visible.length ? "" : localize(scope ? "No notes found" : "Choose a folder in Settings → Notes on the host.");
    list.replaceChildren();
    for (const item of visible) {
      const row = node("div",""), read = node("button",""), star = node("button",item.starred ? "★" : "☆");
      read.append(node("strong",item.title));
      if (item.preview) read.append(node("small",item.preview));
      read.append(node("small",new Date(item.modified * 1000).toLocaleDateString() + " · " + item.path));
      read.onclick = () => edit(item.path);
      star.setAttribute("aria-label",localize("Favorites") + " · " + item.title);
      star.setAttribute("aria-pressed",String(item.starred));
      star.onclick = async () => {
        star.disabled = true;
        try {
          await post("/notes",{op:"star",scope,path:item.path,starred:!item.starred});
          item.starred = !item.starred;
          render();
        } catch (error) { status.textContent = error.message; star.disabled = false; }
      };
      row.append(read,star);
      list.append(row);
    }
  }
  function close() {
    clearTimeout(timer);
    current = null;
    editor.close();
    reader.replaceChildren();
    path.value = text.value = state.textContent = "";
  }
  function showReader(data) {
    reader.innerHTML = data.html;
    if (!reader.querySelector("h1")) reader.prepend(node("h1",current.path.split("/").pop().replace(/\.md$/i,"")));
    text.hidden = move.hidden = remove.hidden = readButton.hidden = true;
    reader.hidden = editButton.hidden = false;
    reader.scrollTop = 0;
    reader.focus();
    state.textContent = "";
  }
  editButton.onclick = () => {
    reader.hidden = editButton.hidden = true;
    text.hidden = remove.hidden = readButton.hidden = false;
    move.hidden = current.linked;
    text.focus();
  };
  add.onclick = () => edit("");
  async function edit(name) {
    clearTimeout(searchTimer);
    path.disabled = false;
    const entry = {scope, path:name, content:"", revision:""};
    current = entry;
    path.value = name || (folder.value ? folder.value + "/" : "");
    path.readOnly = !!name;
    text.value = "";
    reader.hidden = editButton.hidden = readButton.hidden = true;
    text.hidden = text.disabled = !!name;
    apply.hidden = !!name;
    apply.textContent = localize("Create");
    source.hidden = remove.hidden = move.hidden = discard.hidden = true;
    state.textContent = name ? localize("Loading…") : "";
    editor.showModal();
    if (!name) return path.focus();
    try {
      const data = await post("/notes",{op:"read",scope,path:name});
      if (current !== entry) return;
      text.value = data.content;
      // Compare against the textarea's normalized line endings, even on a read-only visit.
      Object.assign(entry,{revision:data.revision, linked:data.linked, source:data.source, content:text.value});
      text.disabled = false;
      source.hidden = !data.source;
      showReader(data);
    } catch (error) { if (current === entry) state.textContent = localize(error.message); }
  }
  function changed() {
    return current && (text.value !== current.content || path.value !== current.path);
  }
  function save() {
    const entry = current;
    clearTimeout(timer);
    if (entry.pending) return entry.pending;
    entry.pending = (async () => {
      while (entry === current && text.value !== entry.content) {
        const content = text.value;
        state.textContent = localize("Saving…");
        const data = await post("/notes",{op:"update",scope:entry.scope,path:entry.path,revision:entry.revision,content});
        entry.revision = data.revision;
        entry.content = content;
      }
      if (current === entry) state.textContent = localize("Saved");
      return true;
    })().catch(error => {
      if (current === entry) { state.textContent = localize(error.message); discard.hidden = false; }
      return false;
    }).finally(() => { entry.pending = null; });
    return entry.pending;
  }
  text.oninput = () => {
    if (!current.path) return;
    clearTimeout(timer);
    state.textContent = localize("Saving…");
    timer = setTimeout(save, 700);
  };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && current?.path && changed()) void save();
  });
  window.addEventListener("beforeunload", event => {
    if (changed() || current?.pending) event.preventDefault();
  });
  move.onclick = () => {
    readButton.hidden = move.hidden = true;
    path.readOnly = apply.hidden = false;
    apply.textContent = localize("Save");
    path.select();
  };
  async function finish(action) {
    const entry = current;
    if (!entry || entry.busy) return;
    if (action === "apply" && (!path.value.trim() || path.value.trim().endsWith("/"))) {
      path.focus();
      return;
    }
    if (action === "close" && !entry.path && !text.value && !path.value) return close();
    entry.busy = true;
    const disabled = text.disabled;
    move.disabled = readButton.disabled = editButton.disabled = text.disabled = path.disabled = true;
    try {
      if (action === "discard" || (action === "close" && !entry.path)) {
        if (!await showMessagePopup(localize("Discard changes") + "?", localize("Discard changes"))) return;
      } else if (entry.revision && !await save()) return;
      if (entry !== current) return;
      const request = {scope:entry.scope,path:entry.path,revision:entry.revision};
      if (action === "read") {
        const data = await post("/notes",{...request,op:"read"});
        if (current !== entry) return;
        if (data.revision !== entry.revision) {
          state.textContent = localize("The note changed. Reopen it before editing.");
          return;
        }
        return showReader(data);
      }
      if (action === "delete") {
        if (!await showMessagePopup(localize("Delete") + " " + entry.path + "?",localize("Delete")) || current !== entry) return;
        await post("/notes",{...request,op:"delete"});
      } else if (action === "apply") {
        const name = path.value.trim();
        const target = /\.md$/i.test(name) ? name : name + ".md";
        if (!entry.path) await post("/notes",{scope:entry.scope,op:"create",path:target,content:text.value});
        else if (target !== entry.path) await post("/notes",{...request,op:"move",target});
      }
      if (entry !== current) return;
      close();
      if (action === "source") await select(entry.source);
      else void load();
    } catch (error) { if (current === entry) state.textContent = localize(error.message); }
    finally {
      entry.busy = false;
      if (current === entry || !current) { text.disabled = disabled; move.disabled = readButton.disabled = editButton.disabled = path.disabled = false; }
    }
  }
  for (const [button,action] of [[readButton,"read"],[remove,"delete"],[source,"source"],[discard,"discard"],[apply,"apply"],[el("#noteClose"),"close"]]) {
    button.onclick = () => finish(action);
  }
  editor.oncancel = event => { event.preventDefault(); void finish("close"); };
  return {access};
};
