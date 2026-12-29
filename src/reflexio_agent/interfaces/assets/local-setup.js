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
    let token, running = false;
    const visible = () => dialog.open && dialog.contains(row);
    function enable(busy) {
      action.disabled = model.disabled = preference.disabled = busy;
    }
    function failed(error) {
      if (!visible()) return;
      running = false;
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
        action.onclick = async () => {
          enable(true);
          running = true;
          try {
            if (!allowed()) throw Error("Host commands are disabled. Check Terminal permissions.");
            let state = await request("start");
            while (visible() && state.running) {
              status.textContent = localize(state.stage) + (state.percent ? " · " + state.percent + "%" : "…");
              await new Promise(resolve => setTimeout(resolve, 500));
              if (!visible()) return;
              state = await request("status");
            }
            if (!state.ready) throw Error(state.error);
            running = false;
            if (visible()) dialog.close();
            connected();
          } catch (error) { failed(error); }
        };
        enable(false);
      } catch (error) { failed(error); }
    }
    preference.onchange = () => review();
    model.onchange = () => review(model.value);
    cancel.onclick = () => dialog.close();
    function closed() {
      if (visible()) return;
      dialog.removeEventListener("close", closed);
      if (running) void request("cancel").catch(() => {});
    }
    dialog.addEventListener("close", closed);
    void review();
  };
};
