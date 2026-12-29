// The host owns app permissions. Dictation and alerts belong to the desktop client.
window.setupDevicePermissions = function ({api, post, node, localize, hostOS, desktopClient, desktopNotifications, bindRefresh}) {
  const microphoneAccess = desktopClient && window.reflexioPrivacy;
  const linuxPermissions = hostOS === "Linux";
  async function requestMicrophoneInput() {
    const stream = await navigator.mediaDevices.getUserMedia({audio: true});
    stream.getTracks().forEach(track => track.stop());
  }
  function panel({list, status, refresh, visible, manage}) {
    const badgeLabels = {
      granted: "Granted", denied: "Denied", "not-determined": "Not requested",
      restricted: "Restricted", unknown: "Check manually",
    };
    let permissionsLoad = 0, permissionBusy = false, generation = 0, kinds;

    function permissionRows(state) {
      if (linuxPermissions) {
        const rows = [{kind: "microphone", label: "Microphone", status: state.microphone,
          hint: "For dictation. Open Voice to choose an input. If blocked, allow microphone access in your browser or Linux sound settings."}];
        if (desktopClient && desktopNotifications) rows.push({kind: "notifications", label: "Notifications",
          status: "unknown", hint: "Manage alerts in Notifications. Linux controls whether they appear."});
        return rows;
      }
      const rows = [];
      if (microphoneAccess) {
        rows.push({kind: "microphone", label: "Microphone", status: state.microphone,
          hint: "Dictation in the desktop app."});
      }
      if (state.accessibility) {
        rows.push({kind: "accessibility", label: "Accessibility", status: state.accessibility,
          hint: "Read and interact with supported app windows."});
        rows.push({kind: "capture", label: "Screen Recording", status: state.capture,
          hint: "Capture individual windows for visual tasks."});
      }
      if (state.automation !== "unsupported") {
        rows.push({kind: "automation", label: "Automation for Reminders", status: state.automation,
          hint: "Optional access for Apple Reminders. Tasks uses local files."});
      }
      if (state.local_network !== "unsupported") {
        rows.push({kind: "local_network", label: "Local network", status: state.local_network,
          hint: "Lets the agent share chat and reach local devices. Check access in System Settings → Privacy & Security → Local Network."});
      }
      rows.push({kind: "files", label: "Full Disk Access", status: state.files,
        hint: "Lets the service read protected files. If you change access for {app}, quit and reopen it, then restart the service."});
      if (desktopClient && desktopNotifications) {
        rows.push({kind: "notifications", label: "Notifications", status: "unknown",
          hint: "Alerts when a task finishes, stops or needs your attention."});
      }
      return rows;
    }
    function renderPermissions(state, focus) {
      const serviceApp = state.app || localize("the app that started Reflexio");
      const focused = list.querySelector("[data-kind]:focus");
      focus ||= focused?.dataset.kind;
      const rows = permissionRows(state).filter(row => !kinds || kinds.includes(row.kind));
      const firstMissing = rows.find(row => row.status !== "granted");
      list.replaceChildren(...rows.map(row => {
        const item = node("li", "");
        item.className = "permission-row";
        const text = node("div", "");
        const title = node("div", "");
        title.className = "permission-title";
        const badge = node("span", localize(row.kind === "local_network" && row.status === "unknown"
          ? "Managed by macOS" : badgeLabels[row.status] || "Check manually"));
        badge.className = "status-badge" + (row.status === "granted" ? ""
          : ["denied", "restricted"].includes(row.status) ? " attention" : " neutral");
        // Service operations use the launcher's grants. The desktop client
        // checks its own microphone and handles its own notifications.
        const owner = linuxPermissions || row.kind === "microphone" ? ""
          : row.kind === "notifications" ? "Reflexio Agent" : serviceApp;
        const name = localize(row.label);
        const target = owner ? name + " · " + owner : name;
        title.append(node("strong", target), badge);
        text.append(title);
        item.append(text);
        if (kinds && row.status === "granted") return item;
        const hint = node("p", localize(row.hint).replace("{app}", () => serviceApp));
        if (!kinds && row.kind === "accessibility" && row.status === "denied" && state.app === "Reflexio Agent") {
          hint.append(" ", localize("If Reflexio Agent is already on, remove its entry in System Settings and add it again from Applications. Enable it, then quit and reopen Reflexio."));
        }
        hint.className = "settings-hint";
        text.append(hint);
        const actions = node("div", "");
        actions.className = "permission-actions";
        const request = ["denied", "not-determined"].includes(row.status)
          || (row.status === "unknown" && (row.kind === "automation" ||
            (linuxPermissions && row.kind === "microphone" && navigator.mediaDevices?.getUserMedia)));
        // macOS may require a manual grant even when access has never been enabled.
        const canPrompt = request && (linuxPermissions
          || row.kind === "automation" || (row.kind === "microphone" && row.status === "not-determined"));
        const label = localize(kinds && !canPrompt ? "Open System Settings" : request ? "Request access" : "Open settings");
        const button = node("button", label);
        button.type = "button";
        if (request && (!kinds || row === firstMissing)) button.className = "primary";
        button.dataset.kind = row.kind;
        button.setAttribute("aria-label", label + " · " + target);
        button.disabled = permissionBusy;
        button.onclick = () => void changePermission(row, canPrompt ? "request" : "open");
        if (!kinds || !linuxPermissions || request) {
          actions.append(button);
          item.append(actions);
        }
        return item;
      }));
      if (kinds) {
        const ready = !firstMissing && rows.length === kinds.length;
        refresh.textContent = localize(ready ? "Done" : "Check again");
        refresh.onclick = ready ? () => refresh.closest("dialog").close() : check;
      }
      if (focus) focusPermission(focus);
    }
    // Keep focus on the row; its action can change once macOS records a decision.
    function focusPermission(focus) {
      (list.querySelector('[data-kind="' + focus + '"]') || refresh).focus();
    }
    async function readPermissions() {
      if (kinds?.includes("microphone") && microphoneAccess) return {microphone: await microphoneAccess.microphone()};
      if (linuxPermissions) {
        try {
          const {state} = await navigator.permissions.query({name: "microphone"});
          return {microphone: state === "prompt" ? "not-determined" : state};
        } catch {
          return {microphone: "unknown"};
        }
      }
      const response = await api(kinds ? "/mac-permissions?scope=computer" : "/mac-permissions", {cache: "no-store"});
      if (!response.ok) throw Error();
      const state = await response.json();
      if (!kinds && microphoneAccess) state.microphone = await microphoneAccess.microphone();
      return state;
    }
    async function loadPermissions(focus, microphoneVerified = false) {
      const load = ++permissionsLoad;
      try {
        const state = await readPermissions();
        // A newer reading or leaving the page supersedes this one; it is not an error.
        if (load !== permissionsLoad || !visible()) return undefined;
        // Some browsers can open a stream but cannot query its permission.
        // Use that result for this reading only. A later check starts fresh.
        if (microphoneVerified && state.microphone === "unknown") state.microphone = "granted";
        renderPermissions(state, focus);
        return state;
      } catch {
        if (load !== permissionsLoad || !visible()) return undefined;
        // Without a fresh reading, old badges and actions could be wrong, so hide them.
        list.replaceChildren();
        if (kinds) {
          refresh.onclick = check;
          refresh.textContent = localize("Check again");
        }
        status.textContent = localize("Could not load macOS permissions.");
        return null;
      }
    }
    async function changePermission(row, action) {
      if (permissionBusy || !visible()) return;
      if (linuxPermissions && action === "open") {
        manage(row.kind);
        return;
      }
      // Ignore any older focus/refresh response while the request is active.
      ++permissionsLoad;
      const current = generation;
      permissionBusy = true;
      refresh.disabled = true;
      for (const button of list.querySelectorAll("button")) button.disabled = true;
      status.textContent = localize("Working…");
      let message = "";
      let microphoneVerified = false;
      try {
        if (linuxPermissions) {
          await requestMicrophoneInput();
          microphoneVerified = true;
        } else if (row.kind === "microphone" && action === "request") {
          const decision = await microphoneAccess.requestMicrophone();
          if (decision === "granted") message = "Access granted.";
          else if (!kinds && visible() && current === generation) action = "open";
        }
        if (!linuxPermissions && (row.kind !== "microphone" || action === "open")) {
          const result = await post("/mac-permissions", {action, kind: row.kind, ...(kinds && {refresh:false})});
          // The desktop app can start from a different terminal than the service.
          if (result.opened && (row.status === "granted" || row.kind === "local_network")) {
            message = "Opened System Settings.";
          } else if (result.opened && row.kind === "microphone") {
            message = "Opened System Settings. Allow the app you used to open Reflexio Desktop, then return here.";
          } else if (result.opened) message = "Opened System Settings. Allow {app} there, then return here.";
          else if (result[row.kind] === "granted") message = "Access granted.";
          else message = "Request sent. Check for a macOS prompt.";
        }
      } catch (error) {
        message = linuxPermissions ? "Allow microphone access to record."
          : error instanceof TypeError || !error.message ? "Could not reach macOS settings." : error.message;
      }
      // Stay busy through the reading after the change, so a focus refresh cannot replace it.
      const state = visible() && await loadPermissions(
        current === generation ? row.kind : undefined, current === generation && microphoneVerified);
      permissionBusy = false;
      refresh.disabled = false;
      // Whichever reading rendered the list, its actions were blocked only for this request.
      for (const button of list.querySelectorAll("button")) button.disabled = false;
      // Keep the load error visible instead of reporting success over a stale list.
      if (!state) return;
      if (current !== generation) {
        status.textContent = "";
        return;
      }
      if (state[row.kind] === "granted" && row.status !== "granted") message = "Access granted.";
      focusPermission(row.kind);
      // Notifications belong to the desktop app itself, not the app that started the service.
      const app = row.kind === "notifications" ? "Reflexio Agent"
        : state.app || localize("the app that started Reflexio");
      status.textContent = localize(message).replace("{app}", () => app);
    }
    async function check() {
      if (!visible() || permissionBusy) return;
      const state = await loadPermissions();
      if (state && !permissionBusy) status.textContent = "";
    }
    if (manage) bindRefresh(refresh, check);
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) void check();
    });
    return {
      open(filter) {
        ++generation;
        kinds = filter;
        if (kinds) refresh.onclick = check;
        list.replaceChildren();
        status.textContent = localize("Loading…");
        void check();
      },
    };
  }
  return {panel, requestMicrophoneInput, voice: linuxPermissions || !!microphoneAccess};
};
