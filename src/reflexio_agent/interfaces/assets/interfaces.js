/* global showMessagePopup */
// This script runs inside the opaque-origin frame. Only its private channel
// carries replies. Never expose a bearer, host URL, arbitrary fetch or IPC.
const pageClient = `<script>
(() => {
  let next = 0;
  const pending = new Map();
  const ready = new Promise(resolve => {
    function attach(event) {
      if (event.source !== parent || !event.ports.length) return;
      removeEventListener("message", attach);
      const port = event.ports[0];
      port.onmessage = ({data}) => {
        const handler = pending.get(data.id);
        pending.delete(data.id);
        if (data.error) handler.reject(new Error(data.error));
        else handler.resolve(data.value);
      };
      if (event.data?.inline) observeHeight(port);
      resolve(port);
    }
    addEventListener("message", attach);
  });
  async function invoke(operation, args = {}) {
    const port = await ready;
    return new Promise((resolve, reject) => {
      const id = ++next;
      port.postMessage({id, operation, args});
      pending.set(id, {resolve, reject});
    });
  }
  const failed = () => ready.then(port => port.postMessage({failed:true}));
  addEventListener("error", failed);
  addEventListener("unhandledrejection", failed);
  // Measure inside the opaque frame. Unlike scrollHeight, the root box can
  // shrink below the current viewport when a section is collapsed.
  function observeHeight(port) {
    const root = document.documentElement;
    let previous, viewport, dependent;
    function measure(fit = false) {
      let height = Math.ceil(root.getBoundingClientRect().height);
      if (root.scrollHeight > innerHeight) height = Math.max(height, root.scrollHeight);
      else if (height < innerHeight && document.body) {
        // scrollHeight bottoms out at the viewport. Check the actual content
        // bounds before shrinking past an absolutely positioned panel.
        const contents = document.createRange();
        contents.selectNodeContents(document.body);
        const bottom = Math.ceil(contents.getBoundingClientRect().bottom + scrollY);
        height = Math.max(height, Math.min(innerHeight, bottom));
      }
      // A vh-based layout may track the host both up and down. Ignore that
      // feedback from resize and the observer, but allow independent changes.
      if (innerHeight !== viewport) {
        const growing = innerHeight > viewport && height > innerHeight &&
          height - previous >= innerHeight - viewport - 1;
        // Keep the larger fit if resizing made the content shorter. This
        // also stops inverse sizes such as calc(1000px - 100vh) oscillating.
        const shrinking = viewport !== undefined && height < innerHeight;
        dependent = growing || shrinking ? height : undefined;
        viewport = innerHeight;
      }
      if (!fit && (height === previous || height === dependent)) return;
      dependent = undefined;
      previous = height;
      port.postMessage({height, fit});
    }
    addEventListener("resize", () => measure());
    // A change commits a value, e.g. after releasing a slider.
    addEventListener("change", () => requestAnimationFrame(() => measure(true)));
    const observer = new ResizeObserver(() => measure());
    observer.observe(root);
    if (document.body) observer.observe(document.body);
    // Out-of-flow panels can change without resizing the root or body.
    // Batch their DOM updates into one measurement per paint.
    let pending = false;
    function schedule() {
      if (pending) return;
      pending = true;
      requestAnimationFrame(() => { pending = false; measure(); });
    }
    new MutationObserver(schedule).observe(root, {
      subtree: true, childList: true, attributes: true, characterData: true
    });
    addEventListener("load", schedule, true);
    addEventListener("transitionend", schedule);
  }
  window.reflexio = {invoke, remember: value => invoke("remember", value), state: INITIAL_STATE};
})();
</script>`;

