// Only the owner listener serves this capability. Keep input, leases and frames
// inside the live dialog, separate from chat, tools, persistence and diagnostics.
window.setupPrivateDesktop = function ({el, node, api, local, localize, showMessagePopup, refreshDevices, stopChat}) {
  const dialog = el("#privateDesktop"), intro = el("#desktopStart"), notice = el("#desktopNotice");
  const connect = el("#connectDesktop"), image = el("#desktopFrame"), viewport = el("#desktopViewport");
  const controls = el("#desktopControls"), keyboard = el("#desktopInput"), zoom = el("#desktopZoom");
  const double = el("#desktopDouble"), recovery = el("#controlRecovery"), openButton = el("#openRemote");
  const banner = el("#remoteActive"), exit = el("#exitDesktop");
  const initial = "Verify your passkey to control this Mac for up to five minutes. Only you see this view in Reflexio.";
  const errors = {
    busy: "Finish other tasks and window sharing on the Mac, then reconnect.",
    locked: "Unlock the Mac locally before connecting.",
    accessibility: "Allow Accessibility in Permissions on the Mac.",
    capture: "Allow Screen Recording in Permissions on the Mac.",
    local: "Someone used the Mac, so remote control stopped. You’re still signed in to chat. Verify your passkey to reconnect.",
    display: "The Mac display changed, so remote control stopped. Verify your passkey to reconnect.",
    interrupted: "Control interrupted. Check the Mac before repeating an action.",
    offline: "Lost contact with the Mac. Check the connection and try again.",
    ended: "Remote desktop ended. Verify your passkey to reconnect.",
  };
  const code = el("#desktopCode");
  let live, generation = 0, point, monitor, waiting, approved = false;
  const scope = "Match the code in Remote desktop on your phone. Enabling a device lets it view and control this Mac, including other apps. Each connection requires your passkey.";
  function grantSwitch(state, device, status, refresh) {
    const toggle = node("input");
    toggle.type = "checkbox";
    toggle.className = "settings-switch";
    toggle.setAttribute("role", "switch");
    toggle.setAttribute("aria-label", localize("Remote desktop") + " · " + device.label);
    toggle.checked = !!device.desktop;
    toggle.disabled = !toggle.checked && state.desktop !== "ready";
    toggle.onchange = async () => {
      const enabled = toggle.checked;
      toggle.checked = !enabled;
      toggle.disabled = true;
      try {
        await request("grant", {id:device.id, enabled});
        toggle.checked = enabled;
        if (refresh) await refresh();
      } catch { status.textContent = localize("Could not update devices. Try again."); }
      finally { toggle.disabled = !toggle.checked && state.desktop !== "ready"; }
    };
    const label = node("label", refresh ? localize("Remote desktop") : device.name + " · " + device.label);
    label.className = "desktop-grant";
    label.append(toggle);
    return label;
  }
  // Settings is removable. Keep the same local revocation path in core chat.
  async function manage() {
    const manager = node("dialog"), close = node("button", localize("Close"));
    const status = node("p", localize("Checking device access…"));
    manager.id = "desktopManager";
    manager.append(node("strong", localize("Remote desktop")), status, close);
    close.onclick = () => manager.close();
    manager.onclose = () => manager.remove();
    document.body.append(manager);
    manager.showModal();
    try {
      const {owner} = await (await api("/sharing")).json();
      if (!owner?.devices?.length || !owner.desktop) {
        status.textContent = localize("Sign in on your phone using this Mac’s Reflexio passkey first.");
        return;
      }
      status.textContent = localize(scope);
      if (errors[owner.desktop]) close.before(node("p", localize(errors[owner.desktop])));
      for (const device of owner.devices) close.before(grantSwitch(owner, device, status));
    } catch { status.textContent = localize("Could not load devices."); }
  }
  function showSetup() {
    code.hidden = approved || !code.textContent;
    connect.hidden = !approved;
    if (!approved) {
      notice.textContent = localize(code.textContent
        ? "On your Mac, type /remote in Reflexio chat. Match this code, then turn on Remote desktop for this device. This screen will update automatically."
        : "Checking device access…");
      waiting ??= setInterval(refreshDevices, 2500);
    } else {
      clearInterval(waiting);
      waiting = undefined;
      notice.textContent = localize(initial);
      connect.focus();
    }
  }
  async function request(action, fields = {}) {
    const response = await api("/private-desktop", {
      method: "POST", headers: {"Content-Type":"application/json"},
      body: JSON.stringify({action, ...fields}), redirect: "error",
      signal: AbortSignal.timeout(["challenge", "start"].includes(action) ? 20000 : 8000),
      keepalive: action === "end",
    });
    if (response.status === 403) throw Error("denied");
    if (!response.ok) throw Error(response.status >= 500 ? "unavailable" : "rejected");
    return response.json();
  }
  function release(lease) {
    void request("end", {lease}).catch(() => {}); // Also expires on missed heartbeats.
  }
  function reset(message) {
    generation++;
    if (message === initial) connect.textContent = localize("Start remote desktop");
    else if (live) connect.textContent = localize("Reconnect");
    if (live) {
      clearTimeout(live.timer);
      release(live.lease);
      live.queue.length = 0;
      live = null;
    }
    point = null;
    image.removeAttribute("src");
    image.classList.remove("zoomed");
    keyboard.blur();
    keyboard.value = "";
    double.setAttribute("aria-pressed", "false");
    zoom.setAttribute("aria-pressed", "false");
    controls.hidden = viewport.hidden = true;
    intro.hidden = connect.disabled = false;
    connect.hidden = !approved;
    exit.textContent = localize("Close");
    notice.textContent = localize(message);
  }
  function open() {
    if (local) {
      const devices = el("#devicesNav");
      if (devices) devices.click();
      else void manage();
      return;
    }
    reset(initial);
    dialog.showModal();
    showSetup();
    void refreshDevices();
  }
  openButton.onclick = open;
  recovery.onclick = async () => {
    if (el("#stop").hidden || await stopChat()) open();
  };
  exit.onclick = () => dialog.close();
  dialog.onclose = () => {
    clearInterval(waiting);
    waiting = undefined;
    reset(initial);
  };
  function leave() {
    if (dialog.open) {
      reset(errors.ended);
      dialog.close();
    }
  }
  document.addEventListener("visibilitychange", () => { if (live && document.hidden) leave(); });
  window.addEventListener("pagehide", leave);

  async function readFrame(session) {
    const {lease, sequence} = session;
    const input = session.queue.shift();
    try {
      return await request("frame", {lease, sequence, input});
    } catch (error) {
      // Only a passive screen read can be retried. Never repeat input or
      // send queued gestures against a screen that the phone hasn't seen.
      if (input || point || session.queue.length || session !== live ||
          error.message === "denied" || error.message === "rejected") throw error;
      controls.hidden = viewport.hidden = connect.hidden = true;
      intro.hidden = false;
      notice.textContent = localize("Reconnecting…");
      await new Promise(resolve => setTimeout(resolve, 250));
      if (session !== live || document.hidden) throw error;
      return request("frame", {lease, sequence, refresh:true}).catch(() => ({state:"offline"}));
    }
  }
  async function pump(session) {
    if (session.busy || point) return;
    session.busy = true;
    clearTimeout(session.timer);
    try {
      const packet = await readFrame(session);
      if (session !== live) return;
      if (packet.state !== "connected") return reset(errors[packet.state]);
      session.sequence = packet.sequence;
      if (packet.image) {
        image.src = "data:image/jpeg;base64," + packet.image;
        await image.decode();
        if (session !== live) return;
        intro.hidden = true;
        connect.hidden = false;
        controls.hidden = viewport.hidden = false;
        exit.textContent = localize("Disconnect");
      }
      session.busy = false;
      session.timer = setTimeout(() => pump(session), session.queue.length ? 0 : 250);
    } catch {
      if (live === session) reset(errors.interrupted);
    }
  }
  connect.onclick = async () => {
    if (!el("#stop").hidden) { notice.textContent = localize(errors.busy); return; }
    const attempt = ++generation;
    let verifying = false;
    connect.disabled = true;
    notice.textContent = localize("Connecting…");
    try {
      const challenge = await request("challenge");
      if (generation !== attempt) return;
      verifying = true;
      const response = await navigator.credentials.get({publicKey:
        PublicKeyCredential.parseRequestOptionsFromJSON(challenge.publicKey)});
      if (generation !== attempt) return;
      verifying = false;
      notice.textContent = localize("Waiting for the Mac…");
      const result = await request("start", {response});
      if (generation !== attempt || document.hidden) {
        if (result.lease) release(result.lease);
        if (generation === attempt) leave();
        return;
      }
      if (!result.lease) return reset(errors[result.state]);
      live = {lease: result.lease, sequence: 0, queue: []};
      void pump(live);
    } catch (error) {
      if (generation !== attempt) return;
      if (verifying) reset("Passkey verification didn’t finish. Try again.");
      else if (error.message === "denied") reset("Access denied. Check Remote desktop in Devices on the Mac.");
      else reset(errors.offline);
    }
  };
  function send(command) {
    if (!live || viewport.hidden) return;
    if (live.queue.length >= 32) return reset(errors.interrupted);
    live.queue.push(command);
    void pump(live);
  }
  function toggle(button) {
    const on = button.getAttribute("aria-pressed") !== "true";
    button.setAttribute("aria-pressed", String(on));
    return on;
  }
  zoom.onclick = () => image.classList.toggle("zoomed", toggle(zoom));
  double.onclick = () => toggle(double);
  image.onpointerdown = event => {
    if (!event.isPrimary || !event.isTrusted) return;
    image.setPointerCapture(event.pointerId);
    point = {x:event.clientX, y:event.clientY, id:event.pointerId};
  };
  image.onpointercancel = () => {
    point = null;
    if (live) void pump(live);
  };
  image.onpointerup = event => {
    if (!point || point.id !== event.pointerId) return;
    const start = point;
    point = null;
    const rect = image.getBoundingClientRect();
    const delta = Math.round(event.clientY - start.y);
    const scroll = Math.abs(delta) > 8;
    if (image.classList.contains("zoomed") && (scroll || Math.abs(event.clientX - start.x) > 8)) {
      if (live) void pump(live);
      return;
    }
    const kind = scroll ? "scroll" : double.getAttribute("aria-pressed") === "true" ? "double" : "tap";
    double.setAttribute("aria-pressed", "false");
    send({kind, x:(start.x-rect.left)/rect.width, y:(start.y-rect.top)/rect.height,
      delta:Math.max(-600, Math.min(600, delta))});
  };
  keyboard.oninput = event => {
    if (event.isComposing) return;
    const text = keyboard.value;
    keyboard.value = "";
    if (event.isTrusted && text && text.length <= 10) send({kind:"text", text});
  };
  keyboard.onkeydown = event => {
    const kind = {Enter:"return", Backspace:"backspace", Tab:"tab", ArrowUp:"up", ArrowDown:"down", ArrowLeft:"left", ArrowRight:"right"}[event.key];
    if (kind && event.isTrusted && !event.isComposing && !event.shiftKey) {
      event.preventDefault();
      send({kind});
    }
  };
  controls.querySelectorAll("[data-remote-key]").forEach(button => {
    button.onclick = () => send({kind:button.dataset.remoteKey});
  });
  banner.querySelector("button").onclick = async () => {
    try {
      await request("end");
      banner.hidden = true;
    } catch {
      showMessagePopup(localize("Couldn’t disconnect. Move the mouse on this Mac to stop control."));
    }
  };
  let recovering = false;
  function recover(needed) {
    recovering = needed;
    recovery.hidden = !approved || !needed;
  }
  return {open, recover, scope, grantSwitch, presence(state) {
    if (local && typeof state.desktopActive === "boolean") {
      banner.hidden = !state.desktopActive;
      monitor ??= setInterval(async () => {
        try { banner.hidden = !(await request("status")).active; }
        catch { /* Keep the host's disconnect action available. */ }
      }, 2000);
    }
    if (state.owner && typeof state.desktop !== "boolean" && dialog.open) {
      notice.textContent = localize("Remote desktop requires a Mac running Reflexio with passkey access.");
      clearInterval(waiting);
      waiting = undefined;
    }
    if (typeof state.desktop === "boolean") {
      const changed = approved !== state.desktop;
      approved = state.desktop;
      code.textContent = state.owner || "";
      openButton.hidden = false;
      recover(recovering);
      if (dialog.open && (changed || !approved)) {
        if (!approved) reset(initial);
        showSetup();
      }
    }
  }};
};
