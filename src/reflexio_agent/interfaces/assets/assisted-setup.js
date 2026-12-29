// Only host-owned controls can supply account names, files or grant a change.
// A chat message may select a topic. Inspection begins after an explicit click.
window.assistedSetup = function ({el, node, localize, post, show, allowed, settings}) {
  const dialog = el("#settingReview");
  const names = {gmail:"Gmail", google:"Gmail and Google Calendar", "google-calendar":"Google Calendar",
    calendar:"Calendar", availability:"Calendar", notes:"Notes folder", dictation:"Speech model", browser:"Browser"};
  const engines = {chromium:"Chromium", firefox:"Firefox", webkit:"WebKit"};
  const button = (name, click) => {
    const b = node("button", localize(name));
    b.type = "button";
    b.onclick = click;
    return b;
  };
  return function open(topic, login) {
    const row = node("section"), fields = node("section"), status = node("p"), buttons = node("div");
    row.className = "local-setup assisted-setup";
    status.setAttribute("role", "status");
    const action = button("Checking…"), cancel = button("Cancel", () => dialog.close());
    action.className = "primary";
    buttons.append(cancel, action);
    row.append(node("strong", localize(names[topic])), fields, status, buttons);
    show(row);
    const visible = () => dialog.open && dialog.contains(row);
    const say = text => fields.append(node("p", localize(text)));
    const label = (text, control) => {
      const l = node("label", localize(text));
      l.append(control);
      fields.append(l);
    };
    function select(name, options, selected, change) {
      const menu = node("select");
      for (const [value, title] of Object.entries(options)) menu.add(new Option(localize(title), value));
      menu.value = selected;
      menu.onchange = () => change(menu.value);
      label(name, menu);
    }
    const primary = (text, run) => {
      action.hidden = false;
      action.disabled = false;
      action.textContent = localize(text);
      action.onclick = run;
    };
    let token, plan, running = false, revision = 0, client;
    function request(method, more) {
      return post("/assisted-setup", {action:method, token, ...more});
    }
    function busy(active) {
      action.disabled = active;
      for (const field of fields.querySelectorAll("input,select,button")) field.disabled = active;
    }
    function done(message, next) {
      fields.replaceChildren();
      status.textContent = localize(message);
      cancel.hidden = !next;
      primary(next ? "Connect calendar" : "Done", next || (() => dialog.close()));
    }
    function renderGoogle() {
      if (plan.download) {
        say("Install the verified gog CLI from GitHub in this Reflexio profile. No administrator access is needed.");
        say("gog " + plan.version + " · " + Math.ceil(plan.download/1e6) + " MB");
        primary("Install and continue", () => track("start"));
        return;
      }
      if (!plan.account) {
        const email = node("input");
        email.type = "email";
        email.autocomplete = "off";
        email.required = true;
        label("Google account", email);
        if (plan.emails.length) select("Existing logins", {"":"Choose an account", ...Object.fromEntries(plan.emails.map(a => [a,a]))}, "", v => { if (v) void review(v); });
        primary("Review access", () => { if (email.reportValidity()) void review(email.value); });
        email.onkeydown = e => { if (e.key === "Enter") action.click(); };
        return;
      }
      say(plan.account);
      if (plan.previous.length) say(localize("Existing services") + " · " + plan.previous.join(", "));
      if (plan.authorize) {
        say("Sign in privately in your browser. Only read access is added. Canceling here cannot undo a Google grant.");
        if (plan.publisher) say("Use this host’s configured Google client with the Google CLI.");
      }
      if (plan.client) {
        say("This host has no Google client. Choose its desktop client JSON here to save it in the CLI.");
        client = node("input");
        client.type = "file";
        client.accept = ".json";
        client.required = true;
        label("Desktop client", client);
        const docs = node("a", localize("Get a desktop client"));
        docs.href = "https://github.com/openclaw/gogcli#authentication";
        docs.target = "_blank";
        docs.rel = "noopener noreferrer";
        fields.append(docs);
      }
      if (!plan.authorize) say("Check access using labels or calendar names. Results stay out of chat.");
      primary(plan.authorize ? "Sign in with Google" : "Test connection", () => track("start"));
    }
    function render() {
      const {options, selected, previous} = plan;
      if (topic === "calendar" || topic === "availability") {
        for (const [account,mode] of Object.entries(previous)) say(account + " · " + localize(mode === "busy" ? "Availability only" : mode === "read" ? "Read only" : "Manage events"));
        if (selected) {
          select("Calendar", options, selected, review);
          select("Access", {availability:"Availability only",calendar:"Read only"}, topic, name => { topic = name; void review(selected); });
          say("Sync your primary calendar to Tasks. Full workspace devices can see the schedule. Sign in privately if asked.");
          if (selected.startsWith("gog:")) say("The Google CLI can read full events even when Reflexio keeps only time ranges.");
          primary("Connect and sync", () => track("start"));
        } else if (Object.keys(previous).length) {
          doneListing();
        } else {
          say("Connect a Google account to use your calendar in Tasks.");
          primary("Set up Google", () => open("google-calendar"));
        }
        return;
      }
      if (!options) return renderGoogle();
      if (topic === "browser") {
        select("Isolated browser", Object.fromEntries(options.map(v => [v, engines[v]])), selected, review);
        say(localize("Current browser") + " · " + (engines[previous] || previous));
        say("Download the Playwright browser if missing, test a blank tab, then use it for new tasks. Switching closes connected task tabs. Your signed-in profiles stay separate.");
        const chrome = settings()?.openChrome;
        if (chrome) fields.append(button("Set up signed-in Chrome", () => { dialog.close(); chrome(); }));
      } else if (topic === "dictation") {
        select("Local speech model", options, selected, review);
        say(localize("Current model") + " · " + (options[previous] || previous));
        say("Download from Hugging Face if needed and load the model before switching dictation and Companion on this host. No recording is made.");
      } else {
        if (previous) say(localize("Current folder") + " · " + previous);
        if (selected) select("Notes folder", Object.fromEntries(options.map(v => [v,v])), selected, review);
        if (window.reflexioNotes) fields.append(button("Choose folder", async () => {
          const path = await window.reflexioNotes.chooseFolder();
          if (path && visible()) void review(path);
        }));
        else {
          const path = node("input");
          path.placeholder = localize("Folder path");
          label("Another folder",path);
          fields.append(button("Check folder", () => review(path.value)));
        }
        if (previous === selected || !selected) {
          say(selected ? "Already connected." : "Choose an existing notes folder.");
          return doneListing();
        }
        say("Switch the notes folder for all sessions. Reflexio can edit notes and full workspace devices can access them. This resets automatic note settings. Other file access stays off.");
      }
      primary(topic === "notes" ? "Use this folder" : "Test and use", () => track("start"));
    }
    function doneListing() {
      cancel.hidden = true;
      primary("Done", () => dialog.close());
    }
    function failed(error) {
      if (!visible()) return;
      if (running) {
        status.textContent = localize("Setup may still be running. Check progress or cancel.");
        primary("Check progress", () => track("status"));
        return;
      }
      busy(false);
      status.textContent = localize(error.message);
      primary("Review again", () => review());
    }
    async function review(choice) {
      fields.replaceChildren();
      cancel.hidden = false;
      client = undefined;
      busy(true);
      status.textContent = localize("Checking this computer…");
      action.textContent = localize("Checking…");
      try {
        if (!allowed()) throw Error("Host commands are disabled. Check Terminal permissions.");
        plan = await request("plan", {preference:topic,choice});
        if (!visible()) return;
        if (login) {
          const key = "gog:" + login;
          const linked = Object.hasOwn(plan.previous,login);
          login = null;
          if (linked) return done("Calendar already connected.");
          if (plan.selected !== key && Object.hasOwn(plan.options,key)) return void review(key);
        }
        token = plan.token;
        status.textContent = "";
        render();
      } catch (e) { failed(e); }
    }
    async function track(method) {
      const id = ++revision, stopping = method === "cancel";
      if (method === "start" && client && !client.reportValidity()) return;
      busy(true);
      try {
        let value;
        if (method === "start" && client) {
          const file = client.files[0];
          if (file.size > 16384) throw Error("Choose the Google desktop client JSON file.");
          value = await file.text();
          client.value = "";
        }
        if (!visible() || id !== revision) return;
        if (method === "start" && !allowed()) throw Error("Host commands are disabled. Check Terminal permissions.");
        running = true;
        cancel.disabled = stopping;
        status.textContent = localize(stopping ? "Stopping…" : "Checking…");
        let state = await request(method, {value});
        while (visible() && id === revision && state.running) {
          if (!stopping) status.textContent = localize(state.stage) + (state.percent ? " · " + state.percent + "%" : "");
          await new Promise(resolve => setTimeout(resolve,500));
          if (!visible() || id !== revision) return;
          method = "status";
          state = await request(method);
        }
        if (id !== revision || !visible()) return;
        running = false;
        cancel.disabled = false;
        if (stopping && !state.ready) return dialog.close();
        if (!state.ready) throw Error(state.error || "Check setup again.");
        if (plan.download) return void review();
        if (plan.services) return done("Google access verified.", plan.services.includes("calendar") ? () => open("availability", plan.account) : null);
        done({calendar:"Calendar synced.",availability:"Calendar synced.",dictation:"Speech model loaded.",notes:"Notes folder connected.",browser:"Browser tested and selected."}[topic]);
      } catch (e) {
        if (id !== revision) return;
        cancel.disabled = false;
        if (method === "start" && [400,403,409].includes(e.status)) running = false;
        failed(e);
      }
    }
    cancel.onclick = () => running ? track("cancel") : dialog.close();
    dialog.addEventListener("close", () => { if (running) void request("cancel").catch(() => {}); }, {once:true});
    void review();
  };
};
