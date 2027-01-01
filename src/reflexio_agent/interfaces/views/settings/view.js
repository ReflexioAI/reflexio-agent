/* global phoneCityAccess, bindRefresh, localize, showMessagePopup, interfaceLanguageNames, setupProfile */
window.mountSettings = function ({ select, settingCards, devicePermissions, commandSettings, refreshHost, privateDesktop, api, models, terminal, composer, desktopClient, desktopNotifications, deviceId, el, features, hostCommandsEnabled, hostOS, lineIcon, local, node, post, refreshDevices, refreshUsage, alertFailure, renderSchedules, requestAlerts, replyActions, session, shortcuts, showChat, restoreWorkspace = showChat, speechEngine, starPrompt, taskView, visibleAccountToggle }) {
    const diagnostics = el("#contextDiagnostics"), diagnosticsStatus = el("#diagnosticsStatus");
    el("#diagnosticsRow").hidden = !local;
    let diagnosticsPending;
    async function refreshDiagnostics(save = false) {
      const focused = document.activeElement === diagnostics;
      diagnostics.disabled = true;
      diagnosticsStatus.textContent = localize(save ? "Saving preference…" : "Loading…");
      try {
        const state = await post("/context-diagnostics", save ? {enabled: diagnostics.checked} : {});
        diagnostics.checked = state.enabled;
        if (state.enabled && !save) el("#diagnosticsRow").open = true;
        diagnosticsStatus.textContent = "";
        diagnostics.disabled = false;
      } catch {
        if (save) {
          diagnostics.checked = !diagnostics.checked;
          diagnostics.disabled = false;
        }
        diagnosticsStatus.textContent = localize(save ? "Couldn’t save. Try again."
          : "Couldn’t load this preference. Reopen General to retry.");
      } finally {
        diagnosticsPending = null;
        if (save && focused && document.activeElement === document.body) diagnostics.focus();
      }
    }
    diagnostics.onchange = () => { diagnosticsPending = refreshDiagnostics(true); };

    const updates = local && desktopClient && window.reflexioUpdates;
    const login = local && desktopClient && window.reflexioLogin;
    let updatesPending, loginPending;
    function desktopSwitch(bridge, preference, id, input) {
      if (!bridge) return;
      const control = el(input), status = el("#" + id + "Status");
      let sequence = 0, message = "";
      const describe = text => {
        message = text;
        status.textContent = text ? localize(text) : "";
      };
      document.addEventListener("interface-language-change", () => describe(message));
      async function refresh(save = false) {
        const request = ++sequence;
        const focused = document.activeElement === control;
        const desired = control.checked;
        control.disabled = true;
        try {
          const value = await bridge[preference](save ? desired : undefined);
          if (request !== sequence) return;
          control.checked = value === true;
          control.disabled = value === "requires-approval";
          describe(value === "requires-approval"
            ? "Allow Reflexio Agent in System Settings → General → Login Items."
            : save && value !== desired ? "Couldn’t save. Try again." : "");
        } catch {
          if (request !== sequence) return;
          if (save) {
            control.checked = !desired;
            control.disabled = false;
          }
          describe(save ? "Couldn’t save. Try again."
            : "Couldn’t load this preference. Reopen General to retry.");
        }
        if (focused && document.activeElement === document.body) control.focus();
      }
      el("#" + id + "Row").hidden = false;
      control.onchange = () => refresh(true);
      bridge.onChange(() => refresh());
      return refresh;
    }
    const refreshUpdates = desktopSwitch(updates, "automatic", "updates", "#automaticUpdates");
    const refreshLogin = desktopSwitch(login, "startAtLogin", "login", "#startAtLogin");
    if (login) window.addEventListener("focus", () => {
      if (!el("#generalPage").hidden) loginPending = refreshLogin();
    });

    const awakeMode = el("#awakeMode"), awakeStatus = el("#awakeStatus");
    const awakeAvailable = features.mac_permissions;
    el("#awakeRow").hidden = !awakeAvailable;
    let awakeReading = 0, awakeSaving = false, awakeSaved = "";
    function awakeMessage(message) {
      const value = localize(message);
      if (awakeStatus.textContent !== value) awakeStatus.textContent = value;
    }
    async function refreshAwake(save = false) {
      if (!awakeAvailable || awakeSaving) return;
      const request = ++awakeReading;
      const focused = document.activeElement === awakeMode;
      if (save) {
        awakeSaving = true;
        awakeMode.disabled = true;
        awakeMessage("Saving preference…");
      } else if (!awakeSaved) {
        awakeMode.selectedIndex = -1;
        awakeMessage("Loading…");
      }
      try {
        const state = save ? await post("/keep-awake", {mode: awakeMode.value})
          : await api("/keep-awake").then(response => {
            if (!response.ok) throw new Error();
            return response.json();
          });
        if (request !== awakeReading) return;
        awakeSaved = state.mode;
        if (awakeMode.value !== awakeSaved) awakeMode.value = awakeSaved;
        awakeMessage(state.failed ? "Sleep prevention unavailable. Retrying…"
          : state.active ? "Preventing idle sleep."
          : state.mode === "working" ? "Waiting for a chat, task or terminal job." : "");
      } catch {
        if (request !== awakeReading) return;
        awakeMode.value = awakeSaved;
        awakeMessage(save ? "Couldn’t save. Try again." : "Couldn’t load this preference. Retrying…");
      } finally {
        if (request === awakeReading) {
          awakeSaving = false;
          awakeMode.disabled = !awakeSaved;
          if (save && focused && document.activeElement === document.body && !el("#generalPage").hidden) awakeMode.focus();
        }
      }
    }
    awakeMode.onchange = () => refreshAwake(true);
    if (awakeAvailable) {
      setInterval(() => {
        if (!session.offline && !document.hidden && !el("#generalPage").hidden) void refreshAwake();
      }, 5000);
      document.addEventListener("interface-language-change", () => {
        if (!el("#generalPage").hidden) void refreshAwake();
      });
    }
    const reviewMode = el("#reviewMode");
    function labelPermissions() {
      for (const {control, title, hint, values} of settingCards.policies.values()) {
        const label = el('label[for="' + control + '"]');
        label.textContent = localize(title);
        label.nextElementSibling.textContent = localize(hint);
        if (!values) continue;
        const select = el("#" + control);
        for (const [id, text] of values) {
          const option = select.querySelector('option[value="' + id + '"]');
          if (option) option.textContent = localize(text);
          else select.add(new Option(localize(text),id));
        }
      }
    }
    labelPermissions();
    document.addEventListener("interface-language-change", labelPermissions);
    const reviewStatus = el("#reviewStatus");
    const reviewOptions = el("#reviewDiagnostics").querySelectorAll("button[data-review]");
    let reviewPending;
    function loadReview(change = {}) {
      return reviewPending ??= updateReview(change).finally(() => { reviewPending = null; });
    }
    async function updateReview(change) {
      if (!local) return;
      el("#reviewRow").hidden = false;
      const focused = document.activeElement;
      reviewMode.disabled = true;
      for (const option of reviewOptions) option.disabled = true;
      try {
        const {mode,revision} = await post("/access-rules", {group:"review", ...change,
          ...(change.mode && {revision:Number(reviewMode.dataset.revision)})});
        reviewMode.dataset.revision = revision;
        reviewMode.dataset.saved = mode;
        reviewStatus.textContent = change.mode ? localize("Permission saved.") : "";
      } catch (error) {
        if (change.mode && error.status === 409) await updateReview({});
        reviewStatus.textContent = error.message;
      } finally {
        const saved = reviewMode.dataset.saved;
        reviewMode.querySelector("option[disabled]")?.remove();
        for (const option of reviewOptions) {
          const active = saved === option.dataset.review;
          option.disabled = !saved;
          option.setAttribute("aria-pressed", String(active));
          if (active) {
            const current = new Option(option.textContent, saved);
            current.disabled = true;
            reviewMode.add(current);
          }
        }
        reviewMode.value = saved || "";
        reviewMode.disabled = !saved;
        if (change.mode && document.activeElement === document.body && !el("#generalPage").hidden) focused?.focus();
      }
    }
    reviewMode.onchange = () => loadReview({mode:reviewMode.value});
    for (const option of reviewOptions) {
      option.onclick = () => loadReview({mode:option.dataset.review});
    }
    const terminalMode = el("#terminalMode");
    let savingTerminal = false;

    function refreshTerminalSetting() {
      if (savingTerminal) return;
      const mode = terminal.current();
      terminalMode.disabled = !hostCommandsEnabled;
      for (const option of terminalMode.options) option.hidden = !terminal.available(option.value);
      terminalMode.value = mode;
      el("#terminalHint").textContent = terminal.description(mode);
    }
    document.addEventListener("owner-renewed", () => {
      hostCommandsEnabled = sessionStorage.ownerCommands === "true";
      refreshTerminalSetting();
    });
    terminalMode.onchange = async () => {
      if (savingTerminal) return;
      savingTerminal = terminalMode.disabled = true;
      let saved;
      try {
        saved = await terminal.apply(terminalMode.value, terminal.snapshot(), () => !el("#generalPage").hidden);
      } finally {
        savingTerminal = false;
        refreshTerminalSetting();
        if (!saved) el("#terminalHint").prepend(localize("Review expired. Try again.") + " ");
      }
    };
    refreshTerminalSetting();
    document.addEventListener("terminal-change", refreshTerminalSetting);
    window.addEventListener("storage", event => {
      if (event.key === "terminalMode" || event.key === "terminalRevision") refreshTerminalSetting();
    });
    document.addEventListener("interface-language-change", refreshTerminalSetting);
    let state, busy = false;
    const labels = { chatgpt: "ChatGPT subscription", openai: "OpenAI API key", anthropic: "Claude API key", ...window.additionalProviders };
    let provider = "", slot = "", adding = false, replacing = false;
    const editor = el("#accountEditor"), manageConnection = el("#manageConnection");
    const accountFeedback = el("#accountFeedback");
    function connectionStatus(id, key) {
      return state?.statuses?.[id]?.[key] || state?.connections[id] || "";
    }
    function focusAccount() {
      const target = [...editor.querySelectorAll("input, button, summary")].find(control => control.getClientRects().length);
      (target || el("#connectionNav")).focus();
    }
    const serverURL = el("#serverURL"), serverModel = el("#serverModel"), serverKey = el("#serverKey");
    const discovery = el("#modelDiscovery"), findModels = el("#findModels");
    function resetServer() {
      serverURL.value = state?.server?.endpoint || "http://127.0.0.1:11434/v1";
      serverModel.value = state?.server?.model || "";
      serverKey.value = discovery.textContent = "";
      el("#serverModels").replaceChildren();
      el("#serverRestrict").checked = state?.server?.restricted ?? true;
      el("#serverGuide").open = false;
    }
    el("#automaticServer").hidden = !settingCards.localSetup;
    el("#automaticServer").onclick = () => settingCards.localSetup();
    serverURL.oninput = () => {
      serverKey.value = serverModel.value = discovery.textContent = "";
      el("#serverModels").replaceChildren();
    };
    el("#serverGuide").ontoggle = async () => {
      if (!el("#serverGuide").open) return;
      try {
        const info = await post("/model-server", {action:"guide"});
        el("#serverResources").textContent = localize("{ram} GiB memory · {free} GiB free disk")
          .replace("{ram}", info.ram).replace("{free}", info.free);
      } catch { el("#serverResources").textContent = ""; }
    };
    findModels.onclick = async () => {
      busy = true;
      renderConnection();
      discovery.textContent = localize("Finding models…");
      try {
        const result = await post("/model-server", {action:"discover", endpoint:serverURL.value, value:serverKey.value});
        el("#serverModels").replaceChildren(...result.models.map(id => new Option(id, id)));
        discovery.textContent = localize(result.models.length ? "Select a model or enter its ID." : "No models listed. Enter a model ID or check the local setup guide.");
      } catch (err) { discovery.textContent = err.message; }
      finally { busy = false; renderConnection(); serverModel.focus(); }
    };
    el("#serverOnly").onchange = () => changeConnection("restrict");
    function chooseAccount(next, id, add = false) {
      resetServer();
      const closing = provider === next && slot === id && adding === add;
      provider = closing ? "" : next;
      slot = id;
      adding = !closing && add;
      replacing = manageConnection.open = false;
      el("#key").value = el("#accountName").value = accountFeedback.textContent = el("#feedback").textContent = "";
      const trigger = renderConnection(next, add);
      if (closing || !provider) trigger?.focus();
      else focusAccount();
    }
    const newProvider = el("#newProvider");
    const preferences = el("#preferences");
    const firstProvider = el("#setupProvider");
    function providerOptions(select, options) {
      options.sort((a, b) => a.text.localeCompare(b.text, document.documentElement.lang));
      select.replaceChildren(new Option(localize("Choose provider"), ""), ...options);
    }
    function firstProviderOptions() {
      providerOptions(firstProvider, Object.entries(labels).map(([id, label]) => new Option(localize(label), id)));
    }
    firstProviderOptions();
    document.addEventListener("interface-language-change", firstProviderOptions);
    firstProvider.onchange = () => {
      if (firstProvider.value) void openProviders(firstProvider.value);
      firstProvider.value = "";
    };
    newProvider.onchange = () => {
      if (newProvider.value) chooseAccount(newProvider.value, "");
      else chooseAccount(provider, slot, adding);
    };
    function renderConnection(focusProvider = provider, focusAdd = adding) {
      const cards = el("#accountCards");
      cards.after(editor);
      cards.replaceChildren();
      let trigger;
      const available = [];
      for (const [id, title] of Object.entries(labels)) {
        if (state?.server?.restricted && id !== "server") continue;
        const providerLabel = localize(title);
        const card = node("section", ""), header = node("header", ""), heading = node("h2", providerLabel);
        heading.id = "account-heading-" + id;
        card.setAttribute("aria-labelledby", heading.id);
        card.className = "settings-card provider-card";
        header.append(heading);
        card.append(header);
        const accounts = Object.entries(state?.accounts?.[id] || {});
        const defaultStatus = connectionStatus(id, "");
        const editable = local && state && !state.session_key && !defaultStatus.startsWith("CLI-managed") &&
          (id === "server" || !state.server?.restricted);
        if (!accounts.length) {
          if (!defaultStatus && id !== state?.provider) continue;
          if (provider === "server" && id !== provider && defaultStatus === "Keychain unavailable") continue;
          if (defaultStatus === "Keychain unavailable" && id !== state?.provider) continue;
          if (defaultStatus === "Not set up" && (id !== "chatgpt" || preferences.classList.contains("first-setup"))) {
            if (editable) available.push(new Option(providerLabel, id));
            continue;
          }
        }
        if (editable && id !== "server" && (accounts.length || defaultStatus === "Saved")) {
          const add = node("button", localize("+ Add account"));
          add.disabled = busy;
          add.setAttribute("aria-label", localize("Add {provider} account").replace("{provider}", providerLabel));
          add.setAttribute("aria-expanded", String(id === provider && adding));
          add.setAttribute("aria-controls", editor.id);
          add.onclick = () => chooseAccount(id, "", true);
          header.append(add);
          if (id === focusProvider && focusAdd) trigger = add;
        }
        const systemName = (id === "server" && state?.server?.model) || state?.remoteNames?.[id] || localize(local ? "System default" : "Host connection");
        if (!accounts.length || defaultStatus !== "Not set up") accounts.unshift(["", systemName]);
        for (const [key, name] of accounts) {
          const status = connectionStatus(id, key);
          const empty = editable && !key && status === "Not set up";
          const active = !state?.temporary_key && state?.provider === id &&
            (state?.selected_accounts?.[id] || "") === key && status === "Saved";
          const actionable = editable && status !== "Keychain unavailable";
          const row = node(actionable ? "button" : "p", empty
            ? localize(id === "chatgpt" ? "Connect ChatGPT" : "Set up API key") : name);
          // Linux and Windows keep secrets in a keyring or credential store, not a Keychain.
          const label = status === "Keychain unavailable" && hostOS !== "macOS" ? "Keyring unavailable" : status;
          if (!empty && status) row.append(node("small", localize(active ? "Active" : label)));
          if (actionable) {
            row.disabled = busy;
            row.setAttribute("aria-expanded", String(id === provider && key === slot && !adding));
            row.setAttribute("aria-controls", editor.id);
            row.onclick = () => {
              chooseAccount(id, key);
              if (empty && id === "chatgpt" && provider === id) void changeConnection("connect");
            };
            if (id === focusProvider && key === slot && !focusAdd) trigger = row;
          }
          card.append(row);
        }
        cards.append(card);
        if (id === provider) card.append(editor);
      }
      const setup = el("#newConnection");
      setup.hidden = !available.length;
      providerOptions(newProvider, available);
      newProvider.disabled = busy;
      if (available.some(option => option.value === provider)) {
        newProvider.value = provider;
        setup.append(editor);
      }
      if (available.some(option => option.value === focusProvider)) trigger = newProvider;
      const locked = local && provider !== "server" && !state?.session_key && Object.values(state?.statuses || {})
        .some(slots => Object.values(slots).includes("Keychain unavailable"));
      el("#keyringHint").hidden = !locked;
      el("#keyringHint").textContent = locked ? localize(state.provider === "server"
        ? "Unlock the system credential store and reopen this page to use other providers. A server without a key works without it."
        : {
        macOS: "Unlock your login keychain, then reopen this page. To use a key without saving it, restart the service with --session-key.",
        Linux: "Reflexio saves keys in a Secret Service keyring, such as GNOME Keyring or KWallet. Install or unlock one, then restart the service. On a computer without a keyring, restart the service with --session-key.",
      }[hostOS] || "Unlock the system credential store, then restart the service. To use a key without saving it, restart the service with --session-key.") : "";
      editor.hidden = !local || !provider || !state || state.session_key;
      const status = connectionStatus(provider, slot);
      const saved = !adding && status === "Saved";
      const active = !state?.temporary_key && state?.provider === provider && slot === (state?.selected_accounts?.[provider] || "");
      const plan = provider === "chatgpt";
      const connecting = adding || replacing || status === "Not set up";
      el("#nameField").hidden = !adding;
      const server = provider === "server";
      el("#serverPolicy").hidden = !local || !state?.server?.id || state.provider !== "server" || state.session_key;
      el("#serverOnly").disabled = busy || adding || replacing;
      if (!busy) el("#serverOnly").checked = Boolean(state?.server?.restricted);
      el("#serverFields").hidden = !server || !connecting;
      el("#serverRestrict").parentElement.hidden = Boolean(replacing && active);
      el("#keyField").hidden = plan || server || !connecting;
      const hint = {
        "minimax-plan": "Use your MiniMax Token Plan key (sk-cp).",
        "kimi-code": "Use a Kimi Code key for personal interactive work only. Automatic learning is off.",
        glm: "Use a Z.AI API key. GLM Coding Plan does not list Reflexio Agent as a supported app.",
        kimi: "Use a Moonshot API key.",
      }[provider];
      el("#providerKeyHint").hidden = !hint || !connecting;
      el("#providerKeyHint").textContent = hint ? localize(hint) : "";
      el("#applyConnection").hidden = !connecting;
      el("#applyConnection").textContent = localize(server ? "Use model" : !plan ? "Save key and use"
        : replacing ? "Sign in again and use" : setup.contains(editor) ? "Connect" : "Continue with ChatGPT");
      el("#selectConnection").textContent = localize(server ? "Use this server" : "Use this account");
      el("#selectConnection").hidden = !saved || active || replacing;
      el("#cancelConnection").hidden = !connecting;
      el("#connectionActions").hidden = !connecting && el("#selectConnection").hidden;
      manageConnection.hidden = adding || replacing || (!saved && !slot);
      el("#updateConnection").hidden = !saved;
      el("#updateConnection").textContent = localize(server ? "Edit server" : plan ? "Sign in again" : "Replace API key");
      el("#disconnect").hidden = manageConnection.hidden;
      el("#disconnect").textContent = localize(saved ? "Disconnect" : "Remove account");
      for (const control of editor.querySelectorAll("button, input")) control.disabled = busy || editor.hidden;
      el("#lockedURL").hidden = !state?.server?.restricted;
      serverURL.readOnly = Boolean(state?.server?.restricted);
      if (serverURL.readOnly) el("#serverRestrict").disabled = true;
      el("#activeConnection").textContent = state && (state.temporary_key ||
        state.connections[state.provider] === "Saved" || state.connections[state.provider]?.startsWith("CLI-managed"))
        ? [localize("Active: ") + localize(labels[state.provider]), state.temporary_key ? localize("Temporary session key") : "", el("#modelSettings").hidden ? state.model : "", state.endpoint].filter(Boolean).join(" · ") : "";
      return trigger;
    }
    async function loadSettings(initial) {
      if (!local) {
        const response = await api("/usage");
        if (!response.ok) throw Error("Could not load connections.");
        const report = await response.json();
        state = {provider: report.provider, temporary_key: report.temporary_key && report.status === "ready", remoteNames: Object.fromEntries(report.providers.map(item => [item.provider, item.account_name])), connections: Object.fromEntries(report.providers.map(item =>
          [item.provider, item.status !== "ready" ? "Unavailable" : report.temporary_key ? "Temporary session key" : "Saved"]))};
        el("#feedback").textContent = localize("Open Settings on the agent host to manage saved accounts.");
        renderConnection();
        return;
      }
      const response = await api("/settings");
      const data = await response.json();
      if (!response.ok) throw Error(data.error || "Could not load settings.");
      state = data;
      el("#modelSettings").hidden = Boolean(data.session_key || (data.provider === "server" && !data.server?.id));
      if (initial) { provider = ""; slot = ""; adding = false; }
      else if (adding) {
        adding = false; slot = state.selected_accounts?.[provider] || "";
      }
      if (state.session_key) el("#feedback").textContent = localize("Restart without --session-key to manage saved connections.");
      renderConnection();
    }
    const settingsNav = el("#settingsSidebar nav");
    const revealSettingsControl = item => item?.scrollIntoView({block: "nearest", inline: "nearest"});
    new ResizeObserver(() => {
      revealSettingsControl(settingsNav.querySelector("button:focus") ||
        settingsNav.querySelector('[aria-current="page"]'));
    }).observe(settingsNav);
    window.addEventListener("resize", () => {
      const focused = document.activeElement;
      if (focused?.closest(".settings-pane .settings-content")) revealSettingsControl(focused);
    });
    function showSettingsPage(page) {
      taskView?.hide();
      for (const panel of document.querySelectorAll("#dashboardSidebar, #dashboardPage, #sessionNotePage, #notesPage")) panel.hidden = true;
      el("#accountMenu").hidePopover();
      starPrompt.hidden = true;
      composer.discard();
      el("#settingsSidebar").hidden = false;
      el("#chat").hidden = true;
      el("#key").value = "";
      for (const item of settingsNav.querySelectorAll("button[aria-controls]")) {
        const target = el("#" + item.getAttribute("aria-controls"));
        target.hidden = target !== page;
        if (target.hidden) item.removeAttribute("aria-current");
        else {
          item.setAttribute("aria-current", "page");
          item.focus({preventScroll: true});
          revealSettingsControl(item);
        }
      }
    }
    const browserMode = el("#browserMode");
    let selectedMode = "auto";
    function showBrowserMode() {
      const automatic = selectedMode === "auto";
      const personal = selectedMode.startsWith("personal-");
      el("#browserModeHint").textContent = localize(automatic
        ? "Automatic uses connected Chrome when available. Otherwise it uses isolated Chromium. Changing browsers closes connected task tabs."
        : personal
        ? "Uses normal networking and website permissions. Changing browsers closes connected task tabs."
        : "Uses restricted networking. Cookies stay in this chat and browser.");
      el("#personalBrowserHint").hidden = !personal;
      const unsaved = el("#chromeToken").value || el("#chromeProfile").value !== chromeProfile;
      const installed = el("#browserInstall").hidden;
      browserMode.closest("section").hidden = !installed;
      el("#chromeHeading").closest("section").hidden = !chromePaired && (!installed || (!automatic && !unsaved));
      el("#chromeTest").hidden = el("#chromeChange").hidden = !installed;
      el("#sitePermissionsCard").hidden = !local;
    }
    browserMode.onchange = async () => {
      browserMode.disabled = true;
      const status = el("#browserModeStatus");
      status.textContent = localize("Saving…");
      try {
        const {mode} = await post("/chrome", {action: "select", mode: browserMode.value});
        selectedMode = mode;
        showBrowserMode();
        status.textContent = localize("Saved");
        el("#chromeStatus").textContent = "";
      } catch (error) {
        browserMode.value = selectedMode;
        status.textContent = error.message;
      } finally { browserMode.disabled = false; }
    };
    async function chromeSetting(action) {
      const token = el("#chromeToken").value;
      el("#chromeToken").value = "";
      const buttons = el("#chromeHeading").closest("section").querySelectorAll("button");
      try {
        buttons.forEach(button => { button.disabled = true; });
        if (action === "connect" || action === "test") el("#chromeStatus").textContent = localize("Checking Chrome…");
        const result = await post("/chrome", {action, token, profile: el("#chromeProfile").value.trim()});
        browserMode.value = selectedMode = result.mode || "auto";
        el("#nativeBrowserHint").hidden = !features.computer_use;
        el("#browserInstall").hidden = !result.install;
        el("#browserInstall").textContent = result.install ? localize(result.install) : "";
        browserMode.disabled = Boolean(result.install);
        chromePaired = Boolean(result.paired);
        chromeProfile = el("#chromeProfile").value = result.profile || "";
        el("#chromeSummary").textContent = [
          // An empty hint can mean a missing or locked keychain entry; Test connection checks it.
          result.token_hint ? localize("Token ending in ••••") + result.token_hint : localize("Token hint unavailable"),
          localize("Profile: ") + (result.profile || localize("Automatic"))
        ].join(" · ");
        if (action === "status" && (chromePaired || selectedMode !== "auto")) el("#browserAdvanced").open = true;
        showChromeSetup(!chromePaired);
        showBrowserMode();
        el("#chromeStatus").textContent = action === "connect" || action === "test"
          ? localize("Chrome connection verified.") : result.install || result.paired || selectedMode !== "auto" ? "" : localize("Using the isolated browser.");
      } catch (err) { el("#chromeStatus").textContent = err.message; }
      finally { buttons.forEach(button => { button.disabled = false; }); chromeAction(); }
    }
    // A paired host shows a summary. Setup stays available for replacing the
    // token or switching profiles; a blank token keeps the saved one.
    let chromePaired = false, chromeProfile = "";
    function chromeAction() {
      const changed = el("#chromeToken").value.trim() || (chromePaired && el("#chromeProfile").value.trim() !== chromeProfile);
      el("#chromeConnect").hidden = !changed;
    }
    el("#chromeToken").oninput = el("#chromeProfile").oninput = chromeAction;
    function showChromeSetup(open) {
      chromeAction();
      el("#chromePaired").hidden = !chromePaired || open;
      el("#chromeSetup").hidden = !open;
      el("#chromeCancel").hidden = !(open && chromePaired);
      el("#chromeConnect").textContent = chromePaired ? localize("Save changes") : localize("Connect Chrome");
      el("#chromeToken").placeholder = chromePaired ? localize("Leave blank to keep the saved token") : "";
    }
    el("#chromeChange").onclick = () => {
      showChromeSetup(true);
      el("#chromeManage").open = false;
      el("#chromeProfileOptions").open = true;
      el("#chromeToken").focus();
    };
    el("#chromeCancel").onclick = () => {
      el("#chromeToken").value = "";
      el("#chromeProfile").value = chromeProfile;
      showChromeSetup(false);
      el("#chromeManage summary").focus();
    };
    el("#browserNav").hidden = !local;
    const macAll = el("#macAll"), macPreview = el("#macPreview");
    const clearMacSessions = el("#clearMacSessions");
    const away = {mac_voice_locked: el("#macVoiceLocked"), mac_background: el("#macBackground")};
    for (const [key, control] of Object.entries(away)) {
      control.onchange = () => showAccessRules("apps", {[key]: control.checked});
    }
    macAll.onchange = () => showAccessRules("apps", {mac_all: macAll.checked});
    macPreview.onchange = () => showAccessRules("apps", {mac_preview: macPreview.checked});
    clearMacSessions.onclick = () => showAccessRules("apps", {clear_sessions: true});

    function disableMacSettings(disabled) {
      macAll.disabled = macPreview.disabled = clearMacSessions.disabled = disabled;
      for (const control of Object.values(away)) control.disabled = disabled;
    }
    async function showAccessRules(group, change = {}) {
      const site = group === "sites";
      const list = el(site ? "#sitePermissions" : "#appPermissions");
      const status = el(site ? "#sitePermissionsStatus" : change.decision ? "#appPermissionsStatus" : "#macAccessStatus");
      const card = list.closest("section");
      if (card.inert) return false;
      card.inert = true;
      if (!site) disableMacSettings(true);
      try {
        const result = await post("/access-rules", {group, ...change});
        const changed = Object.keys(away).find(key => key in change);
        if (changed) {
          away[changed].checked = result[changed] === true;
          disableMacSettings(false);
          status.textContent = localize("Permission saved.");
          return true;
        }
        const {rules, apps, rememberable = apps, browser_default, mac_all, mac_preview, has_sessions} = result;
        if (site) {
          const choice = el("#browserDefault");
          choice.value = choice.dataset.saved = browser_default;
          choice.disabled = false;
        }
        list.replaceChildren();
        if (!site) {
          macAll.checked = mac_all;
          for (const [key, control] of Object.entries(away)) control.checked = result[key] === true;
          macPreview.checked = mac_preview;
          el("#sessionApprovals").hidden = !has_sessions;
          renderAppRules(list, apps, rules, rememberable);
          disableMacSettings(false);
          el("#appPermissionsStatus").textContent = el("#macAccessStatus").textContent = "";
          if (change.clear_sessions) status.textContent = localize("Access reset.");
          else if (Object.keys(change).length) status.textContent = localize("Permission saved.");
          return true;
        }
        for (const target of Object.keys(rules).sort()) {
          const row = node("label", "");
          row.className = "settings-choice";
          const choice = node("select", "");
          const options = [["ask", localize("Ask")], ["allow", localize("Always allow")], ["block", localize("Block")]];
          if (site) options.push(["default", "Use default"]);
          for (const [value, label] of options) {
            const option = node("option", label);
            option.value = value;
            choice.append(option);
          }
          choice.value = rules[target] || "ask";
          choice.setAttribute("aria-label", target + " permission");
          choice.onchange = async () => {
            const decision = choice.value;
            choice.value = rules[target] || "ask";
            await showAccessRules(group, {target, decision});
            list.querySelector(`[aria-label="${CSS.escape(target + " permission")}"]`)?.focus();
          };
          row.append(node("span", target), choice);
          list.append(row);
        }
        status.textContent = change.decision || change.browser_default ? localize("Permission saved.") : "";
        return true;
      } catch (error) {
        if (!site && Object.keys(change).length) disableMacSettings(false);
        if ("mac_all" in change) macAll.checked = !change.mac_all;
        if ("mac_preview" in change) macPreview.checked = !change.mac_preview;
        for (const [key, control] of Object.entries(away)) if (key in change) control.checked = !change[key];
        status.textContent = error.message;
        return false;
      } finally {
        card.inert = false;
      }
    }
    const appMeaning = {ask: "Asks before opening", allow: "Opens without asking", block: "Never opens"};
    function renderAppRules(list, apps, rules, rememberable) {
      const search = el("#appSearch");
      const filter = () => {
        const query = search.value.trim().toLocaleLowerCase();
        for (const row of list.children) {
          const name = row.dataset.app;
          row.hidden = query ? !name.toLocaleLowerCase().includes(query) : !Object.hasOwn(rules, name);
        }
        el("#appNoResults").hidden = !query || !!list.querySelector(".app-rule:not([hidden])");
      };
      search.oninput = filter;
      for (const target of apps) {
        const value = Object.hasOwn(rules, target) ? rules[target] : "ask";
        const row = node("div", "");
        row.className = "access-rule app-rule";
        row.dataset.app = target;
        const text = node("div", "");
        const meaning = macAll.checked && value !== "block" ? "Allowed in all sessions" : appMeaning[value];
        text.append(node("span", target), node("small", localize(meaning)));
        const choices = node("div", "");
        choices.className = "segmented";
        choices.setAttribute("role", "radiogroup");
        choices.setAttribute("aria-label", target + " permission");
        for (const [decision, label] of [["ask", macAll.checked ? "Default" : "Ask"], ["allow", "Allow"], ["block", "Block"]]) {
          if (decision === "allow" && (!rememberable.includes(target) || (macAll.checked && value !== "allow"))) continue;
          const option = node("label", "");
          const input = node("input", "");
          input.type = "radio";
          input.name = "app-" + target;
          input.value = decision;
          input.checked = decision === value;
          input.onchange = async () => {
            const name = CSS.escape("app-" + target);
            // A failed save keeps the host's rule, so show that rule again instead of the new choice.
            if (!await showAccessRules("apps", {target, decision})) {
              list.querySelector(`[name="${name}"][value="${value}"]`).checked = true;
            }
            list.querySelector(`[name="${name}"]:checked`)?.focus();
          };
          option.append(input, node("span", localize(label)));
          choices.append(option);
        }
        row.append(text, choices);
        list.append(row);
      }
      filter();
      const changed = apps.filter(target => (rules[target] || "ask") !== "ask");
      const reset = el("#resetAppAccess");
      reset.hidden = !changed.length;
      reset.onclick = async () => {
        const card = list.closest("section");
        const failed = [];
        let reason = "";
        card.inert = true;
        disableMacSettings(true);
        try {
          for (const target of changed) {
            try {
              await post("/access-rules", {group: "apps", target, decision: "ask"});
            } catch (error) {
              failed.push(target);
              reason = error.message;
            }
          }
        } finally {
          card.inert = false;
        }
        // Each app's rule saves on its own, so show what the host kept even when some resets failed.
        const loaded = await showAccessRules("apps");
        if (failed.length) {
          el("#appPermissionsStatus").textContent =
            localize("Could not reset access for {apps}.").replace("{apps}", failed.join(", ")) + " " + reason;
        } else if (loaded) {
          el("#appPermissionsStatus").textContent = localize("Access reset.");
        }
        list.querySelector("input:checked")?.focus();
      };
    }
    el("#sitePermissionsCard").hidden = !local;
    el("#browserDefault").onchange = async event => {
      const choice = event.target, decision = choice.value;
      choice.value = choice.dataset.saved;
      await showAccessRules("sites", {browser_default: decision});
      choice.focus();
    };
    function siteAction() {
      const empty = !el("#siteOrigin").value.trim();
      el("#siteDecision").hidden = empty;
      el("#addSiteRule button").hidden = empty;
    }
    el("#siteOrigin").oninput = siteAction;
    siteAction();
    el("#addSiteRule").onsubmit = async event => {
      event.preventDefault();
      const field = el("#siteOrigin");
      if (await showAccessRules("sites", {target: field.value, decision: el("#siteDecision").value})) {
        field.value = "";
        siteAction();
        el("#siteDecision").value = "ask";
        field.focus();
      }
    };
    const {sources:personalLabels, providers:sourceLabels} = settingCards;
    const profileCityRow = el("#profileCityRow");
    const phoneCity = el("#phoneCityGroup");
    function showPhoneLocation() {
      if (!document.documentElement.hasAttribute("data-phone-alerts")) return;
      el("#personalNav").hidden = phoneCity.hidden = false;
      const {mode, status, saved} = phoneCityAccess();
      const labels = {inUse:"While using the app", always:"Always", prompt:"Ask next time", denied:"Denied", restricted:"Restricted"};
      const secure = location.protocol === "https:";
      el("#phoneCityState").textContent = secure ? "iOS · " + localize(labels[status] || "Unavailable") : localize("Requires a secure connection");
      el("#phoneCitySettings").hidden = !labels[status] || status === "restricted";
      el("#phoneCityMode").value = mode;
      el("#forgetPhoneCity").hidden = !saved;
    }
    function setCityMode(choice) {
      document.documentElement.dataset.cityChoice = choice;
      showPhoneLocation();
    }
    el("#phoneCityMode").onchange = event => setCityMode(event.target.value);
    el("#forgetPhoneCity").onclick = () => setCityMode("auto");
    document.addEventListener("reflexio-location", showPhoneLocation);
    function renderPersonal({rules, sources, folder, gmail = {}, remembered = []}) {
      el("#personalFolder").textContent = folder;
      const list = el("#personalPermissions");
      const expanded = new Set([...list.querySelectorAll("details[open]")].map(panel => panel.id));
      list.replaceChildren();
      if (Object.keys(gmail).length) {
        const card = node("section", "");
        card.className = "settings-card settings-group";
        const heading = node("h2", localize("Gmail read access"));
        heading.className = "settings-group-heading";
        card.setAttribute("aria-label", heading.textContent);
        card.append(heading);
        for (const [account, all] of Object.entries(gmail)) {
          const row = node("div", "");
          row.className = "settings-row settings-action-row";
          const label = node("div", "");
          const hint = node("p", localize(all ? "All sessions" : "Selected sessions"));
          hint.className = "settings-hint";
          label.append(node("strong", account), hint);
          const revoke = node("button", localize("Revoke access"));
          revoke.setAttribute("aria-label", revoke.textContent + " · " + account);
          revoke.onclick = () => void personalRules({revoke_gmail: account}, "personalStatus");
          row.append(label, revoke);
          card.append(row);
        }
        list.append(card);
      }
      const group = node("section", "");
      group.className = "settings-card settings-group";
      const heading = node("h2", localize(phoneCity.hidden ? "Access from local chats" : "On your computer"));
      heading.className = "settings-group-heading";
      group.append(heading);
      for (const [source, {options, provider, operations}] of Object.entries(sources)) {
        const row = node("div", "");
        row.className = "personal-row";
        const title = localize(personalLabels[source]);
        function choice(parent, label, id, values, selected, change) {
          const line = node("div", "");
          line.className = "personal-choice";
          const input = node("select", "");
          input.id = id;
          input.setAttribute("aria-describedby", "personalHint");
          for (const [value, text] of values) input.add(new Option(localize(text), value));
          input.value = selected;
          input.onchange = () => {
            const request = change(input.value);
            input.value = selected;
            void personalRules(request, id);
          };
          if (parent === details) input.setAttribute("aria-label", title + " · " + label);
          const name = node("label", label);
          name.htmlFor = id;
          line.append(name, input);
          parent.append(line);
        }
        const details = node("details", "");
        details.id = "options-" + source;
        details.open = expanded.has(details.id);
        const summary = localize(operations.length ? sourceLabels[provider] : "Unavailable");
        if (local && (options.length > 1 || !operations.length)) {
          const values = options.map(key => [key, sourceLabels[key]]);
          if (!operations.length) values.unshift([provider, "Unavailable"]);
          choice(details, localize("Source"), "source-" + source, values, provider, value => ({source, provider: value}));
        }
        if (local && provider === "files") {
          const path = node("p", folder + "/" + source);
          path.className = "settings-hint";
          path.translate = false;
          details.append(path);
        }
        if (!operations.includes("read")) row.append(node("strong", title));
        for (const op of operations) {
          const target = op + ":" + source;
          const values = settingCards.personalChoices(source,provider,op);
          choice(op === "read" ? row : details, op === "read" ? title : localize("Changes"),
            op + "-" + source, values, rules[target],
            decision => ({target, decision, provider, previous:rules[target]}));
        }
        const optionsRow = node("div", "");
        optionsRow.className = "personal-options";
        if (details.childElementCount) {
          details.prepend(node("summary", summary));
          optionsRow.append(details);
        } else optionsRow.append(node("span", summary));
        const target = "read:" + source;
        if (remembered.includes(target)) {
          const forget = node("button", localize("Forget permission"));
          forget.type = "button";
          forget.className = "text-button";
          forget.onclick = () => void personalRules({target, provider, previous:"auto", decision:"auto"}, "read-" + source);
          optionsRow.append(forget);
        }
        row.append(optionsRow);
        group.append(row);
      }
      list.append(group);
      if (local) {
        list.append(profileCityRow);
        profileCityRow.hidden = false;
      }
    }
    async function personalRules(change = {}, id) {
      const list = el("#personalPermissions"), status = el("#personalStatus");
      if (list.inert) return;
      list.inert = true;
      status.textContent = localize("Loading…");
      try {
        renderPersonal(local && !change.target ? await post("/access-rules", {group: "personal", ...change}) :
          await post("/personal-settings", change));
        status.textContent = id ? localize("Permission saved.") : "";
      } catch (error) {
        status.textContent = error.message;
        if (!id) list.replaceChildren();
      } finally {
        list.inert = false;
        if (id && document.activeElement === document.body) document.getElementById(id)?.focus();
      }
    }
    el("#personalNav").hidden = !features.personal_access && !(window.resumeOwner && features.task_host);
    el("#personalFolder").closest("section").hidden = !local;
    document.addEventListener("owner-renewed", () => {
      el("#personalNav").hidden = !features.task_host && phoneCity.hidden;
      if (el("#personalNav").hidden && !el("#personalPage").hidden) el("#devicesNav").click();
    });
    el("#personalPage .personal-shortcuts").hidden = hostOS !== "macOS";
    showPhoneLocation();
    el("#personalNav").onclick = () => {
      showSettingsPage(el("#personalPage"));
      showPhoneLocation();
      document.dispatchEvent(new Event("reflexio-check-location"));
      if (features.personal_access || (window.resumeOwner && features.task_host)) void personalRules();
    };
    el("#computerUseNav").hidden = !features.computer_use;
    el("#computerUseNav").onclick = () => {
      showSettingsPage(el("#computerUsePage"));
      void showAccessRules("apps");
    };
    async function openBrowser(pair = false) {
      showSettingsPage(el("#browserPage"));
      if (local) void showAccessRules("sites");
      await chromeSetting("status");
      if (!pair || el("#browserPage").hidden) return;
      el("#browserAdvanced").open = true;
      el("#chromeSetup details").open = true;
      // A reviewed switch to Automatic may be needed before Chrome can be used.
      if (selectedMode !== "auto" && !browserMode.disabled) {
        el("#browserModeStatus").textContent = localize("Choose Automatic to use signed-in Chrome.");
        browserMode.focus();
      } else {
        el("#chromeHeading").closest("section").hidden
          ? el("#browserAdvanced summary").focus()
          : el(chromePaired ? "#chromeTest" : "#chromeSetup summary").focus();
      }
    }
    el("#browserNav").onclick = () => openBrowser();
    const macPermissionsPage = el("#macPermissionsPage");
    const permissions = devicePermissions.panel({
      list: el("#macPermissionList"), status: el("#macPermissionsStatus"),
      refresh: el("#refreshMacPermissions"), visible: () => !macPermissionsPage.hidden,
      manage: kind => el(kind === "notifications" ? "#alertsNav" : "#voiceNav").click(),
    });
    el("#macPermissionsNav").hidden = !local || !["macOS", "Linux"].includes(hostOS);
    el("#macPermissionsNav").onclick = () => {
      showSettingsPage(macPermissionsPage);
      permissions.open();
    };
    function refreshVisibleOwner() {
      if (local && ownerMode && !devicesPage.hidden) void refreshOwner();
    }
    window.addEventListener("focus", refreshVisibleOwner);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) refreshVisibleOwner();
    });
    const devicesPage = el("#devicesPage"), devicesStatus = el("#devicesStatus"), deviceList = el("#deviceList");
    function accessSummary() {
      return localize(features.task_host
        ? "Allows reading, editing and deleting notes and tasks, and delegating work."
        : "Allows reading, editing and deleting notes.");
    }
    const pairedHint = "Match this code in Settings → Devices on the server. Check again after approval.";
    const shareNetwork = el("#shareNetwork"), networkStatus = el("#networkStatus");
    const refreshError = el("#deviceRefreshError");
    const deviceHint = el("#deviceListHint"), passkeyLink = el("#passkeyLink");
    function copyAddress(url, status) {
      const copy = node("button", "");
      copy.title = localize("Copy server address");
      copy.setAttribute("aria-label", copy.title);
      copy.append(lineIcon("M9 9h12v12H9zM5 15H3V3h12v2"));
      copy.onclick = async () => {
        try {
          await navigator.clipboard.writeText(url);
          const copied = localize("Copied");
          status.textContent = copied;
          setTimeout(() => { if (status.textContent === copied) status.textContent = ""; }, 2000);
        } catch { void showMessagePopup(url); }
      };
      return copy;
    }
    function lastSeen(time) {
      const date = new Date(time * 1000);
      const lang = document.documentElement.lang;
      const minutes = Math.max(0, Math.floor((Date.now() - date) / 60000));
      const relative = new Intl.RelativeTimeFormat(lang, {numeric: "auto", style: "short"});
      const short = !minutes ? relative.format(0, "second")
        : minutes < 60 ? relative.format(-minutes, "minute")
        : minutes < 1440 ? relative.format(-Math.floor(minutes / 60), "hour")
        : date.toLocaleDateString(lang, {dateStyle: "medium"});
      const stamp = node("time", localize("Last seen {time}").replace("{time}", short));
      stamp.dateTime = date.toISOString();
      stamp.title = date.toLocaleString(lang);
      return stamp;
    }
    passkeyLink.prepend(lineIcon("M7 10V7a5 5 0 0 1 10 0v3M5 10h14v11H5zM12 14v3"));
    let ownerMode = false;
    let renderedOwner = "", ownerRevision = 0;
    let translateSetup;
    const disconnecting = new Set();
    function renderOwner(state) {
      refreshError.hidden = true;
      ownerMode = true;
      el("#externalService").hidden = el("#networkSharing").hidden = true;
      el("#deviceList").hidden = true;
      const list = el("#ownerDevices");
      deviceHint.hidden = !!state.registered;
      deviceHint.textContent = state.registered ? "" : localize(state.unavailable
        ? "Remote access unavailable. Check the relay configuration and restart Reflexio."
        : "Create a passkey to connect from your other devices.");
      passkeyLink.hidden = !state.registered;
      // A presence update should not replace a focused control or close its disclosure.
      const snapshot = JSON.stringify([state, state.registered && document.documentElement.lang],
        (key, value) => key === "seen" ? undefined : value);
      if (snapshot === renderedOwner) {
        list.querySelectorAll("time").forEach((stamp, i) => stamp.replaceWith(lastSeen(state.devices[i].seen)));
        return translateSetup?.();
      }
      if (state.registered) {
        const url = state.origin + "/owner";
        passkeyLink.querySelector("p").textContent = url;
        passkeyLink.querySelector("button")?.remove();
        passkeyLink.append(copyAddress(url, el("#passkeyCopyStatus")));
      }
      translateSetup = null;
      renderedOwner = snapshot;
      if (!state.registered || !state.devices.some(device => device.id === devicesStatus.dataset.failedDevice)) {
        devicesStatus.textContent = "";
        delete devicesStatus.dataset.failedDevice;
      } else devicesStatus.textContent = localize("Could not update devices. Try again.");
      const expanded = new Set(Array.from(list.querySelectorAll("details[open]"), menu => menu.dataset.device));
      list.replaceChildren();
      const action = (name, detail, label, perform, device) => {
        const id = device?.id;
        const row = node("div","");
        row.className = "settings-row";
        const info = node("div","");
        const hint = node("p",detail);
        hint.className = "settings-hint";
        info.append(node("strong",name),hint);
        const button = node("button",localize(label));
        button.disabled = disconnecting.has(id);
        if (button.disabled) button.setAttribute("aria-busy","true");
        button.onclick = async () => {
          if (id) disconnecting.add(id);
          button.disabled = true;
          button.setAttribute("aria-busy","true");
          devicesStatus.textContent = "";
          delete devicesStatus.dataset.failedDevice;
          const current = () => id ? Array.from(list.querySelectorAll("details"))
            .find(menu => menu.dataset.device === id)?.querySelector(":scope > button") : button;
          try { await perform(button); }
          catch {
            if (current()?.isConnected) {
              if (id) devicesStatus.dataset.failedDevice = id;
              devicesStatus.textContent = localize("Could not update devices. Try again.");
            }
          }
          finally {
            disconnecting.delete(id);
            const active = current();
            if (active) {
              active.disabled = false;
              active.removeAttribute("aria-busy");
              active.textContent = localize(label);
            }
          }
        };
        if (device) {
          row.classList.add("owner-device");
          info.insertBefore(node("code", device.label), hint);
          hint.append(lastSeen(device.seen));
          const menu = node("details");
          menu.className = "settings-disclosure";
          menu.dataset.device = id;
          menu.open = expanded.has(id);
          const summary = node("summary");
          summary.title = localize("Manage connection");
          summary.setAttribute("aria-label", [summary.title, name, device.label].join(" · "));
          summary.append(lineIcon("M5 12h.01M12 12h.01M19 12h.01"));
          menu.append(summary);
          const permissions = node("div");
          permissions.className = "device-permissions";
          permissions.setAttribute("role", "group");
          permissions.setAttribute("aria-label", name + " · " + device.label);
          if (state.desktop) {
            permissions.append(privateDesktop.grantSwitch(state, device, devicesStatus, refreshOwner));
            if (device.desktop) permissions.append(privateDesktop.signInGrant(state, device, devicesStatus, refreshOwner));
          }
          if (hostCommandsEnabled && local) {
            const box = node("div", "");
            box.className = "device-terminal";
            const grant = node("button", localize(device.commands ? "Revoke terminal approvals" : "Allow terminal approvals"));
            grant.onclick = async () => {
              grant.disabled = true;
              try {
                await post("/owner/commands", {id, enabled: !device.commands});
                await refreshOwner();
              } catch {
                devicesStatus.textContent = localize("Could not update devices. Try again.");
                grant.disabled = false;
              }
            };
            box.append(node("p", localize("This device can approve its own commands or use AI review. Commands run with your full user access on this computer.")), grant);
            permissions.append(box);
          }
          menu.append(button);
          const icon = ["iPhone", "iPad", "Android"].includes(name)
            ? lineIcon("M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2M12 18h.01")
            : el("#agentRow > svg").cloneNode(true);
          row.append(icon, info, menu);
          if (permissions.childElementCount) row.append(permissions);
        } else {
          row.append(info,button);
          translateSetup = () => {
            info.firstChild.textContent = localize("Personal server");
            button.textContent = localize(button.hasAttribute("aria-busy") ? "Creating passkey…" : label);
            const fallback = devicesStatus.querySelector("button");
            if (fallback) fallback.textContent = localize("Use browser");
            const message = devicesStatus.querySelector("span");
            if (message?.dataset.message) message.textContent = localize(message.dataset.message);
          };
        }
        list.append(row);
      };
      if (!state.unavailable && !state.registered) action(localize("Personal server"),state.origin,"Create passkey",async button => {
        if (window.reflexioCreatePasskey && state.origin === "https://relay.reflexio.ai:9443") {
          button.textContent = localize("Creating passkey…");
          try {
            const options = await post("/owner/native",{});
            const response = await window.reflexioCreatePasskey(options.publicKey);
            if (!response) throw Error();
            const registered = await post("/owner/native",{challenge:options.publicKey.challenge,response});
            ownerRevision++;
            renderOwner(registered);
          } catch {
            if (!button.isConnected) return;
            const message = node("span",localize("Passkey setup didn’t finish."));
            message.dataset.message = "Passkey setup didn’t finish.";
            const fallback = node("button",localize("Use browser"));
            fallback.onclick = async () => {
              if (button.disabled || fallback.disabled) return;
              button.disabled = fallback.disabled = true;
              try {
                await browserSetup();
                message.dataset.message = "";
                message.textContent = "";
              }
              catch {
                message.dataset.message = "Could not update devices. Try again.";
                message.textContent = localize(message.dataset.message);
              }
              finally { button.disabled = fallback.disabled = false; }
            };
            devicesStatus.replaceChildren(message," ",fallback);
          }
          return;
        }
        await browserSetup();
      });
      async function browserSetup() {
        if (desktopClient) {
          if (state.origin !== "https://relay.reflexio.ai:9443") {
            devicesStatus.textContent = localize("Open the local chat link in your browser to create a passkey for this custom server.");
            return;
          }
          window.open((await post("/owner/setup",{})).url, "_blank", "noopener");
          return;
        }
        const tab = window.open("about:blank","_blank");
        if (!tab) throw Error();
        tab.opener = null;
        try { tab.location.replace((await post("/owner/setup",{})).url); }
        catch (error) { tab.close(); throw error; }
      }
      if (state.registered && state.desktop && state.devices.length) {
        const needs = state.desktop === "accessibility" || state.desktop === "capture";
        const status = node("div");
        status.className = "settings-row";
        const text = node("div");
        const hint = node("p", localize(state.desktop === "capture" ? "Allow Screen Recording in Permissions on the Mac."
          : state.desktop === "accessibility" ? "Allow Accessibility in Permissions on the Mac."
          : state.desktop === "locked" ? "Unlock this Mac to use remote desktop."
          : privateDesktop.scope));
        hint.className = "settings-hint";
        hint.id = "desktopScope";
        text.append(node("h2",localize("Permissions")),hint);
        status.append(text);
        if (needs) {
          const button = node("button", localize("Open settings"));
          const guidance = hint.textContent;
          button.setAttribute("aria-describedby", hint.id);
          button.onclick = async () => {
            button.disabled = true;
            devicesStatus.textContent = "";
            try {
              const result = await post("/mac-permissions", {action:"open", kind:state.desktop});
              if (button.isConnected && result.opened) {
                const app = result.app || localize("the app that started Reflexio");
                hint.textContent = guidance + " " + localize("Opened System Settings. Allow {app} there, then return here.").replace("{app}", () => app);
              }
            } catch {
              devicesStatus.textContent = localize("Could not reach macOS settings.");
            } finally { button.disabled = false; }
          };
          status.append(button);
        }
        list.append(status);
      }
      for (const device of state.devices || []) {
        action(device.name, "", "Disconnect", async () => {
          await post("/owner/remove",{id:device.id});
          await refreshOwner();
        }, device);
      }
      list.hidden = !list.childElementCount;
    }
    let sharingBusy = false, refreshOwnerAfterRead = false;
    function refreshOwner() {
      if (sharingBusy) refreshOwnerAfterRead = true;
      else return loadSharing();
    }
    let lastQR = "";
    async function loadSharing(action, code) {
      if (!local || sharingBusy) return;
      sharingBusy = true;
      shareNetwork.disabled = el("#rotateCode").disabled = true;
      const revision = ownerRevision;
      try {
        const response = action ? null : await api("/sharing");
        if (response && !response.ok) throw Error();
        const state = response ? await response.json() : await post("/sharing", {action, code});
        if (revision !== ownerRevision) return;
        if (state.owner) return renderOwner(state.owner);
        if (ownerMode) throw Error();
        el("#networkSharing").hidden = !state.managed;
        el("#externalService").hidden = state.managed !== false;
        if (!state.managed) return;
        shareNetwork.checked = state.enabled;
        el("#shareDetails").hidden = !state.links.length;
        el("#shareCode").textContent = state.code.replace(/^(...)(...)/, "$1 $2");
        networkStatus.textContent = state.enabled && !state.links.length ? localize("Connect to a private network and turn sharing off and on again.") : "";
        const identity = JSON.stringify(state.links);
        if (!action && identity === lastQR) return;
        lastQR = identity;
        el("#shareLinks").replaceChildren(...state.links.map(({url, qr, match}) => {
          const row = node("div", "");
          row.className = "settings-row";
          const image = node("img", "");
          image.alt = localize("Server address");
          image.src = qr;
          const address = node("div", "");
          address.append(node("h2", localize("Server address")), node("span", url),
            node("p", localize("QR confirmation") + " · " + match.slice(0, 3) + " " + match.slice(3)));
          row.append(image, address, copyAddress(url, networkStatus));
          return row;
        }));
        if (action) await refreshDevices();
      } catch {
        if (ownerMode && revision === ownerRevision) presenceError();
        if (action) {
          if (action === "disable" || action === "enable") shareNetwork.checked = action === "disable";
          networkStatus.textContent = localize("Could not update sharing. Check your network and try again.");
        }
      } finally {
        sharingBusy = shareNetwork.disabled = el("#rotateCode").disabled = false;
        if (refreshOwnerAfterRead) {
          refreshOwnerAfterRead = false;
          void loadSharing();
        }
      }
    }
    shareNetwork.onchange = () => loadSharing(shareNetwork.checked ? "enable" : "disable");
    el("#rotateCode").onclick = () => loadSharing("rotate");
    async function changeAccess(device, button, scope = "workspace") {
      const computer = scope === "computer", browser = scope === "browser";
      const enabled = !device[scope];
      button.disabled = true;
      try {
        if (enabled) {
          const warning = device.scheme === "http" ? localize("This HTTP connection is unencrypted. Use HTTPS for privacy.") : "";
          const message = [localize("Match this code on the other device."), device.code,
            scope === "alerts" ? localize("This device can change desktop alerts and schedules, configure assistance and see previews from tasks, calendars and authorized Gmail accounts.") :
            browser ? localize("This device can view and interact with approved task tabs in signed-in browsers during a handoff.") :
            computer ? localize("This device can control Mac apps and share their contents with your AI provider. Existing app permissions apply.") : accessSummary(),
            localize("Access ends when revoked or when the server restarts."), warning];
          if (!await showMessagePopup(message.filter(Boolean).join("\n\n"), localize("Grant access"))) return;
        }
        await post(computer ? "/device-computer" : "/device-access", {code: device.code, enabled, ...(scope === "alerts" ? {alerts:true} : browser ? {browser:true} : {})});
        await refreshDevices();
      } catch {
        devicesStatus.textContent = localize("Could not change access. Refresh Devices and try again.");
      } finally { button.disabled = false; }
    }
    function renderDevices(devices) {
      deviceHint.hidden = !devices.some(device => device.code);
      const rows = devices.map(device => {
        const row = node("li", "");
        const title = node("div", "");
        title.className = "device-title";
        title.append(node("strong", [localize(device.client), device.platform].filter(Boolean).join(" · ")),
          node("span", localize(device.active ? "Active recently" : "Inactive")));
        const details = node("p", "");
        details.className = "settings-hint";
        details.textContent = localize(device.current ? "This device" : device.local ? "On this computer" : "Paired device");
        details.append(" · ", lastSeen(device.last_seen));
        row.append(title, details);
        if (device.code) {
          const role = localize(device.workspace ? "Full workspace access" : "Paired access");
          const line = node("div", "");
          line.className = "device-access";
          const label = node("span", [device.code, device.scheme.toUpperCase(), role].join(" · "));
          const button = node("button", localize(device.workspace ? "Revoke access" : "Grant access"));
          button.onclick = () => changeAccess(device, button);
          line.append(label, button);
          if (device.workspace && device.scheme === "https") {
            const browser = node("button", localize(device.browser ? "Revoke browser control" : "Allow browser control"));
            browser.onclick = () => changeAccess(device, browser, "browser");
            line.append(browser);
            if (features.alert_host) {
              const alerts = node("button", localize(device.alerts ? "Revoke notification access" : "Allow notifications and assistance"));
              alerts.onclick = () => changeAccess(device, alerts, "alerts");
              line.append(alerts);
            }
          }
          if (features.computer_use && device.workspace && device.scheme === "https") {
            const control = node("button", localize(device.computer ? "Revoke Computer Use" : "Allow Computer Use"));
            control.onclick = () => changeAccess(device, control, "computer");
            line.append(control);
          }
          if (!el("#networkSharing").hidden) {
            const disconnect = node("button", localize("Disconnect"));
            disconnect.onclick = async () => {
              if (await showMessagePopup(localize("Disconnect this device and regenerate the pairing code?"), localize("Disconnect"))) {
                await loadSharing("disconnect", device.code);
              }
            };
            const manage = node("details");
            manage.className = "settings-disclosure";
            manage.append(node("summary", localize("Manage connection")), disconnect);
            row.append(manage);
          }
          row.append(line);
        }
        return row;
      });
      deviceList.replaceChildren(...rows);
      devicesStatus.textContent = rows.length ? "" : localize("No recent device activity.");
    }

    async function presence(state) {
        if (!devicesPage.hidden && el("#machineStatus").dataset.state === "unavailable") {
          void refreshHost();
          if (local && !ownerMode) await loadSharing();
        }
        if (!local) {
          if (state.owner) {
            refreshTerminalSetting();
            deviceTerminal.hidden = !hostCommandsEnabled;
            deviceHint.hidden = el("#refreshAccess").hidden = true;
            el("#connectionRole").textContent = localize("This device") + " · " + state.owner;
            el("#connectionCode").textContent = typeof state.desktop === "boolean"
              ? localize(state.desktop ? "Remote desktop allowed" : "Remote desktop off") : "";
            devicesStatus.textContent = "";
            return;
          }
          el("#connectionCode").textContent = state.code || "";
          el("#connectionRole").textContent = localize(session.workspace ? "Full workspace access" : "Paired access")
            + (state.alerts ? " · " + localize("Notifications") : "")
            + (state.browser ? " · " + localize("Browser control") : "")
            + (state.computer ? " · " + localize("Computer Use") : "");
          devicesStatus.textContent = "";
          return;
        }
        if (devicesPage.hidden) return;
        if (ownerMode) return loadSharing();
        const response = await api("/devices", {headers: {"X-Reflexio-Device": deviceId}});
        if (!response.ok) throw Error();
        const devices = await response.json();
        if (ownerMode) return;
        renderDevices(devices);
        if (shareNetwork.checked) void loadSharing();
    }
    function presenceError() {
      if (devicesPage.hidden) return;
      // A failed device list alone doesn't establish that the host went offline.
      if (el("#machineStatus").dataset.state === "connected") void refreshHost();
      if (ownerMode) {
        refreshError.textContent = localize("Could not load devices.");
        refreshError.hidden = false;
      } else devicesStatus.textContent = localize("Could not load devices.");
    }
    function access() {
      el("#deviceListHint").textContent = session.workspace ? accessSummary() : localize(pairedHint);
      el("#vaultNav").hidden = !session.workspace;
      if (!session.workspace && (!el("#vaultPage").hidden || !el("#profilePage").hidden)) el("#devicesNav").click();
    }
    if (!local) {
      deviceHint.hidden = false;
      deviceHint.textContent = localize(pairedHint);
      el("#connectionAccess").hidden = false;
      el("#refreshAccess").onclick = refreshDevices;
      el("#vaultManage").hidden = true;
      el("#vaultPage .page-intro").append(node("p", localize("Ask Reflexio about your notes in chat. Manage the folder on the server.")));
    }
    const deviceTerminal = el("#deviceTerminal");
    deviceTerminal.hidden = !local || !hostCommandsEnabled;
    deviceTerminal.onclick = () => {
      el("#generalNav").click();
      terminalMode.focus();
    };
    el("#deviceApps").hidden = !local || !features.computer_use;
    el("#deviceApps").onclick = () => el("#computerUseNav").click();
    el("#hostSettingsNav").hidden = !window.resumeOwner;
    el("#hostSettingsNav").onclick = privateDesktop.open;
    el("#devicesNav").onclick = () => {
      if (session.captureBlocked()) return;
      showSettingsPage(devicesPage);
      void refreshHost();
      void loadSharing().then(() => refreshDevices());
    };
    const vaultDialog = el("#vaultDialog"), vaultManage = el("#vaultManage"), vaultStatus = el("#vaultStatus");
    const vaultDialogStatus = el("#vaultDialogStatus"), vaultCancel = el("#vaultCancel");
    const vaultPath = el("#vaultPath"), vaultBrowse = el("#vaultBrowse"), vaultManual = el("#vaultManual");
    const vaultCreate = el("#vaultCreate"), vaultOptions = el("#vaultOptions");
    const vaultPicker = local && desktopClient && window.reflexioNotes;
    const vaultControls = vaultDialog.querySelectorAll("button:not(#vaultCancel), input");
    let vaultFolder = null, vaultIsDefault = false, vaultBusy = false;
    function setVaultBusy(busy) {
      vaultBusy = busy;
      vaultManage.disabled = noteMode.disabled = busy;
      vaultCancel.textContent = localize(busy ? "Close" : "Cancel");
      for (const control of vaultControls) control.disabled = busy;
    }
    function renderVault() {
      const current = el("#vaultCurrent");
      current.textContent = vaultFolder || "";
      el("#vaultAutomation").hidden = !local || !vaultFolder;
      current.hidden = vaultOptions.hidden = el("#vaultObsidian").hidden = !vaultFolder;
      const access = el("#vaultAccess");
      access.hidden = !vaultFolder;
      access.textContent = localize(el("#limitFiles").hidden ? "Notes only" : "Notes, documents and media");
      if (!local) el("#vaultObsidian").hidden = true;
      (vaultFolder ? el("#vaultDisconnect").parentElement : vaultCancel.parentElement).prepend(vaultCreate);
      vaultCreate.classList.toggle("primary", !vaultFolder);
      vaultCreate.hidden = vaultIsDefault;
      el("#vaultEmpty").hidden = vaultFolder !== "";
      vaultManage.classList.toggle("primary", vaultFolder === "");
      vaultManage.setAttribute("aria-haspopup", vaultFolder === null ? "false" : "dialog");
      vaultManage.textContent = localize(vaultFolder === null ? "Reload folder status" :
        vaultFolder ? "Manage folder" : "Choose folder");
      el("#vaultDialogHeading").textContent = localize(vaultFolder ? "Manage folder" : "Choose folder");
    }
    async function loadVault() {
      if (vaultBusy) return;
      vaultStatus.textContent = "";
      setVaultBusy(true);
      try {
        const response = await api("/vault");
        if (!response.ok) throw Error();
        const result = await response.json();
        vaultFolder = result.path;
        vaultIsDefault = result.is_default;
        renderVaultAutomation(result);
      } catch {
        vaultFolder = null;
        vaultIsDefault = false;
        vaultStatus.textContent = localize("Could not load the notes folder.");
      } finally {
        renderVault();
        setVaultBusy(false);
      }
    }
    async function changeVault(action, control, browse = false) {
      if (vaultBusy) return;
      setVaultBusy(true);
      vaultDialogStatus.textContent = "";
      try {
        let path = vaultPath.value;
        if (browse) {
          try {
            path = await vaultPicker.chooseFolder();
          } catch {
            throw Error("Could not open the folder picker.");
          }
          if (!path || !vaultDialog.open) return;
        }
        vaultStatus.textContent = vaultDialogStatus.textContent = localize("Updating notes folder…");
        const result = await post("/vault", action === "files"
          ? {action, scope: folderScope, enabled: false}
          : {action, ...(action === "connect" && {path, exact_path: browse}), include_files: action !== "disconnect"});
        vaultFolder = result.path;
        vaultIsDefault = result.is_default;
        renderVaultAutomation(result);
        renderVault();
        vaultStatus.textContent = vaultFolder ? "" : localize("Notes folder disconnected.");
        vaultDialog.close();
      } catch (error) {
        const status = vaultDialog.open ? vaultDialogStatus : vaultStatus;
        vaultStatus.textContent = "";
        status.textContent = localize(error.message);
      } finally {
        setVaultBusy(false);
        if (vaultDialog.open) control.focus();
      }
    }
    document.addEventListener("interface-language-change", renderVault);
    let folderScope, savedMode;
    const noteMode = el("#noteMode"), modeStatus = el("#noteModeStatus");
    const modeHints = {
      manual: "Reflexio saves notes on request and skips background review.",
      suggest: "Your AI provider reviews recent chats, attachments and related notes. You decide what to save.",
      follow: "Your AI provider suggests notes from chats and attachments. Clear follow-ups are added to notes you accept.",
      capture: "Your AI provider saves notes for useful attachments and updates linked notes from later messages.",
      attachments: "Your AI provider saves notes for useful attachments.",
      sessions: "Your AI provider updates linked notes from later messages.",
    };
    function describeMode() {
      el("#noteModeHint").textContent = localize(modeHints[noteMode.value]);
    }
    document.addEventListener("interface-language-change", describeMode);
    function renderVaultAutomation(result) {
      folderScope = result.scope;
      document.dispatchEvent(new CustomEvent("folder-access", {detail:result}));
      el("#limitFiles").hidden = !result.files;
      modeStatus.textContent = "";
      noteMode.value = savedMode = result.mode;
      // A previous attachment-only or update-only choice remains visible.
      for (const option of noteMode.options) {
        if (["attachments","sessions"].includes(option.value)) option.hidden = option.value !== savedMode;
      }
      describeMode();
    }
    noteMode.onchange = async () => {
      const scope = folderScope;
      modeStatus.textContent = "";
      setVaultBusy(true);
      try {
        const result = await post("/vault", {action:"note_mode", scope, mode:noteMode.value});
        if (folderScope === scope) renderVaultAutomation(result);
      } catch (error) {
        noteMode.value = savedMode;
        modeStatus.textContent = error.message;
      } finally {
        setVaultBusy(false);
      }
    };
    el("#limitFiles").onclick = event => changeVault("files", event.currentTarget);
    const tasksNav = el("#tasksNav");
    tasksNav.hidden = !features.personal_access;

    const shareTasks = el("#shareTasks"), shareStatus = el("#shareTasksStatus");
    shareTasks.onchange = async () => {
      shareTasks.disabled = true;
      shareStatus.textContent = "";
      try {
        await post("/tasks", {action: "sharing", fields: {enabled: shareTasks.checked}});
      } catch {
        shareTasks.checked = !shareTasks.checked;
        shareStatus.textContent = localize("Could not save task access. Try again.");
      } finally {
        shareTasks.disabled = false;
      }
    };
    const calendarBox = el("#calendarAccounts"),
      calendarStatus = el("#calendarStatus"),
      calendarMode = el("#calendarMode");
    async function calendars(action = "list", options = {}) {
      const card = el("#calendarCard");
      if (card.inert) return;
      card.inert = true;
      calendarStatus.textContent = localize(
        action === "connect" && options.provider !== "gog" ? "Finish sign-in in your browser." : "Loading…"
      );
      try {
        const data = await post("/calendars", { action, ...options });
        calendarBox.replaceChildren();
        calendarStatus.textContent = "";
        function command(label, run) {
          const b = node("button", label);
          b.type = "button";
          b.onclick = run;
          return b;
        }
        for (const a of data.accounts) {
          const row = node("div", "");
          row.className = "settings-row";
          const info = node("div", "");
          info.append(
            node("strong", a.label),
            node(
              "p",
              calendarMode.querySelector('[value="' + a.mode + '"]').textContent +
                " · " +
                (a.error ? localize("Sync failed") : new Date(a.updated * 1000).toLocaleString())
            )
          );
          const details = node("details", "");
          details.append(node("summary", localize("Manage account")));
          details.className = "settings-disclosure";
          const selected = new Set(a.calendars.filter(c => c.selected).map(c => c.id));
          const save = command(localize("Save selection"), () =>
            calendars("select", { key: a.key, selected: [...selected] })
          );
          const hint = node("p", localize("Select at least one calendar."));
          hint.className = "settings-hint";
          const sync = command(localize("Sync now"), () => calendars("sync", { key: a.key }));
          const access = calendarMode.cloneNode(true);
          access.removeAttribute("id");
          access.setAttribute("aria-label", localize("Access"));
          access.value = a.mode;
          const reconnect = command(localize("Reconnect"), () =>
            calendars("connect", { provider: a.provider, login: a.label, mode: access.value })
          );
          const disconnect = command(localize("Disconnect"), () => {
            if (window.confirm(localize("Disconnect") + " · " + a.label + "?"))
              void calendars("disconnect", { key: a.key });
          });
          const canReconnect = a.provider === "gog" ? data.local.includes(a.label) : data.providers.includes(a.provider);
          function updateActions() {
            const changed = a.calendars.some(c => selected.has(c.id) !== c.selected);
            save.hidden = !changed;
            save.disabled = !selected.size;
            hint.hidden = selected.size > 0;
            access.hidden = reconnect.hidden = changed || !canReconnect;
            disconnect.hidden = changed || access.value !== a.mode;
            sync.hidden = details.open || changed;
          }
          details.ontoggle = access.onchange = updateActions;
          updateActions();
          for (const c of a.calendars) {
            const label = node("label", c.name);
            const check = node("input", "");
            check.type = "checkbox";
            check.checked = c.selected;
            check.onchange = () => {
              if (check.checked) selected.add(c.id);
              else selected.delete(c.id);
              updateActions();
            };
            label.prepend(check);
            details.append(label);
          }
          const bar = node("div", "");
          bar.className = "settings-actions";
          bar.append(hint, save, access, reconnect, disconnect);
          details.append(bar);
          info.append(details);
          row.append(info, sync);
          calendarBox.append(row);
        }
        const setup = el("#calendarSetup"), source = el("#calendarSource");
        const choices = [];
        for (const [provider, label] of [["google", "Google Calendar"], ["outlook", "Outlook"]]) {
          if (data.providers.includes(provider)) choices.push({ provider, label });
        }
        for (const login of data.local) {
          if (!data.accounts.some(a => a.provider === "gog" && a.label === login))
            choices.push({ provider: "gog", login, label: "Google Calendar · " + login });
        }
        setup.hidden = !choices.length;
        setup.open = !data.accounts.length;
        setup.querySelector("summary").hidden = setup.open;
        calendarMode.value = "read";
        source.replaceChildren(...choices.map(({label}) => new Option(label)));
        el("#calendarSourceRow").hidden = choices.length < 2;
        const guided = el("#setupCalendar");
        guided.hidden = !settingCards.assisted || !!choices.length || !!data.accounts.length;
        guided.onclick = () => {
          settingCards.assisted("google-calendar");
          el("#settingReview").addEventListener("close", () => calendars("list"), {once:true});
        };
        if (guided.hidden && !choices.length && !data.accounts.length) calendarStatus.textContent = localize("Unavailable in this build");
        const connect = el("#calendarConnect");
        connect.textContent = choices.length === 1 ? localize("Connect") + " · " + choices[0].label : localize("Connect");
        source.onchange = () => { calendarMode.value = "read"; };
        connect.onclick = () => {
          const { provider, login } = choices[source.selectedIndex];
          void calendars("connect", { provider, login, mode: calendarMode.value });
        };
      } catch {
        calendarStatus.textContent = localize("Could not connect. Check calendar access and try again.");
      } finally {
        card.inert = false;
      }
    }
    tasksNav.onclick = async () => {
      showSettingsPage(el("#taskSettingsPage"));
      void calendars();
      const folder = el("#taskFolder");
      folder.textContent = localize("Loading…");
      shareTasks.disabled = true;
      shareStatus.textContent = "";
      try {
        const settings = await post("/tasks", {action: "folder"});
        folder.textContent = settings.folder;
        shareTasks.checked = Boolean(settings.sharing);
        el("#taskSharing").open = shareTasks.checked;
        shareTasks.disabled = false;
      } catch {
        folder.textContent = localize("Could not load task files. Check the folder and try again.");
      }
    };
    const alertsNav = el("#alertsNav");
    alertsNav.hidden = !desktopNotifications && !features.alert_host;
    el("#alertDevices").onclick = () => el("#devicesNav").click();
    let alertGrant;
    const alertTest = el("#alertTest");
    const alertStatus = el("#alertStatus");
    const alertPanel = el("#alertPanel"), alertRecover = el("#alertRecover");
    const alertControls = [...alertPanel.querySelectorAll("input")];
    for (const id of ["#alert-brief", "#alert-checks"]) el(id).closest(".settings-row").hidden = !features.task_host;
    function alertsUnavailable(error) {
      alertRequest++;
      alertPanel.hidden = true;
      el("#settingsAssistance").hidden = true;
      el("#alertDevices").hidden = local || error.status !== 403;
      el("#alertJobs").replaceChildren();
      const {message, reconnect} = alertFailure(error);
      alertStatus.textContent = message;
      alertRecover.hidden = reconnect;
      el("#alertReconnect").hidden = !reconnect;
    }
    function renderAlerts({prefs, jobs, grant, zone}) {
      alertGrant = grant;
      el("#settingsAssistance").hidden = !features.task_host;
      el("#alertDelivery").hidden = !zone;
      if (zone) el("#alertDelivery").textContent =
        localize("Checks and alerts run in Reflexio Desktop. Times use the host clock.") + " · " + zone;
      for (const input of alertControls) {
        const key = input.id.slice(6);
        input[input.type === "checkbox" ? "checked" : "value"] = prefs[key];
        input.disabled = key !== "enabled" && !prefs.enabled;
      }
      // Schedules remain manageable even when delivery is off.
      const types = alertControls.filter(input => input.closest("#alertTypes") && !input.closest(".settings-row").hidden);
      el("#alertCount").textContent = types.filter(input => input.checked).length + " / " + types.length;
      el("#alert-previews").closest("details").open ||= prefs.previews || prefs.active;
      for (const id of ["#alertTypes", "#alertSchedule", "#alertPreferences"]) el(id).hidden = !prefs.enabled;
      el("#alertTestRow").hidden = !desktopNotifications || !prefs.enabled;
      const brief = features.task_host && prefs.brief;
      el("#alert-start").closest(".settings-row").hidden = !prefs.quiet;
      el("#alert-end").closest(".settings-row").hidden = !prefs.quiet && !brief;
      el("#alertEndLabel").textContent = localize(prefs.quiet ? "Quiet hours end" : "Morning brief time");
      el("#alert-end-hint").hidden = !prefs.quiet || !brief;
      if (prefs.quiet && brief) el("#alert-end").setAttribute("aria-describedby", "alert-end-hint");
      else el("#alert-end").removeAttribute("aria-describedby");
      alertTest.disabled = !prefs.enabled;
      alertTest.onclick = () => desktopNotifications.show("", "test", {sound: prefs.sound});
      const list = el("#alertJobs");
      list.closest("section").hidden = !prefs.enabled && !jobs.length;
      renderSchedules(list, {prefs, jobs}, changeAlerts);
    }
    let alertRequest = 0;
    async function changeAlerts(request = {action: "read"}) {
      const current = ++alertRequest;
      el("#alertDevices").hidden = true;
      el("#alertReconnect").hidden = true;
      alertStatus.textContent = alertPanel.hidden && alertRecover.hidden ? localize("Loading…") : "";
      for (const input of alertControls) input.disabled = true;
      for (const button of alertPanel.querySelectorAll("button")) button.disabled = true;
      try {
        let data;
        try {
          data = await requestAlerts({...request, grant:alertGrant});
          if (current !== alertRequest) return;
          alertStatus.textContent = "";
        } catch (error) {
          if (request.action === "read" || error.status === 403) throw error;
          // Restore the saved values without replaying a failed write.
          data = await requestAlerts({action: "read"});
          if (current !== alertRequest) return;
          const conflict = request.changes?.end === data.prefs.start && !data.prefs.quiet;
          alertStatus.textContent = localize(conflict
            ? "Choose a different time or change the start of quiet hours."
            : "Check your settings and try again.");
        }
        alertRecover.hidden = true;
        renderAlerts(data);
        alertPanel.hidden = false;
      } catch (error) {
        if (current === alertRequest) alertsUnavailable(error);
      }
    }
    alertsNav.onclick = () => {
      showSettingsPage(el("#alertsPage"));
      alertPanel.hidden = alertRecover.hidden = true;
      void changeAlerts();
    };
    el("#alertReconnect").onclick = () => el("#switchAgent").click();
    bindRefresh(alertRecover, () => changeAlerts());
    for (const input of alertControls) input.onchange = () => {
      const key = input.id.slice(6);
      const value = input.type === "checkbox" ? input.checked : input.value;
      void changeAlerts({action: "save", changes: {[key]: value}});
    };
    el("#vaultNav").hidden = !local;
    el("#vaultNav").onclick = () => {
      showSettingsPage(el("#vaultPage"));
      void loadVault();
    };
    vaultManage.onclick = async () => {
      if (vaultFolder === null) {
        await loadVault();
        vaultManage.focus();
        return;
      }
      vaultPath.value = "";
      vaultDialogStatus.textContent = "";
      vaultOptions.open = false;
      vaultBrowse.hidden = !vaultPicker;
      vaultManual.open = !vaultPicker;
      vaultManual.querySelector("summary").hidden = !vaultPicker;
      vaultDialog.showModal();
      (vaultPicker ? vaultBrowse : vaultPath).focus();
    };
    vaultDialog.onclose = () => {
      if (!el("#vaultPage").hidden) (vaultBusy ? el("#vaultNav") : vaultManage).focus();
    };
    vaultCancel.onclick = () => vaultDialog.close();
    vaultBrowse.onclick = () => changeVault("connect", vaultBrowse, true);
    vaultCreate.onclick = () => changeVault("create", vaultCreate);
    el("#vaultDisconnect").onclick = event => changeVault("disconnect", event.currentTarget);
    el("#vaultForm").onsubmit = event => {
      event.preventDefault();
      void changeVault("connect", vaultPath);
    };
    el("#generalNav").onclick = () => {
      refreshTerminalSetting();
      showSettingsPage(el("#generalPage"));
      void loadReview();
      updatesPending = refreshUpdates?.();
      loginPending = refreshLogin?.();
      void refreshAwake();
      if (local) diagnosticsPending ??= refreshDiagnostics();
    };
    if (window.reflexioInsert && local) {
      const mode = el("#insertMode");
      el("#insertRow").hidden = false;
      mode.checked = localStorage.insertDictation === "on";
      mode.onchange = async () => {
        mode.disabled = true;
        try {
          if (await window.reflexioInsert("enable", mode.checked)) {
            localStorage.insertDictation = mode.checked ? "on" : "off";
          }
        } catch (error) {
          el("#dictationNotice").textContent = error.message;
        } finally {
          mode.checked = localStorage.insertDictation === "on";
          mode.disabled = false;
        }
      };
    }
    const liveText = el("#showDictation"), options = el("#speechPreferences");
    liveText.checked = localStorage.liveDictation !== "off";
    liveText.onchange = () => { localStorage.liveDictation = liveText.checked ? "on" : "off"; };
    const words = el("#speechWords"), saveWords = el("#saveWords"), notice = el("#dictationNotice");
    const fields = {language: el("#recognitionLanguage"), model: el("#recognizer"), cleanup: el("#cleanSpeech")};
    let speechState;
    async function speechSettings(change) {
      if (!local || (!options.hidden && options.disabled)) return;
      options.hidden = false;
      options.disabled = true;
      notice.textContent = localize(change ? "Saving preference…" : "Loading…");
      try {
        speechState = change ? await post("/dictation-settings", change)
          : await api("/dictation-settings").then(r => { if (!r.ok) throw Error(); return r.json(); });
        if (!change || change.words) {
          words.value = speechState.words.join("\n");
          saveWords.disabled = true;
        }
        notice.textContent = change ? localize("Saved") : "";
      } catch (error) {
        notice.textContent = error.message || localize("Could not load dictation settings.");
      } finally {
        if (speechState) {
          for (const [key, control] of Object.entries(fields)) control.value = speechState[key];
          options.disabled = false;
        } else options.hidden = true;
      }
    }
    for (const [key, control] of Object.entries(fields)) control.onchange = () => speechSettings({[key]: control.value});
    words.oninput = () => { saveWords.disabled = false; };
    saveWords.onclick = () => speechSettings({words: words.value.split("\n").map(w => w.trim()).filter(Boolean)});
    el("#voiceNav").onclick = () => {
      showSettingsPage(el("#voicePage"));
      if (dictationCard.hidden) return;
      describeDictation();
      if (saveWords.disabled) void speechSettings();
      void listMicrophones();
    };
    el("#shortcutsNav").onclick = () => showSettingsPage(el("#shortcutsPage"));
    const searchPage = el("#searchSettingsPage"), keywordList = el("#searchKeywords");
    const sourceKeywords = el("#sourceKeywords");
    const systemSearch = el("#systemSearch");
    el("#systemSearchRow").hidden = !features.native_search;
    systemSearch.onchange = () => {
      try { localStorage.launcherFiles = systemSearch.checked ? "system" : "workspace"; }
      catch {
        systemSearch.checked = !systemSearch.checked;
        keywordList.prepend(node("p",localize("Could not save changes.")));
        return;
      }
      loadKeywords();
    };
    let keywordRequest;
    async function loadKeywords() {
      if (features.native_search) {
        try { systemSearch.checked = localStorage.launcherFiles !== "workspace"; }
        catch { systemSearch.checked = false; }
      }
      const request = keywordRequest = commandSettings();
      keywordList.replaceChildren(node("p", localize("Loading…")));
      sourceKeywords.hidden = true;
      const catalog = await request;
      if (request !== keywordRequest) return;
      renderKeywords(catalog);
    }
    function renderKeywords(catalog, focus) {
      const extra = sourceKeywords.querySelector(".settings-group");
      const aliases = Object.entries(catalog.aliases());
      keywordList.replaceChildren();
      extra.replaceChildren();
      const entries = new Map(catalog.entries.map(item => [item.name, item]));
      // A disconnected source's alias can still be removed.
      for (const [,target] of aliases) if (!entries.has(target)) {
        entries.set(target, {name:target, label:localize("Unavailable"), unavailable:true});
      }
      for (const {name,label,source,unavailable} of entries.values()) {
        const row = node("div", ""), controls = node("div", "");
        row.className = "settings-row";
        controls.className = "keyword-controls";
        row.append(node("span", label), controls);
        controls.append(node("code", name));
        (source ? extra : keywordList).append(row);
        function trigger(previous) {
          const button = node("button", previous || "");
          if (!previous) button.append(el("#shortcutIcons").content.firstElementChild.cloneNode(true));
          button.title = localize(previous ? "Edit alias" : "Add alias") + " · " + (previous || name);
          button.setAttribute("aria-label", button.title);
          button.onclick = () => editAlias(row, button, catalog, name, previous, unavailable);
          controls.append(button);
          if (name === focus && !previous) button.focus({preventScroll:true});
        }
        for (const [alias,target] of aliases) if (target === name) trigger(alias);
        if (!unavailable) trigger();
      }
      sourceKeywords.hidden = !extra.childElementCount;
    }
    function editAlias(row, button, catalog, name, previous, unavailable) {
      searchPage.querySelector(".alias-editor")?.remove();
      const form = el("#aliasEditor").content.firstElementChild.cloneNode(true);
      const field = form.querySelector("input"), [save, cancel, remove] = form.querySelectorAll("button");
      field.value = previous || "";
      field.disabled = save.hidden = Boolean(unavailable);
      remove.hidden = !previous;
      const status = form.querySelector("[role=alert]");
      function change(value) {
        const message = catalog.change(name, value, previous);
        if (!message) return renderKeywords(catalog, name);
        status.textContent = localize(message);
        field.focus();
      }
      form.onsubmit = event => { event.preventDefault(); change(field.value.trim().toLowerCase()); };
      field.oninput = () => { status.textContent = ""; };
      remove.onclick = () => change(null);
      cancel.onclick = () => { form.remove(); button.focus(); };
      form.onkeydown = event => {
        if (event.key === "Escape" && !event.isComposing) {
          event.preventDefault();
          event.stopPropagation();
          cancel.click();
        }
      };
      row.append(form);
      (unavailable ? remove : field).focus();
    }
    el("#searchSettingsNav").onclick = () => {
      showSettingsPage(searchPage);
      void loadKeywords();
    };
    document.addEventListener("interface-language-change", () => { if (!searchPage.hidden) void loadKeywords(); });
    el("#chatSearch").addEventListener("aliases-changed", () => { if (!searchPage.hidden) void loadKeywords(); });
    el("#chromeTest").onclick = () => chromeSetting("test");
    el("#chromeConnect").onclick = () => chromeSetting("connect");
    el("#chromeDisconnect").onclick = () => chromeSetting("disconnect");
    el("#modelSettings").hidden = !local;
    el("#connectionNav").onclick = () => openProviders();
    async function openProviders(setup = "") {
      if (!el("#preferences").hidden) return;
      preferences.classList.toggle("first-setup", Boolean(setup));
      showSettingsPage(preferences);
      if (busy) return;
      resetServer();
      el("#key").value = "";
      el("#feedback").textContent = accountFeedback.textContent = "";
      replacing = manageConnection.open = false;
      state = null;
      renderConnection();
      try {
        await loadSettings(true);
        // A search result can focus a control before accounts load above it.
        if (preferences.contains(document.activeElement)) revealSettingsControl(document.activeElement);
        if (!setup || preferences.hidden || !preferences.classList.contains("first-setup")) return;
        // Reuse the account controls so saved or managed accounts cannot be overwritten.
        if ([...newProvider.options].some(option => option.value === setup)) {
          chooseAccount(setup, "");
        }
      }
      catch (err) { el("#feedback").textContent = err.message; }
    }
    // Return focus to whichever control opened Settings.
    let settingsOpener = null;
    const devices = el("#sidebarDevices"), headerDevices = el("#agentHost");
    const details = el("#hostDetails");
    details.removeAttribute("popover");
    // Use the same live host controls as chat when Settings is installed.
    const agentRow = el("#agentRow"), agentDetails = el("#agentDetails");
    agentDetails.querySelector("summary").append(el("#machineName"));
    agentDetails.append(el("#machineAddress"), el("#machineCommands"));
    el("#agentRow .device-meta").append(el("#machineStatus"), el("#showDeviceAlerts"));
    el("#showDeviceAlerts").prepend(el("#alertsNav svg").cloneNode(true));
    agentRow.prepend(headerDevices.firstElementChild);
    el("#agentRow .device-info").append(el("#chatModel"));
    agentRow.append(el("#switchAgent"));
    details.className = "settings-card settings-group";
    const overview = el("#deviceOverview");
    details.replaceChildren(...overview.children);
    overview.replaceWith(details);
    devices.hidden = false;
    headerDevices.removeAttribute("popovertarget");
    headerDevices.title = localize("Devices");
    headerDevices.setAttribute("aria-label", headerDevices.title);
    headerDevices.replaceChildren(devices.firstElementChild.cloneNode(true));
    for (const trigger of [devices, headerDevices]) {
      trigger.onclick = () => {
        settingsOpener = trigger;
        el("#devicesNav").click();
      };
    }
    el("#sidebarSettings").onclick = () => {
      const previous = settingsNav.querySelector('button[aria-current="page"]:not([hidden])');
      // Reloading the profile would replace edits that have not been submitted.
      if (previous === el("#profileNav") && (!el("#profileForm button[type=submit]").hidden || el("#profileEditor"))) {
        showSettingsPage(el("#profilePage"));
      } else {
        (previous || el("#connectionNav")).click();
      }
      settingsOpener = el("#sidebarSettings");
    };
    el("#back").onclick = () => {
      serverKey.value = "";
      const opener = settingsOpener;
      settingsOpener = null;
      restoreWorkspace();
      const target = opener?.checkVisibility() ? opener : visibleAccountToggle();
      (target || el("#sidebarToggle")).focus({preventScroll: true});
    };
    async function changeConnection(action) {
      if (busy || (editor.hidden && action !== "restrict")) return;
      const name = el("#accountName").value.trim();
      if (action !== "restrict" && adding && !name) { el("#accountName").focus(); return; }
      const value = el("#key").value;
      const server = provider === "server" || action === "restrict";
      if (server && action === "connect" && state.server?.authenticated && !serverKey.value.trim()) {
        accountFeedback.textContent = localize("Re-enter the server key or disconnect before setting up a server without a key.");
        serverKey.focus();
        return;
      }
      if (server && action === "connect" && !serverModel.value.trim()) {
        accountFeedback.textContent = localize("Choose a model.");
        serverModel.focus();
        return;
      }
      if (action === "connect" && !server && provider !== "chatgpt" && !value.trim()) {
        accountFeedback.textContent = localize("Enter your API key.");
        el("#key").focus();
        return;
      }
      if (action === "remove" && !(await showMessagePopup(localize("Disconnect {account} from {provider}?").replace(/\{account\}|\{provider\}/g, key => key === "{provider}" ? labels[provider] : server ? state.server.endpoint : state.accounts?.[provider]?.[slot] || localize("System default")), localize("Disconnect")))) return;
      busy = true;
      renderConnection();
      el("#key").value = "";
      const feedback = action === "restrict" ? el("#feedback") : accountFeedback;
      feedback.textContent = localize(action === "connect" && provider === "chatgpt"
        ? "Complete sign-in in your system browser, then return here." : "Updating connection…");
      try {
        const data = server ? await post("/model-server", {
          action, previous:state.server?.id || "",
          ...(action === "connect" && {endpoint:serverURL.value, value:serverKey.value, model:serverModel.value, restricted:el("#serverRestrict").checked}),
          ...(action === "restrict" && {restricted:el("#serverOnly").checked})
        }) : await post("/settings", {
          provider, account_id: slot, name, action: adding ? "add" : action, value: action === "connect" ? value : ""
        });
        serverKey.value = "";
        await loadSettings(false);
        if (action === "remove" || action === "restrict") provider = "";
        replacing = manageConnection.open = false;
        (action === "remove" ? el("#feedback") : feedback).textContent =
          data.warning || (action === "restrict" ? "" : localize(action === "remove" ? "Disconnected." : "Ready for your next message."));
        await models.loadModels();
        refreshUsage();
        if (!preferences.hidden && preferences.classList.contains("first-setup") && !data.warning && action !== "remove") {
          showChat();
          el("#chat form textarea").focus();
        }
      } catch (err) { feedback.textContent = err.message; }
      finally {
        busy = false;
        renderConnection();
        if (!el("#preferences").hidden && action !== "restrict") focusAccount();
      }
    }
    el("#applyConnection").onclick = () => changeConnection("connect");
    el("#selectConnection").onclick = () => changeConnection("activate");
    el("#disconnect").onclick = () => changeConnection("remove");
    el("#updateConnection").onclick = () => {
      resetServer();
      replacing = true;
      manageConnection.open = false;
      accountFeedback.textContent = "";
      renderConnection();
      el(provider === "server" ? "#serverURL" : provider === "chatgpt" ? "#applyConnection" : "#key").focus();
    };
    el("#cancelConnection").onclick = () => {
      if (replacing) {
        resetServer();
        replacing = false;
        el("#key").value = accountFeedback.textContent = "";
        renderConnection();
        manageConnection.querySelector("summary").focus();
      } else chooseAccount(provider, slot, adding);
    };
    // A memory owns the words and their evidence. Profile only groups them.
    let refreshDescriptions;
    let translating = Promise.resolve();
    document.addEventListener("interface-language-change", () => refreshDescriptions?.());
    function renderMemories(data, commit) {
      const area = el("#profileMemories"), identity = el(".avatar-editor");
      const status = el("#profileStatus");
      identity.inert = false;
      area.replaceChildren();
      const button = (title, action, style = "profile-link") => {
        const control = node("button", localize(title));
        control.type = "button";
        control.className = style;
        control.onclick = action;
        return control;
      };
      function sources(container, item) {
        for (const [index, id] of (item.sessions || []).entries()) {
          const link = button("Source chat", () => {
            showChat();
            void select(id);
          });
          if (item.sessions.length > 1) link.append(" " + (index + 1));
          container.append(link);
        }
      }
      sources(area, data);
      const originals = new Map();
      const groups = new Map(), other = [];
      for (const record of data.records || []) {
        if (!record.visible) { other.push(record); continue; }
        const section = record.section || "About you";
        if (!groups.has(section)) groups.set(section, []);
        groups.get(section).push(record);
      }

      function edit(row, item, trigger) {
        const editor = node("div", "");
        editor.id = "profileEditor";
        const section = node("input", ""), text = node("textarea", "");
        section.setAttribute("aria-label", localize("Section"));
        section.maxLength = 60;
        section.value = item?.section || localize("About you");
        text.setAttribute("aria-label", localize("Memory"));
        text.placeholder = localize("What would you like Reflexio to remember?");
        text.rows = 3;
        text.maxLength = 50000;
        text.value = item?.text || "";
        const actions = node("div", "");
        actions.className = "settings-actions";
        const save = button(item ? "Save" : "Remember", () => {
          void commit({action:item ? "edit" : "add", key:item?.key, revision:item?.revision,
            section:section.value.trim(), text:text.value.trim()});
        }, "primary");
        const cancel = () => {
          editor.remove();
          row.hidden = false;
          identity.inert = false;
          for (const child of area.children) child.inert = false;
          el("#profileUndo").hidden = !data.undo;
          trigger.focus();
        };
        actions.append(save, button("Cancel", cancel));
        editor.append(section, text, node("small", localize("Saved in Memory and used in relevant chats.")), actions);
        const check = () => { save.disabled = !text.value.trim() || !section.value.trim() ||
          (item && item.text === text.value.trim() && item.section === section.value.trim()); };
        editor.oninput = check;
        check();
        editor.onkeydown = event => {
          if (event.isComposing) return;
          if (event.key === "Escape") { event.stopPropagation(); cancel(); }
          if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) save.click();
        };
        status.textContent = "";
        el("#profileUndo").hidden = true;
        identity.inert = true;
        for (const child of area.children) child.inert = true;
        row.hidden = true;
        row.after(editor);
        text.focus();
      }
      function fact(item) {
        const row = node("div", "");
        row.className = "profile-fact";
        const change = action => commit({action, key:item.key, revision:item.revision});
        const text = node("button", item.text);
        originals.set(text, item.text);
        text.className = "profile-copy";
        text.type = "button";
        text.onclick = () => edit(row, item, text);
        const actions = node("div", "");
        actions.className = "profile-options";
        actions.hidden = true;
        const more = button("…", () => {
          actions.hidden = !actions.hidden;
          more.setAttribute("aria-expanded", String(!actions.hidden));
        }, "profile-more");
        more.setAttribute("aria-label", localize("Memory options"));
        more.setAttribute("aria-expanded", "false");
        sources(actions, item);
        actions.append(button("Edit", text.onclick), button("Hide from profile", () => change("hide")),
          button("Forget", async () => {
            if (await showMessagePopup(localize("Forget this memory? The original chat will remain."), localize("Forget"))) {
              await change("forget");
            }
          }, "profile-link danger"));
        row.append(text, more, actions);
        return row;
      }
      if (!groups.size) area.append(node("p", localize("As you chat, personal memories appear here.")));
      for (const [section, records] of [...groups].sort(([a], [b]) =>
        Number(b === "About you") - Number(a === "About you"))) {
        const heading = node("h2", section === "About you" ? localize(section) : section);
        if (section !== "About you") originals.set(heading, section);
        area.append(heading);
        for (const item of records) area.append(fact(item));
      }
      refreshDescriptions = () => {
        const language = document.documentElement.lang;
        for (const [element, original] of originals) {
          element.textContent = original;
          element.removeAttribute("title");
        }
        if (!data.localTranslation || !originals.size) return;
        // Finish an in-flight read before requesting another language from the Mac.
        const current = () => language === document.documentElement.lang && area.contains(add);
        translating = translating.then(async () => {
          if (!current()) return;
          const response = await api("/profile?display=" + encodeURIComponent(language));
          if (!response.ok) return;
          const labels = await response.json();
          if (!current()) return;
          for (const [element, original] of originals) {
            if (Object.hasOwn(labels, original) && labels[original] !== original) {
              element.textContent = labels[original];
              element.title = original;
            }
          }
        }).catch(() => {}); // Originals remain readable offline.
      };
      const add = button("Add a memory", () => edit(add, null, add), "profile-add");
      add.prepend(lineIcon("M12 5v14M5 12h14"));
      area.append(add);
      refreshDescriptions();
      if (other.length) {
        const details = node("details", "");
        details.append(node("summary", localize("Other memories")));
        for (const item of other) {
          const row = node("div", "");
          row.className = "profile-extra";
          row.append(node("span",item.text), button("Show on profile", () =>
            commit({action:"show", key:item.key, revision:item.revision})));
          details.append(row);
        }
        area.append(details);
      }
    }
    setupProfile(el, api, post, () => showSettingsPage(el("#profilePage")), !el("#personalNav").hidden, renderMemories, session.workspace);
    const deviceVoice = speechEngine.querySelector('option[value="system"]');
    // Voices load asynchronously, and a device without any may never announce them.
    let deviceVoices = true;
    function speechHint() {
      deviceVoice.textContent = localize(deviceVoices ? "Device voice" : "Device voice · none installed");
      deviceVoice.disabled = !deviceVoices && speechEngine.value !== "system";
      el("#previewVoice").hidden = speechEngine.value === "system" && !deviceVoices;
      el("#speechHint").textContent = {
        local: localize("First playback downloads the voice for that language to the agent host (English 129 MB, Mandarin 132 MB)."),
        system: localize(deviceVoices ? ""
          : navigator.platform.startsWith("Linux")
            ? "No voices are installed on this device. Install speech-dispatcher with a voice such as espeak-ng, then restart Reflexio."
            : "No voices are installed on this device. Add a voice in your system settings."),
        elevenlabs: localize("Read aloud sends the selected reply to ElevenLabs using the host’s API key. Provider charges may apply.")
      }[speechEngine.value];
    }
    function checkDeviceVoices() {
      deviceVoices = Boolean(window.speechSynthesis?.getVoices?.().length);
      speechHint();
    }
    speechHint();
    window.speechSynthesis?.addEventListener?.("voiceschanged", checkDeviceVoices);
    setTimeout(checkDeviceVoices, 1500);
    document.addEventListener("interface-language-change", speechHint);
    speechEngine.onchange = () => {
      replyActions.stop();
      localStorage.speechEngine = speechEngine.value;
      speechHint();
    };
    el("#previewVoice").onclick = () => replyActions.speak("voice-preview",
      localize("Hi, this is how Reflexio reads replies aloud."), el("#previewStatus"));
    const dictationCard = el("#dictationCard");
    dictationCard.hidden = el("#dictate").hidden;
    const microphoneInput = el("#microphoneInput"), allowMicrophone = el("#allowMicrophone");
    function describeDictation() {
      const usage = el("#dictationUsage");
      const key = shortcuts.dictationKey();
      if (!key) {
        usage.replaceChildren(localize("Click the microphone to record. Stop to review the text before sending."));
      } else {
        const keys = node("span", "");
        keys.className = "shortcut-keys";
        shortcuts.showKeys(keys, key);
        usage.replaceChildren(localize("Click the microphone in the message box, or press"), " ", keys, " ",
          localize("from any app."));
      }
      if (!el("#shortcutsNav").hidden) {
        const change = node("button", localize(key ? "Change" : "Set a shortcut"));
        change.type = "button";
        change.className = "text-button";
        change.onclick = () => el("#shortcutsNav").click();
        usage.append(" ", change);
      }
    }
    async function listMicrophones() {
      const inputs = await navigator.mediaDevices.enumerateDevices()
        .then(devices => devices.filter(device => device.kind === "audioinput"), () => []);
      // Browsers hide device names until the page may use the microphone.
      const named = inputs.filter(device => device.label && device.deviceId && !["default", "communications"].includes(device.deviceId));
      const saved = localStorage.microphone || "";
      const missing = saved && !named.some(device => device.deviceId === saved);
      microphoneInput.replaceChildren(new Option(localize("System default"), ""),
        ...named.map(device => new Option(device.label, device.deviceId)));
      if (missing) microphoneInput.append(new Option(localize("Saved microphone (not connected)"), saved));
      microphoneInput.value = saved;
      const locked = inputs.length > 0 && !inputs.some(device => device.label);
      allowMicrophone.hidden = !locked;
      el("#microphoneHint").textContent = localize(locked ? "Allow microphone access to list input devices."
        : missing ? "That microphone isn't connected. Reflexio uses the system default until it's back."
        : "");
    }
    microphoneInput.onchange = () => {
      if (microphoneInput.value) localStorage.microphone = microphoneInput.value;
      else localStorage.removeItem("microphone");
      void listMicrophones();
    };
    allowMicrophone.onclick = async () => {
      try {
        await devicePermissions.requestMicrophoneInput();
      } catch {
        el("#microphoneHint").textContent = localize("Allow microphone access to record.");
        return;
      }
      await listMicrophones();
    };
    navigator.mediaDevices?.addEventListener?.("devicechange", () => {
      if (!el("#voicePage").hidden && !dictationCard.hidden) void listMicrophones();
    });
    document.addEventListener("interface-language-change", () => {
      if (!el("#voicePage").hidden && !dictationCard.hidden) describeDictation();
    });
    // Settings rows open a page and focus the control they name.
    const settingsItem = (id, title, detail, keywords, nav, focus) => ({
      section: "settings", id: "settings:" + id, title: localize(title), detail: localize(detail), keywords: [...keywords, "settings"],
      run: () => {
        el(nav).click();
        if (focus === "#contextDiagnostics") el("#diagnosticsRow").open = true;
        const pending = focus === "#contextDiagnostics" ? diagnosticsPending
          : focus === "#reviewMode" ? reviewPending
          : focus === "#automaticUpdates" ? updatesPending
          : focus === "#startAtLogin" ? loginPending : null;
        if (pending) {
          pending.then(() => {
            if (document.activeElement !== el(nav)) return;
            const target = el(focus);
            if (focus === "#startAtLogin" && target.disabled) el("#loginStatus").focus();
            else target.focus();
          });
        } else if (focus) requestAnimationFrame(() => el(focus)?.focus());
      },
    });
    return {
      openChrome: () => openBrowser(true),
      reload: () => loadSettings(false),
      presence, presenceError, access, alertsUnavailable,
      items: () => [
        settingsItem("general", "General", "Settings", ["preferences"], "#generalNav"),
        ...(!el("#computerUseNav").hidden ? [settingsItem("computer", "Computer Use", "App permissions", ["access"], "#computerUseNav")] : []),
        ...(!el("#modelSettings").hidden ? [settingsItem("model", "Choose model", "AI providers", ["default"], "#connectionNav", "#modelSettingsButton")] : []),
        settingsItem("language", "Language", "Interface language", ["general", "idioma", ...interfaceLanguageNames()], "#generalNav", "#interfaceLanguage"),
        ...(login ? [settingsItem("login", "Start at login", "General", ["startup", "open at login", "launch", "mac"], "#generalNav", "#startAtLogin")] : []),
        ...(updates ? [settingsItem("updates", "Automatic updates", "General", ["desktop", "auto update", "version"], "#generalNav", "#automaticUpdates")] : []),
        ...(awakeAvailable ? [settingsItem("awake", "Keep Mac awake", "General", ["sleep", "power", "overnight", "display"], "#generalNav", "#awakeMode")] : []),
        ...(local ? [settingsItem("diagnostics", "Context diagnostics", "General", ["developer", "tokens", "debug", "context_diagnostics"], "#generalNav", "#contextDiagnostics")] : []),
        ...(local ? [settingsItem("action-review", "Action review", "General", ["permissions", "approval", "read only"], "#generalNav", "#reviewMode")] : []),
        settingsItem("terminal", "Terminal permissions", "General", ["terminal", "cli", "shell", "host commands", "workspace only", "approval", "AI judge"], "#generalNav", "#terminalMode"),
        ...(alertsNav.hidden ? [] : [
          settingsItem("notifications", "Notifications", "Proactive assistance", ["quiet", "alerts", "brief", "proactive assistance", "reminders"], "#alertsNav"),
        ]),
        ...(tasksNav.hidden ? [] : [settingsItem("tasks", "Tasks", "Task files", ["folder", "ics", "vtodo"], "#tasksNav")]),
        ...(el("#personalNav").hidden ? [] : [
          settingsItem("personal", "Personal data", "Location, contacts and calendar", ["health", "finance", "tasks", "region", "gmail"], "#personalNav"),
        ]),
        settingsItem("profile", "Profile", "Personal memories and photo", ["account", "avatar", "personal", "memory", "name"], "#profileNav"),
        settingsItem("providers", "AI providers", "Connect model accounts", ["api key", "model", "account", "login", "chatgpt", "openai", "claude", "anthropic", "ollama", "lm studio", "self-hosted", "local model", "minimax", "glm", "z.ai", "deepseek", "kimi", "moonshot", "subscription"], "#connectionNav"),
        settingsItem("usage", "Show provider usage bar", "AI providers", ["quota", "limit", "footer"], "#connectionNav", "#showUsageBar"),
        ...(el("#macPermissionsNav").hidden ? [] : [
          settingsItem("permissions", "Permissions", hostOS, ["privacy", "permissions", "microphone", "accessibility"], "#macPermissionsNav"),
        ]),
        settingsItem("voice", "Voice", "Dictation, microphone and read aloud", ["speech", "tts", "supertonic", "kokoro", "elevenlabs", "read aloud", "audio", "dictation", "microphone", "whisper"], "#voiceNav", "#speechEngine"),
        settingsItem("search", "Search", "Manage aliases", ["launcher", "search shortcuts", "commands", "keywords", "aliases", "open", "in", "find"], "#searchSettingsNav", "#launcherShortcut"),
        ...(el("#shortcutsNav").hidden ? [] : [
          settingsItem("shortcuts", "Keyboard shortcuts", "Search shortcuts", ["keys", "bindings"], "#shortcutsNav", "#shortcutSearch"),
        ]),
        ...(!el("#dictationShortcut") ? [] : [
          settingsItem("dictation", "Dictate to Reflexio", "Keyboard shortcuts", ["shortcut", "dictation", "voice", "microphone", "dictado"], "#shortcutsNav", "#dictationShortcut"),
        ]),
        ...(el("#vaultNav").hidden ? [] : [
          settingsItem("notes", "Files", "Folder", ["notes", "documents", "gallery", "markdown", "obsidian"], "#vaultNav"),
        ]),
        settingsItem("devices", "Devices", "Device activity", ["paired", "connected", "phone", "computer", "server", "host", "connection status", "agent details", localize("Agent details"), ...(local && features.computer_use ? [localize("Remote desktop")] : [])], "#devicesNav"),
        ...(el("#browserNav").hidden ? [] : [
          settingsItem("browser", "Browser", "Website access and browser automation", ["chrome", "extension", "token", "playwright", "tab", "website", "permissions", "browsing"], "#browserNav"),
        ]),
        {section: "actions", id: "action:settings", title: localize("Open settings"), keywords: ["settings", "preferences", "options"], run: () => el("#sidebarSettings").click()},
      ],
    };
};