window.personalInterfaces = ({api, post, local, workspace, node, editDraft, resizePreview}) => {
  let catalog = [], generation = 0;
  const message = text => showMessagePopup(localize(text));
  const confirm = (text, label) => showMessagePopup(text, localize(label));
  const button = (text, run) => {
    const b = node("button", localize(text));
    b.type = "button";
    b.onclick = run;
    return b;
  };
  async function read(name = "") {
    const response = await api("/personal-pages" + (name ? "?name=" + encodeURIComponent(name) : ""));
    if (!name && response.status === 403) return [];
    if (!response.ok) throw Error(localize("Interface unavailable."));
    return response.json();
  }

  // Per-device preferences only. Never serialize arbitrary form contents or
  // give a different revision access to a previous frame's state.
  const stateKey = page => "interface:" + page.name + ":" + page.revision;
  function writeState(page, value) {
    const data = JSON.stringify(value);
    if (!data || new TextEncoder().encode(data).length > 8192) throw Error("Use up to 8 KB of JSON preferences.");
    page.state = JSON.parse(data);
    if (page.revision) localStorage.setItem(stateKey(page), data);
  }

  function connect(frame, page) {
    const {port1, port2} = new MessageChannel();
    const dialog = frame.closest("dialog");
    const alive = () => frame.isConnected && (!dialog || dialog.open);
    async function check() {
      const {name, revision} = page.original || page;
      if (!alive() || !workspace()) throw Error("Unavailable");
      const response = await api("/personal-pages?check=1" + (name ? "&name=" + encodeURIComponent(name) : ""));
      if (!response.ok || (name && (await response.json()).revision !== revision) ||
          !alive() || !workspace()) throw Error("Unavailable");
    }
    let busy = false;
    const tasks = new Map();
    const permissions = new Map([
      ["tasks.list", "Share task titles, dates and status with this interface?"],
      ["notes.list", "Share note titles and paths with this interface?"],
      ["files.list", "Share file names and paths with this interface?"],
    ]);
    async function invoke(operation, args) {
      if (operation === "remember") return writeState(page, args);
      // Only the frame the user is interacting with can ask for approval.
      // Other chat previews may still be mounted behind a modal.
      if (!workspace() || busy || document.activeElement !== frame ||
          !frame.getClientRects().length || (navigator.userActivation && !navigator.userActivation.isActive))
        throw Error("Unavailable");
      let question = permissions.get(operation), label = "Share once";
      const task = tasks.get(args?.id);
      if (operation === "tasks.complete" && task && !task.done) {
        const when = [task.due, task.time].filter(Boolean).join(" ");
        question = [localize("Complete task"), task.title, when].filter(Boolean).join(" · ");
        if ([...tasks.values()].some(other => other.id !== task.id && !other.done &&
            other.title === task.title && other.due === task.due && other.time === task.time))
          question += "\n" + task.id;
        label = "Complete";
      } else if (operation === "tool.request" && /^[a-zA-Z][\w.-]{0,63}$/.test(String(args?.name)) && typeof args?.name === "string") {
        const request = JSON.stringify({name:args.name, inputs:args.inputs || {}}, null, 2);
        if (request.length > 4096) throw Error("Request too long");
        question = localize("Draft a request") + "\n\n" + request;
        label = "Draft a request";
      }
      if (!question) throw Error("Unsupported operation");
      busy = true;
      try {
        const title = page.name || localize("HTML document preview");
        if (!await confirm(title + "\n\n" + localize(question), label)) throw Error("Canceled");
        await check();
        if (operation === "tool.request") {
          editDraft(localize("Review the attached tool request and run it if appropriate."),
            new File([JSON.stringify({name:args.name, inputs:args.inputs || {}})], "request.json", {type:"application/json"}));
          dialog?.close();
          return {drafted:true};
        }
        if (operation === "tasks.complete") {
          await post("/tasks", {action:"complete", item_id:task.id, fields:{expected:task.due, revision:task.revision}});
          tasks.delete(task.id);
          return {completed:true};
        }
        if (operation === "tasks.list") {
          const data = await post("/tasks", {action:"read"});
          await check();
          if (data.workspace === false) throw Error("Unavailable");
          tasks.clear();
          return data.items.map(item => {
            tasks.set(item.id, item);
            const {id, title, due, time, done, in_progress} = item;
            return {id, title, due, time, done, in_progress};
          });
        }
        let data = await post("/notes", {op:"list"});
        if (operation === "files.list") data = await post("/notes", {op:"files", scope:data.scope, query:""});
        await check();
        return data.items.map(({title, path}) => ({title, path}));
      } finally { busy = false; }
    }
    port1.onmessage = async ({data}) => {
      if (!alive()) return;
      if (!dialog && Number.isSafeInteger(data?.height)) {
        resizePreview(frame, Math.min(8192, Math.max(48, data.height)), data.fit === true);
        return;
      }
      if (data?.failed) { page.failed = true; return; }
      if (!Number.isSafeInteger(data?.id)) return;
      const {id, operation, args} = data;
      try {
        const value = await invoke(operation, args);
        if (alive()) port1.postMessage({id, value});
      } catch {
        if (alive()) port1.postMessage({id, error:"Canceled or unavailable. Refresh and try again."});
      }
    };
    frame.contentWindow.postMessage({inline: !dialog}, "*", [port2]);
  }

  function frameFor(source, interactive = false, automatic = false, page = {}) {
    const frame = document.createElement("iframe");
    frame.title = localize("HTML document preview");
    frame.setAttribute("sandbox", interactive ? "allow-scripts" : "");
    if (automatic) frame.loading = "lazy";
    frame.referrerPolicy = "no-referrer";
    frame.allow = "camera 'none'; microphone 'none'; geolocation 'none'; clipboard-read 'none'; clipboard-write 'none'";
    const policy = "default-src 'none'; " + (interactive ? "script-src 'unsafe-inline'; " : "") +
      "style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; base-uri 'none'; frame-src 'none'";
    if (interactive) frame.addEventListener("load", () => connect(frame, page), {once:true});
    const initial = JSON.stringify(page.state || {}).replaceAll("<", "\\u003c");
    frame.srcdoc = '<!doctype html><meta http-equiv="Content-Security-Policy" content="' + policy + '"><meta name="color-scheme" content="light dark">' +
      '<style>img,svg{max-width:100%}body{font:inherit;font-family:system-ui;overflow-wrap:anywhere}body>svg:only-child{display:block;margin:auto;height:auto;max-height:calc(100vh - 16px)}</style>' +
      (interactive ? pageClient.replace("INITIAL_STATE", () => initial) : "") + source;
    return frame;
  }

  function keep(source, page, original) {
    const form = document.querySelector("#keepInterface");
    const input = form.querySelector("input"), submit = form.querySelector("[type=submit]");
    const error = form.querySelector("[role=status]");
    input.value = original?.name || "";
    error.textContent = "";
    form.onsubmit = async event => {
      event.preventDefault();
      const name = input.value;
      submit.disabled = true;
      try {
        let revision;
        if (name === original?.name) {
          const current = await read(name);
          if (current.document !== original.document)
            throw Error(localize("This interface changed. Reopen it before trying again."));
          revision = current.revision;
          if (!await confirm(localize("Replace this interface and turn off sharing?") + " · " + name, "Replace")) return;
        }
        // Initialization may have failed while the replacement prompt was open.
        if (page.failed) throw Error(localize("The preview had a script error. Ask for a correction before saving."));
        const action = page.interactive ? (revision ? "update" : "keep") : "save";
        await post("/interfaces", {action, name, document:source, revision});
        form.close();
        await refresh();
        await open(name, {source, state:page.state});
      } catch (e) { error.textContent = e.message; }
      finally { submit.disabled = false; }
    };
    form.showModal();
    input.select();
  }

  // Tie replacement to this turn's actual source, including after a reload.
  // A canceled draft or an unrelated HTML response can't replace another page.
  function attached(text) {
    const end = /\n\[End of attached file ([a-f0-9]{16})\]$/.exec(text);
    if (!end) return;
    const marker = "\n\n[Attached file " + end[1] + ": ";
    const start = text.indexOf(marker);
    if (start < 0) return;
    const file = text.slice(start + marker.length, end.index);
    const match = /^([a-z][a-z0-9-]{0,47})\.html\]\n/.exec(file);
    if (match) return {name:match[1], document:file.slice(match[0].length), prompt:text.slice(0, start)};
  }

  function preview(card, source, interactive, automatic) {
    const page = {interactive};
    const frame = frameFor(source, interactive, automatic, page);
    if (local) {
      const b = button("Keep", () => keep(source, page, card.interfaceSource));
      b.className = "keep-interface";
      card.querySelector(".code-toolbar").append(b);
    }
    return frame;
  }

  async function open(name, preview) {
    try {
      const page = {...await read(name), name};
      if (!workspace() || document.querySelector("#savedPage")) return;
      const dialog = node("dialog", "");
      dialog.id = "savedPage";
      dialog.className = "popup";
      dialog.setAttribute("aria-label", name);
      const bar = node("div", "");
      const title = node("strong", name);
      bar.append(title);
      if (local) {
        const menu = node("details", "");
        const summary = node("summary", "•••");
        summary.setAttribute("aria-label", localize("More options"));
        const options = node("div", "");
        options.append(button("Improve", () => {
          try {
            editDraft(localize("Improve the attached interface. Return a full HTML preview.") + " ",
              new File([page.document], name + ".html", {type:"text/html"}));
            dialog.close();
          } catch (e) { void message(e.message); }
        }));
        if (page.interactive) {
          const share = button(page.shared ? "Stop sharing" : "Share with workspace", async () => {
            const shared = !page.shared;
            share.disabled = true;
            try {
              if (shared && !await confirm(localize("Share this page and its source with all devices that have workspace access?"), "Share")) return;
              await post("/interfaces", {action:"share", name, revision:page.revision, shared});
              page.shared = shared;
              share.textContent = localize(page.shared ? "Stop sharing" : "Share with workspace");
            } catch (e) { void message(e.message); }
            finally { share.disabled = false; }
          });
          options.append(share);
        } else {
          const review = button("Preview", () => {
            menu.open = false;
            review.remove();
            const candidate = {interactive:true, original:page};
            dialog.querySelector("iframe").replaceWith(frameFor(page.document, true, false, candidate));
            bar.prepend(button("Keep", () => {
              dialog.close();
              keep(page.document, candidate, page);
            }));
          });
          options.append(review);
        }
        options.append(button("Remove", async () => {
          if (!await confirm(localize("Remove interface?") + " · " + name, "Remove")) return;
          try {
            await post("/interfaces", {action:"remove", name, revision:page.revision});
            localStorage.removeItem(stateKey(page));
            dialog.close();
            await refresh();
          } catch (e) { void message(e.message); }
        }));
        menu.append(summary, options);
        bar.append(menu);
      }
      bar.append(button("Close", () => dialog.close()));
      if (preview?.state && preview.source === page.document) writeState(page, preview.state);
      else {
        // Device preferences are optional. A damaged entry must not hide the saved page.
        try { page.state = JSON.parse(localStorage.getItem(stateKey(page))); }
        catch { page.state = {}; }
      }
      dialog.append(bar, frameFor(page.document, page.interactive, false, page));
      document.body.append(dialog);
      dialog.onclose = () => dialog.remove();
      dialog.showModal();
    } catch (e) { void message(e.message); }
  }
  async function refresh() {
    const token = ++generation;
    const names = workspace() ? await read().catch(() => null) : [];
    if (!names || token !== generation) return;
    document.querySelectorAll(".personal-link").forEach(b => b.remove());
    const current = document.querySelector("#savedPage");
    if (current && !names.includes(current.getAttribute("aria-label"))) current.close();
    catalog = names.map(name => {
      const run = () => open(name);
      const b = button(name, run);
      b.textContent = name;
      b.translate = false;
      b.className = "personal-link";
      document.querySelector(".chat-actions").append(b);
      return {section:"actions", id:"interface:" + name, title:name, detail:localize("Interface"), keywords:["interface", "page", name.replaceAll("-", " ")], run};
    });
  }
  return {refresh, preview, open, attached, items:() => catalog};
};
