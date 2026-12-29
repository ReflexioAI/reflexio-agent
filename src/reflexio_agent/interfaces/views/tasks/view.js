/* global localize, showMessagePopup */
window.mountTasks = function ({ activityIcon, applyAccess, chatFind, compact, composer, draft, el, features, lineIcon, local, node, openOptions, palette, post, select, session, showChat }) {
    const scrollPositions = new Map();
    let positionKey = "";
    function rememberPosition() {
      if (positionKey && !tasks.hidden)
        scrollPositions.set(positionKey, [tasks.scrollTop, groupsBody.scrollLeft, taskSidebar.scrollTop]);
    }
    let visit = 0;
    function hideTasks() {
      visit++;
      rememberPosition();
      positionKey = "";
      el("#taskOptions").hidePopover();
      el("#taskFilters").hidePopover();
      el("#tasks").hidden = true;
      el("#openTasks").removeAttribute("aria-current");
    }
    const tasks = el("#tasks"), openTasks = el("#openTasks");
    // Only full workspace clients can see private sources and run controls.
    const panel = el("#taskPanel"),
      content = el("#taskPanelBody"),
      panelError = el("#taskPanelError");
    const taskSidebar = el("#taskSidebar");
    const detailDrafts = new Map();
    function hasDetailDraft(item) {
      return !!item && detailDrafts.get(item.id)?.revision === item.revision;
    }
    let selectedTask = "";
    const suggested = el("#taskSuggested"),
      planning = el("#taskPlanning");
    const controls = [...planning.querySelectorAll("[name]")];
    const attention = ["Needs input", "Needs approval", "Ready for review", "Blocked"];
    let suggestions = [],
      version = 0,
      pending = false;
    const paused = t => t.paused || t.until > taskToday || t.state === "Paused";
    const children = t => taskItems.filter(child => child.parent === t.id && !child.archived);
    const byId = id => taskItems.find(t => t.id === id);
    const request = (action, fields = {}, item_id = "", title = "") => post("/tasks", { action, fields, item_id, title });
    function button(label, run, primary = false) {
      const b = node("button", localize(label));
      b.type = "button";
      if (primary) b.className = "primary";
      b.onclick = () => run(b);
      return b;
    }
    function field(parent, label, value = "", type = "text") {
      const wrap = node("label", localize(label));
      const input = document.createElement(type === "textarea" ? type : "input");
      if (type !== "textarea") input.type = type;
      if (type === "checkbox") input.checked = Boolean(value);
      else input.value = value;
      wrap.append(input);
      parent.append(wrap);
      return input;
    }
    function section(parent) {
      const box = node("div", "");
      box.className = "task-section";
      parent.append(box);
      return box;
    }
    function actions(parent, ...buttons) {
      const bar = node("div", "");
      bar.className = "settings-actions";
      bar.append(...buttons);
      parent.append(bar);
      return bar;
    }
    function showPanel(title) {
      el("#taskPanelTitle").textContent = title;
      content.ondragover = content.ondrop = null;
      content.replaceChildren();
      panelError.textContent = "";
      if (!panel.open) panel.showModal();
      panel.scrollTop = 0;
    }
    panel.oncancel = event => {
      if (pending) event.preventDefault();
    };
    el("#taskPanelClose").onclick = () => panel.close();
    async function busy(run) {
      if (pending) return;
      const target = panel.open ? content : el("#taskGroups");
      const status = panel.open ? panelError : el("#taskStatus");
      const snapshot = session.accessVersion;
      pending = target.inert = el("#taskPanelClose").disabled = true;
      taskAdd.disabled = true;
      status.textContent = localize("Loading…");
      try {
        await run();
        if (status.textContent === localize("Loading…")) status.textContent = "";
      } catch (error) {
        status.textContent = localize(
          error.detail?.stale
            ? "This task changed. Refresh Tasks."
            : "Could not finish. Check the details, connection and AI provider."
        );
      } finally {
        pending = target.inert = el("#taskPanelClose").disabled = false;
        taskAdd.disabled = false;
        if (!session.workspace || snapshot !== session.accessVersion) panel.close();
      }
    }
    function stateLabel(t) {
      if (t.done) return "Completed";
      if (t.pause_requested) return "Pausing";
      if (paused(t)) return "Paused";
      if (t.after && !byId(t.after)?.done) return "Waiting";
      if (t.state === "Queued" && (t.retry_at || t.start) > hostTime) return "Scheduled";
      return t.state || "";
    }
    function bindPlanning(item) {
      planning.open = false;
      planning.hidden = !session.workspace;
      for (const c of controls) {
        if (c.tagName === "SELECT") {
          c.length = 1;
          for (const t of taskItems) if (t !== item && !t.archived) c.add(new Option(t.title, t.id));
        }
        if (c.type === "checkbox") c.checked = !!item?.[c.name];
        else c.value = item?.[c.name === "actual" ? "spent" : c.name] || "";
        c.initial = c.type === "checkbox" ? c.checked : c.value;
      }
    }
    function savePlanning(fields) {
      for (const c of controls) {
        const val = c.type === "checkbox" ? c.checked : c.value;
        if (c.initial !== val) fields[c.name] = c.type === "number" ? Number(val) : val;
      }
    }
    function amend(item, changes, operation = "edit") {
      return busy(async () => {
        await request(operation, { revision: item.revision, run: item.run, ...changes }, item.id);
        panel.close();
        await loadTasks();
      });
    }
    function phoneLayout() {
      return document.documentElement.hasAttribute("data-phone-layout");
    }
    function phoneAlert(item, action) {
      if (item.done || !document.documentElement.hasAttribute("data-phone-alerts")) return;
      const alert = action("Set iPhone alert", () => {});
      alert.dataset.phoneAlert = JSON.stringify({
        kind: "reminder", title: Array.from(item.title).slice(0,120).join(""),
        at: item.due ? item.due + "T" + (item.reminder || item.time || "08:00") : "",
      });
      return alert;
    }
    function reviewTask(t, destination = content) {
      function additional(label) {
        if (destination === content) return section(content);
        const details = node("details", "");
        details.className = "task-section";
        details.append(node("summary", localize(label)));
        destination.append(details);
        return details;
      }
      const inline = destination !== content;
      const draftFields = new Map();
      function draftField(parent, label, type = "text") {
        const input = field(parent, label, type === "checkbox" ? false : "", type);
        draftFields.set(label, input);
        return input;
      }
      if (inline || layout !== "details") selectedTask = t.id;
      const state = stateLabel(t);
      if (!inline) showPanel(t.title);
      else {
        const heading = node("h2", t.title);
        if (phoneLayout() && !readonlyTask(t)) {
          const row = node("div", "");
          row.className = "task-detail-heading";
          row.append(heading, button("Edit", () => editTask(t)));
          destination.append(row);
        } else destination.append(heading);
        const meta = [taskProperty(t, "Owner"), state || stage(t)].map(localize);
        if (t.due) meta.push([taskDate(t.due), t.time].filter(Boolean).join(" "));
        destination.append(node("small", meta.join(" · ")));
      }
      const top = section(destination);
      if (state && !inline) top.append(node("strong", localize(state)));
      if (inline && t.content && (t.activity || t.report)) top.append(node("p", t.content));
      if (t.activity || t.report || t.content) top.append(node("p", t.activity || t.report || t.content));
      if (t.condition) top.append(node("p", t.condition + " · " + t.interval + " min"));
      const next = (t.state === "Queued" && t.retry_at) || t.start;
      if (next && !t.done)
        top.append(
          node(
            "small",
            localize(t.state === "Monitoring" || t.retry_at ? "Next check" : "Start time") + " · " + next.replace("T", " ")
          )
        );
      if (t.after) top.append(node("p", localize("After") + " · " + (byId(t.after)?.title || localize("Missing task"))));
      if (t.source || t.note) top.append(node("p", [...new Set([t.source, t.note].filter(Boolean))].join(" · ")));
      const bar = actions(top);
      if (inline) {
        const facts = node("div", "");
        facts.className = "task-facts";
        if (t.repeat) facts.append(node("span", repeatLabel(t.repeat)));
        progressFacts(t, facts);
        if (personal(t) && t.due) {
          const label = phoneLayout()
            ? (t.reminder ? "Change desktop reminder" : "Add desktop reminder")
            : (t.reminder ? "Reschedule reminder" : "Add reminder");
          facts.append(button(label, () => {
            showPanel(t.title);
            const alarm = field(content, "Reminder on due date", t.reminder || t.time || "", "time");
            alarm.required = true;
            content.append(node("small", localize("Host time. Requires desktop reminders and the desktop app running.")));
            const set = button("Save reminder", () => {
              if (alarm.reportValidity()) amend(t, {reminder: alarm.value});
            }, true);
            actions(content, set);
            if (t.reminder) content.append(button("Remove reminder", () => amend(t, {reminder: ""})));
          }));
        }
        if (phoneLayout()) {
          const alert = phoneAlert(t, button);
          if (alert) facts.append(alert);
        }
        bar.before(facts);
      }
      const goal = t.target && !t.repeat && (t.progress || 0) < t.target;
      if (inline && personal(t) && t.target) {
        const amount = draftField(top, "Progress", "number");
        amount.min = 0;
        amount.max = 1000000000;
        amount.required = true;
        amount.value = t.progress || 0;
        bar.before(amount.parentElement);
        bar.append(button("Update progress", () => {
          if (amount.reportValidity()) amend(t, {progress: amount.valueAsNumber});
        }, goal));
      }
      if (inline && personal(t))
        bar.append(button(t.repeat ? "Complete occurrence" : "Complete", () => loadTasks("complete", {
          item_id: t.id, fields: { expected: t.due, revision: t.revision }
        }), !goal));
      if (personal(t) && session.workspace) {
        if (outlook.targets?.length && !t.done) bar.append(button("Add to calendar", () => calendarEvent({},t)));
        const active = taskItems.find(x => x.timer);
        if ((!active && !paused(t)) || t.timer)
          bar.append(
            button(t.timer ? "Stop timer" : "Start timer", () => amend(t, {}, t.timer ? "clock_out" : "clock_in"))
          );
        if (t.timer || t.spent) top.append(node("small", localize("Minutes spent") + " · " + worked(t)));
        if (!t.locked && !t.timer && outlook.snapshot)
          bar.append(
            button("Planned time", () => place(t, t.planned || outlook.rows?.find(r => r.id === t.id)?.planned || ""))
          );
      }
      if (t.run)
        bar.append(
          button("View run", () => {
            panel.close();
            select(t.run);
          })
        );
      if (t.session)
        bar.append(
          button("Open chat", () => {
            panel.close();
            select(t.session);
          })
        );
      if (t.note && el("#openNotes"))
        bar.append(
          button("Open note", () => {
            panel.close();
            document.dispatchEvent(new CustomEvent("task-note", { detail: t.note }));
          })
        );
      if (t.context) top.append(node("p", t.context));
      if (!t.done && !t.archived) {
        if (t.review_on && t.state !== "Running") {
          const feedback = draftField(top, "Review notes", "textarea");
          actions(
            top,
            button("Mark reviewed", () => amend(t, { answer: feedback.value }, "reviewed"))
          );
        }
        if (t.state === "Running") {
          if (!t.pause_requested) bar.append(button("Pause", () => amend(t, {}, "pause_run")));
        } else {
          if (t.state === "Paused" || (!paused(t) && attention.includes(t.state))) {
            const reply = draftField(top, "Response or new instructions", "textarea");
            const decisions = actions(
              top,
              button(
                "Respond",
                () => {
                  if (!reply.value.trim()) return reply.focus();
                  return amend(t, { answer: reply.value }, "respond");
                },
                state === "Needs input"
              )
            );
            if (state === "Needs approval")
              decisions.append(button("Approve this step", () => amend(t, {}, "approve"), true));
            if (state === "Ready for review") decisions.append(button("Accept result", () => amend(t, {}, "accept"), true));
            if (t.state === "Paused")
              decisions.append(
                button(
                  "Resume",
                  () => amend(t, { answer: localize("Continue from the previous result.") }, "respond"),
                  true
                )
              );
          } else
            bar.append(
              button(paused(t) ? "Resume" : "Pause", () =>
                amend(t, paused(t) ? { paused: false, until: "" } : { paused: true })
              )
            );
          if (t.repeat) bar.append(button("Skip once", () => amend(t, {}, "skip")));
          if (t.owner !== "reflexio") bar.append(button("Delegate to Reflexio", () => delegate(t)));
          bar.append(button("Ask Reflexio", () => advice(t)));
          if (!inline || !phoneLayout()) bar.append(button("Open task", () => {
            panel.close();
            editTask(t);
          }));
          const child = additional("Subtasks");
          const title = draftField(child, "New child task");
          for (const step of t.subtasks || [])
            if (!step.done && !children(t).some(c => c.title === step.title))
              child.append(
                button(step.title, () => {
                  title.value = step.title;
                  if (inline) saveDraft();
                  title.focus();
                })
              );
          const delegateChild = draftField(child, "Delegate to Reflexio", "checkbox");
          actions(
            child,
            button("Add task", () =>
              busy(async () => {
                if (!title.value.trim()) return title.focus();
                await request(
                  "create",
                  { parent: t.id, owner: delegateChild.checked ? "reflexio" : "me", review: delegateChild.checked },
                  undefined,
                  title.value
                );
                title.value = "";
                delegateChild.checked = false;
                if (inline) saveDraft();
                panel.close();
                await loadTasks();
              })
            )
          );
          for (const task of children(t))
            child.append(button((task.done ? "✓ " : "○ ") + task.title, () => reviewTask(task)));
        }
      }
      if (inline && personal(t)) {
        const secondary = [...bar.children].filter(b => !b.classList.contains("primary") &&
          !(t.timer && b.textContent === localize("Stop timer")));
        const more = node("details", "");
        more.className = "task-secondary";
        more.append(node("summary", localize("More")));
        actions(more, ...secondary);
        bar.append(more);
      }
      function saveDraft() {
        const values = new Map();
        for (const [key, input] of draftFields)
          values.set(key, input.type === "checkbox" ? input.checked : input.value);
        const changed = [...values].some(([key, value]) =>
          key === "Progress" ? value !== String(t.progress || 0) : !!value);
        if (changed) detailDrafts.set(t.id, {revision: t.revision, run: t.run, state, values});
        else detailDrafts.delete(t.id);
      }
      if (inline) {
        const draft = detailDrafts.get(t.id);
        if (draft && draft.revision === t.revision) {
          for (const [key, input] of draftFields) {
            if (!draft.values.has(key)) continue;
            if (input.type === "textarea" && (t.run !== draft.run || state !== draft.state)) {
              // A rename can invalidate the previous result. Let the user
              // recover their text without treating it as a fresh response.
              if (t.run === draft.run && draft.values.get(key)) {
                const recover = button("Restore original draft", () => {
                  input.value = draft.values.get(key);
                  saveDraft();
                  recover.remove();
                  input.focus();
                });
                input.parentElement.after(recover);
                input.addEventListener("input", () => recover.remove(), {once: true});
              }
              continue;
            }
            if (input.type === "checkbox") input.checked = draft.values.get(key);
            else input.value = draft.values.get(key);
          }
        }
        destination.oninput = saveDraft;
      }
      if (t.history?.length) {
        const history = additional("History");
        if (!inline) history.append(node("strong", localize("History")));
        for (const h of [...t.history].reverse()) {
          const line = node("p", h.at.replace("T", " ") + " · " + localize(h.event) + "\n" + h.detail);
          if (h.run)
            line.append(
              button("View run", () => {
                panel.close();
                select(h.run);
              })
            );
          history.append(line);
        }
      }
    }
    function delegate(t) {
      showPanel(t.title);
      const context = field(content, "Description", t.content || "", "textarea");
      const start = field(content, "Start time", "", "datetime-local");
      content.append(node("small", localize("Leave blank to start immediately in a separate workspace.")));
      const condition = field(content, "Monitor until");
      const every = field(content, "Check interval in minutes", 60, "number");
      const review = field(content, "Review before completion", true, "checkbox");
      actions(
        content,
        button(
          "Delegate to Reflexio",
          () =>
            amend(t, {
              owner: "reflexio",
              content: context.value,
              start: start.value,
              condition: condition.value,
              interval: condition.value ? Number(every.value) : 0,
              review: review.checked,
            }),
          true
        )
      );
    }
    function advice(t) {
      showPanel(t.title);
      const goal = field(content, "What should Reflexio consider?", "", "textarea");
      const memory = field(content, "Include related memories", false, "checkbox");
      const note = t.note && field(content, "Include linked note", false, "checkbox");
      content.append(node("small", localize("This sends task details and selected context to your AI provider.")));
      actions(
        content,
        button(
          "Suggest next steps",
          () =>
            busy(async () => {
              const result = await request("advise", {
                include_memory: memory.checked,
                include_note: !!note?.checked,
                note: t.note,
                title: t.title,
                content: t.content,
                subtasks: t.subtasks,
                history: t.history?.slice(-10),
                context: [t.context, goal.value],
                goal: [t.progress, t.target, t.unit, t.weekly, t.repeat],
                children: children(t)
                  .map(c => [c.title, c.done])
                  .slice(0, 30),
              });
              showPanel(t.title);
              content.append(node("p", result.plan), node("strong", localize("Next step")), node("p", result.next));
              if (result.memories) {
                const details = node("details", "");
                details.append(node("summary", localize("Related memories")), node("p", result.memories));
                content.append(details);
              }
              const desc = field(content, "Description", result.description, "textarea");
              const minutes = field(content, "Estimated minutes", result.minutes, "number");
              const steps = result.steps.map(title => field(content, title, true, "checkbox"));
              actions(
                content,
                button("Use description", () => amend(t, { content: desc.value })),
                button("Use estimate", () => amend(t, { minutes: Number(minutes.value) })),
                button(
                  "Add selected steps",
                  () =>
                    amend(t, {
                      subtasks: [
                        ...(t.subtasks || []),
                        ...result.steps.filter((_, i) => steps[i].checked).map(title => ({ title })),
                      ],
                    }),
                  true
                )
              );
            }),
          true
        )
      );
    }
    function draftRow(entry) {
      const box = section(el("#taskGroups")),
        data = entry.fields;
      box.append(node("strong", data.title), node("small", entry.source), node("p", entry.reason));
      const details = [
        data.content,
        data.due,
        data.time,
        data.repeat && repeatLabel(data.repeat),
        data.location,
        data.priority && localize(taskLevel(data.priority)),
        data.minutes && data.minutes + " min",
        ...(data.tags || []),
      ].filter(Boolean);
      if (details.length) box.append(node("small", details.join(" · ")));
      const decide = (action, changes = {}) =>
        busy(async () => {
          suggestions = (await request(action, changes, entry.id)).items;
          panel.close();
          await loadTasks();
        });
      const resolve = (action, changes) => {
        showPanel(data.title);
        return decide(action, changes);
      };
      const bar = actions(
        box,
        button("Accept", () => resolve("accept_suggestion"), true),
        button("Edit", () => {
          showPanel(data.title);
          const title = field(content, "Title", data.title);
          const desc = field(content, "Description", data.content, "textarea");
          const due = field(content, "Due date", data.due, "date");
          const time = field(content, "Time", data.time, "time");
          const tags = field(content, "Tags", data.tags?.join(", "));
          const location = field(content, "Location", data.location);
          const minutes = field(content, "Estimated minutes", data.minutes, "number");
          function choice(label, selector, value) {
            const wrap = node("label", localize(label));
            const select = el(selector).cloneNode(true);
            select.removeAttribute("id");
            select.value = value;
            wrap.append(select);
            content.append(wrap);
            return select;
          }
          const priority = choice("Priority", "#taskPriority", data.priority || 0);
          const repeat = choice("Repeat", "#taskRepeat", data.repeat || "");
          actions(
            content,
            button(
              "Accept",
              () =>
                decide("accept_suggestion", {
                  title: title.value,
                  content: desc.value,
                  due: due.value,
                  time: time.value,
                  tags: tags.value
                    .split(",")
                    .map(t => t.trim())
                    .filter(Boolean),
                  location: location.value,
                  minutes: Number(minutes.value),
                  priority: Number(priority.value),
                  repeat: repeat.value,
                }),
              true
            )
          );
        }),
        button("Dismiss", () => resolve("dismiss"))
      );
      if (entry.session) bar.append(button("Open chat", () => select(entry.session)));
      if (entry.note)
        bar.append(button("Open note", () => document.dispatchEvent(new CustomEvent("task-note", { detail: entry.note }))));
    }
    async function readSuggestions() {
      const stamp = ++version;
      try {
        const data = await request("suggestions");
        if (stamp !== version || !session.workspace || tasks.hidden) return;
        suggestions = data.items;
        autoSuggest = !!data.automatic;
        suggested.textContent = localize("Suggested") + (suggestions.length ? " " + suggestions.length : "");
        if (taskView === "suggested") renderTasks();
        else if (layout === "details") suggestionLinks();
      } catch {
        if (taskView === "suggested") el("#taskStatus").textContent = localize("Could not load tasks.");
      }
    }
    let autoSuggest = false;
    function capturePanel(source = {}) {
      showPanel(localize("Capture tasks"));
      const input = field(content, "Text or corrections", source.text, "textarea");
      const file = field(content, "Image or document", "", "file");
      file.accept = ".pdf,.docx,.md,.txt,.png,.jpeg,.jpg,.webp";
      input.onpaste = event => {
        if (event.clipboardData.files.length) {
          file.files = event.clipboardData.files;
          event.preventDefault();
        }
      };
      content.ondragover = e => e.preventDefault();
      content.ondrop = e => {
        e.preventDefault();
        file.files = e.dataTransfer.files;
      };
      content.append(
        node(
          "small",
          localize("Sends selected content and task titles to your AI provider. Review suggestions before adding them.")
        )
      );
      async function extract(scan) {
        if (composer.recordingTask()) return;
        const data = { ...source, text: input.value, scan };
        if (file.files[0] && !scan) {
          const selected = file.files[0];
          if (selected.size > 1000000) {
            panelError.textContent = localize("Choose a file up to 1 MB.");
            return;
          }
          data.source = selected.name;
          data.suffix = selected.name.slice(selected.name.lastIndexOf(".")).toLowerCase();
          if ([".txt", ".md"].includes(data.suffix)) data.text += "\n" + (await selected.text());
          else
            data.file = await new Promise((resolve, reject) => {
              const reader = new FileReader();
              reader.onload = () => resolve(reader.result.split(",")[1]);
              reader.onerror = reject;
              reader.readAsDataURL(selected);
            });
        }
        if (!scan && !data.file && !data.text.trim()) return input.focus();
        const result = await request("capture", data);
        if (!session.workspace) return;
        suggestions = result.items;
        panel.close();
        await openTaskPage();
        setTaskView("suggested");
      }
      const bar = actions(
        content,
        button("Find tasks", () => busy(() => extract("")), true)
      );
      if (!el("#dictate").hidden) {
        const mic = button("Dictate", () => {
          composer.recordTask(input, panelError);
          syncMic();
        });
        function syncMic() {
          const active = composer.recordingTask();
          mic.disabled = active && el("#finishRecording").disabled;
          mic.textContent = localize(active ? "Finish recording" : "Dictate");
          for (const control of content.querySelectorAll("button")) if (control !== mic) control.disabled = active;
        }
        const observer = new MutationObserver(syncMic);
        observer.observe(panelError, { childList: true });
        panel.addEventListener("close", () => observer.disconnect(), { once: true });
        bar.append(mic);
      }
      if (!source.text) {
        const scan = section(content);
        if (local) {
          const auto = field(scan, "Suggest tasks after each new chat turn", autoSuggest, "checkbox");
          scan.append(
            node(
              "small",
              localize("Uses an extra AI request for the latest exchange and existing task titles on this host.")
            )
          );
          auto.onchange = () =>
            busy(async () => {
              try {
                autoSuggest = (await request("auto_suggest", { enabled: auto.checked })).automatic;
              } finally {
                auto.checked = autoSuggest;
              }
            });
        }
        scan.append(node("small", localize("Find commitments in the five most recent chats or notes.")));
        actions(
          scan,
          button("Scan chats", () => busy(() => extract("chats"))),
          button("Scan notes", () => busy(() => extract("notes")))
        );
      }
    }
    panel.onclose = () => {
      content.ondragover = content.ondrop = null;
      composer.cancelTask();
      content.replaceChildren();
    };
    el("#taskCapture").onclick = () => capturePanel();
    document.addEventListener("task-selection", e => {
      if (session.workspace && !openTasks.hidden) capturePanel(e.detail);
    });
    const selectionButton = el("#captureSelection");
    document.addEventListener("selectionchange", () => {
      const selection = window.getSelection();
      const text = selection.toString().trim();
      selectionButton.hidden = true;
      if (!text || !session.workspace || openTasks.hidden || !selection.anchorNode?.parentElement?.closest("#chat article"))
        return;
      selectionButton.hidden = false;
      selectionButton.onmousedown = e => e.preventDefault();
      selectionButton.onclick = () => {
        selectionButton.hidden = true;
        capturePanel({ text, session: el("#chat article").dataset.sessionId, source: localize("Chat") });
      };
    });
    let outlook = {},
      dailyOnly = false,
      batch = "";
    let hours = {};
    function readSchedule() {
      const planning = {};
      if (layout === "calendar" && weekly && selectedDay)
        planning.week = shiftDay(selectedDay, -(new Date(selectedDay).getUTCDay() + 6) % 7);
      return post("/tasks", { action: "read", planning });
    }
    const hhmm = min => [Math.floor(min / 60), min % 60].map(n => String(n).padStart(2, "0")).join(":");
    const at = t => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
    function calendarEvent(event = {}, task = {}) {
      const editing = Boolean(event.reference);
      const choices = outlook.targets.filter(t => !editing || t.target === event.target);
      showPanel(localize(editing ? "Edit event" : "New event"));
      const label = node("label", localize("Calendar")),
        select = node("select", "");
      for (const t of choices) select.append(node("option", t.label));
      select.disabled = choices.length === 1;
      label.append(select);
      content.append(label);
      const title = field(content, "Title", event.title || task.title || "");
      const from = task.planned || hostTime.slice(0, 16);
      const until = new Date(Date.parse(from + "Z") + (task.block || task.minutes || 30) * 60000)
        .toISOString()
        .slice(0, 16);
      const start = field(content, "Start time", event.eventStart || from, "datetime-local");
      const end = field(content, "End time", event.eventEnd || until, "datetime-local");
      content.append(node("small", localize("One event in the host time zone. No guests. Tasks stay independent.")));
      const save = operation =>
        busy(async () => {
          const { key, calendar } = choices[select.selectedIndex];
          await post("/calendars", {
            action: "write",
            key,
            calendar,
            operation,
            confirmed: true,
            reference: event.reference,
            title: title.value,
            start: start.value,
            end: end.value,
          });
          panel.close();
          await loadTasks();
        });
      const submit = button(editing ? "Save changes" : "Create event", () => save(editing ? "edit" : "create"), true);
      const validate = () => {
        submit.disabled = !title.value.trim() || !start.value || !end.value || start.value >= end.value;
      };
      title.maxLength = 200;
      title.oninput = start.oninput = end.oninput = validate;
      validate();
      const bar = actions(content, submit);
      if (editing)
        bar.append(
          button("Cancel event", () => {
            if (window.confirm(localize("Cancel event") + " · " + event.title + "?")) void save("cancel");
          })
        );
    }
    el("#newEvent").onclick = () => calendarEvent();
    function meeting(event) {
      showPanel(event.title || localize("Busy"));
      const summary = event.day + " · " + hhmm(event.start) + "–" + hhmm(event.end);
      content.append(node("p", summary));
      if (event.reference && outlook.targets?.some(t => t.target === event.target))
        actions(content, button("Edit event", () => calendarEvent(event)));
      const notes = field(content, "Meeting notes", "", "textarea");
      content.append(node("small", localize("This sends task details and selected context to your AI provider.")));
      actions(
        content,
        button("Prepare meeting", () =>
          busy(async () => {
            const result = await request("advise", {
              title: event.title,
              content: notes.value,
              context: summary,
              meeting: true,
            });
            showPanel(event.title || localize("Busy"));
            content.append(node("p", result.plan));
            for (const step of result.steps) content.append(node("p", "• " + step));
            actions(
              content,
              button("Capture tasks", () => capturePanel({ source: event.title, text: result.steps.join("\n") }))
            );
          })
        ),
        button("Capture follow-ups", () => capturePanel({ source: event.title || summary, text: notes.value }))
      );
    }
    function briefing(body) {
      const now = at(hostTime.slice(11));
      const events = (outlook.events || []).filter(e => e.day === taskToday);
      const upcoming = events.find(e => e.end > now);
      const last = events.filter(e => e.end <= now).at(-1);
      const summary = node("div", "");
      summary.className = "day-brief";
      if (outlook.unavailable) summary.append(node("span", localize("Check calendar files and planning hours.")));
      else summary.append(node("span", localize("Free now") + " · " + (outlook.free || 0) + " min"));
      for (const event of [upcoming, last].filter(Boolean)) {
        const link = button("", () => meeting(event));
        link.textContent =
          (event === last ? localize("Follow up") : hhmm(event.start)) + " · " + (event.title || localize("Busy"));
        summary.append(link);
      }
      const tracked = taskItems.reduce((total, t) => {
        let previous = 0;
        for (const h of t.history || []) {
          if (h.event === "Minutes") {
            const value = Number(h.detail);
            if (h.at.startsWith(taskToday)) total += value - previous;
            previous = value;
          }
          if (h.event === "Completed" || h.event === "Skipped") previous = 0;
        }
        return total;
      }, 0);
      if (tracked > 0) summary.append(node("small", localize("Minutes spent") + " · " + tracked));
      const logged = taskItems
        .flatMap(t => t.history || [])
        .filter(h => h.event === "Completed" && h.at.startsWith(taskToday));
      if (logged.length) summary.append(node("small", localize("Completed") + " · " + logged.length));
      body.append(summary);
    }
    // Membership is independent of layout, sorting and grouping.
    function todaySections(items) {
      const now = at(hostTime.slice(11));
      const risk = [],
        next = [],
        waiting = [];
      for (const t of items) {
        if (t.done || t.archived || paused(t)) continue;
        const row = outlook.rows?.find(r => r.id === t.id);
        if (attention.includes(t.state) || stateLabel(t) === "Waiting") waiting.push(t);
        else if (
          outlook.conflicts?.includes(t.id) ||
          (t.due && (t.due < taskToday || (t.due <= shiftDay(taskToday, 6) && row && !row.planned)))
        )
          risk.push(t);
        else if (
          t.timer ||
          (t.planned?.startsWith(taskToday) &&
            at(t.planned.slice(11)) <= now &&
            at(t.planned.slice(11)) + (t.block || t.minutes || 30) > now) ||
          (outlook.free && row?.planned?.startsWith(taskToday) && row.planned.slice(11) === hhmm(now + 1))
        )
          next.push(t);
      }
      const shown = new Set([...waiting, ...risk, ...next]);
      const today = items.filter(t => !shown.has(t) && (t.due === taskToday ||
        t.planned?.startsWith(taskToday) || (t.review_on && t.review_on <= taskToday)));
      return new Map([
        ["Waiting for you", waiting],
        ["At risk", risk],
        ["Recommended now", next],
        ["Today", today],
      ]);
    }
    function timeGrid(items, start) {
      const wrap = node("div", "");
      wrap.className = "time-grid";
      const count = dailyOnly ? 1 : 7;
      wrap.style.setProperty("--days", String(count));
      const from = dailyOnly ? selectedDay : start;
      const blocks = [...(outlook.events || [])];
      for (const t of items)
        if (t.planned && !t.done) {
          const a = at(t.planned.slice(11));
          blocks.push({
            day: t.planned.slice(0, 10),
            start: a,
            end: a + (t.block || t.minutes || 30),
            title: t.title,
            task: t,
          });
        }
      wrap.append(node("small", ""));
      for (let i = 0; i < count; i++) wrap.append(node("small", taskDate(shiftDay(from, i))));
      for (let hour = 0; hour < 24; hour++) {
        const tick = node("small", hhmm(hour * 60));
        tick.className = "hour";
        wrap.append(tick);
        for (let i = 0; i < count; i++) {
          const day = shiftDay(from, i),
            a = hour * 60;
          const cell = node("div", "");
          cell.dataset.slot = day + "T" + hhmm(a);
          const occupied = blocks.filter(e => e.day === day && e.start < a + 60 && e.end > a);
          for (const e of occupied) {
            cell.classList.add(e.task ? "working" : "occupied");
            if (e.start < a) continue;
            const link = button("", () => (e.task ? reviewTask(e.task) : meeting(e)));
            link.textContent = hhmm(e.start) + "–" + hhmm(e.end) + " " + (e.title || localize("Busy"));
            link.title = link.textContent;
            if (e.task && personal(e.task) && !e.task.locked) draggableCard(link, e.task);
            cell.append(link);
          }
          if (!occupied.length && outlook.snapshot && cell.dataset.slot > hostTime && day < shiftDay(taskToday, 7)) {
            dropTarget(
              cell,
              t => personal(t) && !t.locked,
              t => place(t, cell.dataset.slot)
            );
          }
          wrap.append(cell);
        }
      }
      const first = blocks
        .filter(e => e.day >= from && e.day < shiftDay(from, count))
        .reduce((m, e) => Math.min(m, e.start), 480);
      requestAnimationFrame(() => {
        wrap.scrollTop = wrap.children[(count + 1) * (1 + Math.floor(first / 60))].offsetTop - 36;
      });
      return wrap;
    }
    function place(t, when) {
      const minutes = outlook.rows?.find(r => r.id === t.id)?.minutes || t.block || t.minutes || 30;
      showPanel(t.title);
      const input = field(content, "Planned time", when, "datetime-local");
      content.append(node("small", minutes + " min"));
      actions(
        content,
        button(
          "Save",
          () => saveBlocks({ [t.id]: { planned: input.value, minutes } }, outlook, { ...hours, days: 7 }),
          true
        )
      );
    }
    function saveBlocks(slots, preview, options) {
      return busy(async () => {
        let result;
        try {
          result = await request("book", { slots, snapshot: preview.snapshot, options });
        } catch (error) {
          if (error.status === 409 || error.detail?.stale) {
            panelError.textContent = localize("Check task times, calendar conflicts and daily limits. Preview again.");
            return;
          }
          throw error;
        }
        batch = result.batch;
        panel.close();
        await loadTasks();
      });
    }
    el("#undoPlan").onclick = () => {
      showPanel(localize("Undo plan"));
      actions(
        content,
        button(
          "Undo plan",
          () =>
            busy(async () => {
              await request("undo_plan", { batch });
              batch = "";
              panel.close();
              await loadTasks();
            }),
          true
        )
      );
    };
    function planDay(week = false) {
      showPanel(localize("Plan my day"));
      const saved = hours;
      const times = section(content);
      const start = field(times, "Start time", saved.from || "09:00", "time");
      const end = field(times, "End time", saved.to || "18:00", "time");
      const minutes = field(times, "Default minutes", saved.default || 30, "number");
      const horizon = field(times, "Plan seven days", week, "checkbox");
      const buffer = field(times, "Meeting buffer (min)", saved.buffer || 0, "number");
      const cap = field(times, "Daily limit (min)", saved.cap || 480, "number");
      const busyTimes = field(times, "Busy times", saved.busy || "");
      busyTimes.placeholder = "12:00-13:00, 15:00-15:30";
      const location = field(times, "Location");
      const preferences = field(times, "Planning preferences (optional)", "", "textarea");
      times.append(
        node(
          "small",
          localize("Add preferences to ask your AI provider to prioritize eligible tasks. Leave blank to plan locally.")
        )
      );
      const file = field(times, "Calendar (.ics)", "", "file");
      file.accept = ".ics";
      times.append(
        node(
          "small",
          localize(
            "Sync .ics files from ~/.reflexio-agent/calendars or choose one for this preview. Previewing saves hours and limits for this profile."
          )
        )
      );
      actions(
        content,
        button(
          "Preview plan",
          () =>
            busy(async () => {
              const prefs = {
                from: start.value,
                to: end.value,
                default: Number(minutes.value),
                buffer: Number(buffer.value),
                cap: Number(cap.value),
                busy: busyTimes.value,
              };
              const options = { ...prefs, days: horizon.checked ? 7 : 1, calendar: await file.files[0]?.text() };
              const result = await request("plan", {
                ...options,
                remember: true,
                preferences: preferences.value,
                location: location.value,
              });
              hours = prefs;
              showPanel(localize("Plan my day"));
              const total = result.rows.reduce((n, row) => n + (row.wanted || row.minutes), 0);
              content.append(
                node("strong", total + " / " + result.capacity + " min"),
                node("p", localize("Deadlines first, then priority and location. Applying keeps deadlines unchanged."))
              );
              for (const id of result.conflicts || [])
                content.append(node("p", localize("Conflict") + " · " + byId(id)?.title));
              if (result.reason) content.append(node("p", result.reason));
              const slots = [];
              for (const row of result.rows) {
                const item = byId(row.id);
                if (!item) continue;
                const box = section(content);
                box.append(
                  node("strong", item.title),
                  node("small", [item.due, row.minutes + " min"].filter(Boolean).join(" · "))
                );
                if (item.planned) box.append(node("small", localize("Current") + " · " + item.planned.replace("T", " ")));
                if (row.learned) box.append(node("small", localize("Based on similar tasks")));
                if (row.wanted > row.minutes)
                  box.append(node("small", localize("Shortened") + " · " + row.wanted + " → " + row.minutes + " min"));
                if (!row.planned) box.append(node("p", localize("No free block before the deadline or end of day.")));
                else
                  slots.push({
                    item,
                    minutes: row.minutes,
                    input: field(box, "Planned time", row.planned, "datetime-local"),
                  });
              }
              if (slots.length)
                actions(
                  content,
                  button(
                    "Apply plan",
                    () =>
                      saveBlocks(
                        Object.fromEntries(
                          slots.map(({ item, input, minutes }) => [item.id, { planned: input.value, minutes }])
                        ),
                        result,
                        options
                      ),
                    true
                  )
                );
            }),
          true
        )
      );
    }
    el("#planDay").onclick = () => planDay(layout === "calendar");
    let hostTime = "";
    function worked(t) {
      if (!t.timer) return t.spent || 0;
      const elapsed = t.timer.length > 19
        ? Date.now() - Date.parse(t.timer)
        : Date.parse(hostTime + "Z") - Date.parse(t.timer + "Z");
      return (t.spent || 0) + Math.max(0, Math.floor(elapsed / 60000));
    }
    function progressFacts(t, info) {
      if (t.reminder) info.append(node("span", localize("Reminder") + " · " + t.reminder));
      if (t.timer || t.spent)
        info.append(node("span", (t.timer ? "▶ " : "") + worked(t) + " min · " + localize("Minutes spent")));
      if (t.locked) info.append(node("span", localize("Locked")));
      const group = children(t);
      if (group.length)
        info.append(node("span", group.filter(c => c.done).length + "/" + group.length + " " + localize("Subtasks")));
      if (t.target) {
        const meter = document.createElement("progress");
        meter.setAttribute("aria-label", localize("Progress"));
        meter.max = t.target;
        meter.value = t.progress || 0;
        info.append(meter, node("span", (t.progress || 0) + " / " + t.target + " " + (t.unit || "")));
      }
      if (t.planned) info.append(node("span", t.planned.replace("T", " ")));
      if (t.minutes) info.append(node("span", t.minutes + " min"));
      if (t.review_on && (t.review_on > taskToday || t.state || t.done))
        info.append(node("span", localize("Review") + " · " + taskDate(t.review_on)));
      if (t.repeat && t.weekly) {
        const monday = new Date(taskToday + "T00:00:00Z");
        monday.setUTCDate(monday.getUTCDate() - ((monday.getUTCDay() + 6) % 7));
        const count = (t.history || []).filter(
          h => h.event === "Completed" && h.at.slice(0, 10) >= monday.toISOString().slice(0, 10)
        ).length;
        info.append(node("span", count + "/" + t.weekly + " " + localize("This week")));
        if (count >= t.weekly) info.append(node("span", localize("Target reached")));
        else if (t.due < taskToday) info.append(node("span", localize("Consider rescheduling")));
      }
      const label = stateLabel(t);
      if (t.owner === "reflexio" || paused(t) || label === "Waiting")
        info.append(node("span", (t.owner === "reflexio" ? "Reflexio · " : "") + localize(label)));
      if (t.condition) info.append(node("span", t.interval + " min ↻"));
      if (t.parent) info.append(node("span", byId(t.parent)?.title || ""));
    }
    function progress(t, row, info) {
      progressFacts(t, info);
      const label = stateLabel(t);
      if (
        !t.done &&
        !t.archived &&
        (t.activity ||
          t.report ||
          attention.includes(label) ||
          label === "Paused" ||
          label === "Running" ||
          (t.review_on && t.review_on <= taskToday))
      ) {
        const line = node("div", "");
        line.className = "task-followup";
        line.append(
          node(
            "span",
            t.activity || t.report || (label ? localize(label) : localize("Review date") + " · " + taskDate(t.review_on))
          ),
          button(
            label === "Needs input"
              ? "Respond"
              : label === "Paused"
                ? "Resume"
                : label === "Running"
                  ? "View run"
                  : "Review",
            () => reviewTask(t)
          )
        );
        row.append(line);
      }
    }
    let refreshing = false;
    async function refreshSchedule() {
      const idle = () =>
        !tasks.hidden &&
        !session.offline &&
        !document.hidden &&
        !tasksLoading &&
        !pending &&
        !dragging &&
        !taskEditor.open &&
        !panel.open &&
        !(layout === "details" && groupsBody.contains(document.activeElement)) &&
        !taskOptions.matches(":popover-open") &&
        !el("#taskFilters").matches(":popover-open") &&
        session.workspace &&
        taskView !== "suggested";
      if (refreshing || !idle()) return;
      refreshing = true;
      const before = taskItems;
      try {
        const data = await readSchedule();
        if (!idle() || before !== taskItems) return;
        if (!local && !data.workspace) {
          applyAccess(false);
          return;
        }
        // The user may have started a draft while a Companion turn was running.
        const selected = layout === "details" && byId(selectedTask);
        if (hasDetailDraft(selected) &&
            !data.items.some(item => item.id === selected.id && item.revision === selected.revision)) return;
        const clockChanged = hostTime !== data.now && data.now;
        hostTime = data.now || data.today + "T00:00";
        if (
          clockChanged ||
          JSON.stringify(hours) !== JSON.stringify(data.hours || {}) ||
          JSON.stringify(outlook) !== JSON.stringify(data.outlook || {}) ||
          data.today !== taskToday ||
          JSON.stringify(data.items) !== JSON.stringify(taskItems)
        ) {
          hours = data.hours || {};
          outlook = data.outlook || {};
          taskItems = data.items;
          taskToday = data.today;
          const focused = document.activeElement?.closest("#taskGroups .task-body")?.closest("li")?.task;
          renderTasks();
          if (focused) focusTask(focused.id);
          renderTaskLinks(taskItems);
        }
      } catch (error) {
        if (error.detail?.task_access === false) applyAccess(false);
      } finally {
        refreshing = false;
      }
    }
    setInterval(refreshSchedule, 5000);

    const taskOptions = el("#taskOptions");
    let tasksLoading;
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
    async function openTaskPage(targeted = false) {
      if (openTasks.hidden) return;
      showChat();
      chatFind.close();
      el("#chat").hidden = true;
      tasks.hidden = false;
      openTasks.setAttribute("aria-current", "page");
      el("#tasksTitle").focus();
      if (taskEditor.open) el("#taskName").focus();
      else return readyForTask(targeted);
    }
    async function readyForTask(targeted = false) {
      const request = ++visit;
      const current = () => visit === request && !tasks.hidden && !document.querySelector(":modal") && !session.capturing;
      // An earlier read can populate the list, but it predates a selection
      // made in chat or search. Revalidate that target after the read settles.
      if (tasksLoading) {
        const loaded = await tasksLoading;
        if (!current() || !targeted) return loaded && current();
      }
      return await loadTasks() && current();
    }
    function blockedByEdit(id) {
      if (!taskEditor.open || (id && editingTask?.id === id)) return false;
      void showMessagePopup(localize("Tasks") + " · " + localize("Finish your draft first."));
      return true;
    }
    async function newTask() {
      if (!session.workspace || openTasks.hidden || session.captureBlocked() || blockedByEdit()) return;
      if (tasks.hidden) {
        if (!await openTaskPage()) return;
      } else if (tasksLoading) {
        if (!await readyForTask()) return;
      } else visit++;
      if (session.workspace && !session.capturing && !taskAdd.disabled && !el("#taskViews").hidden) editTask(null);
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
      remove.onclick = () => {
        row.remove();
        taskEditor.dataset.modified = "true";
      };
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
      taskSidebar.inert = layouts.inert = el("#taskViews").inert = false;
      for (const other of el("#taskGroups").querySelectorAll("li")) other.inert = false;
      editingTask = null;
      row?.querySelector(".task-body").focus({preventScroll:true});
    }
    function readonlyTask(item) {
      return item.state === "Running" || (!session.workspace && item.owner === "reflexio");
    }
    function editTask(item, dueDay = "") {
      if (taskEditor.open || tasksLoading || pending) return;
      if (item && readonlyTask(item)) {
        const checklist = (item.subtasks || []).map(step => (step.done ? "☑ " : "☐ ") + step.title);
        void showMessagePopup([item.title, item.content, item.location, ...checklist].filter(Boolean).join("\n"));
        return;
      }
      capture++;
      editingTask = item;
      if (item) selectedTask = item.id;
      bindPlanning(item);
      delete taskEditor.dataset.owner;
      delete taskEditor.dataset.modified;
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
      if (!item || layout !== "list") {
        if (item) {
          extras.hidden = false;
          taskChips.replaceChildren();
          for (const control of [el("#taskCancel"), el("#taskFields .primary")]) control.textContent = control.title;
        } else if (dueDay) {
          el("#taskDue").value = dueDay;
          manual.add("taskDue");
          el("#taskDetails").hidden = false;
        }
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
      taskSidebar.inert = layouts.inert = el("#taskViews").inert = true;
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
    taskEditor.addEventListener("input", () => { taskEditor.dataset.modified = "true"; });
    el("#taskClose").onclick = () => taskEditor.close();
    el("#taskMic").onclick = () => composer.recordTask(el("#taskName"), el("#taskError"));
    taskEditor.onclose = () => {
      if (taskEditor.open) return;
      finishInlineEdit();
      capture++;
      composer.cancelTask();
      if (taskEditor.dataset.denied || taskEditor.dataset.refresh) {
        delete taskEditor.dataset.refresh;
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
      const single = manual.size > 0 || fields.subtasks.length > 0;
      if (session.workspace) savePlanning(fields);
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
          const parsed = await post("/tasks", {action: "parse", title, single});
          if (token !== capture || !taskEditor.open) return;
          if (parsed.items) {
            if (single) throw Error();
            suggestions=parsed.items;
            taskEditor.close();
            setTaskView("suggested");
            return;
          }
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
    function linkedTasks(items) {
      return items.filter(item => item.session === session.id && !item.done && !item.archived);
    }
    function renderTaskLinks(items) {
      const linked = linkedTasks(items);
      if (linked.length < 2) taskLinks.hidePopover();
      sessionTasks.popoverTargetElement = linked.length > 1 ? taskLinks : null;
      sessionTasks.onclick = linked.length === 1 ? () => openLinkedTask(linked[0].id, true) : null;
      sessionTasks.title = linked.length === 1 ? linked[0].title : "";
      sessionTasks.hidden = !linked.length;
      sessionTasks.textContent = "☑ " + localize("Tasks") + " (" + linked.length + ")";
      taskLinks.replaceChildren();
      if (linked.length < 2) return;
      for (const item of linked) {
        const button = node("button", item.title);
        button.onclick = () => openLinkedTask(item.id);
        taskLinks.append(button);
      }
    }
    async function openLinkedTask(id, direct = false) {
      taskLinks.hidePopover();
      const source = session.id;
      if (!session.workspace || session.captureBlocked() || blockedByEdit(id) || !await openTaskPage(true)) return;
      if (!session.workspace || session.capturing || session.id !== source) return;
      const linked = linkedTasks(taskItems);
      if (direct && linked.length > 1) {
        showChat();
        sessionTasks.focus();
        taskLinks.showPopover();
        taskLinks.firstElementChild.focus();
        return;
      }
      const current = linked.find(task => task.id === id);
      if (current) editTask(current);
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
      edit.onclick = () => {
        if (!phoneLayout() || !session.workspace || !compact.matches) return editTask(item);
        selectedTask = item.id;
        // Drilling into one row leaves the preferred layout intact.
        returnLayout = layout;
        layout = "details";
        renderTasks();
        taskBack.focus({preventScroll:true});
      };
      edit.append(node("strong", item.title));
      if (item.content) edit.append(node("span", item.content));
      const info = node("small", "");
      if (session.workspace) progress(item,row,info);
      else if (item.owner === "reflexio") info.append(node("span", "Reflexio · " + localize(item.state || "Queued")));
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
      row.prepend(checkbox, edit, more);
      return row;
    }
    const taskIcons = {
      "Move to To do": "M4 11h16m-9-7-7 7 7 7",
      "Mark in progress": "M4 11h16m-7-7 7 7-7 7",
      "Task activity": "M3 12h5l3-8 4 16 3-8h3",
      "Ask Reflexio": "M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z",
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
      selectedTask = item.id;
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
      phoneAlert(item, action);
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
        if (personal(item) && layout === "board" && !filters.has("Group by")) {
          action(item.in_progress ? "Move to To do" : "Mark in progress",
            () => moveCard(item, item.in_progress ? "To do" : "In progress"));
        }
        action(item.done ? "Reopen" : "Complete", () => checkbox.click());
      }
      if (!session.workspace || !readonlyTask(item)) action("Open task", () => editTask(item));
      if (session.workspace) {
        if (!item.done && !item.archived && !readonlyTask(item)) action("Ask Reflexio",()=>advice(item));
        action("Task activity",()=>reviewTask(item));
      }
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
    let taskToday = "", taskView = "all", visibleTasks = [];
    const filterMenu = el("#taskFilters"), filterButton = el("#taskFilter");
    const filters = new Map();
    // Keep the same controls, keyboard focus targets and filter state in both layouts.
    const toolbar = el("#taskViews");
    const sidebar = el("#sidebar");
    function placeToolbar() {
      if (sidebar.hidden || compact.matches) el("#taskFilters").before(toolbar);
      else taskSidebar.before(toolbar);
    }
    new MutationObserver(placeToolbar).observe(sidebar, { attributes: true, attributeFilter: ["hidden"] });
    compact.addEventListener("change", placeToolbar);
    placeToolbar();
    const views = toolbar.querySelectorAll("[data-view]");
    const levels = ["High", "Medium", "Low", "None"];
    const dateRanges = ["Today", "This week", "Next 7 days", "This month", "Next 30 days", "No date"];
    const optionsForTasks = {
      Show: ["Goals", "Routines", "With reminders"],
      Date: dateRanges, Priority: levels, Tags: [], Owner: ["Me", "Reflexio"],
      Status: ["Active", "Completed", "Archived"],
      get "Group by"() {
        return ["Priority", "Owner", "Date", "Tags", "Status", "Date added", ...(session.workspace ? ["Goal", "Execution"] : [])];
      },
      "Sort by": ["Name", "Due date", "Date added", "Priority", "Owner", "Status"],
    };
    const taskKind = el("#taskKind");
    const kinds = ["All tasks", ...optionsForTasks.Show];
    for (const kind of kinds) taskKind.add(new Option(localize(kind), kind));
    document.addEventListener("interface-language-change", () => {
      for (const option of taskKind.options) option.text = localize(option.value);
    });
    function showKind(kind) {
      if (kind === "All tasks") filters.delete("Show");
      else filters.set("Show", kind);
      renderTasks();
    }
    taskKind.onchange = () => showKind(taskKind.value);
    function taskLevel(value) {
      return !value ? "None" : value < 5 ? "High" : value > 5 ? "Low" : "Medium";
    }
    function taskProperty(item, key) {
      switch (key) {
        case "Priority": return taskLevel(item.priority);
        case "Goal": return byId(item.parent)?.title||"";
        case "Execution": return stateLabel(item)||stage(item);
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
      Show: taskIcons.Complete,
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
        if (key === "Show" && !session.workspace) continue;
        if (layout === "calendar" && key === "Group by") continue;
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
    const layouts = el("#taskLayouts");
    const groupsBody = el("#taskGroups");
    let layout = "list", returnLayout = "list";
    const taskBack = el("#taskBack");
    function chooseLayout(key) {
      if (layout !== "details") returnLayout = layout;
      layout = key;
      if (session.workspace) refreshSchedule();
      try {
        localStorage.setItem("taskLayout", key);
      } catch { /* Keep this session's choice when storage is full. */ }
      renderTasks();
    }
    function focusTask(id) {
      const row = [...groupsBody.querySelectorAll("li")].find(li => li.task?.id === id);
      (row?.querySelector(".task-body:enabled") || layouts.querySelector("[aria-pressed=true]")).focus({preventScroll:true});
    }
    taskBack.onclick = () => {
      chooseLayout(returnLayout);
      focusTask(selectedTask);
    };
    try {
      const saved = localStorage.getItem("taskLayout");
      if (saved === "calendar" || saved === "board" || (saved === "details" && session.workspace)) layout = saved;
    } catch { /* Storage may be unavailable in private browsing. */ }
    let selectedDay = "", weekly = false, undated = false, dragging = null;
    for (const [key, label, path] of [
      ["details", "Details", "M4 3h16v18H4zM8 8h8m-8 4h8m-8 4h4"],
      ["list", "List", "M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11"],
      ["calendar", "Calendar", filterIcons.Date],
      ["board", "Board", "M3 4h18v16H3zM9 4v16m6-16v16"],
    ]) {
      const pick = button(label, () => chooseLayout(key));
      pick.dataset.layout = key;
      pick.title = localize(label);
      pick.prepend(lineIcon(path));
      layouts.append(pick);
    }
    const personal = t => !t.archived && !t.done && t.owner !== "reflexio" && !readonlyTask(t);
    const stage = t => t.archived ? "Archived" : t.done ? "Completed" :
      (t.owner === "reflexio" ? t.state === "Running" : t.in_progress) ? "In progress" : "To do";
    function moveCard(item, destination) {
      if (destination === "Completed" || item.done) {
        return loadTasks(item.done ? "reopen" : "complete",
          {item_id:item.id, fields:{revision:item.revision, expected:item.due}});
      }
      return loadTasks("edit", {item_id:item.id, fields:{
        revision:item.revision, in_progress:destination === "In progress",
      }});
    }
    function draggableCard(card, item) {
      card.draggable = true;
      card.ondragstart = event => {
        dragging = item;
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("application/x-reflexio-task", "move");
      };
      card.ondragend = () => {
        dragging = null;
        groupsBody.querySelectorAll(".drop-target").forEach(target => target.classList.remove("drop-target"));
      };
    }
    function dropTarget(target, accepts, move) {
      target.ondragover = event => {
        if (!dragging || !accepts(dragging)) return;
        event.preventDefault();
        target.classList.add("drop-target");
      };
      target.ondragleave = event => {
        if (!target.contains(event.relatedTarget)) target.classList.remove("drop-target");
      };
      target.ondrop = event => {
        event.preventDefault();
        const item = dragging;
        dragging = null;
        target.classList.remove("drop-target");
        if (item && accepts(item) && taskItems.includes(item)) move(item);
      };
    }
    function board(body, items, group, names, groups, heading) {
      const state = filters.get("Status");
      const lanes = group ? names : state === "Archived" || state === "Completed" ? [state] :
        state === "Active" ? ["To do", "In progress"] : ["To do", "In progress", "Completed"];
      for (const name of lanes) {
        const column = node("section", "");
        const list = groups.get(name) || node("ul", "");
        const title = node("h3", heading(name));
        column.className = "task-lane";
        column.dataset.lane = name;
        column.append(title, list);
        if (!group && name !== "Archived") {
          dropTarget(column, item => stage(item) !== name && (!item.done || name === "To do"),
            item => moveCard(item, name));
          for (const row of list.children) {
            if (personal(row.task) || (row.task.done && row.task.owner !== "reflexio")) {
              draggableCard(row, row.task);
            }
          }
          if (name === "Completed" && !showCompleted && !state) {
            column.append(button("Show completed", () => {
              showCompleted = true;
              renderTasks();
            }));
          }
        }
        body.append(column);
      }
      if (!items.length && !lanes.length) body.append(node("p", localize("No tasks")));
    }

    // Keep host calendar dates independent of client timezone and DST.
    const isoDay = date => date.toISOString().slice(0, 10);
    function shiftDay(day, offset) {
      const date = new Date(day);
      date.setUTCDate(date.getUTCDate() + offset);
      return isoDay(date);
    }
    function calendar(body, items) {
      selectedDay ||= taskView === "upcoming" ? shiftDay(taskToday, 1) : taskToday;
      const byDay = new Map([["", []]]);
      for (const item of items) {
        const due = item.due || "";
        if (!byDay.has(due)) byDay.set(due, []);
        byDay.get(due).push(item);
      }
      const format = (day, options) => new Date(day).toLocaleDateString(
        document.documentElement.lang, {timeZone:"UTC", ...options});
      const month = selectedDay.slice(0,7) + "-01";
      const first = weekly ? selectedDay : month;
      const start = shiftDay(first, -(new Date(first).getUTCDay() + 6) % 7);
      const tools = node("div", "");
      tools.className = "calendar-tools";
      function pick(date, focus) {
        selectedDay = date;
        undated = false;
        renderTasks();
        if(session.workspace) refreshSchedule();
        groupsBody.querySelector(focus).focus({preventScroll:true});
      }
      function navigate(direction) {
        const date = new Date(month);
        date.setUTCMonth(date.getUTCMonth() + direction);
        pick(weekly ? shiftDay(selectedDay, (dailyOnly?1:7) * direction) : isoDay(date),
          direction < 0 ? ".previous" : ".next");
      }
      const label = node("strong", dailyOnly ? taskDate(selectedDay) : weekly ? new Intl.DateTimeFormat(document.documentElement.lang,
        {timeZone:"UTC", year:"numeric", month:"short", day:"numeric"}).formatRange(
          new Date(start), new Date(shiftDay(start,6))) : format(month, {month:"long", year:"numeric"}));
      label.setAttribute("aria-live", "polite");
      tools.append(label);
      for (const direction of [-1, 1]) {
        const arrow = button(direction < 0 ? "Previous" : "Next", () => navigate(direction));
        arrow.title = arrow.textContent;
        arrow.setAttribute("aria-label", arrow.title);
        arrow.className = direction < 0 ? "previous" : "next";
        arrow.replaceChildren(lineIcon(direction < 0 ? "M15 5l-7 7 7 7" : "M9 5l7 7-7 7"));
        tools.append(arrow);
      }
      const today = button("Today", () => pick(taskToday, ".go-today"));
      today.className = "go-today";
      const period = node("div", "");
      period.className = "task-segments";
      for (const key of (session.workspace?["Month", "Week","Day"]:["Month","Week"])) {
        const option = button(key, () => {
          dailyOnly=key==="Day";
          weekly = key !== "Month";
          pick(selectedDay, '.task-segments [aria-pressed=true]');
        });
        option.setAttribute("aria-pressed", String(key===(dailyOnly?"Day":weekly?"Week":"Month")));
        period.append(option);
      }
      tools.append(today, period);
      const grid = node("div", "");
      grid.className = weekly ? "task-calendar week" : "task-calendar";
      for (let i = 0; i < 7; i++) grid.append(node("small", format(shiftDay(start,i), {weekday:"short"})));
      for (let i = 0; i < 42; i++) {
        const day = shiftDay(start,i);
        if (i && i % 7 === 0 && (weekly || day.slice(0,7) !== month.slice(0,7))) break;
        const entries = byDay.get(day) || [];
        const cell = node("div", "");
        cell.className = "task-day";
        cell.dataset.day = day;
        cell.classList.toggle("outside", !weekly && day.slice(0,7) !== month.slice(0,7));
        const selectDay = button("", () => pick(day, '[data-day="' + day + '"] > button'));
        selectDay.setAttribute("aria-label", taskDate(day) + " (" + entries.length + ")");
        selectDay.setAttribute("aria-pressed", String(!undated && day === selectedDay));
        if (day === taskToday) selectDay.setAttribute("aria-current", "date");
        selectDay.append(node("span", String(Number(day.slice(-2)))));
        if (entries.length) selectDay.append(node("small", String(entries.length)));
        cell.append(selectDay);
        cell.onclick = event => { if (event.target === cell) selectDay.click(); };
        selectDay.onkeydown = event => {
          const delta = {ArrowLeft:-1, ArrowRight:1, ArrowUp:-7, ArrowDown:7}[event.key];
          if (!delta) return;
          event.preventDefault();
          const next = shiftDay(day, delta);
          pick(next, '[data-day="' + next + '"] > button');
        };
        for (const item of entries.slice(0, weekly ? entries.length : 2)) {
          const chip = button("", () => editTask(item));
          chip.className = "calendar-task";
          chip.title = chip.textContent = [item.time, item.title].filter(Boolean).join(" ");
          chip.classList.toggle("done", Boolean(item.done));
          chip.disabled = readonlyTask(item) && session.workspace;
          if (personal(item)) draggableCard(chip,item);
          cell.append(chip);
        }
        dropTarget(cell, item => item.due !== day, item => {
          selectedDay = day;
          undated = false;
          void loadTasks("edit", {item_id:item.id, fields:{revision:item.revision,due:day}});
        });
        grid.append(cell);
      }
      const agenda = node("div", "");
      agenda.className = "task-agenda";
      const noDate = button("No date", () => {
        undated = !undated;
        renderTasks();
        el("#taskUndated").focus({preventScroll:true});
      });
      noDate.id = "taskUndated";
      noDate.setAttribute("aria-pressed", String(undated));
      noDate.append(" · " + byDay.get("").length);
      agenda.append(node("h3", undated ? localize("No date") : taskDate(selectedDay)), noDate);
      if (!undated) {
        const add = button("Add a task", () => editTask(null, selectedDay));
        add.id = "addOnDay";
        add.title = add.textContent;
        add.setAttribute("aria-label", add.title);
        add.replaceChildren(lineIcon("M5 12h14M12 5v14"));
        agenda.prepend(add);
      }
      const list = node("ul", "");
      for (const item of byDay.get(undated ? "" : selectedDay) || []) {
        const row = taskRow(item);
        if (personal(item)) draggableCard(row,item);
        list.append(row);
      }
      body.append(tools,grid);
      if(weekly && session.workspace) {
        if(outlook.unavailable) body.append(node("small",localize("Check calendar files and planning hours.")));
        body.append(timeGrid(items,start));
      }
      body.append(agenda,list.children.length ? list : node("p",localize("No tasks")));
    }
    function setTaskView(view) {
      if (view !== taskView) {
        selectedDay = "";
        undated = false;
      }
      taskView = view;
      for (const button of views) button.setAttribute("aria-pressed", String(button.dataset.view === view));
      renderTasks();
    }
    for (const view of views) view.onclick = () => setTaskView(view.dataset.view);
    function suggestionLinks() {
      taskSidebar.querySelector(".task-suggestions")?.remove();
      if (!suggestions.length) return;
      const links = node("div", "");
      links.className = "task-suggestions";
      const heading = node("h2", localize("Suggested"));
      heading.className = "sidebar-heading";
      links.append(heading);
      for (const entry of suggestions) {
        const choice = button("", () => {
          setTaskView("suggested");
          if (compact.matches) el("#dismissSidebar").click();
          const row = groupsBody.children[suggestions.indexOf(entry)];
          row.querySelector("button").focus({ preventScroll: true });
          row.scrollIntoView({ block: "nearest" });
        });
        choice.append(node("span", entry.fields.title));
        links.append(choice);
      }
      taskSidebar.append(links);
    }
    function taskNavigation(items) {
      taskSidebar.replaceChildren();
      if (!session.workspace) return;
      function heading(label, count = "") {
        const title = node("h2", localize(label));
        title.className = "sidebar-heading";
        if (count) title.append(node("small", " " + count));
        taskSidebar.append(title);
      }
      if (layout !== "details") {
        heading("Show");
        for (const kind of kinds) {
          const choice = button(kind, () => {
            showKind(kind);
            if (compact.matches) el("#dismissSidebar").click();
          });
          choice.setAttribute("aria-pressed", String(kind === (filters.get("Show") || "All tasks")));
          taskSidebar.append(choice);
        }
        heading("Owner");
        for (const owner of ["All", "Me", "Reflexio"]) {
          const choice = button(owner, () => {
            if (owner === "All") filters.delete("Owner");
            else filters.set("Owner", owner);
            renderTasks();
            if (compact.matches) el("#dismissSidebar").click();
          });
          choice.setAttribute("aria-pressed", String(owner === (filters.get("Owner") || "All")));
          taskSidebar.append(choice);
        }
        return;
      }
      const groups = new Map(["Needs you", "My tasks", "With Reflexio", "Completed"].map(n => [n, []]));
      for (const item of items) {
        const group = item.done ? "Completed" : attention.includes(item.state) ? "Needs you" :
          item.owner === "reflexio" ? "With Reflexio" : "My tasks";
        groups.get(group).push(item);
      }
      const current = items.find(t => t.id === selectedTask) || items[0];
      if (current) selectedTask = current.id;
      for (const [label, entries] of groups) {
        if (!entries.length) continue;
        heading(label, entries.length);
        for (const t of entries) {
          const choice = button("", () => {
            selectedTask = t.id;
            renderTasks();
            if (compact.matches) el("#dismissSidebar").click();
            el("#tasksTitle").focus();
          });
          if (t === current) choice.setAttribute("aria-current", "page");
          const status = stateLabel(t);
          const icon = attention.includes(status) ? "attention" : ({
            Running: "working", Pausing: "paused", Paused: "paused", Completed: "completed",
            Scheduled: "scheduled", Waiting: "scheduled", Monitoring: "scheduled",
          })[status] || "task";
          choice.append(activityIcon(icon), node("span", t.title));
          // The Completed group already names the state of every row in it.
          if (status && !t.done) choice.append(node("small", localize(status)));
          else if (t.due) choice.append(node("small", taskDate(t.due)));
          taskSidebar.append(choice);
        }
      }
      suggestionLinks();
      return current;
    }
    function taskPosition() {
      return [taskView, layout, layout === "details" ? selectedTask : ""].join(":");
    }
    function renderTasks() {
      rememberPosition();
      const previous = positionKey;
      renderLayout();
      positionKey = taskPosition();
      const [top, left, nav] = scrollPositions.get(positionKey) || [0, 0, 0];
      tasks.scrollTop = top;
      groupsBody.scrollLeft = left;
      taskSidebar.scrollTop = nav;
      if (previous !== positionKey) taskSidebar.querySelector("[aria-current]")?.scrollIntoView({block: "nearest"});
    }
    function renderLayout() {
      const body = el("#taskGroups"), state = filters.get("Status");
      dragging = null;
      body.replaceChildren();
      body.oninput = null;
      filterButton.setAttribute("aria-pressed", String(filters.size > 0 || showCompleted));
      const drafts = taskView==="suggested" && session.workspace;
      tasks.classList.toggle("focus-layout", layout === "details" && !drafts);
      taskBack.hidden = !phoneLayout() || drafts || layout !== "details";
      taskKind.hidden = !phoneLayout() || drafts || !session.workspace;
      taskKind.value = filters.get("Show") || "All tasks";
      layouts.querySelector('[data-layout="details"]').hidden = !session.workspace;
      layouts.hidden = drafts || el("#taskViews").hidden;
      for (const pick of layouts.children) pick.setAttribute("aria-pressed", String(pick.dataset.layout === layout));
      body.dataset.layout = drafts ? "list" : layout;
      suggested.hidden=!session.workspace;
      const planningVisible=session.workspace && !drafts && (taskView==="today" || layout==="calendar");
      el("#taskActions").hidden=!drafts && !planningVisible;
      el("#undoPlan").hidden=!planningVisible || !batch;
      el("#taskCapture").hidden=!drafts;
      el("#planDay").hidden=!planningVisible;
      el("#newEvent").hidden=!planningVisible || !outlook.targets?.length;
      filterButton.disabled=drafts;
      if (drafts) {
        visibleTasks = [];
        taskSidebar.replaceChildren();
        for (const entry of suggestions) draftRow(entry);
        if (!suggestions.length) body.append(node("p",localize("No suggestions")));
        return;
      }
      const sections = taskView === "today" && session.workspace ? todaySections(taskItems) : null;
      const today = sections && new Set([...sections.values()].flat());
      const items = taskItems.filter(item => {
        if (!state && item.archived) return false;
        if (item.done && !showCompleted && state !== "Completed" && state !== "Archived") return false;
        if (taskView === "today" && (today ? !today.has(item) : item.due !== taskToday)) return false;
        if (taskView === "upcoming" && !(item.due > taskToday)) return false;
        for (const [key, value] of filters) {
          if (key === "Group by" || key === "Sort by") continue;
          if (key === "Show") {
            if (!(value === "Goals" ? item.target || children(item).length : value === "Routines" ? item.repeat : item.reminder)) return false;
          } else if (key === "Date") {
            if (!matchesDate(item.due, value)) return false;
          } else if (key === "Tags") {
            if (!item.tags?.includes(value)) return false;
          } else if (taskProperty(item, key) !== value) return false;
        }
        return true;
      });
      // A completion or edit can remove the selected row from the current filter.
      // Return to the collection instead of putting the next task under the same tap.
      if (!taskBack.hidden && compact.matches && selectedTask &&
          positionKey === taskPosition() && !items.some(t => t.id === selectedTask)) {
        selectedTask = "";
        layout = returnLayout;
        return renderLayout();
      }
      const sort = filters.get("Sort by"), group = layout === "calendar" ? null : filters.get("Group by");
      const compare = (a, b) => String(a).localeCompare(String(b), document.documentElement.lang, {numeric:true});
      function order(item) {
        if (!sort || sort === "Date added") return -(item.created_at || 0);
        if (sort === "Name") return item.title;
        if (sort === "Due date") return item.due ? item.due + (item.time || "") : "9999-12-31T23:59";
        if (sort === "Priority") return item.priority || 10;
        return localize(taskProperty(item, sort));
      }
      items.sort((a, b) => {
        if (!sort && !group) {
          const rank=t=>attention.includes(t.state) ? 0 : t.state==="Running" ? 1 : 2;
          if (rank(a)!==rank(b)) return rank(a)-rank(b);
          if (taskView==="today") return compare(a.planned||"z",b.planned||"z");
        }
        const left = order(a), right = order(b);
        return typeof left === "number" ? left - right : compare(left, right);
      });
      visibleTasks = items;
      const current = taskNavigation(items);
      if (layout === "details") {
        if (current) reviewTask(current, body);
        else body.append(node("p", localize("No tasks")));
        return;
      }
      if (layout === "calendar") {
        if (sections) {
          const outside = items.filter(t => t.due !== taskToday);
          if (outside.length) {
            const attentionList = node("ul", "");
            attentionList.append(...outside.map(taskRow));
            body.append(node("h3",localize("Also needs attention today")),attentionList);
          }
        }
        if (!sort) items.sort((a,b) => compare(a.time || "", b.time || ""));
        if (taskToday) calendar(body,items);
        return;
      }
      if (sections && layout === "list" && !filters.size) {
        briefing(body);
        for (const [label, sectionItems] of sections) {
          const section = new Set(sectionItems);
          const rows = items.filter(t => section.has(t));
          if (!rows.length) continue;
          body.append(node("h3",localize(label)));
          const list=node("ul","");
          for(const t of rows) {
            const li=taskRow(t);
            const proposal=outlook.rows?.find(r=>r.id===t.id);
            if(label==="At risk" && personal(t)) {
              const note=node("div",""); note.className="task-followup";
              note.append(node("small",localize(outlook.conflicts?.includes(t.id)?"Conflict":"At risk")+(proposal?.planned?" → "+proposal.planned.replace("T"," "):"")));
              if(!t.timer) note.append(button("Delegate to Reflexio",()=>delegate(t)));
              li.append(note);
            }
            list.append(li);
          }
          body.append(list);
        }
        return;
      }
      const groups = new Map();
      for (const item of items) {
        const name = group ? taskProperty(item, group) : layout === "board" ? stage(item) : "";
        if (!groups.has(name)) groups.set(name, node("ul", ""));
        groups.get(name).append(taskRow(item));
      }
      const byDate = group === "Date" || group === "Date added";
      const names = [...groups.keys()].sort((a,b) => {
        if (!a || !b) return a ? -1 : 1;
        if (group === "Priority") return levels.indexOf(a) - levels.indexOf(b);
        return compare(a,b);
      });
      const heading = name => !name ? localize(byDate ? "No date" : "None") :
        byDate ? taskDate(name) : group === "Tags" ? name : localize(name);
      if (layout === "board") return board(body, items, group, names, groups, heading);
      for (const name of names) {
        if (group) body.append(node("h3", heading(name)));
        body.append(groups.get(name));
      }
      if (!items.length) body.append(node("p", localize("No tasks")));
    }
    function loadTasks(action = "read", fields = {}) {
      // Reads can share the pending refresh. Never coalesce or replay a write.
      if (tasksLoading) return action === "read" ? tasksLoading : undefined;
      tasksLoading = refreshTasks(action, fields);
      return tasksLoading;
    }
    async function refreshTasks(action, fields) {
      const status = el("#taskStatus"), body = el("#taskGroups");
      taskOptions.hidePopover();
      const priorStatus = status.textContent;
      taskSidebar.inert = layouts.inert = taskEditor.inert = taskAdd.inert = true;
      taskBack.disabled = taskKind.disabled = true;
      body.inert = true;
      status.textContent = localize("Loading…");
      let version = session.accessVersion;
      try {
        if (action !== "read") {
          const result = await post("/tasks", {action, ...fields});
          // Only carry the draft across our own acknowledged edit. The run
          // and state checks still apply when the updated record is rendered.
          const draft = detailDrafts.get(fields.item_id);
          if (action === "edit" && draft && draft.revision === fields.fields.revision && result.revision)
            draft.revision = result.revision;
        }
        if (taskEditor.open) {
          delete taskEditor.dataset.denied;
          taskEditor.close();
          finishInlineEdit();
        }
        // Only repeat reads. A permission change must never replay a write.
        let data;
        do {
          version = session.accessVersion;
          data = await readSchedule();
          if (openTasks.hidden) return;
        } while (version !== session.accessVersion);
        if (!local) applyAccess(data.workspace === true);
        hours=data.hours||{}; outlook=data.outlook||{};
        taskItems = data.items;
        el("#taskAccess").hidden = true;
        el("#taskViews").hidden = el("[data-scope=tasks]").hidden = false;
        renderTaskLinks(taskItems);
        taskToday = data.today;
        hostTime = data.now || data.today+"T00:00";
        if (session.workspace) void readSuggestions();
        status.textContent = data.skipped ? localize("Skipped invalid or duplicate files") + " (" + data.skipped + ")" : "";
        renderTasks();
        return true;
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
          layouts.hidden = el("#taskViews").hidden = el("[data-scope=tasks]").hidden = true;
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
        taskSidebar.replaceChildren();
      } finally {
        taskSidebar.inert = layouts.inert = el("#taskViews").inert;
        taskBack.disabled = taskKind.disabled = false;
        taskEditor.inert = taskAdd.inert = body.inert = false;
        if (action === "create" && !taskEditor.open && !tasks.hidden) taskAdd.focus();
        tasksLoading = undefined;
      }
    }

    document.addEventListener("owner-renewed", () => {
      if (!features.task_host) {
        version++;
        linkedRevision = "";
        taskItems = [];
        taskSidebar.replaceChildren();
        detailDrafts.clear();
        scrollPositions.clear();
        renderTaskLinks([]);
        el("[data-scope=tasks]").hidden = true;
        panel.close();
        selectionButton.hidden = true;
        if (!tasks.hidden && !taskEditor.open) showChat();
      }
    });
    function access() {
      version++;
      if (!session.workspace) {
        taskItems=[];
        taskSidebar.replaceChildren();
        scrollPositions.clear();
        detailDrafts.clear();
        groupsBody.oninput = null;
        taskBack.hidden = taskKind.hidden = true;
        if (layout === "details") layout = "list";
        panel.close();
        content.replaceChildren();
        suggestions=[];
        outlook={}; hours={}; batch="";
        filters.delete("Show");
        if (["Goal","Execution"].includes(filters.get("Group by"))) filters.delete("Group by");
        suggested.hidden=planning.hidden=el("#taskActions").hidden=selectionButton.hidden=true;
        if (taskView==="suggested") setTaskView("all");
        if (!taskEditor.open) bindPlanning(null);
      }
      linkedRevision = "";
      el("#chooseOwner").hidden = el("#taskOwner").parentElement.hidden = !session.workspace;
      if (session.workspace) {
        if (taskEditor.open && taskEditor.dataset.owner) {
          planning.hidden = false;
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
      workingContext() {
        if (tasks.hidden) return;
        const item = taskEditor.open ? editingTask : layout === "details" && visibleTasks.find(t => t.id === selectedTask);
        if (item) return {page:"tasks", view:taskView, layout, id:item.id, revision:item.revision,
          dirty:hasDetailDraft(item) || (taskEditor.open && !!taskEditor.dataset.modified)};
        const visible = visibleTasks.slice(0,10).map(t => t.title).join("\n").slice(0,650);
        return {page:"tasks", view:taskView, layout, summary:visible};
      },
      async refreshWorking(ref) {
        if (tasks.hidden || tasksLoading || ref?.dirty || hasDetailDraft(byId(ref?.id))) return;
        if (taskEditor.open) {
          const prior = editingTask;
          if (!prior || ref?.id !== prior.id || taskEditor.dataset.modified) return;
          const {items} = await post("/tasks",{action:"read"}).catch(() => ({}));
          if (!items || editingTask !== prior || !taskEditor.open || taskEditor.dataset.modified ||
              items.some(t => t.id === prior.id && t.revision === prior.revision)) return;
          taskEditor.dataset.refresh = "true";
          taskEditor.close();
        } else await loadTasks();
      },
      access, update, newTask, open: openTaskPage, hide: hideTasks,
      reset() { linkedRevision = ""; },
      clear() { sessionTasks.hidden = true; taskLinks.hidePopover(); },
      items: (records = taskItems) => openTasks.hidden ? [] : records.map(item => ({
          id: "task:" + item.id, section: "tasks", title: item.title, detail: item.content || item.due || "",
          keywords: [item.location, item.due, ...(item.tags || [])],
          run: async () => {
            if (session.captureBlocked() || blockedByEdit(item.id)) return;
            if (!await openTaskPage(true)) return;
            const current = taskItems.find(task => task.id === item.id);
            if (current && !tasks.hidden && (!session.workspace || current.state !== "Running")) editTask(current);
            else if (current?.run) select(current.run);
          },
        })),
    };
};
