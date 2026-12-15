/* global localize, showMessagePopup */
window.mountTasks = function ({ applyAccess, chatFind, compact, composer, draft, el, features, lineIcon, local, node, openOptions, palette, post, select, session, showChat }) {
    function hideTasks() {
      el("#taskOptions").hidePopover();
      el("#taskFilters").hidePopover();
      el("#tasks").hidden = true;
      el("#openTasks").removeAttribute("aria-current");
    }
    const tasks = el("#tasks"), openTasks = el("#openTasks");
    const taskOptions = el("#taskOptions");
    let tasksLoading = false;
    const taskAdd = el("#taskAdd");
    el("[data-scope=tasks]").hidden = !features.personal_access;
    openTasks.hidden = !features.task_host;
    el("#checkTaskAccess").onclick = () => loadTasks();
    if (!local) {
      el("#taskViews").hidden = true;
      el("#chooseOwner").hidden = el("#taskOwner").parentElement.hidden = true;
    }
    let taskItems = [];
    openTasks.onclick = () => openTaskPage();
    async function openTaskPage() {
      showChat();
      chatFind.close();
      el("#chat").hidden = true;
      tasks.hidden = false;
      openTasks.setAttribute("aria-current", "page");
      el("#tasksTitle").focus();
      if (taskEditor.open) el("#taskName").focus();
      else await loadTasks();
    }
    document.addEventListener("keydown", event => {
      if (tasks.hidden || event.defaultPrevented || event.isComposing) return;
      if (!event.altKey && !event.shiftKey && (event.key === "F5" ||
          ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "r"))) {
        event.preventDefault();
        if (!taskEditor.open && !event.repeat) void loadTasks();
      }
      if (event.key === "Escape" && editingTask && taskEditor.open && !tasksLoading &&
          !document.querySelector(":modal, :popover-open")) {
        event.preventDefault();
        taskEditor.close();
        return;
      }
      if (event.key === "Escape" && !document.querySelector("dialog[open], :popover-open") &&
          !(compact.matches && !el("#sidebar").hidden)) {
        showChat();
        draft.focus();
      }
    }, true);
    const taskEditor = el("#taskEditor"), taskRepeat = el("#taskRepeat"), steps = el("#taskSteps");
    const taskLinks = el("#taskLinks"), sessionTasks = el("#sessionTasks");
    let editingTask = null, linkedRevision = "";
    const owner = el("#taskOwner"), startTime = el("#taskStart"), priority = el("#taskPriority"), flag = el("#taskFlag");
    owner.onchange = () => {
      el("#taskDelegation").hidden = owner.value !== "reflexio";
      el("#taskRetry").hidden = editingTask?.state !== "Blocked" || owner.value !== "reflexio";
    };
    function repeatLabels() {
      const days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
      const formatter = new Intl.DateTimeFormat(document.documentElement.lang, {weekday: "long"});
      taskRepeat.options.length = 4;
      days.forEach((day, index) => taskRepeat.add(new Option(
        localize("Every {day}").replace("{day}", formatter.format(new Date(2024, 0, index + 1))), day)));
    }
    repeatLabels();
    document.addEventListener("interface-language-change", repeatLabels);
    function addStep(step = {}) {
      const row = node("div", ""), check = node("input", ""), title = node("input", "");
      check.type = "checkbox";
      check.checked = Boolean(step.done);
      check.setAttribute("aria-label", localize("Completed"));
      title.value = step.title || "";
      title.maxLength = 500;
      title.setAttribute("aria-label", localize("Subtask"));
      const remove = node("button", "×");
      remove.type = "button";
      remove.setAttribute("aria-label", localize("Remove subtask"));
      remove.onclick = () => row.remove();
      row.append(check, title, remove);
      steps.append(row);
      return title;
    }
    el("#addStep").onclick = () => addStep().focus();
    const taskChips = el("#taskChips"), extras = el("#taskExtras");
    function updateTaskChips() {
      const due = el("#taskDue").value;
      const labels = [
        ["Location", localize("Details"), el("#chooseContent")],
        ["Due", due ? taskDate(due) + (taskRepeat.value ? " ↻" : "") : localize("Due date"), el("#chooseDue")],
        ["Owner", owner.selectedOptions[0].text, el("#chooseOwner")],
        ["Priority", priority.value === "0" ? localize("Priority") : priority.selectedOptions[0].text, el("#chooseFlag")],
        ["Tags", localize("Tags"), el("#chooseTags")],
      ];
      taskChips.replaceChildren();
      for (const [field, label, source] of labels) {
        if (!session.workspace && field === "Owner") continue;
        const chip = node("button", label);
        chip.title = field === "Location" ? label : field === "Priority" ? localize("Priority") : source.title;
        chip.type = "button";
        const svg = source.querySelector("svg").cloneNode(true);
        if (field === "Priority") svg.dataset.level = taskLevel(Number(priority.value));
        chip.prepend(svg);
        chip.onclick = () => {
          extras.hidden = field === "Location" && !extras.hidden;
          if (!extras.hidden) el("#task" + field).focus();
        };
        taskChips.append(chip);
      }
    }
    extras.addEventListener("change", updateTaskChips);
    function finishInlineEdit() {
      if (!editingTask) return;
      const row = taskEditor.closest("li");
      el("#taskGroups").before(taskEditor);
      el("#taskViews").inert = false;
      for (const other of el("#taskGroups").querySelectorAll("li")) other.inert = false;
      editingTask = null;
      row?.querySelector(".task-body").focus({preventScroll:true});
    }
    function readonlyTask(item) {
      return item.state === "Running" || (!session.workspace && item.owner === "reflexio");
    }
    function editTask(item) {
      if (taskEditor.open || tasksLoading) return;
      if (item && readonlyTask(item)) {
        const checklist = (item.subtasks || []).map(step => (step.done ? "☑ " : "☐ ") + step.title);
        void showMessagePopup([item.title, item.content, item.location, ...checklist].filter(Boolean).join("\n"));
        return;
      }
      capture++;
      editingTask = item;
      delete taskEditor.dataset.owner;
      taskEditor.classList.toggle("quick", !item);
      el("#taskDetails").hidden = !item;
      el("#taskLocation").value = item?.location || "";
      el("#taskMic").hidden = el("#dictate").hidden || el("#dictate").disabled;
      manual.clear();
      parseTask = session.workspace && !item;
      el("#taskEditorHeading").textContent = localize(item ? "Task details" : "Add a task");
      el("#taskName").value = item?.title ?? "";
      el("#taskContent").value = item?.content || "";
      for (const [button, label, symbol] of [
        [el("#taskCancel"), "Cancel", "M5 5l14 14M19 5 5 19"],
        [el("#taskFields .primary"), item ? "Save" : "Add", "M4 12l5 6L20 6"],
      ]) {
        button.replaceChildren(item ? lineIcon(symbol) : localize(label));
        button.title = localize(label);
        button.setAttribute("aria-label", button.title);
      }
      el("#taskDue").value = item?.due || "";
      el("#taskTime").value = item?.time || "";
      taskRepeat.value = item?.repeat || "";
      el("#taskTags").value = (item?.tags || []).join(", ");
      steps.replaceChildren();
      for (const step of item?.subtasks || []) addStep(step);
      el("#taskError").textContent = "";
      owner.value = item?.owner || "me";
      owner.onchange();
      startTime.value = item?.start || "";
      priority.value = !item?.priority ? "0" : item.priority < 5 ? "1" : item.priority > 5 ? "9" : "5";
      flag.checked = Boolean(item?.flagged);
      for (const field of [owner, startTime, priority, flag]) field.defaultChoice = field.type === "checkbox" ? field.checked : field.value;
      for (const control of el("#taskFields").elements) control.disabled = false;
      extras.hidden = Boolean(item);
      if (!item) {
        taskEditor.showModal();
        return;
      }
      const findRow = () => [...el("#taskGroups").querySelectorAll("li")].find(row => row.task === item);
      if (!findRow()) {
        filters.clear();
        if (item.archived) filters.set("Status", "Archived");
        else if (item.done) filters.set("Status", "Completed");
        setTaskView("all");
      }
      const row = findRow();
      if (!row) { editingTask = null; return; }
      el("#taskViews").inert = true;
      for (const other of el("#taskGroups").querySelectorAll("li")) other.inert = other !== row;
      row.append(taskEditor);
      updateTaskChips();
      taskEditor.show();
      taskEditor.scrollIntoView({block:"nearest"});
      el("#taskName").focus();
    }
    const manual = new Set();
    let parseTask = false, capture = 0;
    el("#taskDetails").addEventListener("input", event => manual.add(event.target.id));
    for (const button of el("#taskTools").children) {
      button.onclick = () => {
        el("#taskDetails").hidden = false;
        el("#task" + button.id.slice(6)).focus();
      };
    }
    el("#taskClose").onclick = () => taskEditor.close();
    el("#taskMic").onclick = () => composer.recordTask(el("#taskName"), el("#taskError"));
    taskEditor.onclose = () => {
      if (taskEditor.open) return;
      finishInlineEdit();
      capture++;
      composer.cancelTask();
      if (taskEditor.dataset.denied) {
        delete taskEditor.dataset.denied;
        void loadTasks();
      }
      for (const control of el("#taskFields").elements) control.disabled = false;
    };
    taskAdd.onclick = () => editTask(null);
    el("#taskCancel").onclick = () => taskEditor.close();
    taskEditor.oncancel = event => { if (tasksLoading) event.preventDefault(); };
    el("#taskFields").onsubmit = async event => {
      event.preventDefault();
      if (composer.recordingTask()) return;
      if (!session.workspace && editingTask?.owner === "reflexio") {
        el("#taskError").textContent = localize("Restore workspace access to save this assignment.");
        return;
      }
      const due = el("#taskDue").value, time = el("#taskTime").value;
      if (time && !due && !taskRepeat.value && !parseTask) {
        el("#taskError").textContent = localize("Choose a date for this time.");
        return;
      }
      const fields = {
        content: el("#taskContent").value, due, time, repeat: taskRepeat.value,
        tags: el("#taskTags").value.split(/[,，]/).map(tag => tag.trim().replace(/^#/, "")).filter(Boolean),
        subtasks: [...steps.children].map(row => ({
          title: row.children[1].value.trim(), done: row.children[0].checked,
        })).filter(step => step.title),
      };
      if (session.workspace && owner.value !== owner.defaultChoice) fields.owner = owner.value;
      if (session.workspace && event.submitter === el("#taskRetry")) fields.retry_run = editingTask.run;
      if (session.workspace && owner.value === "reflexio" && (fields.owner || startTime.value !== startTime.defaultChoice)) fields.start = startTime.value;
      if (priority.value !== priority.defaultChoice) fields.priority = Number(priority.value);
      if (flag.checked !== flag.defaultChoice) fields.flagged = flag.checked;
      let title = el("#taskName").value;
      const location = el("#taskLocation").value;
      if (location !== (editingTask?.location || "")) fields.location = location;
      if (parseTask) {
        const token = ++capture;
        const status = el("#taskError");
        status.textContent = localize("Reading task…");
        const form = el("#taskFields");
        for (const control of form.elements) if (control.id !== "taskClose") control.disabled = true;
        try {
          const parsed = await post("/tasks", {action: "parse", title});
          if (token !== capture || !taskEditor.open) return;
          if (!parsed.title) throw Error();
          title = parsed.title;
          for (const key of ["content", "location", "due", "time", "repeat", "priority", "tags"]) {
            if (parsed[key] && !manual.has("task" + key[0].toUpperCase() + key.slice(1))) fields[key] = parsed[key];
          }
          if (fields.time && !fields.due && !fields.repeat) {
            status.textContent = localize("Choose a date for this time.");
            el("#taskDetails").hidden = false;
            return;
          }
          status.textContent = "";
        } catch {
          if (token !== capture || !taskEditor.open) return;
          parseTask = false;
          el("#taskDetails").hidden = false;
          status.textContent = localize("Could not parse task. Review and save manually.");
          return;
        } finally {
          if (token === capture) for (const control of form.elements) control.disabled = false;
        }
      }
      if (editingTask) {
        if (editingTask.revision) fields.revision = editingTask.revision;
        if (fields.content === editingTask.content) delete fields.content;
        if (el("#taskTags").value === (editingTask.tags || []).join(", ")) delete fields.tags;
        if (JSON.stringify(fields.subtasks) === JSON.stringify(editingTask.subtasks || [])) delete fields.subtasks;
        if (due === (editingTask.due || "") && time === (editingTask.time || "") &&
            fields.repeat === (editingTask.repeat || "")) {
          delete fields.due;
          delete fields.time;
          delete fields.repeat;
        }
      }
      await loadTasks(editingTask ? "edit" : "create",
        {item_id: editingTask?.id, title: title === editingTask?.title ? undefined : title, fields});
    };
    function renderTaskLinks(items) {
      const linked = items.filter(item => item.session === session.id && !item.done && !item.archived);
      if (!linked.length) taskLinks.hidePopover();
      sessionTasks.hidden = !linked.length;
      sessionTasks.textContent = "☑ " + localize("Tasks") + " (" + linked.length + ")";
      taskLinks.replaceChildren();
      for (const item of linked) {
        const button = node("button", item.title);
        button.onclick = async () => {
          taskLinks.hidePopover();
          await openTaskPage();
          const current = taskItems.find(task => task.id === item.id && !task.done);
          if (current && !tasks.hidden) editTask(current);
        };
        taskLinks.append(button);
      }
    }
    async function refreshTaskLinks(active, view, revision) {
      try {
        const data = await post("/tasks", {action: "read"});
        if (session.workspace && active === session.id && view === session.view && revision === linkedRevision && tasks.hidden && !taskEditor.open) {
          taskItems = data.items || [];
          renderTaskLinks(taskItems);
        }
      } catch {
        if (active === session.id && view === session.view && revision === linkedRevision) sessionTasks.hidden = true;
      }
    }
    function taskDate(value) {
      return new Date(value + "T12:00:00").toLocaleDateString(document.documentElement.lang, {dateStyle: "medium"});
    }
    function repeatLabel(value) {
      return [...taskRepeat.options].find(option => option.value === value)?.text || localize("Repeat");
    }
    function taskRow(item) {
      const row = node("li", ""), checkbox = node("input", "");
      row.task = item;
      checkbox.type = "checkbox";
      checkbox.checked = item.done;
      checkbox.value = item.id;
      checkbox.setAttribute("aria-label", item.title);
      checkbox.onchange = async () => {
        const inputs = [...el("#taskGroups").querySelectorAll("input")];
        const position = inputs.indexOf(checkbox);
        await loadTasks(item.done ? "reopen" : "complete",
          {item_id: item.id, fields: {expected: item.due, revision: item.revision}});
        if (tasks.hidden || document.activeElement !== document.body) return;
        const open = [...el("#taskGroups").querySelectorAll("input:not(:checked)")];
        const next = item.done ? open.find(input => input.value === item.id) : open[position];
        (next || filterButton).focus();
      };
      const edit = node("button", "");
      edit.className = "task-body";
      if (readonlyTask(item)) {
        edit.disabled = session.workspace;
        checkbox.disabled = true;
        edit.title = checkbox.title = localize(item.state === "Running" ? "Running" : "Manage this task on your computer.");
      }
      edit.onclick = () => editTask(item);
      edit.append(node("strong", item.title));
      if (item.content) edit.append(node("span", item.content));
      const info = node("small", "");
      if (item.owner === "reflexio") info.append(node("span", "Reflexio · " + localize(item.state || "Queued")));
      if (item.due) {
        const due = node("time", [taskDate(item.due), item.time].filter(Boolean).join(" "));
        due.dateTime = item.due + (item.time ? "T" + item.time : "");
        due.classList.toggle("overdue", !item.done && item.due < taskToday);
        due.prepend(lineIcon(filterIcons.Date));
        if (item.repeat) {
          const repeat = lineIcon("M3 11V9a3 3 0 0 1 3-3h14m-3-3 3 3-3 3M21 13v2a3 3 0 0 1-3 3H4m3 3-3-3 3-3");
          repeat.removeAttribute("aria-hidden");
          repeat.setAttribute("role", "img");
          repeat.setAttribute("aria-label", repeatLabel(item.repeat));
          due.append(repeat);
        }
        info.append(due);
      }
      if (info.childElementCount) edit.append(info);
      const more = node("button", "⋯");
      more.className = "task-more";
      more.title = localize("More options for {title}").replace("{title}", () => item.title);
      more.setAttribute("aria-label", more.title);
      more.setAttribute("aria-controls", taskOptions.id);
      more.onclick = () => showTaskOptions(item, more, checkbox);
      row.append(checkbox, edit, more);
      return row;
    }
    const taskIcons = {
      Copy: "M9 9h12v12H9zM5 15H3V3h12v2",
      Archive: "M3 4h18v4H3zM5 8v12h14V8M10 12h4",
      Unarchive: "M4 10v10h16V10M12 15V3m-5 5 5-5 5 5",
      Complete: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6",
      Reopen: "M4 4v6h6M4 10a8 8 0 1 1 1 7",
      "Set iPhone alert": "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 7v5l3 2",
      "Open task": "M14 4h6v6m0-6-10 10M10 5H4v15h15v-6",
      "View run": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M10 8l6 4-6 4z",
      "Open chat": "M3 4h18v13H9l-6 4z",
      Delete: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
    };
    function showTaskOptions(item, anchor, checkbox) {
      taskOptions.replaceChildren();
      function action(label, run) {
        const button = node("button", localize(label));
        const icon = lineIcon(taskIcons[label]);
        icon.classList.add("icon");
        button.prepend(icon);
        if (label === "Delete") button.dataset.action = "delete";
        button.onclick = () => {
          taskOptions.hidePopover();
          anchor.focus();
          run();
        };
        taskOptions.append(button);
        return button;
      }
      if (!item.done && document.documentElement.hasAttribute("data-phone-alerts")) {
        const alert = action("Set iPhone alert", () => {});
        alert.dataset.phoneAlert = JSON.stringify({
          kind: "reminder", title: Array.from(item.title).slice(0,120).join(""),
          at: item.due ? item.due + "T" + (item.time || "08:00") : "",
        });
      }
      action("Copy", async () => {
        const text = [item.title, item.content].filter(Boolean).join("\n");
        try {
          await navigator.clipboard.writeText(text);
        } catch {
          void showMessagePopup(localize("Select the text to copy it.") + "\n\n" + text);
        }
      });
      if (!readonlyTask(item)) {
        if (session.workspace) action(item.archived ? "Unarchive" : "Archive", () => loadTasks("edit",
          {item_id: item.id, fields: {revision: item.revision, archived: !item.archived}}));
        action(item.done ? "Reopen" : "Complete", () => checkbox.click());
      }
      if (!session.workspace || !readonlyTask(item)) action("Open task", () => editTask(item));
      if (item.run) action("View run", () => select(item.run));
      if (item.session) action("Open chat", () => select(item.session));
      const meta = node("small", "");
      if (item.flagged) meta.append(node("span", "⚑ " + localize("Flag")));
      if (item.priority) meta.append(node("span", localize(item.priority < 5 ? "High" : item.priority > 5 ? "Low" : "Medium")));
      if (item.repeat) meta.append(node("span", "↻ " + repeatLabel(item.repeat)));
      if (item.subtasks?.length) meta.append(node("span", "☑ " + item.subtasks.filter(t => t.done).length + "/" + item.subtasks.length));
      for (const tag of item.tags || []) meta.append(node("span", "#" + tag));
      if (item.created) meta.append(node("span", localize("Created {date}").replace("{date}", taskDate(item.created))));
      if (meta.childElementCount) taskOptions.append(meta);
      if (session.workspace && item.state !== "Running") {
        action("Delete", async () => {
          if (await showMessagePopup(localize("Delete task?") + " " + item.title, localize("Delete"))) {
            await loadTasks("delete", {item_id: item.id, fields: {revision: item.revision}});
          }
        });
      }
      openOptions(taskOptions, anchor);
    }
    let taskToday = "", taskView = "all";
    const filterMenu = el("#taskFilters"), filterButton = el("#taskFilter");
    const filters = new Map();
    const views = el("#taskViews").querySelectorAll("[data-view]");
    const levels = ["High", "Medium", "Low", "None"];
    const dateRanges = ["Today", "This week", "Next 7 days", "This month", "Next 30 days", "No date"];
    const optionsForTasks = {
      Date: dateRanges, Priority: levels, Tags: [], Owner: ["Me", "Reflexio"],
      Status: ["Active", "Completed", "Archived"],
      "Group by": ["Priority", "Owner", "Date", "Tags", "Status", "Date added"],
      "Sort by": ["Name", "Due date", "Date added", "Priority", "Owner", "Status"],
    };
    function taskLevel(value) {
      return !value ? "None" : value < 5 ? "High" : value > 5 ? "Low" : "Medium";
    }
    function taskProperty(item, key) {
      switch (key) {
        case "Priority": return taskLevel(item.priority);
        case "Owner": return item.owner === "reflexio" ? "Reflexio" : "Me";
        case "Date": return item.due || "";
        case "Date added": return item.created || "";
        case "Tags": return item.tags?.join(", ") || "";
        case "Status": return item.archived ? "Archived" : item.done ? "Completed" : "Active";
      }
    }
    function matchesDate(due, range) {
      if (range === "No date") return !due;
      if (!due || due < taskToday) return false;
      const day = new Date(taskToday + "T00:00:00Z");
      const offset = (Date.parse(due) - day.getTime()) / 86400000;
      switch (range) {
        case "Today": return offset === 0;
        case "This week": return offset + (day.getUTCDay() + 6) % 7 < 7;
        case "Next 7 days": return offset < 7;
        case "This month": return due.slice(0, 7) === taskToday.slice(0, 7);
        case "Next 30 days": return offset < 30;
      }
    }
    let showCompleted = false;
    const filterIcons = {
      Date: "M4 5h16v16H4zM4 10h16M8 3v4m8-4v4",
      Priority: "M5 21V4l14 1v10L5 14",
      Tags: "M10 3 6 21M18 3l-4 18M4 9h17M3 15h17",
      Owner: "M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0",
      Status: "M21 12a9 9 0 1 1-9-9m4 1 2 1m2 3 1 1M12 8v5l3 2",
      "Group by": "M3 4h7v6H3zM14 4h7v6h-7zM3 14h7v6H3zM14 14h7v6h-7z",
      "Sort by": "M4 5h11M4 10h8M4 15h5M18 5v15m-4-4 4 4 4-4",
      Reset: taskIcons.Reopen,
      "Completed tasks": taskIcons.Complete,
    };
    function taskFilterMenu() {
      filterMenu.replaceChildren();
      const panel = node("div", "");
      panel.id = "taskChoices";
      panel.popover = "auto";
      let active, timer;
      const close = () => {
        clearTimeout(timer);
        panel.hidePopover();
        active?.setAttribute("aria-expanded", "false");
      };
      filterMenu.onbeforetoggle = event => { if (event.newState === "closed") clearTimeout(timer); };
      panel.onbeforetoggle = event => {
        if (event.newState === "closed") active?.setAttribute("aria-expanded", "false");
      };
      function apply() {
        filterMenu.hidePopover();
        renderTasks();
        filterButton.focus();
      }
      function submenu(anchor, focus) {
        clearTimeout(timer);
        if (!filterMenu.matches(":popover-open")) return;
        const key = anchor.dataset.filter;
        active?.setAttribute("aria-expanded", "false");
        active = anchor;
        anchor.setAttribute("aria-expanded", "true");
        panel.replaceChildren();
        const back = node("button", localize(key));
        back.prepend(lineIcon("M15 5l-7 7 7 7"));
        back.onclick = () => { close(); anchor.focus(); };
        panel.append(back);
        const values = key === "Tags" ? [...new Set(taskItems.flatMap(item => item.tags || []))].sort() : optionsForTasks[key];
        const fallback = key === "Group by" ? "None" : key === "Sort by" ? "Default" : "All";
        for (const value of ["", ...values]) {
          const button = node("button", key === "Tags" && value ? "#" + value : localize(value || fallback));
          button.onclick = () => {
            if (value) filters.set(key, value);
            else filters.delete(key);
            apply();
          };
          button.setAttribute("aria-pressed", String(value === (filters.get(key) || "")));
          if (key === "Priority" && value) {
            const icon = lineIcon(filterIcons.Priority);
            icon.dataset.level = value;
            button.prepend(icon);
          }
          panel.append(button);
        }
        if (!panel.matches(":popover-open")) panel.showPopover();
        const rect = filterMenu.getBoundingClientRect(), width = panel.offsetWidth;
        const right = rect.right + width <= innerWidth - 4;
        const overlay = !right && rect.left < width + 4;
        back.hidden = !overlay;
        panel.style.left = (overlay ? rect.left : right ? rect.right - 1 : rect.left - width + 1) + "px";
        panel.style.top = Math.max(4, Math.min(overlay ? rect.top : anchor.getBoundingClientRect().top - 5,
          innerHeight - panel.offsetHeight - 4)) + "px";
        panel.scrollTop = 0;
        panel.onkeydown = event => {
          if (event.key === "ArrowLeft") { event.preventDefault(); back.click(); }
        };
        if (focus) (panel.querySelector("[aria-pressed=true]") || back.nextElementSibling).focus();
      }
      function row(key, tag = "button") {
        const element = node(tag, localize(key));
        element.prepend(lineIcon(filterIcons[key]));
        element.onpointerenter = close;
        filterMenu.append(element);
        return element;
      }
      for (const key of Object.keys(optionsForTasks)) {
        const button = row(key);
        button.dataset.filter = key;
        button.setAttribute("aria-expanded", "false");
        button.setAttribute("aria-controls", panel.id);
        const value = filters.get(key);
        if (value) button.append(node("small", key === "Tags" ? "#" + value : localize(value)));
        button.append(lineIcon("M9 5l7 7-7 7"));
        button.onclick = () => submenu(button, true);
        button.onkeydown = event => {
          if (event.key === "ArrowRight") { event.preventDefault(); submenu(button, true); }
        };
        button.onpointerenter = event => {
          if (event.pointerType !== "mouse") return;
          clearTimeout(timer);
          timer = setTimeout(() => submenu(button, false), 130);
        };
        button.onpointerleave = () => clearTimeout(timer);
      }
      const toggle = node("input", "");
      toggle.type = "checkbox";
      toggle.className = "settings-switch";
      toggle.setAttribute("role", "switch");
      toggle.checked = filters.get("Status") === "Completed" || (!filters.has("Status") && showCompleted);
      toggle.onchange = () => {
        showCompleted = toggle.checked;
        filters.delete("Status");
        apply();
      };
      row("Completed tasks", "label").append(toggle);
      const reset = row("Reset");
      reset.id = "taskReset";
      reset.onclick = () => {
        filters.clear();
        showCompleted = false;
        apply();
      };
      filterMenu.append(panel);
      filterMenu.scrollTop = 0;
      openOptions(filterMenu, filterButton);
    }
    filterButton.onclick = taskFilterMenu;
    el("#taskSearch").onclick = () => palette.open("tasks");
    function setTaskView(view) {
      taskView = view;
      for (const button of views) button.setAttribute("aria-pressed", String(button.dataset.view === view));
      renderTasks();
    }
    for (const view of views) view.onclick = () => setTaskView(view.dataset.view);
    function renderTasks() {
      const body = el("#taskGroups"), state = filters.get("Status");
      body.replaceChildren();
      filterButton.setAttribute("aria-pressed", String(filters.size > 0 || showCompleted));
      const items = taskItems.filter(item => {
        if (!state && item.archived) return false;
        if (item.done && !showCompleted && state !== "Completed" && state !== "Archived") return false;
        if (taskView === "today" && item.due !== taskToday) return false;
        if (taskView === "upcoming" && !(item.due > taskToday)) return false;
        for (const [key, value] of filters) {
          if (key === "Group by" || key === "Sort by") continue;
          if (key === "Date") {
            if (!matchesDate(item.due, value)) return false;
          } else if (key === "Tags") {
            if (!item.tags?.includes(value)) return false;
          } else if (taskProperty(item, key) !== value) return false;
        }
        return true;
      });
      const sort = filters.get("Sort by"), group = filters.get("Group by");
      const compare = (a, b) => String(a).localeCompare(String(b), document.documentElement.lang, {numeric:true});
      function order(item) {
        if (!sort || sort === "Date added") return -(item.created_at || 0);
        if (sort === "Name") return item.title;
        if (sort === "Due date") return item.due ? item.due + (item.time || "") : "9999-12-31T23:59";
        if (sort === "Priority") return item.priority || 10;
        return localize(taskProperty(item, sort));
      }
      items.sort((a, b) => {
        const left = order(a), right = order(b);
        return typeof left === "number" ? left - right : compare(left, right);
      });
      const groups = new Map();
      for (const item of items) {
        const name = group ? taskProperty(item, group) : "";
        if (!groups.has(name)) groups.set(name, node("ul", ""));
        groups.get(name).append(taskRow(item));
      }
      const byDate = group === "Date" || group === "Date added";
      const names = [...groups.keys()].sort((a,b) => {
        if (!a || !b) return a ? -1 : 1;
        if (group === "Priority") return levels.indexOf(a) - levels.indexOf(b);
        return compare(a,b);
      });
      for (const name of names) {
        if (group) {
          const heading = !name ? localize(byDate ? "No date" : "None") :
            byDate ? taskDate(name) : group === "Tags" ? name : localize(name);
          body.append(node("h3", heading));
        }
        body.append(groups.get(name));
      }
      if (!items.length) body.append(node("p", localize("No tasks")));
    }
    async function loadTasks(action = "read", fields = {}) {
      if (tasksLoading) return;
      const status = el("#taskStatus"), body = el("#taskGroups");
      taskOptions.hidePopover();
      tasksLoading = true;
      const priorStatus = status.textContent;
      taskEditor.inert = taskAdd.inert = true;
      body.inert = true;
      status.textContent = localize("Loading…");
      let version = session.accessVersion;
      try {
        if (action !== "read") await post("/tasks", {action, ...fields});
        if (taskEditor.open) {
          delete taskEditor.dataset.denied;
          taskEditor.close();
          finishInlineEdit();
        }
        // Only repeat reads. A permission change must never replay a write.
        let data;
        do {
          version = session.accessVersion;
          data = await post("/tasks", {action: "read"});
        } while (version !== session.accessVersion);
        body.replaceChildren();
        if (!local) applyAccess(data.workspace === true);
        taskItems = data.items;
        el("#taskAccess").hidden = true;
        el("#taskViews").hidden = el("[data-scope=tasks]").hidden = false;
        renderTaskLinks(taskItems);
        taskToday = data.today;
        status.textContent = data.skipped ? localize("Skipped invalid or duplicate files") + " (" + data.skipped + ")" : "";
        renderTasks();
      } catch (error) {
        if (!local && error.detail?.task_access === false) {
          if (version !== session.accessVersion) {
            status.textContent = priorStatus;
            if (!taskEditor.open) queueMicrotask(() => loadTasks());
            else el("#taskError").textContent = localize("Access changed. Your draft is still here. Review it before saving.");
            return;
          }
          const wasTrusted = session.workspace;
          applyAccess(false);
          if (taskEditor.open) {
            status.textContent = priorStatus;
            if (!wasTrusted) el("#taskError").textContent = localize("Task sharing is off. Turn it back on at the server and save again, or copy your changes before closing.");
            taskEditor.dataset.denied = "true";
            return;
          }
          taskItems = [];
          body.replaceChildren();
          status.textContent = "";
          el("#taskAccess").hidden = false;
          el("#taskViews").hidden = el("[data-scope=tasks]").hidden = true;
          return;
        }
        if (taskEditor.open) {
          el("#taskError").textContent = localize(error.detail?.stale ? "This task changed. Refresh Tasks." : "Could not save this task. Check the details and try again.");
          status.textContent = priorStatus;
          return;
        }
        if (error.detail?.stale) {
          status.textContent = localize("This task changed. Refresh Tasks.");
          for (const box of body.querySelectorAll("input")) {
            if (box.value === fields.item_id) box.checked = false;
          }
          return;
        }
        status.textContent = localize("Could not load task files. Check the folder and try again.");
        body.replaceChildren();
        taskItems = [];
      } finally {
        taskEditor.inert = taskAdd.inert = body.inert = false;
        if (action === "create" && !taskEditor.open && !tasks.hidden) taskAdd.focus();
        tasksLoading = false;
      }
    }

    function access() {
      linkedRevision = "";
      el("#chooseOwner").hidden = el("#taskOwner").parentElement.hidden = !session.workspace;
      if (session.workspace) {
        if (taskEditor.open && taskEditor.dataset.owner) {
          owner.value = taskEditor.dataset.owner;
          owner.onchange();
          if (editingTask) updateTaskChips();
        }
      } else {
        taskItems = [];
        renderTaskLinks([]);
        el("[data-scope=tasks]").hidden = true;
        if (taskEditor.open) {
          taskEditor.dataset.denied = "true";
          capture++;
          parseTask = false;
          for (const control of el("#taskFields").elements) control.disabled = false;
          taskEditor.dataset.owner = owner.value;
          owner.value = "me";
          owner.onchange();
          if (editingTask) updateTaskChips();
          el("#taskError").textContent = localize("Access changed. Your draft is still here. Review it before saving.");
        } else {
          el("#taskGroups").replaceChildren();
        }
      }
      if (!tasks.hidden && !tasksLoading && !taskEditor.open) void loadTasks();
    }
    function update(rows, active, view) {
      if (session.workspace && !openTasks.hidden) {
        const lastTask = rows.findLast(row => row.kind === "tool_result" && row.data?.tool === "tasks");
        if (lastTask && lastTask.id !== linkedRevision) {
          linkedRevision = lastTask.id;
          void refreshTaskLinks(active, view, lastTask.id);
        }
      }
    }
    return {
      access, update, open: openTaskPage, hide: hideTasks,
      reset() { linkedRevision = ""; },
      clear() { sessionTasks.hidden = true; taskLinks.hidePopover(); },
      items: () => [
        ...taskItems.map(item => ({
          id: "task:" + item.id, section: "tasks", title: item.title, detail: item.content || item.due || "",
          keywords: [item.location, item.due, ...(item.tags || [])],
          run: async () => {
            if (tasks.hidden) await openTaskPage();
            const current = taskItems.find(task => task.id === item.id);
            if (current && !tasks.hidden && (!session.workspace || current.state !== "Running")) editTask(current);
            else if (current?.run) select(current.run);
          },
        })),
      ],
    };
};
