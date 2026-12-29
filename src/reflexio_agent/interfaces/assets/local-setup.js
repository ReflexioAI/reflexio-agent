// One host review, shared by the empty chat, /setup and provider settings.
window.localAISetup = function ({el, node, localize, post, show, allowed, connected}) {
  const dialog = el("#settingReview");
  return function open(priority = "auto") {
    const row = node("section");
    row.className = "local-setup";
    const status = node("p"), summary = node("p"), scope = node("p");
    status.setAttribute("role", "status");
    const preference = node("select"), model = node("select");
    for (const [id, label] of [["auto","Use installed models first"], ["fast","Fast replies"], ["balanced","Balanced"], ["quality","Higher quality"]]) {
      preference.add(new Option(localize(label), id));
    }
    preference.value = priority;
    const field = (name, control) => {
      const label = node("label", localize(name));
      label.append(control);
      return label;
    };
    const models = field("Model", model);
    const action = node("button"), cancel = node("button", localize("Cancel"));
    action.className = "primary";
    const buttons = node("div");
    buttons.append(cancel, action);
    row.append(node("strong", localize("Set up local AI")), field("Priority", preference),
      models, summary, scope, status, buttons);
    show(row);
    let token, running = false, revision = 0;
    const visible = () => dialog.open && dialog.contains(row);
    function enable(busy) {
      action.disabled = model.disabled = preference.disabled = busy;
    }
    function failed(error) {
      if (!visible()) return;
      if (running) {
        // A lost response is not proof that the host stopped the job.
        status.textContent = localize("Setup may still be running. Check progress or cancel.");
        action.textContent = localize("Check progress");
        action.disabled = false;
        action.onclick = () => track("status");
        return;
      }
      enable(false);
      status.textContent = localize(error.message);
      action.textContent = localize("Review again");
      action.onclick = () => review();
    }
    const request = (action, values) => post("/local-setup", {action, token, ...values});
    async function review(choice) {
      enable(true);
      models.hidden = true;
      scope.textContent = summary.textContent = "";
      action.textContent = localize("Checking…");
      status.textContent = localize("Checking this computer…");
      try {
        if (!allowed()) throw Error("Host commands are disabled. Check Terminal permissions.");
        const plan = await request("plan", {preference:preference.value, choice});
        if (!visible()) return;
        token = plan.token;
        model.replaceChildren(...plan.options.map(label => new Option(label, label)));
        model.value = plan.selected;
        models.hidden = false;
        summary.textContent = localize("{ram} GiB memory · {free} GiB free disk")
          .replace("{ram}", plan.ram).replace("{free}", plan.free) + " · " +
          (plan.download ? localize("About {size} GB to download").replace("{size}", plan.download) :
            localize("Already installed"));
        scope.textContent = [
          plan.runtime && localize("Install {runtime} privately in this profile.").replace("{runtime}", plan.runtime),
          plan.download && localize("Download the model from Ollama. Downloads can remain after cancellation."),
          localize("Test with a sample, then use this server for all AI requests.") + " " + plan.endpoint,
          plan.previous && localize("Replaces {previous} as the default.").replace("{previous}", plan.previous),
          localize("Tools and the server can still use the internet."),
        ].filter(Boolean).join(" ");
        status.textContent = "";
        action.textContent = localize(plan.download ? "Install and use" : "Test and use");
        action.onclick = () => track("start");
        enable(false);
      } catch (error) { failed(error); }
    }
    async function track(method) {
      const current = ++revision;
      enable(true);
      try {
        if (method === "start" && !allowed()) throw Error("Host commands are disabled. Check Terminal permissions.");
        running = true;
        let state = await request(method);
        while (visible() && current === revision && method !== "cancel" && state.running) {
          status.textContent = localize(state.stage) + (state.percent ? " · " + state.percent + "%" : "…");
          await new Promise(resolve => setTimeout(resolve, 500));
          if (!visible() || current !== revision) return;
          method = "status";
          state = await request(method);
        }
        if (current !== revision) return;
        running = false;
        if (!state.ready && method !== "cancel") throw Error(state.error || "Review again");
        if (visible()) dialog.close();
        if (state.ready) connected();
      } catch (error) {
        if (current !== revision) return;
        if (method === "start" && [400, 403, 409].includes(error.status)) running = false;
        failed(error);
      }
    }
    preference.onchange = () => review();
    model.onchange = () => review(model.value);
    cancel.onclick = () => running ? track("cancel") : dialog.close();
    function closed() {
      if (visible()) return;
      dialog.removeEventListener("close", closed);
      if (running) void request("cancel").catch(() => {});
    }
    dialog.addEventListener("close", closed);
    void review();
  };
};
