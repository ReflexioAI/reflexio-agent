/* global bindRefresh, localize, showMessagePopup */
// The dashboard: an overview of recent activity, and one filterable table per kind of saved data.
function createDashboard({ api, post, openNote, confirmAction, openSession, sessionOptions, sessionsChanged, sessionsDeleted }) {
  const el = selector => document.querySelector(selector);
  const node = (tag, text = "", className = "") => {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
  };
  const DAY = 86400000, PERIOD = 30 * DAY, PAGE = 50;
  const page = el("#dashboardPage");
  const tabs = [...el("#dashboardSidebar nav").querySelectorAll("button")];
  const filterInputs = ["#dashboardSearch", "#dashboardFrom", "#dashboardTo", "#dashboardShow",
    "#dashboardModel", "#dashboardSource", "#dashboardSort"].map(el);
  const [search, from, to, show, model, source, sort] = filterInputs;
  const table = el("#dashboardTable"), drawer = el("#dashboardDrawer");
  let tab = tabs[0], rows = [], result = null, overview = null, request = 0;
  const views = {}; // The Daily / Weekly / Monthly choice of each chart.

  const kind = () => tab.dataset.collection;
  const label = button => button.querySelector("span").textContent;
  const language = () => document.documentElement.lang || undefined;
  const count = value => new Intl.NumberFormat(language()).format(value);
  const plural = (value, one, many) => localize(value === 1 ? one : many).replace("{count}", count(value));
  const collection = () => label(tab).toLocaleLowerCase(language());

  // "3 hours ago", in the interface language, with the exact time on hover.
  function age(ms) {
    const seconds = (ms - Date.now()) / 1000;
    const units = [["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60]];
    const [unit, size] = units.find(([, length]) => Math.abs(seconds) >= length) || ["second", 1];
    return new Intl.RelativeTimeFormat(language(), { numeric: "auto" }).format(Math.round(seconds / size), unit);
  }
  function time(ms) {
    const date = new Date(ms);
    const element = node("time", age(ms));
    element.dateTime = date.toISOString();
    element.title = date.toLocaleString(language());
    return element;
  }
  const glyph = name => el("#dashboardGlyphs").content.querySelector(`[data-glyph=${name}]`);
  function icon(source) {
    const holder = node("span", "", "dashboard-icon");
    holder.append(source.cloneNode(true));
    return holder;
  }

  function statCard(title, value, detail, svg, onOpen) {
    const card = node(onOpen ? "button" : "div", "", "stat-card");
    if (onOpen) {
      card.type = "button";
      card.onclick = onOpen;
    }
    const heading = node("span", "", "stat-label");
    heading.append(icon(svg), node("span", title));
    card.append(heading, node("strong", value, "stat-value"));
    if (detail) card.append(detail instanceof Node ? detail : node("span", detail, "stat-detail"));
    return card;
  }

  // ---- Filters -------------------------------------------------------------------------------

  function filters() {
    const values = { q: search.value.trim(), sort: sort.value };
    // Dates are whole local days; the server compares milliseconds.
    if (from.value) values.from = new Date(from.value + "T00:00").getTime();
    if (to.value) values.to = new Date(to.value + "T23:59:59.999").getTime();
    if (kind() === "sessions") {
      values.status = show.value;
      if (model.value) values.model = model.value;
    } else if (kind() === "tools") {
      values.source = source.value;
      if (source.value === "all") values.grouped = "1";
    }
    return values;
  }
  // Whether a set of filter values narrows the page; judged on the values a result was loaded with.
  const filtered = values => Boolean(values.q || values.from || values.to || values.model ||
    (values.status && values.status !== "active") || (values.source && values.source !== "all"));
  // A changed filter makes the shown rows stale, so bulk deletion and paging wait for the new result.
  const filtersChanged = () => {
    el("#dashboardDeleteFiltered").disabled = true;
    el("#dashboardLoadMore").disabled = true;
  };
  function resetFilters() {
    for (const input of [search, from, to]) input.value = "";
    show.value = "active";
    source.value = "all";
    sort.value = "recent";
    model.replaceChildren(new Option(localize("All models"), ""));
  }
  let typing;
  search.oninput = () => {
    filtersChanged();
    clearTimeout(typing);
    typing = setTimeout(() => void load(), 200);
  };
  for (const input of filterInputs.slice(1)) input.onchange = () => {
    filtersChanged();
    void load();
  };
  el("#dashboardMoreFilters").onclick = event => {
    const extra = el("#dashboardExtraFilters");
    extra.hidden = !extra.hidden;
    event.currentTarget.setAttribute("aria-expanded", String(!extra.hidden));
  };
  el("#dashboardClearFilters").onclick = () => {
    filtersChanged();
    resetFilters();
    void load();
  };

  // ---- Tables --------------------------------------------------------------------------------

  const columns = {
    sessions: [
      ["Session", row => {
        const cell = node("div", "", "cell-title");
        cell.append(node("span", row.title), node("code", row.id));
        return cell;
      }],
      ["Started", row => time(row.created_ms)],
      ["Last activity", row => time(row.updated_ms)],
      ["Messages", row => count(row.turns), "number"],
      ["Tool calls", row => count(row.tools), "number"],
      ["Model", row => row.model || "—"],
    ],
    components: [
      ["Name", row => {
        const cell = node("div", "", "cell-title");
        cell.append(node("span", row.name));
        if (row.variants) cell.append(node("small", localize("{count} variants").replace("{count}", count(row.variants.length)), "dashboard-tag"));
        else if (kind() === "tools") cell.append(node("small", localize(row.source === "generated" ? "Generated tool" : "Installed tool"), "dashboard-tag"));
        return cell;
      }],
      ["Updated", row => time(row.updated_ms)],
      ["Size", row => row.size < 1000 ? new Intl.NumberFormat(language(), { style: "unit", unit: "byte", unitDisplay: "narrow" }).format(row.size)
        : new Intl.NumberFormat(language(), { style: "unit", unit: "kilobyte", maximumFractionDigits: 1 }).format(row.size / 1000), "number"],
    ],
  };
  const columnsFor = () => columns[kind() === "sessions" ? "sessions" : "components"];
  const titleOf = row => row.title || row.name;

  function render() {
    const sessions = kind() === "sessions", stats = result.stats, svg = tab.querySelector("svg");
    el("#dashboardStats").replaceChildren(...(sessions ? [
      statCard(localize("Sessions"), count(stats.sessions), localize("All chats, including archived"), svg),
      statCard(localize("Messages"), count(stats.turns), localize("Messages you sent"), glyph("message")),
      statCard(localize("Tool calls"), count(stats.tools), localize("Actions Reflexio took"), glyph("tool")),
    ] : [
      statCard(label(tab), count(stats.total), localize("Saved on this computer"), svg),
      statCard(localize("Updated this week"), count(stats.recent), localize("Changed in the last 7 days"), glyph("pulse")),
      statCard(localize("Last update"), stats.latest_ms ? age(stats.latest_ms) : "—", localize("Most recent change"), glyph("clock")),
    ]));
    if (sessions) {
      const chosen = model.value;
      model.replaceChildren(new Option(localize("All models"), ""), ...result.models.map(name => new Option(name, name)));
      model.value = result.models.includes(chosen) ? chosen : "";
    }

    const head = table.tHead.rows[0], body = table.tBodies[0];
    head.replaceChildren(...columnsFor().map(([name, , type]) => {
      const cell = node("th", localize(name));
      cell.scope = "col";
      if (type) cell.className = type;
      return cell;
    }), Object.assign(node("th", localize("Actions"), "actions"), { scope: "col" }));
    body.replaceChildren(...rows.map(row => {
      const line = node("tr");
      line.dataset.id = row.id;
      line.tabIndex = 0;
      line.setAttribute("aria-label", localize("Show details for {title}").replace("{title}", () => titleOf(row)));
      line.onclick = event => {
        if (!event.target.closest("button")) void details(row, line);
      };
      line.onkeydown = event => {
        if (event.target === line && (event.key === "Enter" || event.key === " ")) {
          event.preventDefault();
          void details(row, line);
        }
      };
      for (const [, value, type] of columnsFor()) {
        const cell = node("td", "", type || "");
        const content = value(row);
        cell.append(content);
        line.append(cell);
      }
      const actions = node("td", "", "actions");
      if (sessions) {
        actions.append(actionButton("Open chat", "Open {title} in chat", row, () => openSession(row.id)));
        const more = actionButton("More options", "More options for {title}", row, () =>
          sessionOptions(row, more, () => changed(row), () => void remove([row.id], titleOf(row))));
        more.setAttribute("aria-controls", "sessionOptions");
        actions.append(more);
      } else if (!row.variants) actions.append(actionButton("Delete", "Delete {title}", row, () => void remove([row.id], titleOf(row))));
      line.append(actions);
      return line;
    }));

    const empty = !result.matched && !filtered(result.filters);
    el("#dashboardEmpty").hidden = !empty;
    table.parentElement.hidden = !rows.length;
    el("#dashboardEmptyTitle").textContent = localize("No saved {collection} yet.").replace("{collection}", collection());
    el("#dashboardHint").textContent = localize(sessions ? "Chats appear here once you send a message."
      : "Reflexio saves {collection} here as it learns from your chats.").replace("{collection}", collection());
    el("#dashboardEmptyIcon").replaceChildren(svg.cloneNode(true));
    el("#dashboardTableHeading").textContent = label(tab);
    el("#dashboardStatus").textContent = empty ? "" : !result.matched ? localize("No matching items.")
      : localize("Showing {shown} of {total}").replace("{shown}", count(rows.length)).replace("{total}", count(result.matched));
    el("#dashboardLoadMore").hidden = rows.length >= result.matched;
    el("#dashboardLoadMore").disabled = false;
    const deleteFiltered = el("#dashboardDeleteFiltered");
    el("#dashboardMenuButton").hidden = Boolean(stats.grouped);
    deleteFiltered.hidden = stats.grouped || !filtered(result.filters) || !result.matched;
    deleteFiltered.disabled = false;
    deleteFiltered.textContent = localize("Delete filtered ({count})").replace("{count}", count(result.matched));
    el("#dashboardDeleteAll").disabled = !(sessions ? stats.sessions : stats.total);
  }
  function actionButton(name, description, row, run) {
    const button = node("button", "", "row-action");
    button.type = "button";
    if (name === "More options") button.textContent = "⋯";
    else button.append(glyph(name === "Delete" ? "trash" : "open").cloneNode(true));
    button.title = localize(name);
    button.setAttribute("aria-label", localize(description).replace("{title}", () => titleOf(row)));
    button.onclick = run;
    return button;
  }

  async function load(append = false) {
    // A next page continues the loaded result, so it uses that result's filters.
    if (append && el("#dashboardLoadMore").disabled) return;
    const current = ++request;
    const params = new URLSearchParams({ kind: kind(), offset: append ? rows.length : 0, limit: PAGE });
    const values = append ? result.filters : filters();
    for (const [name, value] of Object.entries(values)) if (value !== "") params.set(name, value);
    page.classList.add("is-loading");
    el("#dashboardStatus").textContent = rows.length ? el("#dashboardStatus").textContent : localize("Loading…");
    try {
      const response = await api("/dashboard?" + params);
      const data = await response.json();
      if (!response.ok) throw Error(data.error);
      if (current !== request) return;
      rows = append ? rows.concat(data.items) : data.items;
      result = { ...data, filters: values };
      render();
    } catch {
      if (current === request) el("#dashboardStatus").textContent = localize("Could not load this page.");
    } finally {
      if (current === request) page.classList.remove("is-loading");
    }
  }
  el("#dashboardLoadMore").onclick = () => void load(true);

  // ---- Deleting ------------------------------------------------------------------------------

  async function remove(ids, title) {
    const sessions = kind() === "sessions";
    if (!ids && result.stats.grouped) return false;
    const total = ids ? ids.length : result.matched;
    const subject = title ? "“" + title + "”" : plural(total, sessions ? "1 session" : "1 item", sessions ? "{count} sessions" : "{count} items");
    const question = localize(sessions ? "Permanently delete {subject}, with attachments and workspace files?" : "Permanently delete {subject}?")
      .replace("{subject}", () => subject);
    if (!await confirmAction(question, localize("Delete"))) return false;
    const status = el(drawer.open ? "#drawerStatus" : "#dashboardStatus");
    let outcome;
    try {
      // Delete what the confirmation described: the loaded result's filters and count.
      outcome = await post("/dashboard-delete", ids ? { kind: kind(), ids }
        : { kind: kind(), filters: result.filters, expected: result.matched });
    } catch (error) {
      status.textContent = localize(error.message);
      return false;
    }
    if (drawer.open && outcome.deleted.length) drawer.close();
    if (sessions && outcome.deleted.length) await sessionsDeleted(outcome.deleted);
    await load();
    el("#dashboardStatus").textContent = plural(outcome.deleted.length, "Deleted 1 item.", "Deleted {count} items.") +
      (outcome.skipped.length ? " " + plural(outcome.skipped.length, "1 item is in use and was kept.", "{count} items are in use and were kept.") : "");
    return true;
  }
  el("#dashboardDeleteFiltered").onclick = () => void remove(null);
  el("#dashboardMenu").addEventListener("toggle", event => {
    if (event.newState !== "open") return;
    const menu = event.currentTarget, anchor = el("#dashboardMenuButton").getBoundingClientRect();
    menu.style.top = anchor.bottom + 4 + "px";
    menu.style.left = Math.max(4, anchor.right - menu.offsetWidth) + "px";
    el("#dashboardDeleteAll").focus();
  });
  el("#dashboardDeleteAll").onclick = async () => {
    el("#dashboardMenu").hidePopover();
    resetFilters();
    if (kind() === "sessions") show.value = "all";
    await load();
    await remove(null);
    show.value = "active";
    await load();
  };

  // After a chat is pinned, renamed, archived or unarchived: refresh the table, the sidebar and
  // the open drawer, which closes once the chat no longer matches the filters.
  async function changed(row) {
    await Promise.all([load(), sessionsChanged()]);
    if (!drawer.open || opener?.dataset.id !== row.id) return;
    const fresh = rows.find(item => item.id === row.id);
    if (fresh) void details(fresh, table.querySelector(`tr[data-id="${CSS.escape(row.id)}"]`));
    else drawer.close();
  }

  // ---- Details drawer ------------------------------------------------------------------------

  function facts(pairs) {
    const list = node("dl", "", "drawer-facts");
    for (const [name, value, mono] of pairs) {
      list.append(node("dt", localize(name)));
      const detail = node("dd", "", mono ? "mono" : "");
      detail.append(value instanceof Node ? value : String(value));
      list.append(detail);
    }
    return list;
  }
  function specialistControls(row, data, content, source, status) {
    const { retired, runs, revision } = data.specialist;
    const history = node("details");
    history.append(node("summary", localize("Run history") + " (" + count(runs.length) + ")"));
    for (const run of [...runs].reverse()) {
      const quality = {useful: "Useful", partial: "Partial", poor: "Poor", failed: "Failed", unrated: "Unrated"}[run.quality];
      history.append(node("p", [new Date(run.time * 1000).toLocaleString(language()), localize(quality), run.revision.slice(0, 8)].join(" · ")));
    }
    content.append(history);
    const footer = el("#drawerActions"), discard = footer.firstElementChild;
    const edit = node("button", localize("Edit"), "primary");
    const toggle = node("button", localize(retired ? "Restore" : "Retire"));
    const manage = node("details");
    manage.append(node("summary", localize("Manage specialist")), toggle, discard);
    const controls = () => {
      manage.open = false;
      footer.replaceChildren(manage, edit);
    };
    controls();
    async function submit(action, body) {
      const buttons = footer.querySelectorAll("button");
      for (const button of buttons) button.disabled = true;
      status.textContent = localize("Saving…");
      try {
        await post("/specialist", {name: row.name, revision, action, body});
        await changed(row);
      } catch (error) {
        status.textContent = error.message;
        for (const button of buttons) button.disabled = false;
      }
    }
    toggle.onclick = () => void submit(retired ? "restore" : "retire");
    edit.onclick = () => {
      const editor = node("textarea");
      editor.setAttribute("aria-label", localize("Contents"));
      editor.rows = 14;
      editor.maxLength = 50000;
      editor.defaultValue = data.body;
      const save = node("button", localize("Save"), "primary");
      const cancel = node("button", localize("Cancel"));
      save.disabled = true;
      editor.oninput = () => { save.disabled = !editor.value.trim() || editor.value === data.body; };
      save.onclick = () => { editor.readOnly = true; void submit("edit", editor.value).finally(() => { editor.readOnly = false; }); };
      cancel.onclick = async () => {
        if (!await canDismiss()) return;
        editor.replaceWith(source);
        status.textContent = "";
        controls();
        edit.focus();
      };
      source.replaceWith(editor);
      footer.replaceChildren(cancel, save);
      editor.focus();
    };
  }
  let opener = null;
  async function details(row, line, family = null) {
    opener = line;
    const sessions = kind() === "sessions";
    el("#drawerTitle").textContent = titleOf(row);
    el("#drawerSubtitle").textContent = sessions ? plural(row.turns, "1 message", "{count} messages") : label(tab);
    const content = node("div", "", "drawer-content");
    const status = node("p", localize("Loading…"), "settings-status");
    status.id = "drawerStatus";
    status.setAttribute("role", "status");
    el("#drawerBody").replaceChildren(facts(sessions ? [
      ["Session", row.id, true], ["Started", new Date(row.created_ms).toLocaleString(language())],
      ["Last activity", new Date(row.updated_ms).toLocaleString(language())], ["Model", row.model || "—", true],
      ["Tool calls", count(row.tools)], ["Status", localize(row.archived ? "Archived" : row.pinned ? "Pinned" : "Active")],
    ] : [
      ["Name", row.name, true], ["Source", localize(row.source === "generated" ? "Generated" : "Installed")],
      ["Updated", new Date(row.updated_ms).toLocaleString(language())],
    ]), content, status);
    const actions = [];
    if (sessions) {
      const open = node("button", localize("Open in chat"), "primary");
      open.type = "button";
      open.onclick = () => {
        drawer.close();
        openSession(row.id);
      };
      // Pin, rename, archive and delete stay under one menu beside the primary action.
      const manage = node("button", localize("Manage chat"));
      manage.type = "button";
      manage.setAttribute("aria-controls", "sessionOptions");
      manage.onclick = () => sessionOptions(row, manage, () => changed(row), () => void remove([row.id], titleOf(row)));
      actions.push(manage, open);
    } else if (row.variants) {
      content.append(node("h3", localize("{count} variants").replace("{count}", count(row.variants.length))));
      for (const member of row.variants) {
        const button = node("button", member.name, "tool-variant");
        button.type = "button";
        button.onclick = () => void details(member, line, row);
        content.append(button);
      }
    } else {
      if (family) {
        const back = node("button", localize("‹ Back"));
        back.type = "button";
        back.onclick = () => void details(family, line);
        actions.push(back);
      }
      const discard = node("button", localize("Delete"), "danger");
      discard.type = "button";
      discard.onclick = () => void remove([row.id], titleOf(row));
      actions.push(discard);
    }
    el("#drawerActions").replaceChildren(...actions);
    if (!drawer.open) {
      // Let the dialog restore the row synchronously, including after a pointer click.
      line.focus({preventScroll: true});
      drawer.showModal();
    }
    el("#drawerClose").focus();
    if (row.variants) {
      status.textContent = "";
      return;
    }
    try {
      if (sessions) {
        const response = await api("/" + row.id, {headers: {"X-Reflexio-Render":"markdown"}});
        if (!response.ok) throw Error();
        const events = await response.json();
        const topics = events.find(e => e.kind === "topic_notes")?.data;
        content.replaceChildren(transcript(events.filter(e => e.kind !== "topic_notes")));
        if (openNote) {
          const links = [...(topics?.links || [])];
          const legacy = "Reflexio Sessions/" + row.id + ".md";
          if (response.headers?.get("X-Reflexio-Linked-Note") === "1") links.push(legacy);
          for (const path of links) {
            const link = node("button",path === legacy ? localize("View session note ↗") : path.split("/").pop().slice(0,-3));
            link.onclick = () => { drawer.close(); void openNote(path,topics?.scope); };
            content.prepend(link);
          }
        }
      } else {
        const query = new URLSearchParams({ kind: kind(), name: row.name, source: row.source });
        const response = await api("/dashboard?" + query);
        const data = await response.json();
        if (!response.ok) throw Error(data.error);
        const source = node("pre", data.body);
        if (typeof data.body_html === "string") {
          source.className = "tool-source";
          source.tabIndex = 0;
          const code = node("code");
          if (data.body.includes("\0")) code.textContent = data.body;
          else code.innerHTML = data.body_html; // The backend returns escaped Pygments tokens.
          source.replaceChildren(code);
        }
        content.replaceChildren(node("h3", localize("Contents")), source);
        if (data.specialist && status.isConnected) specialistControls(row, data, content, source, status);
      }
      status.textContent = "";
    } catch (error) {
      status.textContent = error.message || localize("Could not load this item.");
    }
  }
  function transcript(events) {
    const shown = events.filter(event => ["user", "assistant", "tool_started"].includes(event.kind) && typeof event.data === "string");
    const section = node("section", "", "transcript");
    section.append(node("h3", localize("Transcript") + " · " + count(shown.filter(event => event.kind !== "tool_started").length)));
    for (const event of shown) {
      if (event.kind === "tool_started") {
        section.append(node("p", localize("Used {tool}").replace("{tool}", () => event.data), "transcript-tool"));
        continue;
      }
      // A div, not an article: the chat view looks up its transcript as the page's first <article>.
      const message = node("div", "", "transcript-message " + event.kind);
      const head = node("div", "", "transcript-meta");
      head.append(node("strong", localize(event.kind === "user" ? "You" : "Reflexio")), time(event.time * 1000));
      message.append(head, node("p", event.data));
      section.append(message);
    }
    return section;
  }
  async function canDismiss() {
    const editor = drawer.querySelector("textarea");
    if (!editor) return true;
    if (editor.readOnly) return false;
    return editor.value === editor.defaultValue ||
      confirmAction(localize("Discard unsaved changes?"), localize("Discard"));
  }
  async function dismiss() {
    if (await canDismiss()) drawer.close();
  }
  el("#drawerClose").onclick = dismiss;
  drawer.oncancel = event => {
    event.preventDefault();
    void dismiss();
  };
  drawer.onclick = event => {
    if (event.target === drawer) void dismiss();
  };
  drawer.onclose = () => {
    // A queued close event must not steal focus from a newer selection.
    if (!drawer.open && document.activeElement === document.body && opener?.isConnected) opener.focus();
  };

  // ---- Overview ------------------------------------------------------------------------------

  // Bucket timestamps into the last 30 days, 12 weeks or 12 months, in local time.
  function buckets(times, view) {
    const now = new Date(), starts = [];
    const day = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    if (view === "daily") for (let i = 29; i >= 0; i--) starts.push(new Date(day.getFullYear(), day.getMonth(), day.getDate() - i));
    else if (view === "weekly") {
      const monday = new Date(day.getFullYear(), day.getMonth(), day.getDate() - (day.getDay() + 6) % 7);
      for (let i = 11; i >= 0; i--) starts.push(new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() - 7 * i));
    } else for (let i = 11; i >= 0; i--) starts.push(new Date(day.getFullYear(), day.getMonth() - i, 1));
    const format = new Intl.DateTimeFormat(language(), view === "monthly" ? { month: "short", year: "2-digit" } : { month: "short", day: "numeric" });
    return starts.map((start, index) => {
      const end = starts[index + 1]?.getTime() ?? Infinity;
      return { label: format.format(start), value: times.filter(moment => moment >= start.getTime() && moment < end).length };
    });
  }
  function niceMax(value) {
    const step = 10 ** Math.floor(Math.log10(Math.max(value, 1) / 4));
    return [1, 2, 2.5, 5, 10].map(factor => factor * step * 4).find(top => top >= value);
  }
  function lineChart(container, points, name) {
    const width = Math.max(280, container.clientWidth || 520), height = 220;
    const left = 40, right = 14, top = 12, bottom = 28, plotWidth = width - left - right, plotHeight = height - top - bottom;
    const max = niceMax(Math.max(...points.map(point => point.value), 1));
    const x = index => left + (points.length === 1 ? plotWidth / 2 : index * plotWidth / (points.length - 1));
    const y = value => top + plotHeight - value / max * plotHeight;
    const ns = "http://www.w3.org/2000/svg";
    const shape = (tag, attributes) => {
      const element = document.createElementNS(ns, tag);
      for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
      return element;
    };
    const svg = shape("svg", { viewBox: `0 0 ${width} ${height}`, width, height, class: "line-chart", tabindex: "0", role: "img" });
    const total = points.reduce((sum, point) => sum + point.value, 0);
    svg.setAttribute("aria-label", localize("{name}: {total} from {start} to {end}. Use the arrow keys to read each value.")
      .replace("{name}", name).replace("{total}", count(total)).replace("{start}", points[0].label).replace("{end}", points.at(-1).label));
    for (let tick = 0; tick <= 4; tick++) {
      const value = max * tick / 4, line = y(value);
      svg.append(shape("line", { x1: left, x2: width - right, y1: line, y2: line, class: "grid" }));
      const text = shape("text", { x: left - 8, y: line + 4, "text-anchor": "end", class: "axis" });
      text.textContent = count(value);
      svg.append(text);
    }
    const every = Math.ceil(points.length / 6);
    points.forEach((point, index) => {
      if (index % every && index !== points.length - 1) return;
      const text = shape("text", { x: x(index), y: height - 8, "text-anchor": index === points.length - 1 ? "end" : index ? "middle" : "start", class: "axis" });
      text.textContent = point.label;
      svg.append(text);
    });
    svg.append(shape("path", { d: points.map((point, index) => (index ? "L" : "M") + x(index) + " " + y(point.value)).join(" "), class: "series" }));
    const end = points.length - 1;
    svg.append(shape("circle", { cx: x(end), cy: y(points[end].value), r: 4, class: "marker" }));
    const cross = shape("line", { y1: top, y2: top + plotHeight, class: "crosshair", visibility: "hidden" });
    const dot = shape("circle", { r: 4, class: "marker", visibility: "hidden" });
    svg.append(cross, dot);
    const tip = node("div", "", "chart-tip");
    tip.hidden = true;
    const select = index => {
      const point = points[index];
      for (const [key, value] of [["x1", x(index)], ["x2", x(index)]]) cross.setAttribute(key, value);
      dot.setAttribute("cx", x(index));
      dot.setAttribute("cy", y(point.value));
      cross.setAttribute("visibility", "visible");
      dot.setAttribute("visibility", "visible");
      tip.replaceChildren(node("strong", count(point.value)), node("span", point.label));
      tip.hidden = false;
      tip.style.left = Math.min(Math.max(x(index) / width * 100, 8), 92) + "%";
      svg.dataset.index = index;
    };
    const clear = () => {
      cross.setAttribute("visibility", "hidden");
      dot.setAttribute("visibility", "hidden");
      tip.hidden = true;
    };
    svg.onpointermove = event => {
      const box = svg.getBoundingClientRect();
      const position = (event.clientX - box.left) / box.width * width;
      select(Math.max(0, Math.min(end, Math.round((position - left) / plotWidth * end))));
    };
    svg.onpointerleave = svg.onblur = clear;
    svg.onkeydown = event => {
      const step = { ArrowLeft: -1, ArrowRight: 1, Home: -Infinity, End: Infinity }[event.key];
      if (step === undefined) return;
      event.preventDefault();
      const index = svg.dataset.index === undefined ? end : Number(svg.dataset.index);
      select(Math.max(0, Math.min(end, index + step)));
    };
    // Every value stays reachable without hovering.
    const values = node("details", "", "chart-table");
    values.append(node("summary", localize("Show as table")));
    const grid = node("table");
    const head = grid.createTHead().insertRow();
    head.append(node("th", localize("Period")), node("th", name));
    const rowsBody = grid.createTBody();
    for (const point of points) {
      const row = rowsBody.insertRow();
      row.append(node("td", point.label), node("td", count(point.value)));
    }
    values.append(grid);
    values.open = Boolean(container.querySelector(".chart-table[open]"));
    container.replaceChildren(svg, tip, values);
  }
  function renderCharts() {
    for (const card of document.querySelectorAll(".chart-card")) {
      const series = card.dataset.series, view = views[series] || "daily";
      if (!card.querySelector(".segmented")) {
        const choices = node("div", "", "segmented");
        choices.setAttribute("role", "radiogroup");
        choices.setAttribute("aria-label", localize("{name} period").replace("{name}", card.querySelector("h2").textContent));
        for (const [value, name] of [["daily", "Daily"], ["weekly", "Weekly"], ["monthly", "Monthly"]]) {
          const option = node("label");
          const input = node("input");
          Object.assign(input, { type: "radio", name: "chart-" + series, value, checked: value === view });
          input.onchange = () => {
            views[series] = value;
            renderCharts();
          };
          option.append(input, node("span", localize(name)));
          choices.append(option);
        }
        card.querySelector(".chart-head").append(choices);
      }
      lineChart(card.querySelector(".chart"), buckets(overview[series], view), card.querySelector("h2").textContent);
    }
  }
  function renderOverview() {
    const now = Date.now();
    const recent = times => times.filter(moment => moment > now - PERIOD).length;
    const before = times => times.filter(moment => moment > now - 2 * PERIOD && moment <= now - PERIOD).length;
    const learned = Object.values(overview.components).flat();
    const trend = times => {
      const current = recent(times), previous = before(times);
      const text = !previous ? localize(current ? "New in the last 30 days" : "No activity yet")
        : localize("{change} vs previous 30 days").replace("{change}", new Intl.NumberFormat(language(), { style: "percent", signDisplay: "exceptZero", maximumFractionDigits: 1 }).format((current - previous) / previous));
      const detail = node("span", text, "stat-detail");
      detail.dataset.trend = !previous || current === previous ? "flat" : current > previous ? "up" : "down";
      return detail;
    };
    const jobs = overview.background || {};
    const blocked = (jobs.failed || 0) + (jobs.damaged || 0) + (jobs.uncertain || 0);
    el("#overviewStatus").textContent = [
      jobs.waiting && localize("Background work will retry automatically ({count})").replace("{count}", count(jobs.waiting)),
      jobs.credentials && localize("Check provider access ({count})").replace("{count}", count(jobs.credentials)),
      blocked && localize("Background work stopped for review ({count})").replace("{count}", count(blocked)),
    ].filter(Boolean).join(" · ");
    const sessionsIcon = tabs[1].querySelector("svg");
    el("#overviewCards").replaceChildren(
      statCard(localize("Sessions (30d)"), count(recent(overview.sessions)), trend(overview.sessions), sessionsIcon, () => open("sessions")),
      statCard(localize("Messages (30d)"), count(recent(overview.messages)), trend(overview.messages), glyph("message"), () => open("sessions")),
      statCard(localize("Tool calls (30d)"), count(recent(overview.tools)), trend(overview.tools), glyph("tool"), () => open("sessions")),
      statCard(localize("Knowledge updates (30d)"), count(recent(learned)), trend(learned), glyph("pulse"), () => open("skills")),
    );
    el("#overviewComponents").replaceChildren(...tabs.slice(2).map(button => {
      const times = overview.components[button.dataset.collection];
      return statCard(label(button), count(times.length),
        plural(recent(times), "1 updated in 30 days", "{count} updated in 30 days"), button.querySelector("svg"), () => button.click());
    }));
    renderCharts();
  }
  async function loadOverview() {
    const current = ++request;
    page.classList.add("is-loading");
    el("#overviewStatus").textContent = overview ? "" : localize("Loading…");
    try {
      const response = await api("/dashboard?kind=overview");
      if (!response.ok) throw Error();
      const data = await response.json();
      if (current !== request) return;
      overview = data;
      el("#overviewStatus").textContent = "";
      renderOverview();
    } catch {
      if (current === request) el("#overviewStatus").textContent = localize("Could not load this page.");
    } finally {
      if (current === request) page.classList.remove("is-loading");
    }
  }
  // Charts are drawn at their card's width, so redraw when that width changes.
  let chartWidth = 0;
  new ResizeObserver(([entry]) => {
    const width = Math.round(entry.contentRect.width);
    if (width === chartWidth) return;
    chartWidth = width;
    if (overview && width) renderCharts();
  }).observe(el("#dashboardOverview"));

  // ---- Navigation ----------------------------------------------------------------------------

  function refresh() {
    return kind() === "overview" ? loadOverview() : load();
  }
  for (const button of tabs) {
    button.onclick = () => {
      clearTimeout(typing);
      page.scrollTop = 0;
      tab.removeAttribute("aria-current");
      tab = button;
      page.dataset.collection = kind();
      button.setAttribute("aria-current", "page");
      el("#dashboardHeading").textContent = label(button);
      el("#dashboardLead").textContent = localize(button.dataset.lead);
      const isOverview = kind() === "overview", sessions = kind() === "sessions";
      el("#dashboardOverview").hidden = !isOverview;
      el("#dashboardBrowse").hidden = isOverview;
      el("#dashboardMenuButton").hidden = isOverview;
      el("#dashboardStatusFilter").hidden = el("#dashboardModelFilter").hidden = !sessions;
      el("#dashboardSourceFilter").hidden = kind() !== "tools";
      sort.querySelector("[value=turns]").hidden = !sessions;
      search.placeholder = localize(sessions ? "Search by title, message or ID" : "Filter by name");
      search.setAttribute("aria-label", search.placeholder);
      rows = [];
      result = null;
      resetFilters();
      table.parentElement.hidden = el("#dashboardEmpty").hidden = true;
      table.tBodies[0].replaceChildren();
      void refresh();
    };
  }
  bindRefresh(el("#dashboardRefresh"), refresh);

  function open(name) {
    // Resume the current table from the footer. A refresh would discard
    // additional pages and push the user back to the first 50 rows.
    if (!name && tab.hasAttribute("aria-current")) {
      if (rows.length <= PAGE) void refresh();
    } else {
      tabs.find(button => button.dataset.collection === (name || "overview")).click();
    }
    return tab;
  }
  return { open, refresh, workingContext() {
    if (page.hidden) return;
    const cards = kind() === "overview" ? "#overviewCards, #overviewComponents" : "#dashboardStats";
    const summary = drawer.open ? el("#drawerTitle").textContent :
      [...page.querySelectorAll(cards)].map(row => row.innerText).join("\n");
    return {page:"dashboard", view:kind(), summary:summary.slice(0,700)};
  }, close: () => drawer.open && dismiss() };
}

window.mountDashboard = function ({ openNote, api, compact, composer, el, list, navToggle, post, resetDeletedConversation, select, session, sessionNotePage, showChat, restoreWorkspace = showChat, showSessionOptions, toggleNavigation }) {
    const dashboard = createDashboard({
      api, post, openNote,
      confirmAction: showMessagePopup,
      openSession: sessionId => {
        showChat();
        void select(sessionId);
        el("#chat form textarea").focus();
      },
      sessionOptions: (session, anchor, done, remove) => showSessionOptions(session, anchor, done, {remove, stay: true}),
      sessionsChanged: () => list(),
      // Deleting the open chat clears it without leaving the dashboard.
      sessionsDeleted: deleted => deleted.includes(session.id) ? resetDeletedConversation({stay: true}) : list(),
    });
    function openDashboard(name) {
      if (compact.matches) toggleNavigation(false);
      composer.discard();
      showChat();
      el("#chat").hidden = true;
      el("#dashboardSidebar").hidden = el("#dashboardPage").hidden = false;
      dashboard.open(name).focus({preventScroll: true});
    }
    el("#dashboardSidebar").addEventListener("click", event => {
      if (event.target.closest("[data-collection]")) {
        sessionNotePage.hidden = true;
        el("#dashboardPage").hidden = false;
      }
    });
    el("#sidebarDashboard").onclick = () => openDashboard();
    el("#dashboardBack").onclick = () => {
      restoreWorkspace();
      (el("#sidebar").hidden ? navToggle : el("#sidebarDashboard")).focus({preventScroll: true});
    };
    return {open: openDashboard, workingContext:dashboard.workingContext};
};
