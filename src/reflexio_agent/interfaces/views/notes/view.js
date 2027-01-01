/* global localize, showMessagePopup */
window.mountNotes = function ({ bindRefresh, closeButton, local, openWorkspaceFile, draft, el, node, openOptions, post, session, select, showChat, chatFind }) {
  const open = el("#openNotes"), page = el("#notesPage"), list = el("#noteList");
  const find = el("#findNotes"), folder = el("#noteFolder"), tag = el("#noteTag");
  const status = el("#notesStatus"), add = el("#newNote"), tabs = [...page.querySelectorAll("#noteFilters button")];
  const editor = el("#noteEditor"), path = el("#notePath"), text = el("#noteText"), state = el("#noteState");
  const apply = el("#noteApply"), move = el("#noteMove"), source = el("#noteSource");
  const remove = el("#noteDelete"), discard = el("#noteDiscard");
  const heading = el("#noteTitle");
  const tools = el("#noteTools"), insertMenu = el("#noteInsert"), linkDialog = el("#noteLink");
  const actions = el("#noteActions"), preview = el("#notePreview");
  const library = el("#noteLibrary"), sidebar = el("#sidebar"), panel = el("#noteSidebar");
  const title = el("#notesTitle"), chatBack = el("#noteChatBack");
  const filter = el("#noteFilter"), optionsPanel = el("#noteOptions"), search = el("#noteSearch");
  const reader = el("#noteReader"), editButton = el("#noteEdit"), readButton = el("#noteRead");
  let scope, items = [], generation = 0, tab = 0, searchTimer, timer, current;

  const flow = el("#noteFlow"), body = el("#flowBody"), feedback = el("#flowState");
  const connections = el("#noteConnections"), collections = el("#noteCollections");
  const hint = node("div",""), ask = el("#askNotes"), review = el("#reviewNotes");
  hint.id = "noteHint";
  draft.after(hint);
  let flowVersion = 0, hintTimer, dismissed = false;
  const request = (op, fields = {}) => post("/notes",{op,scope,...fields});
  function button(title, action, primary = false) {
    const control = node("button",localize(title));
    control.type = "button";
    control.classList.toggle("primary",primary);
    control.onclick = async () => {
      const version = flowVersion;
      control.disabled = true;
      try { await action(); }
      catch (error) { if (version === flowVersion) feedback.textContent = localize(error.message); }
      finally { control.disabled = false; }
    };
    return control;
  }
  function field(title, control) {
    const label = node("label",localize(title));
    label.append(control);
    return label;
  }
  function resetFlow() {
    flowVersion++;
    body.replaceChildren();
    feedback.textContent = "";
  }
  function start(title) {
    resetFlow();
    el("#flowTitle").textContent = localize(title);
    if (!flow.open) flow.showModal();
    flow.scrollTop = 0;
    return flowVersion;
  }
  el("#flowClose").onclick = () => flow.close();
  flow.onclose = () => { resetFlow(); void updateReviewCount(); };
  function row(...children) {
    const group = node("div","");
    group.className = "notes-row";
    group.append(...children);
    return group;
  }
  function noteTitle(name) { return name.replace(/\.md$/i,""); }
  function wiki(name) { return "[[" + noteTitle(name) + "]]"; }
  async function showPassage(hit) {
    await edit(hit.path,"read",hit.scope || scope);
    if (current?.path !== hit.path || scroll.hidden) return;
    if (hit.revision && current.revision !== hit.revision) {
      state.textContent = localize("The note changed. Reopen it before editing.");
    } else if (hit.passage) {
      const excerpt = node("blockquote",hit.passage);
      reader.prepend(excerpt);
      excerpt.scrollIntoView({block:"nearest"});
    }
  }

  async function connect(entry) {
    connections.hidden = true;
    try {
      const info = await request("suggest",{scope:entry.scope,path:entry.path});
      if (entry !== current || scroll.hidden) return;
      connections.replaceChildren();
      function insert(value) {
        showEditor();
        text.value += "\n\n" + value;
        text.dispatchEvent(new Event("input"));
      }
      const linked = new Set(Array.from(reader.querySelectorAll("[data-wiki]"), link => noteTitle(link.dataset.wiki)));
      const titles = new Map(items.map(item => [item.path,item.title]));
      const labels = new Map(), counts = new Map();
      for (const name of new Set([...info.backlinks,...info.related])) {
        const display = name.endsWith(".md") ? titles.get(name) || noteTitle(name) : name;
        labels.set(name,display);
        counts.set(display,(counts.get(display) || 0) + 1);
      }
      const reserved = new Set(counts.keys());
      for (const [name,display] of labels) {
        if (counts.get(display) === 1) continue;
        const path = noteTitle(name);
        const base = path.endsWith("/" + display) ? path : display + " · " + path;
        let label = base;
        for (let i = 2; reserved.has(label); i++) label = base + " (" + i + ")";
        labels.set(name,label);
        reserved.add(label);
      }
      function reference(name, related) {
        const title = noteTitle(name);
        const open = button("",() => edit(name,"read",entry.scope));
        const label = labels.get(name);
        open.textContent = label;
        open.title = name;
        open.className = "note-reference";
        // A wiki delimiter would silently redirect the inserted link.
        if (!related || linked.has(title) || !name.endsWith(".md") || /[#|[\]]/.test(title) ||
            /\.md$/i.test(title)) return open;
        const add = button("+",() => insert(wiki(name)));
        add.title = localize("Add link") + " · " + label;
        add.setAttribute("aria-label",add.title);
        const pair = node("span","");
        pair.className = "note-reference-pair";
        pair.append(open,add);
        return pair;
      }
      for (const [title,names,related] of [["Backlinks",info.backlinks,false],["Related notes",info.related,true]]) {
        if (names.length) connections.append(row(node("strong",localize(title)),
          ...names.map(name => reference(name,related))));
      }
      const inferred = items.find(item => item.path === entry.path)?.inferred || [];
      const additions = [...new Set([...info.tags,...inferred])].map(t => "#" + t)
        .filter(value => !entry.content.includes(value));
      if (additions.length) connections.append(row(node("strong",localize("Add")),
        ...additions.map(value => button(value,() => insert(value)))));
      connections.hidden = !connections.childElementCount;
    } catch (error) { if (current === entry) state.textContent = localize(error.message); }
  }

  function addCapture(section,event) {
    const saveButton = button("Save to Notes",() => {
      const selection = window.getSelection();
      const selected = section.contains(selection?.anchorNode) && section.contains(selection.focusNode)
        ? selection.toString().trim() : "";
      return capture(selected || event.data,session.id);
    });
    saveButton.title = saveButton.textContent;
    saveButton.setAttribute("aria-label",saveButton.title);
    saveButton.dataset.saveNote = "";
    saveButton.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 3h14v18l-7-5-7 5z"/></svg>';
    saveButton.onmousedown = e => e.preventDefault();
    saveButton.hidden = !session.workspace;
    section.querySelector(".reply-actions").append(saveButton);
  }
  async function capture(content,sourceId) {
    const version = start("Save to Notes");
    feedback.textContent = localize("Loading…");
    const data = await request("list");
    if (version !== flowVersion) return;
    if (!data.scope) {
      feedback.textContent = localize("Choose a folder in Settings → Files on the host.");
      return;
    }
    const info = await request("suggest",{scope:data.scope,content});
    if (version !== flowVersion) return;
    feedback.textContent = "";
    const target = node("select",""), name = node("input",""), snippet = node("textarea","");
    target.add(new Option(localize("Inbox"),""));
    target.add(new Option(localize("New note"),"new"));
    for (const item of data.items) target.add(new Option(item.path,item.path));
    name.value = info.target;
    snippet.value = content;
    const newPath = field("Note path",name);
    const saveButton = button("Save",async () => {
      const selected = data.items.find(item => item.path === target.value);
      const dest = selected?.path || (target.value ? name.value : "Inbox/" + new Date().toISOString().replace(/:/g,"-") + ".md");
      const excerpt = snippet.value + (sourceId ? "\n\n" + localize("Source chat") + " · " + sourceId : "");
      if (selected) {
        const previous = await request("read",{scope:data.scope,path:dest,render:false});
        if (version !== flowVersion) return;
        await request("update",{scope:data.scope,path:dest,revision:selected.revision,content:previous.content+"\n\n"+excerpt});
      } else await request("create",{scope:data.scope,path:dest,content:excerpt});
      if (version === flowVersion) {
        body.replaceChildren(node("strong",localize("Saved") + " · " + dest));
        if (!page.hidden) void load();
      }
    },true);
    target.onchange = () => { newPath.hidden = target.value !== "new"; };
    newPath.hidden = true;
    snippet.oninput = () => { saveButton.disabled = !snippet.value.trim(); };
    body.append(field("Save to",target),newPath,field("Excerpt",snippet),
      row(...[...info.tags.map(t => "#"+t),...info.related.map(wiki)].map(value =>
        button("+ " + value,() => { if (!snippet.value.includes(value)) snippet.value += "\n\n"+value; }))),saveButton);
  }

  async function askNotes(initial = "", mode = "ask", preselect = []) {
    const version = start("Ask Notes");
    const existingTopic = mode === "topic" ? preselect[0] : null;
    feedback.textContent = localize("Loading…");
    let catalog;
    try { catalog = await request("list"); }
    catch (error) {
      if (version === flowVersion) feedback.textContent = error.message;
      return;
    }
    if (version !== flowVersion) return;
    if (catalog.scope !== scope || preselect.some(path => !catalog.items.some(item => item.path === path))) {
      feedback.textContent = localize("Reopen Notes and try again.");
      return;
    }
    feedback.textContent = "";
    const question = node("input",""), choices = node("div",""), output = node("div","");
    const operation = node("select","");
    for (const [key,title] of [["ask","Ask a question"],["topic","Update a topic"],["audit","Check for conflicts"]]) {
      operation.add(new Option(localize(title),key));
    }
    operation.value = mode;
    question.value = initial;
    const selected = new Map();
    let pending = false;
    function validate() {
      run.disabled = pending || !selected.size || selected.size>8 || !question.value.trim();
    }
    const run = button("Generate",async () => {
      const op = operation.value, query = question.value.trim();
      const sources = Object.fromEntries(selected);
      feedback.textContent = localize("Loading…");
      output.replaceChildren();
      pending = true;
      choices.inert = question.disabled = operation.disabled = true;
      const result = await request(op,{sources,query}).finally(() => {
        choices.inert = question.disabled = operation.disabled = pending = false;
      });
      if (version !== flowVersion) return;
      feedback.textContent = "";
      const answer = node("p","");
      for (const piece of result.answer.split(/(\[\d\])/)) {
        const hit = result.sources[Number(piece[1])-1];
        answer.append(/^\[\d\]$/.test(piece) && hit ? button(piece,() => showPassage(hit)) : piece);
      }
      if (op !== "topic") output.append(answer);
      for (const [i,hit] of result.sources.entries()) output.append(button("["+(i+1)+"] "+hit.path,() => showPassage(hit)));
      const title = query.replace(/[^\p{L}\p{N} -]/gu,"").trim().slice(0,80);
      const target = existingTopic || "Topics/"+title+".md";
      const prior = catalog.items.find(item => item.path === target);
      const markdown = result.answer + "\n\n" + result.sources.map((hit,i) =>
        "["+(i+1)+"] "+(op === "topic" && hit.path === target ? localize("Previous version") : wiki(hit.path))).join("\n");
      if (op === "topic") topicDraft(title,target,prior,markdown,output,version);
      else output.append(button("Save to Notes",() => capture(markdown,"")));
      output.scrollIntoView({block:"nearest"});
    },true);
    const refresh = () => {
      selected.clear();
      choices.replaceChildren();
      const query = question.value.trim().toLowerCase();
      const matches = new Set(catalog.items.filter(item => (item.path+" "+item.preview).toLowerCase().includes(query)));
      const candidates = [...matches,...catalog.items.filter(item => !matches.has(item))];
      for (const item of candidates) {
        const box = node("input","");
        box.type = "checkbox";
        box.onchange = () => {
          if (box.checked) selected.set(item.path,item.revision);
          else selected.delete(item.path);
          validate();
        };
        box.value = item.path;
        if (preselect.includes(item.path)) {
          box.checked = true;
          selected.set(item.path,item.revision);
        }
        const label = field(item.title,box);
        label.prepend(box);
        label.title = item.path;
        if (item.path.includes("/")) label.append(node("small",item.path.slice(0,item.path.lastIndexOf("/"))));
        choices.append(label);
      }
      validate();
    };
    refresh();
    choices.className = "note-sources";
    let searchTimer;
    question.oninput = () => {
      validate();
      clearTimeout(searchTimer);
      const query = question.value.trim();
      if (query.length < 3) return;
      searchTimer = setTimeout(async () => {
        if (version !== flowVersion) return;
        try {
          const hits = await request("find",{query});
          if (hits.scope !== scope || version !== flowVersion || query !== question.value.trim()) return;
          const order = new Map(hits.items.map((hit,i) => [hit.path,i]));
          for (const label of choices.children) {
            const rank = order.get(label.querySelector("input").value);
            label.style.order = rank ?? 9;
            label.classList.toggle("suggested",rank !== undefined);
          }
          choices.scrollTop = 0;
        } catch (error) { if (version === flowVersion) feedback.textContent = error.message; }
      },350);
    };
    body.append(field("Action",operation),field("Question or topic",question),
      node("small",localize("Choose up to eight notes. Your AI provider receives the question and excerpts, then checks the claims in a second request.")),
      choices,run,output);
    question.focus();
  }

  function topicDraft(title,target,prior,markdown,output,version) {
    if (!prior && !title) {
      feedback.textContent = localize("Enter a topic name.");
      return;
    }
    const proposal = node("textarea","");
    proposal.value = markdown;
    output.append(field(target,proposal),button(prior ? "Append update" : "Create topic",async () => {
      let previous;
      if (prior) previous = await request("read",{path:target,render:false});
      if (version !== flowVersion) return;
      const content = (previous ? previous.content+"\n\n## "+new Date().toISOString().slice(0,10) : "# "+title)+"\n\n"+proposal.value;
      const result = await request(prior ? "update" : "create",{path:target,revision:prior?.revision,content});
      if (version === flowVersion) saved(target,result.revision,previous);
    },true));
  }
  function saved(name,revision,previous) {
    body.replaceChildren(node("strong",localize("Saved")+" · "+name),button("Undo",async () => {
      await request(previous ? "update" : "delete",{path:name,revision,content:previous?.content});
      flow.close();
      void load();
    }));
    void load();
  }

  async function reviewNotes() {
    const version = start("Review");
    feedback.textContent = localize("Loading…");
    const data = await request("review");
    if (version !== flowVersion) return;
    feedback.textContent = "";
    body.append(button("Check for conflicts",() => askNotes("","audit")));
    const low = issue => Number(issue.kind === "Unlinked note");
    for (const issue of data.items.sort((a,b) => low(a)-low(b))) {
      const key = "note-dismissed/"+issue.id;
      if (localStorage.getItem(key)) continue;
      const card = node("section","");
      card.append(node("strong",localize(issue.kind)),node("p",issue.path));
      if (issue.detail) card.append(node("small",issue.detail));
      const controls = row(button("Open note",() => edit(issue.path)),
        button("Dismiss",() => {
          localStorage.setItem(key,"1");
          card.replaceChildren(button("Undo",() => { localStorage.removeItem(key); return reviewNotes(); }));
        }));
      if (issue.other) controls.prepend(button(issue.other,() => edit(issue.other,"read")));
      if (issue.kind === "Updated source") {
        controls.prepend(button("Update a topic",() =>
          askNotes(issue.path.slice(7,-3),"topic",[issue.path,issue.other])));
      } else if (issue.kind === "Ready to archive") {
        const target = "Archive/"+issue.path;
        controls.prepend(button("Archive",async () => {
          await request("move",{path:issue.path,revision:issue.revision,target});
          body.replaceChildren(node("strong",target),button("Undo",async () => {
            await request("move",{path:target,revision:issue.revision,target:issue.path});
            flow.close();
            void load();
          }));
          void load();
        }));
      } else if (issue.kind === "Broken link" && issue.other) {
        controls.prepend(button("Repair link",async () => {
          const previous = await request("read",{path:issue.path,render:false});
          if (version !== flowVersion) return;
          if (previous.revision !== issue.revision) throw new Error("The note changed. Reopen it before editing.");
          const content = previous.content.replace(/(?<!!)\[\[([^\]\n|#]+)([#|][^\]\n]*)?\]\]/g,
            (match,name,suffix) => {
              if (name.replace(/\.md$/,"") !== issue.detail) return match;
              const target = name.endsWith(".md") ? issue.other : issue.other.replace(/\.md$/,"");
              return "[[" + target + (suffix || "") + "]]";
            });
          if (content===previous.content) return edit(issue.path);
          const result = await request("update",{path:issue.path,revision:issue.revision,content});
          if (version === flowVersion) saved(issue.path,result.revision,previous);
        }));
      } else if (["Duplicate","Repeated passage","Possible conflict"].includes(issue.kind)) {
        controls.prepend(button("Review merge",() => askNotes(localize("Compare these notes and suggest a consolidated version."),"audit",[issue.path,issue.other])));
      }
      card.append(controls);
      body.append(card);
    }
    if (body.childElementCount === 1) feedback.textContent = localize("Nothing to review.");
  }
  async function updateReviewCount() {
    const active = scope;
    if (!active || page.hidden || !session.workspace || document.hidden) return;
    try {
      const data = await request("review");
      if (active !== scope || !session.workspace) return;
      const count = data.items.filter(issue => !localStorage.getItem("note-dismissed/"+issue.id)).length;
      review.textContent = localize("Review") + (count ? " · "+count : "");
    } catch { review.textContent = localize("Review"); }
  }
  setInterval(updateReviewCount, 300000);
  review.onclick = () => reviewNotes().catch(error => { feedback.textContent = error.message; });
  ask.onclick = () => askNotes(find.value);
  for (const [i,name] of ["Inbox","Topics","Archive"].entries()) {
    const tabButton = collections.children[i];
    tabButton.onclick = () => {
      folder.value = folder.value === name ? "" : name;
      tag.value = "";
      tabs[0].click();
    };
    tabButton.dataset.folder = name;
  }
  const opt = el("#suggestDraft");
  opt.checked = localStorage.noteHints === "on";
  opt.onchange = () => {
    localStorage.noteHints = opt.checked ? "on" : "off";
    hint.replaceChildren();
    clearTimeout(hintTimer);
  };
  draft.addEventListener("input",() => {
    clearTimeout(hintTimer);
    hint.replaceChildren();
    const query = draft.value.trim(), view = session.view;
    if (!query) dismissed = false;
    if (!opt.checked || !session.workspace || dismissed || query.length < 12 || query.startsWith("/") || query.includes("[[")) return;
    hintTimer = setTimeout(async () => {
      try {
        const result = await request("find",{query:query.slice(0,500)});
        if (!opt.checked || view !== session.view || query !== draft.value.trim() || !session.workspace || dismissed) return;
        const hit = result.items[0];
        if (!hit || hit.score < .78 || !hit.passage) return;
        hint.replaceChildren(node("span",localize("Related note")),
          button(hit.path,() => showPassage({...hit,scope:result.scope})),
          button("Include",async () => {
            const data = await request("read",{scope:result.scope,path:hit.path,render:false});
            if (!session.workspace || view !== session.view || query !== draft.value.trim() || data.revision !== hit.revision || dismissed) return;
            dismissed = true;
            draft.value += "\n\n"+wiki(hit.path)+"\n> "+hit.passage.replaceAll("\n","\n> ");
            draft.dispatchEvent(new Event("input"));
            draft.focus();
          }),button("Dismiss",() => { dismissed = true; hint.replaceChildren(); }));
      } catch { /* A disconnected vault must never interrupt typing. */ }
    },650);
  });

  // Files use the connected folder. A layout change leaves the note editor mounted.
  const views = el("#fileViews"), shelf = el("#fileShelf"), rows = el("#fileRows");
  const fileStatus = el("#fileStatus"), fileInput = el("#fileInput"), fileFolder = el("#fileFolder");
  const fileQuery = el("#fileQuery"), fileSort = el("#fileSort");
  let fileMode = "notes", files = [], shelfNotes = [], fileVersion = 0, truncated = false;
  let navigation = 0;
  const fileViews = [...views.children];
  function displayMode(mode) {
    if (mode !== "notes" && changed()) void save();
    navigation++;
    fileMode = mode;
    const writing = mode === "notes";
    page.classList.toggle("file-overview", !writing);
    shelf.hidden = writing;
    for (const choice of fileViews) choice.setAttribute("aria-pressed", String(choice.dataset.files === mode));
    placeLibrary();
  }
  let allowed = false, folderPath = "";
  const allow = el("#allowFiles");
  function fileAccess(enabled) {
    allowed = !!(session.workspace && scope && enabled);
    for (const control of tools.querySelectorAll("[data-tool=photo],[data-tool=camera],[data-tool=file]"))
      control.hidden = !allowed;
    el("#fileTools").hidden = !allowed;
    el("#fileAccess").hidden = allowed;
    if (allowed) return;
    fileVersion++;
    thumbnails.disconnect();
    files = shelfNotes = [];
    rows.replaceChildren();
    fileFolder.length = 1;
    fileSort.selectedIndex = 0;
    fileQuery.value = fileStatus.textContent = "";
    allow.hidden = !local || !scope || !folderPath;
    el("#fileAccessPath").textContent = allow.hidden ? "" : folderPath;
    el("#fileAccessHint").textContent = localize(!scope
      ? "Choose a folder in Settings → Files on the host."
      : allow.hidden ? "Only notes are shared. Open Files on the host to allow access."
      : "Devices with full workspace access will be able to search, preview, download and add files in this folder and its subfolders. You can limit access again in Manage folder.");
  }
  document.addEventListener("folder-access", ({detail}) => {
    const previous = allowed;
    fileAccess(scope === detail.scope && detail.files);
    if (previous !== allowed && allowed && fileMode !== "notes" && !page.hidden) void showFiles(fileMode);
  });
  document.addEventListener("interface-language-change", () => {
    if (!allowed) fileAccess(false);
  });
  allow.onclick = async () => {
    const target = scope;
    allow.disabled = true;
    try {
      const result = await post("/vault", {action:"files", scope:target, enabled:true});
      if (scope === target) document.dispatchEvent(new CustomEvent("folder-access", {detail:result}));
    } catch (error) {
      if (scope === target) fileStatus.textContent = localize(error.message);
    } finally { allow.disabled = false; }
  };
  function fileKind(item) {
    if (!item.mime) return "documents";
    return item.mime.startsWith("audio/") ? "audio" : "gallery";
  }
  function renderFiles() {
    thumbnails.disconnect();
    const version = fileVersion;
    const words = fileQuery.value.toLocaleLowerCase().trim().split(/\s+/u);
    const hits = (fileMode === "all" ? [...files, ...shelfNotes] : files.filter(item => fileKind(item) === fileMode))
      .filter(item => (!fileFolder.value || item.path.startsWith(fileFolder.value + "/")) &&
        (fileSort.selectedIndex !== 2 || item.starred) &&
        words.every(word => item.path.toLocaleLowerCase().includes(word)));
    hits.sort((a,b) => fileSort.selectedIndex === 1 ? b.modified - a.modified : noteLabel(a).localeCompare(noteLabel(b)));
    fileStatus.textContent = truncated ? localize("Showing the first 5,000 entries.") :
      hits.length ? "" : localize(files.length || fileQuery.value ? "No matching files" : "No files here yet");
    rows.replaceChildren();
    for (const file of hits) {
      const row = node("div","");
      const read = node("button","");
      const label = noteLabel(file);
      read.append(node("strong",label));
      if (file.path !== label) read.append(node("small", file.path));
      read.dataset.path = file.path;
      read.dataset.format = file.path.split(".").pop().toUpperCase();
      read.onclick = () => {
        if (file.mime === undefined) {
          void edit(file.path);
        } else void openWorkspaceFile(file,scope);
      };
      const star = node("button",file.starred ? "★" : "☆");
      star.setAttribute("aria-label", localize("Favorites") + " · " + label);
      star.setAttribute("aria-pressed",String(file.starred));
      star.onclick = async () => {
        star.disabled = true;
        try {
          await request(file.mime === undefined ? "star" : "file_star", {
            path:file.path, revision:file.revision, starred:!file.starred,
          });
          if (version !== fileVersion) return;
          file.starred = !file.starred;
          if (file.mime === undefined) {
            const note = items.find(item => item.path === file.path);
            if (note) note.starred = file.starred;
          }
          render();
          renderFiles();
        } catch (e) { fileStatus.textContent = localize(e.message); star.disabled = false; }
      };
      if (fileMode === "gallery" && file.mime.startsWith("image/") && file.size <= 10000000) {
        const image = node("img","");
        image.alt = "";
        read.prepend(image);
        thumbnails.observe(image);
        image.file = file;
      }
      row.append(read, star);
      rows.append(row);
    }
  }
  const thumbnails = new IntersectionObserver(entries => {
    for (const {target,isIntersecting} of entries) {
      target.visible = isIntersecting;
      if (!isIntersecting) { target.removeAttribute("src"); continue; }
      if (target.getAttribute("src")) continue;
      const {path,revision,mime} = target.file;
      request("file",{path,revision}).then(data => {
        if (target.visible && target.isConnected) target.src = "data:" + mime + ";base64," + data.content;
      }).catch(() => target.remove());
    }
  });
  async function showFiles(mode) {
    fileVersion++;
    displayMode(mode);
    rows.replaceChildren();
    thumbnails.disconnect();
    if (mode === "notes" || !allowed) return;
    const version = fileVersion;
    fileStatus.textContent = localize("Loading…");
    try {
      const [data, allNotes] = await Promise.all([
        request("files"), mode === "all" && find.value ? request("list") : null,
      ]);
      if (version !== fileVersion || !session.workspace) return;
      if (allNotes && allNotes.scope !== scope) throw Error("The notes folder changed. Reopen Files.");
      shelfNotes = allNotes ? allNotes.items : items;
      files = data.items;
      truncated = data.truncated;
      options(fileFolder, [...files,...shelfNotes].flatMap(item => {
        const parts = item.path.split("/").slice(0,-1);
        return parts.map((_,i) => parts.slice(0,i+1).join("/"));
      }));
      renderFiles();
      return true;
    } catch (error) {
      if (version === fileVersion) {
        files = [];
        rows.replaceChildren();
        fileStatus.textContent = localize(error.message);
      }
    }
  }
  for (const choice of fileViews) choice.onclick = () => showFiles(choice.dataset.files);
  bindRefresh(el("#refreshFiles"), () => showFiles(fileMode));
  fileQuery.oninput = fileSort.onchange = fileFolder.onchange = () => {
    navigation++;
    renderFiles();
  };
  const importFile = el("#fileAdd");
  importFile.onclick = () => fileInput.click();
  async function importInto(file,target,path) {
    if (!file.size || file.size > 10000000) throw Error("Choose a non-empty file up to 10 MB.");
    const content = await new Promise((resolve,reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(file);
    });
    await post("/notes",{op:"import",scope:target,path,content});
  }
  fileInput.onchange = async () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    const destination = fileFolder.value ? fileFolder.value + "/" : "";
    const target = scope;
    importFile.disabled = true;
    try {
      await importInto(file,target,destination + file.name);
      if (session.workspace && scope === target && allowed) {
        fileQuery.value = "";
        fileSort.selectedIndex = 0;
        await showFiles("all");
      }
    } catch (error) { fileStatus.textContent = localize(error.message); }
    finally { importFile.disabled = false; }
  };

  function access() {
    for (const control of document.querySelectorAll("[data-save-note]")) control.hidden = !session.workspace;
    open.hidden = el("[data-scope=notes]").hidden = !session.workspace;
    if (!session.workspace) {
      scope = undefined;
      folderPath = "";
      fileAccess(false);
      displayMode("notes");
      generation++;
      flow.close();
      resetFlow();
      clearTimeout(hintTimer);
      hint.replaceChildren();
      connections.replaceChildren();
      clearTimeout(searchTimer);
      items = [];
      actions.hidePopover();
      list.replaceChildren();
      find.value = "";
      folder.length = tag.length = 1;
      close();
      if (!page.hidden) showChat();
    }
  }
  // Keep one library, including search and filters, across both layouts.
  function placeLibrary() {
    chatBack.hidden = fileMode !== "notes" || current?.origin?.view !== session.view;
    const inPage = sidebar.hidden && !current;
    const host = inPage ? page.querySelector(".settings-content") : panel;
    if (host !== library.parentElement) host.append(library);
    for (const read of list.querySelectorAll("[data-path]")) {
      if (read.dataset.path === current?.path) read.setAttribute("aria-current","page");
      else read.removeAttribute("aria-current");
    }
  }
  new MutationObserver(placeLibrary).observe(sidebar, {attributes:true,attributeFilter:["hidden"]});
  new MutationObserver(() => {
    placeLibrary();
    if (page.hidden) {
      open.removeAttribute("aria-current");
      if (!preview.open && changed()) void save();
    } else open.setAttribute("aria-current", "page");
  })
    .observe(page, {attributes: true, attributeFilter: ["hidden"]});
  open.onclick = async (event, refreshShelf = true) => {
    navigation++;
    showChat();
    chatFind.close();
    el("#chat").hidden = true;
    page.hidden = false;
    if (!current) title.focus({preventScroll:true});
    const initial = event && !current && !scope;
    await load(refreshShelf);
    if (initial && fileMode === "notes" && !current && !sidebar.hidden && !page.hidden) list.querySelector("[data-path]")?.click();
    void updateReviewCount();
  };
  function options(control, values) {
    const selected = control.value;
    control.length = 1;
    for (const value of [...new Set(values)].sort()) control.add(new Option(value, value));
    if (values.includes(selected)) control.value = selected;
  }
  const installSearch = el("#installSearch");
  installSearch.onclick = async () => {
    const target = scope;
    installSearch.disabled = true;
    status.textContent = localize("Downloading…");
    try {
      await post("/vault", {action:"search_model", scope:target});
      if (target === scope) await load();
    } catch (error) {
      if (target === scope) status.textContent = localize(error.message);
    } finally { installSearch.disabled = false; }
  };
  async function load(refreshShelf = true) {
    clearTimeout(searchTimer);
    if (!session.workspace) return;
    const request = ++generation;
    status.textContent = localize("Loading…");
    if (!scope) fileStatus.textContent = status.textContent;
    add.disabled = true;
    actions.hidePopover();
    try {
      const data = await post("/notes", {op:"list", query:find.value});
      if (request !== generation) return;
      if (scope !== data.scope && flow.open && !page.hidden) flow.close();
      if (current && current.scope !== data.scope) {
        // Never carry an update or a file revision across vaults. Keep unsaved
        // text as a new draft requiring explicit creation in the new folder.
        const recovery = changed() && {title: heading.value, body: text.value};
        close();
        if (recovery) {
          const entry = prepareEditor("", data.scope, false);
          entry.folder = "";
          entry.recovery = true;
          discard.hidden = false;
          heading.value = recovery.title;
          text.value = recovery.body;
          updateDraft();
          if (data.scope) void renderBody();
          else showEditor();
          state.textContent = localize("Notes folder changed. Review this draft before saving.");
          if (data.scope) state.append(" ",button("Create note", () => {
            if (current !== entry) return;
            entry.recovery = false;
            void save();
          }));
        }
      }
      if (scope !== data.scope) fileAccess(false);
      scope = data.scope;
      folderPath = data.folder || "";
      el("#relatedSearch").hidden = !local || !data.offer_search;
      items = data.items;
      fileAccess(!!data.files);
      if (refreshShelf && fileMode !== "notes") void showFiles(fileMode);
      ask.hidden = review.hidden = !items.length;
      add.disabled = !scope;
      options(folder, items.flatMap(item => {
        const parts = item.path.split("/").slice(0,-1);
        return parts.map((_, i) => parts.slice(0,i+1).join("/"));
      }));
      options(tag, items.flatMap(item => [...item.tags,...item.inferred]));
      render();
    } catch (error) {
      if (request !== generation) return;
      fileAccess(false);
      el("#fileAccess").hidden = true;
      status.textContent = localize(error.message);
      fileStatus.replaceChildren(status.textContent, " ", button("Refresh", load));
    }
  }
  filter.onclick = () => openOptions(optionsPanel, filter);
  el("#noteReset").onclick = () => {
    navigation++;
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
    navigation++;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(load, 250);
  };
  tabs.forEach((button, index) => button.onclick = () => {
    navigation++;
    tab = index;
    tabs.forEach(t => t.setAttribute("aria-pressed", String(t === button)));
    render();
  });
  folder.onchange = tag.onchange = () => { navigation++; render(); };
  // A heading can change without renaming a Markdown file or breaking its links.
  const noteLabel = item => item.heading || item.title;
  function render() {
    for (const control of collections.children) {
      control.hidden = !items.some(item => item.path.startsWith(control.dataset.folder+"/"));
      control.classList.toggle("active",folder.value === control.dataset.folder);
    }
    collections.hidden = !collections.querySelector("button:not([hidden])");
    filter.classList.toggle("active", !!(folder.value || tag.value));
    const visible = items.filter(item => (!folder.value || item.path.startsWith(folder.value + "/")) &&
      (!tag.value || item.tags.includes(tag.value) || item.inferred.includes(tag.value)) && (tab !== 2 || item.starred));
    if (!find.value || tab === 1) visible.sort((a,b) => tab === 1 ? b.modified - a.modified : noteLabel(a).localeCompare(noteLabel(b)));
    status.textContent = visible.length ? "" : localize(scope ? "No notes found" : "Choose a folder in Settings → Files on the host.");
    actions.hidePopover();
    list.replaceChildren();
    const titles = new Set(), duplicates = new Set();
    for (const title of visible.map(noteLabel)) {
      if (titles.has(title)) duplicates.add(title);
      titles.add(title);
    }
    for (const item of visible) {
      const label = noteLabel(item);
      const row = node("div",""), read = node("button",""), star = node("button",item.starred ? "★" : "☆");
      read.append(node("strong",label));
      if (duplicates.has(label)) read.className = "show-path";
      read.dataset.path = item.path;
      read.title = item.preview;
      const inferred = item.inferred.map(t => "  #"+t).join("");
      read.append(node("small",item.path + inferred));
      read.onclick = () => edit(item.path);
      star.setAttribute("aria-label",localize("Favorites") + " · " + label);
      star.setAttribute("aria-pressed",String(item.starred));
      star.onclick = async () => {
        star.disabled = true;
        try {
          await post("/notes",{op:"star",scope,path:item.path,starred:!item.starred});
          item.starred = !item.starred;
          render();
        } catch (error) { status.textContent = error.message; star.disabled = false; }
      };
      const more = node("button", "⋯");
      more.className = "note-more";
      more.title = localize("More options for {title}").replace("{title}", () => label);
      more.setAttribute("aria-label", more.title);
      more.setAttribute("aria-controls", actions.id);
      more.onclick = () => showActions(item, more);
      row.append(read,star,more);
      list.append(row);
    }
    placeLibrary();
  }
  function showActions(item, anchor) {
    const scopeAtOpen = scope;
    actions.querySelector("[data-action=move]").hidden = item.linked;
    openOptions(actions, anchor);
    actions.onclick = async event => {
      const action = event.target.closest("button")?.dataset.action;
      if (!action) return;
      actions.hidePopover();
      anchor.focus();
      if (action !== "delete") return edit(item.path, action);
      if (current?.path === item.path) return finish("delete");
      if (!await confirmDelete(item.path) || !session.workspace || scope !== scopeAtOpen) return;
      try {
        await post("/notes", {op:"delete", scope:scopeAtOpen, path:item.path, revision:item.revision});
        await load();
        el("#notesTitle").focus();
      } catch (error) { status.textContent = localize(error.message); }
    };
  }
  function confirmDelete(name) {
    return showMessagePopup(localize("Delete") + " " + name + "?", localize("Delete"));
  }
  const reviewBar = el("#noteReview"), reviewContext = el("#reviewContext");
  const reviewSave = el("#reviewSave"), dismiss = el("#reviewDismiss");

  // A proposal edits only its proposed Markdown. It has no writable note
  // path until chat commits the exact suggestion and destination revision.
  function reviewProposal(item, proposal, refreshChat) {
    if (current || !session.workspace || !page.hidden) return false;
    const entry = prepareEditor("",proposal.scope,true);
    entry.proposal = proposal;
    entry.loading = true;
    entry.refreshChat = refreshChat;
    reviewSave.hidden = false;
    entry.folder = item.path.slice(0,item.path.lastIndexOf("/")+1);
    heading.hidden = el("#noteClose").hidden = true;
    reviewBar.hidden = reviewContext.hidden = dismiss.hidden = false;
    reviewSave.textContent = localize(item.revision ? "Append to note" : "Create note");
    text.value = proposal.content;
    entry.content = item.content;
    updateDraft();
    const details = node("details","");
    const name = item.destination.split("/").pop().replace(/\.md$/i,"");
    details.append(node("summary",item.revision ? name : item.title),node("small",item.path));
    reviewContext.append(details);
    for (const file of item.names) reviewContext.append(node("small",file));
    let contextReady;
    if (item.revision) {
      const existing = node("div","");
      existing.className = "markdown";
      details.append(existing);
      existing.textContent = localize("Loading…");
      contextReady = request("read",{scope:entry.scope,path:item.path}).then(data => {
        if (entry !== current) return;
        if (data.revision !== item.revision) throw Error("Note changed. Dismiss this suggestion.");
        existing.innerHTML = data.html;
      }).catch(error => {
        if (entry !== current) return;
        existing.textContent = "";
        entry.conflict = reviewSave.disabled = true;
        state.textContent = localize(error.message);
      });
      if (item.title !== name) reviewContext.append(node("strong",item.title));
    }
    scroll.inert = reviewSave.disabled = true;
    void Promise.all([renderBody(),contextReady]).finally(() => {
      entry.loading = false;
      if (entry === current && !entry.busy) {
        scroll.inert = false;
        updateDraft();
      }
    });
    el("#reviewBack").focus({preventScroll:true});
    return true;
  }
  function extendReview(proposal, addition, files) {
    if (current?.proposal !== proposal) return;
    const at = selectedRange();
    text.setRangeText(addition,text.value.length,text.value.length,"preserve");
    for (const file of files) reviewContext.append(node("small",file));
    updateDraft();
    if (text.hidden) void renderBody(at?.start,at ? at.end-at.start : 0);
  }
  function endReview(proposal) {
    if (proposal && current?.proposal === proposal && !current.busy) close();
  }
  async function decideReview(op) {
    const entry = current;
    if (!entry?.proposal || entry.busy || !session.workspace) return;
    const {scope,session:chat,id} = entry.proposal;
    if (session.id !== chat) return close();
    hideTools();
    entry.busy = scroll.inert = text.disabled = more.disabled = reviewSave.disabled = true;
    try {
      const result = await request(op,{scope,session:chat,revision:id,content:text.value});
      if (entry !== current) return;
      close();
      await entry.refreshChat();
      if (result.path && session.workspace && session.id === chat && !current && page.hidden && !document.querySelector(":modal")) {
        await edit(result.path,"read",scope);
      }
    } catch (error) {
      if (entry !== current) return;
      entry.busy = scroll.inert = text.disabled = more.disabled = false;
      updateDraft();
      state.textContent = localize(error.message);
    }
  }
  reviewSave.onclick = () => decideReview("topic_save");
  dismiss.onclick = () => decideReview("topic_dismiss");
  el("#reviewBack").onclick = () => finish("close");

  function close() {
    reviewContext.replaceChildren();
    reviewBar.hidden = reviewContext.hidden = dismiss.hidden = true;
    el("#noteClose").hidden = false;
    const inline = !page.hidden && !preview.open && !editor.hidden;
    clearTimeout(timer);
    current = null;
    linkDialog.close();
    linkDialog.querySelector("form").reset();
    hideTools();
    menu.hidePopover();
    preview.close();
    editor.hidden = true;
    placeLibrary();
    reader.replaceChildren();
    heading.value = path.value = text.value = state.textContent = "";
    if (inline) (add.disabled ? title : add).focus({preventScroll: true});
  }
  const scroll = el("#noteScroll"),
    naming = el("#noteNaming");
  const menu = el("#noteMenu"),
    more = el("#noteMore");
  let selection = "";
  more.onpointerdown = () => {
    const range = window.getSelection();
    selection = text.hidden
      ? reader.contains(range.anchorNode)
        ? range.toString()
        : ""
      : text.value.slice(text.selectionStart, text.selectionEnd);
  };
  more.onclick = event => {
    if (!event.detail) selection = "";
    openOptions(menu, more);
  };
  menu.addEventListener(
    "click",
    event => {
      if (event.target.closest("button")) menu.hidePopover();
    },
    true
  );
  preview.onclick = event => {
    if (event.target !== preview) return;
    const r = preview.getBoundingClientRect();
    if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom)
      void finish("close");
  };

  // Bind visible text to slices of the original Markdown. Never serialize HTML
  // back into a note or rebuild unedited links, embeds or formatting.
  function liveBlocks() {
    const ranges = current.ranges = new Map(), original = text.value;
    function bind(start, size, control, read, event = "input") {
      const run = {start,end:start + size};
      ranges.set(control,run);
      control.addEventListener(event, () => {
        if (current?.ranges !== ranges) return;
        const value = read();
        replaceSource(control,run.start,run.end,value);
        // Typing may outpace a round trip to the Markdown renderer.
        if (current.rendering) void renderBody(selectedRange()?.end);
      });
    }
    function editable(control, start, size) {
      control.contentEditable = "plaintext-only";
      bind(start, size, control, () =>
        control.innerText.replace(/\n$/, control.lastChild?.nodeName === "BR" ? "" : "\n")
      );
    }
    for (const block of reader.querySelectorAll("[data-start]")) {
      const start = Number(block.dataset.start),
        size = Number(block.dataset.size);
      const raw = original.slice(start, start + size);
      if (block.hasAttribute("data-check")) {
        const check = node("input", "");
        check.type = "checkbox";
        check.className = "note-check";
        check.checked = block.dataset.check !== " ";
        check.setAttribute("aria-label", block.textContent);
        block.before(check);
        bind(start - 3, 1, check, () => (check.checked ? "x" : " "), "change");
      }
      if (!block.children.length && block.textContent === raw) {
        editable(block, start, size);
        continue;
      }
      // In formatted paragraphs keep emphasis, links and code rendered.
      // Only edit literal runs with an unambiguous position in the source.
      const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
      const runs = [];
      for (let leaf = walker.nextNode(); leaf; leaf = walker.nextNode()) {
        if (leaf.data.trim()) runs.push(leaf);
      }
      // Escapes and decoded entities can look identical to markup or URL text.
      if (/\\|&(?:#\d+|#x[\da-f]+|[a-z]+);/i.test(raw)) continue;
      let end = raw.length;
      const last = new Map();
      for (const leaf of runs.slice().reverse()) {
        end = raw.lastIndexOf(leaf.data, end - leaf.length);
        last.set(leaf, end);
        if (end < 0) break;
      }
      let pos = 0;
      for (const leaf of runs) {
        const i = raw.indexOf(leaf.data, pos);
        if (i < 0) break;
        pos = i + leaf.length;
        if (i !== last.get(leaf) || leaf.parentElement.closest("a")) continue;
        const span = node("span", leaf.data);
        leaf.replaceWith(span);
        editable(span, start + i, leaf.length);
      }
    }
    const tail = node("div", "");
    tail.className = "note-tail";
    if (!current.path) tail.dataset.placeholder = localize("Start writing…");
    tail.setAttribute("aria-label", localize("Note body"));
    tail.setAttribute("role", "textbox");
    tail.setAttribute("aria-multiline", "true");
    reader.append(tail);
    bind(original.length, 0, tail, () => (tail.textContent ? (original ? "\n\n" : "") + tail.innerText : ""));
    tail.contentEditable = "plaintext-only";
  }
  function codeFence(code, minimum) {
    const size = (code.match(/\x60+/g) || []).reduce((n,part) => Math.max(n,part.length+1),minimum);
    return "\x60".repeat(size);
  }
  function inlineCode(code) {
    if (!code) return "";
    const fence = codeFence(code,1);
    // A code span strips one space at each edge unless it is all spaces.
    const pad = /^\x60|\x60$/.test(code) || (/^ .* $/.test(code) && code.trim()) ? " " : "";
    return fence + pad + code + pad + fence;
  }
  // Rich text already distinguishes formatting from literal punctuation.
  // Only the plain-text clipboard fallback should interpret Markdown syntax.
  function literalMarkdown(value) {
    return value.replace(/([\\\x60*_[\]~<>]|&(?=#?\w+;))/g,"\\$1")
      .replace(/^(\s*)([#>+-](?=\s|$)|#(?=#)|-(?=-)|=(?==|$))/,"$1\\$2")
      .replace(/^(\s*\d+)([.)])(?=\s)/,"$1\\$2");
  }
  // Read clipboard HTML in an inert template. Only Markdown produced here goes
  // to the existing renderer. Never mount clipboard nodes or load remote media.
  function clipboardMarkdown(data) {
    const plain = data.getData("text/plain").replace(/\r\n?/g,"\n");
    const html = data.getData("text/html");
    if (!html) return plain;
    const template = document.createElement("template");
    template.innerHTML = html;
    const root = template.content;
    if (plain && !root.querySelector("h1,h2,h3,h4,h5,h6,ul,ol,table,blockquote,pre,strong,b,em,i,s,del,code,a,span[style]"))
      return plain;
    // Keep code out of whitespace normalization. HTML parsing cannot produce
    // NULs in text, so these placeholders are unambiguous.
    const codeBlocks = [];
    const children = element => Array.from(element.childNodes, convert).join("");
    function convert(item) {
      if (item.nodeType === Node.TEXT_NODE) return literalMarkdown(item.data.replace(/[\s\u00a0]+/g," "));
      if (item.nodeType !== Node.ELEMENT_NODE || item.matches("style,script,iframe,svg,object,[hidden]")) return "";
      const tag = item.localName;
      if (tag === "br") return "\n";
      if (tag === "img") return literalMarkdown(item.alt);
      if (tag === "pre") {
        const code = item.textContent;
        const fence = codeFence(code,3);
        const index = codeBlocks.push(fence + "\n" + code + (code.endsWith("\n") ? "" : "\n") + fence) - 1;
        return "\n\n\0" + index + "\0\n\n";
      }
      if (tag === "code") return inlineCode(item.textContent);
      if (tag === "table") {
        const rows = Array.from(item.rows, r => Array.from(r.cells, cell =>
          children(cell).trim().replace(/\n+/g," ").replace(/\|/g,"\\|")));
        if (!rows[0]?.length) return "";
        rows.splice(1,0,rows[0].map(() => "---"));
        return "\n\n" + rows.map(row => "| " + row.join(" | ") + " |").join("\n") + "\n\n";
      }
      if (tag === "ul" || tag === "ol") {
        const lines = Array.from(item.children, (li,index) => {
          const box = li.querySelector("input[type=checkbox],[role=checkbox],.checkbox");
          const marker = tag === "ol" ? (item.start + index) + ". " : "- ";
          const check = box && box.closest("li") === li
            ? (box.checked || box.matches('[aria-checked=true],.checkbox-on') ? "[x] " : "[ ] ") : "";
          return marker + check + children(li).trim().replace(/\n\s*\n/g,"\n").replace(/\n/g,"\n" + " ".repeat(marker.length));
        });
        return "\n\n" + lines.join("\n") + "\n\n";
      }
      const value = children(item);
      const trimmed = value.trim();
      if (!trimmed) return value;
      if (/^h[1-6]$/.test(tag)) return "\n\n" + "#".repeat(Number(tag[1])) + " " + trimmed + "\n\n";
      if (tag === "blockquote") return "\n\n> " + trimmed.replace(/\n/g,"\n> ") + "\n\n";
      if (item.matches("p,div,section,article")) return "\n\n" + trimmed + "\n\n";
      if (tag === "a" && /^https?:\/\//i.test(item.getAttribute("href")))
        return markdownLink(trimmed,item.getAttribute("href"),true);
      let marks = "";
      if (item.matches("strong,b") || /bold|[6-9]00/.test(item.style.fontWeight)) marks += "**";
      if (item.matches("em,i") || item.style.fontStyle === "italic") marks += "*";
      if (item.matches("s,del,strike") || item.style.textDecoration.includes("line-through")) marks += "~~";
      return marks ? value.replace(trimmed,() => marks + trimmed + [...marks].reverse().join("")) : value;
    }
    return children(root).trim().replace(/\n(?:[ \t]*\n)+/g,"\n\n")
      .replace(/\0(\d+)\0/g,(_,index) => codeBlocks[index]) || plain;
  }

  function markdownLink(label, url, formatted = false) {
    return "[" + (formatted ? label : literalMarkdown(label)).replace(/\n/g," ") + "](<" +
      url.replace(/[<>\s\\]/g,encodeURIComponent) + ">)";
  }

  // Each editable run already knows its location in the Markdown. Capture the
  // range before a picker takes focus and never replay it into another draft.
  function selectedRange() {
    const selection = window.getSelection();
    const range = selection.rangeCount && selection.getRangeAt(0);
    const control = document.activeElement;
    const run = current?.ranges?.get(control);
    if (!run || !range || !control.contains(range.commonAncestorContainer) || !control.isContentEditable)
      return;
    // Range.toString() drops the line breaks represented by WebKit's divs
    // and Chromium's brs. Count them in the same coordinate space as innerText.
    function offset(container,index) {
      const before = range.cloneRange();
      before.selectNodeContents(control);
      before.setEnd(container,index);
      let size = before.toString().length;
      if (control.childElementCount) {
        for (const part of before.cloneContents().querySelectorAll("div,br")) {
          if (part.localName === "div" ? part.previousSibling : part.previousSibling || part.nextSibling) size++;
        }
      }
      return run.start + (control.classList.contains("note-tail") && run.start ? 2 : 0) + size;
    }
    const start = offset(range.startContainer,range.startOffset);
    const end = range.collapsed ? start : offset(range.endContainer,range.endOffset);
    return {control,entry:current,body:text.value,start,end};
  }

  function focusAt(offset, length = 0) {
    let target = reader.lastElementChild, index = 0;
    // Markdown drops trailing spaces. If a render lands between words, keep
    // the space in the active block and its source range instead of jumping
    // to the empty paragraph at the end of the note.
    const spaces = text.value.slice(0,offset).match(/[ \t]+$/)?.[0];
    for (const [control,run] of current.ranges) {
      if (!control.isContentEditable || !control.firstChild) continue;
      if (spaces && run.end === offset - spaces.length && control.hasAttribute("data-start")) {
        control.textContent += spaces;
        run.end = offset;
      }
      const {start} = run;
      if (offset >= start && offset <= start + control.textContent.length) {
        target = control;
        index = offset - start;
        break;
      }
    }
    target.focus({preventScroll:true});
    const range = document.createRange();
    range.setStart(target.firstChild || target,index);
    range.setEnd(target.firstChild || target,Math.min(index+length,target.textContent.length));
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    target.scrollIntoView({block:"nearest"});
  }

  async function renderBody(offset, length) {
    const entry = current, content = text.value;
    const version = {};
    entry.rendering = version;
    try {
      const data = await request("render",{scope:entry.scope,content,path:entry.path || entry.folder + "Draft.md"});
      if (entry !== current || entry.busy || version !== entry.rendering || content !== text.value) return;
      const focus = reader.contains(document.activeElement);
      showReader(data,true);
      if (focus && (!page.hidden || preview.open) && offset !== undefined) focusAt(offset,length);
    } catch (error) {
      if (entry !== current || version !== entry.rendering) return;
      showEditor();
      state.textContent = localize(error.message);
    } finally {
      if (entry.rendering === version) entry.rendering = null;
    }
  }

  // Keep the source and offsets current while the preview is in flight. Only
  // the edited run and the ones following it can move.
  function replaceSource(control,start,end,value) {
    const delta = value.length - (end-start);
    const run = current.ranges.get(control);
    for (const [element,other] of current.ranges) {
      if (other === run) other.end += delta;
      else if (other.start >= end) {
        other.start += delta;
        other.end += delta;
      } else if (other.end > start) {
        // A removed block marker can own a live checkbox.
        current.ranges.delete(element);
        element.remove();
      }
    }
    text.value = text.value.slice(0,start) + value + text.value.slice(end);
    text.dispatchEvent(new Event("input"));
  }

  function insertMarkdown(at,value,caret = value.length,length = 0) {
    if (!at || at.entry !== current || at.body !== text.value || current.busy || scroll.hidden) return;
    const prefix = at.start > at.body.length ? "\n\n" : "";
    const start = Math.min(at.start,at.body.length);
    const end = Math.min(at.end,at.body.length);
    // A preview can replace the DOM while a link dialog or file picker is
    // open. The source and entry checks above still protect its selection.
    if (!current.ranges.has(at.control)) {
      replaceSource(null,start,end,prefix+value);
      void renderBody(at.start + caret,length);
      return;
    }
    const run = current.ranges.get(at.control);
    run.start = Math.min(run.start,start);
    run.end = Math.max(run.end,end);
    replaceSource(at.control,start,end,prefix+value);
    // An immediate second keystroke must edit the new text, even over relay.
    const base = run.start + (at.control.classList.contains("note-tail") && run.start ? 2 : 0);
    at.control.textContent = text.value.slice(base,run.end);
    if (at.control.isContentEditable && (!page.hidden || preview.open)) {
      at.control.focus({preventScroll:true});
      const pos = Math.min(at.control.textContent.length,Math.max(0,at.start + caret - base));
      const content = at.control.firstChild || at.control;
      window.getSelection().setBaseAndExtent(content,pos,content,Math.min(pos+length,at.control.textContent.length));
    }
    void renderBody(at.start + caret,length);
  }

  function paste(event) {
    const data = event.clipboardData;
    const valueFromClipboard = clipboardMarkdown(data);
    if (event.target === heading) {
      if (text.value || heading.value || !valueFromClipboard.includes("\n")) return;
      reader.lastElementChild.focus();
    }
    const at = selectedRange();
    if (!at) return;
    if (allowed && data.files[0] && !data.getData("text/plain")) {
      event.preventDefault();
      void attach(at,data.files[0],data.files[0].type.startsWith("image/"));
      return;
    }
    let value = valueFromClipboard;
    if (!value) return;
    event.preventDefault();
    if (!heading.hidden && !heading.value && !at.body) {
      const first = /^# +([^\n]+)(?:\n+|$)/.exec(value);
      if (first) {
        heading.value = first[1].trim();
        value = value.slice(first[0].length);
        updateDraft();
      }
    }
    insertMarkdown(at,value);
  }
  reader.onpaste = heading.onpaste = paste;

  // The visual viewport shrinks above the iOS keyboard even when the CSS
  // layout viewport doesn't. Keep the controls relative to the visible area.
  function placeTools() {
    if (tools.hidden) return;
    const box = editor.getBoundingClientRect(), view = window.visualViewport;
    const bottom = Math.max(0,innerHeight - view.height - view.offsetTop);
    tools.style.left = box.left + box.width/2 + "px";
    tools.style.bottom = "calc(max(var(--usage-height), " + bottom + "px) + 10px)";
    tools.style.maxWidth = box.width + "px";
    // Leave room for the phone's fixed navigation and the keyboard toolbar.
    insertMenu.style.maxHeight = Math.max(44,view.height - 142) + "px";
    editor.style.setProperty("--note-inset",bottom + 82 + "px");
  }
  let keyboardRange;
  function hideTools() {
    keyboardRange = null;
    tools.hidden = true;
    for (const button of tools.querySelectorAll("[aria-pressed]")) button.removeAttribute("aria-pressed");
    insertMenu.hidden = true;
    tools.firstElementChild.setAttribute("aria-expanded","false");
    editor.style.removeProperty("--note-inset");
  }
  window.visualViewport.addEventListener("resize",placeTools);
  window.visualViewport.addEventListener("scroll",placeTools);
  new ResizeObserver(placeTools).observe(editor);
  reader.addEventListener("focusin",event => {
    if (!event.target.isContentEditable) return;
    tools.hidden = false;
    delete event.target.dataset.format;
    placeTools();
  });
  editor.addEventListener("focusout",event => {
    if (!tools.contains(event.relatedTarget) && !reader.contains(event.relatedTarget)) hideTools();
  });
  // Keep the caret (and software keyboard) when tapping an action.
  tools.onpointerdown = event => event.preventDefault();
  // Blurring the editor removes its bottom inset and moves Retry before pointerup.
  state.onpointerdown = event => {
    if (event.target.closest("button")) event.preventDefault();
  };
  reader.addEventListener("pointerdown", () => {
    insertMenu.hidden = true;
    tools.firstElementChild.setAttribute("aria-expanded","false");
  });
  const blocks = {heading:"## ",bullet:"- ",number:"1. ",check:"- [ ] ",quote:"> "};
  const marks = {bold:"**",italic:"*",strike:"~~",code:"\x60"};
  function marked(value, command) {
    return command === "code" ? inlineCode(value) : marks[command] + value + marks[command];
  }
  function format(at,command) {
    const {control,body,start,end} = at;
    const prefix = blocks[command];
    // With no selection, arm the format for the next text (including IME).
    if (start === end && (!prefix || !control.textContent)) {
      for (const button of tools.querySelectorAll("[aria-pressed]")) button.removeAttribute("aria-pressed");
      const active = control.dataset.format !== command;
      control.dataset.format = active ? command : "";
      tools.querySelector("[data-tool="+command+"]").setAttribute("aria-pressed",String(active));
      return;
    }
    if (prefix) {
      const pos = body.slice(0,start).lastIndexOf("\n")+1;
      const old = body.slice(pos).match(/^(?:#{1,6} |> |(?:- |[0-9]+\. )(?:\[[ xX]\] )?)/)?.[0] || "";
      const value = old === prefix ? "" : prefix;
      const after = pos + old.length, caret = Math.max(end,after) + value.length - old.length;
      // Rendered blocks can have several independently editable runs. Change
      // only the marker and rebase every run while the renderer is in flight.
      const run = current.ranges.get(control);
      if (!run || (after <= run.start && !control.classList.contains("note-tail"))) {
        replaceSource(null,pos,after,value);
        void renderBody(caret);
      } else {
        insertMarkdown({...at,start:pos,end:after},value,caret-pos);
      }
      return;
    }
    const value = body.slice(start,end);
    const element = {bold:"strong",italic:"em",strike:"s",code:"code"}[command];
    if (control.closest(element)) {
      const left = body.slice(0,start), right = body.slice(end);
      // Existing notes may use a longer delimiter than the minimum needed.
      const open = command === "code" ? left.match(/\x60+ ?$/)?.[0] : marks[command];
      if (open && left.endsWith(open) && right.startsWith([...open].reverse().join(""))) {
        insertMarkdown({...at,start:start-open.length,end:end+open.length},value,0,value.length);
        return;
      }
    }
    const wrapped = marked(value,command);
    insertMarkdown(at,wrapped,(wrapped.length-value.length)/2,value.length);
  }
  function applyPendingFormat(event) {
    const control = event.target, command = control.dataset.format;
    if (!command || event.isComposing || !event.data ||
        (event.type === "input" && !event.inputType.startsWith("insert"))) return;
    const at = selectedRange();
    if (!at || !at.body.slice(0,at.end).endsWith(event.data)) return;
    delete control.dataset.format;
    const prefix = blocks[command];
    const value = prefix ? prefix + event.data : marked(event.data,command);
    const caret = prefix ? value.length : (value.length+event.data.length)/2;
    insertMarkdown({...at,start:at.end-event.data.length},value,caret);
  }
  // Chromium's last input still reports isComposing. Other engines also
  // send a final input, so consume the pending format only once.
  reader.addEventListener("input",applyPendingFormat);
  reader.addEventListener("compositionend",applyPendingFormat);
  function link(at) {
    const form = linkDialog.querySelector("form");
    const [label,url] = form.querySelectorAll("input");
    label.value = at.body.slice(at.start,at.end);
    url.value = "";
    form.querySelector("button").onclick = () => linkDialog.close();
    form.onsubmit = event => {
      event.preventDefault();
      linkDialog.close();
      insertMarkdown(at,markdownLink(label.value.trim() || url.value,url.value));
    };
    linkDialog.showModal();
  }
  function randomId() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)),byte => byte.toString(16).padStart(2,"0")).join("");
  }
  async function attach(at,file,photo) {
    const entry = at.entry;
    if (!file || !allowed || entry.proposal || entry !== current || entry.busy || at.body !== text.value) return;
    entry.busy = scroll.inert = more.disabled = true;
    state.textContent = localize("Saving…");
    let attachment;
    try {
      if (photo && (!/^image\/(png|jpeg|webp|gif)$/.test(file.type) || file.size > 4000000)) {
        const bitmap = await createImageBitmap(file);
        const canvas = document.createElement("canvas");
        const scale = Math.min(1,2048/Math.max(bitmap.width,bitmap.height));
        canvas.width = Math.round(bitmap.width * scale);
        canvas.height = Math.round(bitmap.height * scale);
        canvas.getContext("2d").drawImage(bitmap,0,0,canvas.width,canvas.height);
        bitmap.close();
        const blob = await new Promise(resolve => canvas.toBlob(resolve,"image/jpeg",0.85));
        file = new File([blob],"Photo.jpg",{type:"image/jpeg"});
      }
      const id = randomId();
      const ext = photo ? file.type.split("/")[1] : file.name.split(".").pop().toLowerCase();
      if (!/^[a-z0-9]+$/.test(ext)) throw Error("Choose a supported document, image, video or audio file.");
      const name = "note-" + id + "." + ext;
      if (!allowed || entry !== current) return;
      await importInto(file,entry.scope,entry.folder + name);
      if (!allowed || entry !== current) return;
      attachment = (photo ? "!" : "") + markdownLink(file.name,name);
      state.textContent = "";
    } catch (error) {
      if (entry === current) state.textContent = localize(error.message);
    } finally {
      entry.busy = false;
      if (entry === current) {
        scroll.inert = more.disabled = false;
        if (!entry.path) updateDraft();
        if (attachment) insertMarkdown(at,attachment);
        else state.scrollIntoView({block:"nearest"});
      }
    }
  }
  const inputs = {camera:el("#noteCamera"),photo:el("#notePhoto"),file:el("#noteFile")};
  tools.onclick = event => {
    const command = event.target.closest("button")?.dataset.tool;
    let at = selectedRange() || keyboardRange;
    if (!command || !at || at.entry !== current || at.body !== text.value) return;
    const open = command === "more" && insertMenu.hidden;
    insertMenu.hidden = !open;
    tools.firstElementChild.setAttribute("aria-expanded",String(open));
    if (command === "more") return;
    if (command === "dismiss") return document.activeElement.blur();
    if (tools.contains(document.activeElement)) {
      if (current.ranges.has(at.control)) at.control.focus();
      else {
        focusAt(at.start,at.end - at.start);
        const refreshed = selectedRange();
        if (refreshed?.start === at.start && refreshed.end === at.end) at = refreshed;
      }
    }
    if (command === "link") return link(at);
    if (inputs[command]) {
      const input = inputs[command];
      input.value = "";
      input.onchange = () => attach(at,input.files[0],command !== "file");
      input.click();
    } else format(at,command);
  };

  async function follow(name) {
    const entry = current;
    if (!entry.path || entry.busy || !(await save()) || current !== entry) return;
    const target = name.replace(/\.md$/i, "") + ".md";
    const list = await request("list", { scope: entry.scope });
    if (entry !== current || changed() || entry.pending || list.scope !== entry.scope) return;
    const matches = list.items.filter(item => item.path.endsWith("/" + target));
    const match = list.items.find(item => item.path === target) || (matches.length === 1 && matches[0]);
    if (match) await edit(match.path, "read", entry.scope);
    else state.textContent = localize("No notes found");
  }
  reader.onclick = event => {
    const file = event.target.closest("[data-file]");
    if (file) {
      const entry = current;
      request("files",{scope:entry.scope,query:file.dataset.file}).then(data => {
        if (entry !== current) return;
        const target = data.items.find(item => item.path === entry.folder + file.dataset.file);
        if (!target) throw Error("No matching files");
        return openWorkspaceFile(target,entry.scope);
      }).catch(error => { if (entry === current) state.textContent = localize(error.message); });
      return;
    }
    const doc = event.target.closest("[data-document]");
    if (doc) {
      const dialog = node("dialog","");
      dialog.className = "document-preview";
      dialog.setAttribute("aria-label",doc.textContent);
      const output = node("p",localize("Loading…"));
      output.setAttribute("role","status");
      dialog.append(row(node("strong",doc.textContent),closeButton(dialog)),output);
      document.body.append(dialog);
      dialog.onclose = () => dialog.remove();
      dialog.showModal();
      void request("document_preview",{scope:current.scope,path:current.path,target:doc.dataset.document}).then(result => {
        output.textContent = result.text;
      }).catch(error => { output.textContent = localize(error.message); });
      return;
    }
    const link = event.target.closest("[data-wiki]");
    if (link)
      void follow(link.dataset.wiki).catch(error => {
        state.textContent = localize(error.message);
      });
  };
  reader.onkeydown = event => {
    if (event.key === "Tab") keyboardRange = selectedRange();
    if (event.key === "Enter" && event.target.matches("[data-wiki],[data-document],[data-file]")) event.target.click();
  };

  // Keep automatic sizing until the first adjustment. Widths belong to
  // this preview only, never to the Markdown or its editable source ranges.
  function prepareTable(table) {
    const frame = node("div","");
    frame.className = "note-table";
    table.replaceWith(frame);
    frame.append(table);
    // Allow emergency wrapping only inside long URLs and identifiers.
    for (const cell of table.querySelectorAll("th,td")) {
      // Match across emphasis and link boundaries, then wrap just the
      // matching slices of each leaf without replacing formatted elements.
      if (!/\S{32}/u.test(cell.textContent)) continue;
      const walker = document.createTreeWalker(cell,NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
      const leaves = [];
      let content = "";
      while (walker.nextNode()) {
        const leaf = walker.currentNode;
        if (leaf.nodeType === Node.TEXT_NODE) {
          leaves.push([leaf,content.length]);
          content += leaf.data;
        } else if (leaf.matches("img,br")) content += " ";
      }
      const runs = content.matchAll(/\S{32,}/gu);
      let run = runs.next().value;
      for (const [leaf,offset] of leaves) {
        const end = offset + leaf.length;
        const parts = [];
        let cursor = 0;
        while (run && run.index < end) {
          const start = Math.max(0,run.index - offset);
          const stop = run.index + run[0].length - offset;
          const span = node("span",leaf.data.slice(start,stop));
          span.className = "note-long-token";
          parts.push(leaf.data.slice(cursor,start),span);
          cursor = stop;
          if (stop > leaf.length) break;
          run = runs.next().value;
        }
        if (parts.length) leaf.replaceWith(...parts,leaf.data.slice(cursor));
      }
    }
    const headers = Array.from(table.tHead.rows[0].cells);
    const direction = () => getComputedStyle(table).direction === "rtl" ? -1 : 1;
    let minima;
    const maximum = 1600;
    function widths() { return headers.map(cell => cell.getBoundingClientRect().width); }
    function resize(initial,index,delta) {
      // Measure intrinsic widths once, before switching to fixed layout.
      // This includes cell padding, inline formatting and header handles.
      if (!minima) {
        table.style.width = "min-content";
        minima = widths().map(Math.ceil);
        headers.forEach((cell,i) => cell.lastElementChild.setAttribute("aria-valuemin",minima[i]));
      }
      const sizes = initial.slice();
      sizes[index] = Math.max(minima[index],Math.min(maximum,initial[index] + delta));
      if (index + 1 < sizes.length) {
        sizes[index+1] = Math.max(minima[index+1],Math.min(maximum,initial[index+1] - (sizes[index] - initial[index])));
      }
      table.style.width = sizes.reduce((sum,size) => sum + size,0) + "px";
      table.style.tableLayout = "fixed";
      headers.forEach((cell,i) => { cell.style.width = sizes[i] + "px"; });
    }
    function reset() {
      minima = undefined;
      table.style.width = table.style.tableLayout = "";
      for (const cell of headers) cell.style.width = "";
    }
    headers.forEach((cell,index) => {
      const handle = node("span","");
      handle.className = "note-resize";
      handle.tabIndex = 0;
      handle.title = localize("Drag to resize, double-click to reset");
      handle.setAttribute("role","separator");
      handle.setAttribute("aria-orientation","vertical");
      handle.setAttribute("aria-label",localize("Resize column") + " " + (cell.textContent || index+1));
      handle.setAttribute("aria-valuemin",0);
      handle.setAttribute("aria-valuemax",maximum);
      handle.onpointerdown = event => {
        if (event.button !== 0) return;
        const initial = widths();
        const scrollStart = frame.scrollLeft;
        handle.setPointerCapture(event.pointerId);
        handle.onpointermove = move => {
          resize(initial,index,direction() * (move.clientX - event.clientX));
          frame.scrollLeft = scrollStart;
          handle.scrollIntoView({block:"nearest",inline:"nearest"});
        };
      };
      handle.onlostpointercapture = () => { handle.onpointermove = null; };
      handle.ondblclick = reset;
      handle.onkeydown = event => {
        if (event.key === "Enter") reset();
        else if (event.key === "ArrowLeft" || event.key === "ArrowRight")
          resize(widths(),index,direction() * (event.key === "ArrowLeft" ? -16 : 16));
        else return;
        event.preventDefault();
        handle.scrollIntoView({block:"nearest",inline:"nearest"});
      };
      cell.append(handle);
    });
    const observer = new ResizeObserver(entries => {
      for (const {target} of entries)
        target.lastElementChild.setAttribute("aria-valuenow",target.offsetWidth);
    });
    for (const cell of headers) observer.observe(cell);
  }
  function showReader(data, refresh = false) {
    if (current.path && heading.hidden) void connect(current);
    reader.innerHTML = data.html;
    if (heading.hidden && current.path && !reader.querySelector("h1")) reader.prepend(node("h1",current.path.split("/").pop().replace(/\.md$/i,"")));
    text.hidden = readButton.hidden = true;
    scroll.hidden = editButton.hidden = false;
    liveBlocks();
    reader.querySelectorAll("table").forEach(prepareTable);
    move.hidden = !current.path || current.linked;
    remove.hidden = !current.path;
    if (!refresh) {
      scroll.scrollTop = 0;
      reader.focus({preventScroll:true});
    }
    if (!refresh) state.textContent = "";
  }
  function showEditor() {
    hideTools();
    current.rendering = null;
    connections.hidden = true;
    scroll.hidden = editButton.hidden = true;
    text.hidden = readButton.hidden = false;
    remove.hidden = !current.path;
    move.hidden = !current.path || current.linked;
    text.focus();
  }
  editButton.onclick = showEditor;
  document.addEventListener("task-note",async event=>{
    if (!session.workspace || preview.open) return;
    await open.onclick();
    if (!page.hidden && session.workspace) void edit(event.detail,"read");
  });
  document.addEventListener("owner-renewed", () => {
    el("#noteTasks").hidden = !current?.revision || !el("#openTasks") || el("#openTasks").hidden;
  });
  el("#noteTasks").onclick=async()=>{
    const entry=current;
    const detail={text:selection || text.value,note:entry.path,source:entry.path};
    await finish("close");
    if (!current && session.workspace) document.dispatchEvent(new CustomEvent("task-selection",{detail}));
  };
  add.onclick = () => edit("");
  function prepareEditor(name, activeScope, overlay, origin) {
    clearTimeout(timer);
    hideTools();
    naming.hidden = true;
    heading.hidden = !!name;
    heading.value = "";
    heading.disabled = scroll.inert = more.disabled = false;
    reader.replaceChildren();
    el("#noteTasks").hidden=true;
    path.disabled = false;
    const parent = name ? name.slice(0,name.lastIndexOf("/")+1) : folder.value && folder.value + "/";
    const entry = {scope:activeScope, path:name, folder:parent, title:"", content:"", revision:"", origin};
    connections.hidden = true;
    current = entry;
    path.value = name;
    path.readOnly = !!name;
    text.value = "";
    scroll.hidden = editButton.hidden = readButton.hidden = true;
    text.hidden = true;
    text.disabled = !!name;
    if (!name) {
      scroll.hidden = editButton.hidden = false;
      liveBlocks();
    }
    menu.querySelectorAll("[data-topic-source]").forEach(b => b.remove());
    source.hidden = remove.hidden = move.hidden = discard.hidden = true;
    state.textContent = name ? localize("Loading…") : "";
    editor.hidden = false;
    reviewBar.hidden = !overlay || !name;
    reviewSave.hidden = true;
    // Previews launched over a dialog or a chat keep that caller in place.
    if (overlay) {
      preview.append(editor);
      if (!preview.open) preview.showModal();
    } else {
      displayMode("notes");
      el("#fileHeading").after(editor);
      if (matchMedia("(max-width: 700px)").matches && !sidebar.hidden) el("#dismissSidebar").click();
      page.scrollTop = 0;
    }
    placeLibrary();
    if (!name) updateDraft();
    return entry;
  }
  async function edit(name, mode = "read", activeScope = scope, origin) {
    const visit = navigation;
    const prior=current;
    const overlay = flow.open || page.hidden;
    if (prior?.busy) return;
    if (prior && !prior.recovery && !await save()) return;
    if (prior && current === prior && changed()) {
      if (!await showMessagePopup(localize("Discard changes") + "?",localize("Discard changes"))) return;
    }
    if (current !== prior || !session.workspace || (overlay && !flow.open && !page.hidden)) return;
    if (!name && (visit !== navigation || page.hidden || document.querySelector(":modal") || session.captureBlocked())) return;
    if (origin && (origin.view !== session.view || page.hidden || visit !== navigation)) return;
    const entry = prepareEditor(name, activeScope, overlay, origin);
    if (!name) return reader.lastElementChild.focus({preventScroll:true});
    try {
      const data = await post("/notes",{op:"read",scope:activeScope,path:name,render:mode === "read"});
      if (current !== entry) return;
      text.value = data.content;
      text.setSelectionRange(0, 0);
      text.scrollTop = 0;
      // Use the normalized textarea value so opening a note alone never saves it.
      Object.assign(entry,{revision:data.revision, linked:data.linked, source:data.source, content:text.value});
      text.disabled = false;
      el("#noteTasks").hidden=!el("#openTasks") || el("#openTasks").hidden;
      entry.source = data.sources?.find(s => s.id === session.id)?.id || data.source || data.sources?.[0]?.id;
      source.hidden = !entry.source;
      menu.querySelectorAll("[data-topic-source]").forEach(b => b.remove());
      const chats = [...(data.sources || [])];
      if (data.source && !chats.some(chat => chat.id === data.source)) {
        chats.push({id:data.source,title:localize("Original chat")});
      }
      for (const chat of chats) {
        if (chat.id === entry.source) continue;
        const other = button(localize("Source chat") + " · " + chat.title, () => finish("source",chat.id));
        other.dataset.topicSource = "";
        source.after(other);
      }
      if (mode === "read") return showReader(data);
      state.textContent = "";
      showEditor();
      if (mode === "move" && !entry.linked) rename();
    } catch (error) { if (current === entry) state.textContent = localize(error.message); }
  }
  function edited() {
    if (current.proposal) return text.value !== current.content;
    // Resolve a possibly committed create even if the user erased the draft.
    if (current.draftId) return true;
    if (!current.path) return !!(heading.value.trim() || text.value.trim());
    return text.value !== current.content || heading.value !== current.title;
  }
  function changed() {
    return current && (edited() || path.value !== current.path);
  }
  function updateDraft() {
    if (current.proposal) {
      current.proposal.content = text.value;
      reviewSave.disabled = !!(current.busy || current.loading || current.conflict || !text.value.trim());
      return;
    }
    heading.style.height = "auto";
    heading.style.height = heading.scrollHeight + "px";
  }
  heading.oninput = () => {
    updateDraft();
    scheduleSave();
  };
  heading.onkeydown = event => {
    if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      (scroll.hidden ? text : reader.querySelector("[contenteditable]")).focus();
    }
  };
  async function writeNote(entry,title,content) {
    const fields = {scope:entry.scope,content};
    if (!heading.hidden) fields.title = title;
    if (!entry.path) {
      entry.draftId ??= randomId();
      const data = await request("create",{...fields,folder:entry.folder.slice(0,-1),draft_id:entry.draftId});
      if (entry !== current || data.empty) return;
      entry.path = path.value = data.created;
      entry.revision = data.revision;
      path.readOnly = true;
      remove.hidden = move.hidden = false;
      el("#noteTasks").hidden = !el("#openTasks") || el("#openTasks").hidden;
      // If the original reply was lost, newer edits still need a revision check.
      if (!data.retry) return;
    }
    const data = await request("update",{...fields,path:entry.path,revision:entry.revision});
    entry.revision = data.revision;
  }
  function save() {
    const entry = current;
    clearTimeout(timer);
    if (!entry || entry.proposal || entry.recovery) return false;
    if (entry.pending) return entry.pending;
    if (!edited()) return true;
    entry.pending = (async () => {
      const firstLine = body => body.startsWith("# ") ? body.split("\n",1)[0] : "";
      const previous = entry.title || firstLine(entry.content);
      const creating = !entry.path;
      while (entry === current && edited()) {
        // Capture both fields together. Keep the live editor (and its selection)
        // intact while the first write assigns a path and subsequent writes queue.
        const title = heading.value, content = text.value;
        state.textContent = localize("Saving…");
        await writeNote(entry,title,content);
        entry.draftId = null;
        entry.content = content;
        entry.title = title;
      }
      if (current !== entry) return false;
      const renamed = previous !== (entry.title || firstLine(entry.content));
      if (entry.path && !page.hidden && !entry.busy && (creating || renamed)) void load(fileMode === "all");
      discard.hidden = true;
      state.textContent = entry.path ? localize("Saved") : "";
      return true;
    })().catch(error => {
      if (current === entry) {
        clearTimeout(timer);
        state.replaceChildren(localize(error.message), " ", button("Try again", save));
        discard.hidden = false;
      }
      return false;
    }).finally(() => { entry.pending = null; });
    return entry.pending;
  }
  function scheduleSave() {
    if (!current || current.recovery) return;
    if (current.proposal) return updateDraft();
    clearTimeout(timer);
    if (current.pending || current.composing) return;
    discard.hidden = true;
    if (!edited()) {
      state.textContent = "";
      return;
    }
    state.textContent = localize("Saving…");
    timer = setTimeout(save, 700);
  }
  text.oninput = scheduleSave;
  // Wait for IME confirmation before deriving a new filename from the text.
  editor.addEventListener("compositionstart", () => {
    if (!current) return;
    current.composing = true;
    clearTimeout(timer);
  });
  editor.addEventListener("compositionend", () => {
    if (!current) return;
    current.composing = false;
    scheduleSave();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && changed()) void save();
  });
  window.addEventListener("beforeunload", event => {
    if (changed() || current?.pending) event.preventDefault();
  });
  function rename() {
    naming.hidden=false;
    readButton.hidden = move.hidden = true;
    path.readOnly = false;
    path.focus();
    path.select();
  }
  move.onclick = rename;
  async function finish(action, target) {
    const entry = current;
    if (!entry || entry.busy) return;
    if (action === "apply" && (!path.value.trim() || path.value.trim().endsWith("/"))) {
      path.focus();
      return;
    }
    if (action === "close" && (entry.proposal || (!entry.path && !entry.pending && !changed()))) return close();
    if (action === "read" && (!entry.path || !heading.hidden)) return renderBody();
    hideTools();
    heading.disabled = true;
    entry.busy = scroll.inert = true;
    const disabled = text.disabled;
    move.disabled = readButton.disabled = editButton.disabled = text.disabled = path.disabled = true;
    try {
      if (action === "discard" || (entry.recovery && changed())) {
        if (!await showMessagePopup(localize("Discard changes") + "?", localize("Discard changes"))) return;
      } else if (!entry.recovery && !await save()) return;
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
        if (!await confirmDelete(entry.path) || current !== entry) return;
        await post("/notes",{...request,op:"delete"});
      } else if (action === "apply") {
        const name = path.value.trim();
        const target = /\.md$/i.test(name) ? name : name + ".md";
        if (target !== entry.path) await post("/notes",{...request,op:"move",target});
      }
      if (entry !== current) return;
      close();
      if (action === "source") {
        if ((target || entry.source) === session.id) {
          showChat();
          const opener = entry.origin?.opener;
          (opener?.isConnected ? opener : el("#topicBar button") || draft).focus({preventScroll:true});
        } else await select(target || entry.source);
      }
      else if (!page.hidden) void load();
    } catch (error) { if (current === entry) state.textContent = localize(error.message); }
    finally {
      entry.busy = scroll.inert = false;
      if (current === entry) heading.disabled = false;
      if (current === entry || !current) { text.disabled = disabled; move.disabled = readButton.disabled = editButton.disabled = path.disabled = false; }
    }
  }
  for (const [button,action] of [[readButton,"read"],[remove,"delete"],[source,"source"],[discard,"discard"],[apply,"apply"],[el("#noteClose"),"close"],[el("#libraryBack"),"close"]]) {
    button.onclick = () => finish(action);
  }
  chatBack.onclick = () => {
    if (current?.origin?.view === session.view) void finish("source",session.id);
  };
  preview.oncancel = event => { event.preventDefault(); void finish("close"); };
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || event.defaultPrevented || page.hidden || fileMode !== "notes" || !current ||
        document.querySelector(":modal, :popover-open") || event.isComposing ||
        (!sidebar.hidden && matchMedia("(max-width: 700px)").matches)) return;
    event.preventDefault();
    if (!insertMenu.hidden) {
      insertMenu.hidden = true;
      tools.firstElementChild.setAttribute("aria-expanded","false");
      return;
    }
    void finish("close");
  });
  // A restricted device closes the editor during this first access check.
  access();
  async function openLinked(name, expectedScope, opener) {
    const view = session.view;
    if (page.hidden) await open.onclick();
    if (page.hidden || !session.workspace || session.view !== view || (expectedScope && scope !== expectedScope)) return;
    await edit(name, "read", scope, opener && {view, opener});
  }
  async function newNote() {
    if (!session.workspace || session.captureBlocked()) return;
    const previous = current;
    if (fileMode !== "notes") await showFiles("notes");
    const opening = page.hidden && open.onclick();
    const visit = navigation;
    if (opening) await opening;
    if (visit !== navigation || page.hidden || fileMode !== "notes" || !session.workspace || session.capturing || document.querySelector(":modal") ||
        add.disabled || current !== previous) return;
    if (current && !current.path && (!changed() || current.recovery)) {
      if (matchMedia("(max-width: 700px)").matches && !sidebar.hidden) el("#dismissSidebar").click();
      return (scroll.hidden ? text : reader.lastElementChild).focus();
    }
    await edit("");
  }
  async function reveal(path, expectedScope) {
    find.value = "";
    // Reload the folder once, then fetch the requested view. User navigation
    // during either request takes precedence over the pending reveal.
    const opening = open.onclick(null, false);
    const visit = navigation;
    const request = generation;
    await opening;
    if (visit !== navigation || request !== generation || page.hidden ||
        !session.workspace || scope !== expectedScope || add.disabled) return;
    const parent = path.split("/").slice(0,-1).join("/");
    if (allowed) {
      const showing = showFiles("all");
      const view = navigation;
      if (!await showing || view !== navigation || request !== generation ||
          scope !== expectedScope || page.hidden) return;
      fileFolder.value = parent;
      fileQuery.value = "";
      fileSort.selectedIndex = 0;
      renderFiles();
    } else {
      displayMode("notes");
      folder.value = parent;
      tag.value = "";
      tabs[0].click();
    }
    const target = [...(allowed ? rows : list).querySelectorAll("[data-path]")].find(row => row.dataset.path === path);
    if (target) {
      target.focus();
      target.scrollIntoView({block:"center"});
    }
  }
  function workingContext() {
    if (page.hidden) return;
    const view = {page:"files", view:fileMode, scope};
    if (fileMode !== "notes") view.summary = rows.innerText.slice(0,600);
    if (!current || editor.hidden || fileMode !== "notes") return view;
    return {...view, path:current.path, scope:current.scope, revision:current.revision,
      dirty:!!(changed() || current.pending || !current.revision || current.busy)};
  }
  async function refreshWorking(ref) {
    if (page.hidden) return;
    const entry = current;
    // A missing note is a deletion only once the folder listing has caught up.
    await load();
    if (entry !== current || !ref?.path || ref.dirty || JSON.stringify(ref) !== JSON.stringify(workingContext())) return;
    const data = await post("/notes", {op:"read", scope:entry.scope, path:entry.path, render:true}).catch(() => null);
    if (entry !== current || JSON.stringify(ref) !== JSON.stringify(workingContext()) || data?.revision === entry.revision) return;
    if (!data) {
      if (!find.value && !items.some(item => item.path === entry.path)) close();
      else state.textContent = localize("Refresh");
      return;
    }
    const start = text.selectionStart, end = text.selectionEnd, top = text.scrollTop;
    text.value = data.content;
    text.setSelectionRange(start,end);
    text.scrollTop = top;
    // The refreshed source already includes any title typed during creation.
    heading.hidden = true;
    heading.value = "";
    Object.assign(entry, {title:"", content:text.value, revision:data.revision});
    if (text.hidden) showReader(data,true);
  }
  return {review:reviewProposal, extendReview, endReview, workingContext, refreshWorking, openLinked, access, addCapture, newNote, reveal, async open(path, scope) {
    if (page.hidden) await open.onclick();
    if (!page.hidden && session.workspace) await edit(path, "read", scope);
  }};
};
