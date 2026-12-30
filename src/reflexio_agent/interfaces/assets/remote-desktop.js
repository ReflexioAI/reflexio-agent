// Only the owner listener serves this capability. Keep input, leases and frames
// inside the live dialog, separate from chat, tools, persistence and diagnostics.
window.setupPrivateDesktop = function ({el, node, api, local, localize, showMessagePopup, refreshDevices, stopChat, showChat}) {
  const dialog = el("#privateDesktop"), intro = el("#desktopStart"), notice = el("#desktopNotice");
  const title = el("#privateTitle"), mainDisplay = title.textContent;
  const connect = el("#connectDesktop"), image = el("#desktopFrame"), viewport = el("#desktopViewport");
  const controls = el("#desktopControls"), keyboard = el("#desktopInput"), zoom = el("#desktopZoom");
  const double = el("#desktopDouble"), recovery = el("#controlRecovery"), openButton = el("#openRemote");
  const banner = el("#remoteActive"), exit = el("#exitDesktop");
  const chat = el("#desktopChat"), dock = el("#pausedDesktop"), back = el("#returnDesktop");
  const timeout = el("#desktopTimeout select"), reveal = el("#desktopReveal");
  try { timeout.value = localStorage.desktopPauseSeconds || "180"; } catch { /* Private browsing */ }
  if (!timeout.value) timeout.value = "180";
  timeout.onchange = () => {
    try { localStorage.desktopPauseSeconds = timeout.value; } catch { /* This page only */ }
  };
  const dropped = el("#desktopDropped");
  const isTap = command => command.kind === "tap" || command.kind === "double";
  // Keep the original frame identity. Only the Mac may validate a delayed tap.
  const tapWindow = 8000;
  const inputWindow = command => isTap(command) ? tapWindow : 3000;
  // Keep each request within the host keyboard contract. Count Unicode code points.
  const textPacket = 1000, queueLimit = 32;
  const partialText = "Only part of the text was sent. Check the Mac before typing more.";
  const invalidText = "Text not sent. Use printable characters only.";
  function reportDropped(message = "Screen out of date. Input discarded. Check the screen before continuing.") {
    dropped.textContent = localize(message);
    dropped.hidden = false;
  }
  const initial = "Verify your passkey to control this Mac for up to five minutes. Only you see this view in Reflexio.";
  const errors = {
    busy: "Finish other tasks and window sharing on the Mac, then reconnect.",
    locked: "Unlock the Mac locally before connecting.",
    sharing: "Check Screen Sharing in System Settings → General → Sharing on the Mac.",
    sharingTimeout: "Screen Sharing on the Mac didn’t respond in time. Wait a moment, then reconnect.",
    sharingClosed: "Apple Screen Sharing closed the connection during sign-in.",
    displayTimeout: "Signed in, but Screen Sharing didn’t send a display. Reconnect to try again.",
    displayIncomplete: "Signed in, but only part of the display arrived. Control stopped. Reconnect to try again.",
    signInTimeout: "Apple Screen Sharing didn’t confirm sign-in in time.",
    rejected: "Mac sign-in failed. Check your account and Screen Sharing access before reconnecting.",
    accessibility: "Allow Accessibility in Permissions on the Mac.",
    capture: "Allow Screen Recording in Permissions on the Mac.",
    local: "Someone used the Mac, so remote control stopped. You’re still signed in to chat. Verify your passkey to reconnect.",
    display: "The Mac display changed, so remote control stopped. Verify your passkey to reconnect.",
    interrupted: "Control interrupted. Check the Mac before repeating an action.",
    offline: "Lost contact with the Mac. Check the connection and try again.",
    ended: "Remote desktop ended. Verify your passkey to reconnect.",
  };
  const code = el("#desktopCode"), handoff = el("#desktopHandoff");
  const resume = handoff.querySelector("button"), hint = handoff.querySelector("span");
  let recoveryTicket = "", ticket = "";
  let live, generation = 0, point, pressedControl, monitor, waiting, approved = false;
  const scope = "Match the code on your phone before allowing it to view and control this Mac and its apps. Each connection requires your passkey.";
  function signInGrant(state, device, status, refresh) {
    const box = node("div"), on = !!device.signIn;
    box.className = "desktop-signin";
    const button = node("button", localize(on ? "Remove Mac sign-in" : "Allow Mac sign-in"));
    const help = localize(!state.sharing && !on ? errors.sharing :
      "After passkey and Mac sign-in, this phone can view and control Apple’s shared display while the Mac is locked. People nearby may see the screen. Disconnecting ends control. macOS decides when to lock the screen.");
    button.disabled = !on && (!state.sharing || state.desktop !== "ready");
    button.onclick = async () => {
      button.disabled = true;
      try {
        await request("sign-in-grant", {id:device.id, enabled:!on});
        await refresh();
      } catch {
        status.textContent = localize("Could not update devices. Try again.");
        button.disabled = false;
      }
    };
    box.append(node("p", help), button);
    return box;
  }
  function grantSwitch(state, device, status, refresh, standalone = false) {
    const toggle = node("input");
    toggle.type = "checkbox";
    toggle.className = "settings-switch";
    toggle.setAttribute("role", "switch");
    toggle.setAttribute("aria-label", localize("Remote desktop") + " · " + device.label);
    if (!standalone) toggle.setAttribute("aria-describedby", "desktopScope");
    toggle.checked = !!device.desktop;
    toggle.disabled = !toggle.checked && state.desktop !== "ready";
    toggle.onchange = async () => {
      const enabled = toggle.checked;
      toggle.checked = !enabled;
      toggle.disabled = true;
      try {
        await request("grant", {id:device.id, enabled});
        toggle.checked = enabled;
        await refresh();
      } catch { status.textContent = localize("Could not update devices. Try again."); }
      finally { toggle.disabled = !toggle.checked && state.desktop !== "ready"; }
    };
    const label = node("label", standalone ? device.name + " · " + device.label : localize("Remote desktop"));
    label.className = "desktop-grant";
    label.append(toggle);
    return label;
  }
  // Settings is removable. Keep the same local revocation path in core chat.
  async function manage() {
    const manager = node("dialog"), close = node("button", localize("Close"));
    const status = node("p", localize("Checking device access…"));
    manager.id = "desktopManager";
    const list = node("div");
    manager.append(node("strong", localize("Remote desktop")), status, list, close);
    close.onclick = () => manager.close();
    manager.onclose = () => manager.remove();
    document.body.append(manager);
    manager.showModal();
    async function refresh() {
      const {owner} = await (await api("/sharing")).json();
      list.replaceChildren();
      if (!owner?.devices?.length || !owner.desktop) {
        status.textContent = localize("Sign in on your phone using this Mac’s Reflexio passkey first.");
        return;
      }
      status.textContent = localize(scope);
      if (errors[owner.desktop]) list.append(node("p", localize(errors[owner.desktop])));
      for (const device of owner.devices) {
        list.append(grantSwitch(owner, device, status, refresh, true));
        if (device.desktop) list.append(signInGrant(owner, device, status, refresh));
      }
    }
    try { await refresh(); } catch { status.textContent = localize("Could not load devices."); }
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
      signal: AbortSignal.timeout(action === "frame" && fields.sequence ? 6000 : ["challenge", "start"].includes(action) ? 20000 : 8000),
      keepalive: action === "end" || action === "pause",
    });
    if (response.status === 403) throw Error("denied");
    if (!response.ok) throw Error(response.status >= 500 ? "unavailable" : "rejected");
    if (response.headers.get("Content-Type") === "image/jpeg") {
      const blob = await response.blob();
      const sequence = Number(response.headers.get("X-Reflexio-Sequence"));
      if (!Number.isSafeInteger(sequence) || sequence <= fields.sequence) throw Error("rejected");
      const age = Number(response.headers.get("X-Reflexio-Frame-Age-Ms"));
      if (!Number.isSafeInteger(age) || age < 0) throw Error("rejected");
      const remaining = response.headers.get("X-Reflexio-Remaining");
      return {state:"connected", sequence, age, remaining, image:blob.size ? blob : null, ready:response.headers.get("X-Reflexio-Ready") === "1"};
    }
    return response.json();
  }
  // Ask for a missing acknowledgment without ever resending the action.
  async function requestWithReceipt(action, fields) {
    const attempt = generation, initialView = view;
    const input = action === "input";
    const receipt = crypto.randomUUID();
    try {
      return await request(action, {...fields, receipt});
    } catch (error) {
      if (error.message === "denied" || error.message === "rejected") throw error;
      if (attempt !== generation) throw error;
      if (input) {
        if (view !== initialView || !live || pause || document.hidden) throw error;
        // Hide the old target and drop unsent edits. Require fresh pixels
        // before enabling any more input, even after confirmed delivery.
        discardInput(live);
        live.recovery++;
        intro.hidden = false;
        notice.textContent = localize("Reconnecting…");
      }
      for (const delay of [250, 750, 1500]) {
        await new Promise(resolve => setTimeout(resolve, delay));
        if (attempt !== generation || (input && view !== initialView)) throw error;
        if (pause) await pause.visible;
        if (attempt !== generation || document.hidden) throw error;
        let result;
        try {
          result = await request("progress", {receipt});
        } catch (failure) {
          if (failure.message === "denied" || failure.message === "rejected") throw failure;
          continue;
        }
        if (input) {
          if (view !== initialView) throw error;
          if (result.state === "connected" && result.sequence === fields.sequence + 1) return result;
        } else if (result.state !== "ended") return result;
      }
      throw error;
    }
  }
  async function release(session, notify = false) {
    const attempt = generation;
    // Explicit disconnect can cancel a handoff while the same end is pending.
    session.ending ??= request("end", {lease:session.lease}).catch(() => null);
    const result = await session.ending;
    session.ending = null;
    if (result?.state === "ended") return true;
    if (notify && generation === attempt) void showMessagePopup(localize("Couldn’t confirm disconnect. The connection will expire automatically."));
    return false;
  }
  function hidePhoneLogin(session) {
    if (!session.phoneLogin) return;
    session.phoneLogin = null;
    void window.webkit.messageHandlers.macLogin.postMessage({action:"close", lease:session.lease}).catch(() => {});
  }
  function clearLogin(session) {
    hidePhoneLogin(session);
    clearTimeout(session.timeout);
    session.port?.close();
    session.login?.remove();
    session.login = null;
  }
  const remaining = el("#desktopRemaining");
  let pause, view = 0;
  const sessionTime = el("#desktopTime");
  function clock(ms) {
    const seconds = Math.max(0, Math.ceil(ms / 1000));
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }
  function showRemaining() {
    remaining.textContent = clock(pause.until - Date.now());
  }
  function clearPause() {
    recovery.disabled = back.disabled = releasing;
    clearTimeout(pause?.timer);
    clearInterval(pause?.countdown);
    remaining.textContent = "";
    pause?.resolve();
    pause = null;
  }
  function discardInput(session) {
    viewport.removeAttribute("aria-busy");
    sessionTime.textContent = "";
    if (session.queue.length || point || pressedControl) reportDropped(session.queue[0]?.continuation ? partialText : undefined);
    session.queue.length = 0;
    clearTouches();
    point = pressedControl = null;
    controls.hidden = viewport.hidden = handoff.hidden = true;
    controls.querySelector(":focus")?.blur();
    resume.disabled = true;
    resume.blur();
    clearTyping();
    double.setAttribute("aria-pressed", "false");
  }
  function reset(message, {notify = false, expired = false} = {}) {
    viewport.removeAttribute("aria-busy");
    if (!dock.hidden && message !== initial && !expired) void showMessagePopup(localize(message));
    dock.hidden = chat.hidden = true;
    sessionTime.textContent = "";
    resetZoom();
    clearPause();
    generation++;
    if (message === initial) connect.textContent = localize("Start remote desktop");
    else if (live) connect.textContent = localize("Reconnect");
    if (live) {
      clearTimeout(live.timer);
      clearLogin(live);
      if (!live.ended) void release(live, notify);
      live.queue.length = 0;
      live = null;
    }
    clearTouches();
    point = pressedControl = null;
    URL.revokeObjectURL(image.src);
    image.removeAttribute("src");
    handoff.hidden = resume.hidden = true;

    dropped.hidden = true;
    keyboard.blur();
    clearTyping();
    double.setAttribute("aria-pressed", "false");
    zoom.setAttribute("aria-pressed", "false");
    controls.hidden = viewport.hidden = true;
    intro.hidden = connect.disabled = false;
    connect.hidden = !approved;
    title.textContent = mainDisplay;
    exit.textContent = localize("Close");
    notice.textContent = localize(message);
  }
  let releasing = false;
  let setupTopic;
  async function open(topic) {
    setupTopic = typeof topic === "string" ? topic : undefined;
    if (releasing || pause?.waking) return;
    if (!dock.hidden) {
      if (!recoveryTicket) return restore();
      // A waiting task needs its own scoped connection and fresh verification.
      const pending = recoveryTicket;
      const session = live;
      releasing = recovery.disabled = back.disabled = openButton.disabled = true;
      const ended = await release(session, true);
      releasing = recovery.disabled = back.disabled = openButton.disabled = false;
      if (live !== session) return;
      if (!ended) {
        if (pause && Date.now() >= pause.until) expirePause();
        return;
      }
      session.ended = true;
      reset(initial);
      if (pending !== recoveryTicket || document.hidden) return;
    }
    ticket = recoveryTicket;
    if (local) {
      const devices = el("#devicesNav");
      if (devices) devices.click();
      else void manage();
      return;
    }
    reset(initial);
    dialog.showModal();
    showSetup();
    if (approved) void start();
    else {
      const attempt = generation;
      void refreshDevices().then(() => {
        if (attempt === generation && dialog.open && approved) void start();
      });
    }
  }
  openButton.onclick = () => open();
  recovery.onclick = async () => {
    if (recoveryTicket || el("#stop").hidden || await stopChat({waitForEnd:true})) open();
  };
  // End control synchronously, before a pending input failure can consume the lease.
  function disconnect() {
    reset(initial, {notify:true});
    dialog.close();
  }
  exit.onclick = disconnect;
  dialog.oncancel = event => {
    event.preventDefault();
    disconnect();
  };
  dialog.onclose = () => {
    if (!dock.hidden || dialog.open) return; // A queued close event can arrive after reopening.
    clearInterval(waiting);
    waiting = undefined;
    if (live) reset(initial);
  };
  // The host still enforces the deadline. Expiry of a parked view cannot
  // cancel a separate task handoff already waiting for disconnect.
  function expirePause() {
    if (!releasing) leave();
  }
  function leave() {
    if (dialog.open || pause) {
      reset(errors.ended, {expired:true});
      dialog.close();
    }
  }
  // A single best-effort suspension. No background polling or stored credentials.
  function suspend() {
    if (pause) return;
    if (live?.finishing) return leave();
    view++;
    const park = !ticket && (live?.frame || (live?.login && live.pauseSetup));
    const seconds = ticket ? 10 : Number(timeout.value);
    let resolve;
    const visible = new Promise(done => { resolve = done; });
    const hold = pause = {visible, resolve, until:Date.now() + seconds * 1000,
      timer:setTimeout(expirePause, seconds * 1000)};
    if (!live) return;
    clearTimeout(live.timer);
    discardInput(live);
    live.recovery++;
    URL.revokeObjectURL(image.src);
    image.removeAttribute("src");
    if (live.login) live.login.hidden = true;
    hidePhoneLogin(live);
    chat.hidden = true;
    intro.hidden = false;
    notice.textContent = localize("Reconnecting…");
    if (park) {
      // Include transit time rather than promising time beyond the host deadline.
      const requested = Date.now();
      hold.result = request("pause", {lease:live.lease, seconds}).catch(() => null);
      hold.result.then(result => {
        if (pause !== hold) return;
        if (result?.state !== "paused") {
          const reason = errors[result?.state] || errors.offline;
          reset(live?.sending ? errors.interrupted : reason);
          return;
        }
        hold.until = Math.min(hold.until, requested + result.remaining * 1000);
        if (!dock.hidden) showRemaining();
        clearTimeout(hold.timer);
        hold.timer = setTimeout(expirePause, Math.max(0, hold.until - Date.now()));
      });
    }
  }
  async function restore() {
    const hold = pause;
    if (!hold || hold.waking || releasing || document.hidden) return;
    if (Date.now() >= hold.until) return leave();
    if (hold.result) {
      hold.waking = recovery.disabled = back.disabled = true;
      const parked = await hold.result;
      if (pause !== hold) return;
      if (document.hidden) { hold.waking = recovery.disabled = back.disabled = false; return; }
      const result = parked?.state === "paused"
        ? await request("wake", {lease:live.lease}).catch(() => null) : null;
      if (pause !== hold) return;
      hold.waking = recovery.disabled = back.disabled = false;
      if (result?.state === "busy") {
        toChat();
        void showMessagePopup(localize("Wait for the current task to finish and try again."));
        return;
      }
      if (result?.state !== "connected" || document.hidden || Date.now() >= hold.until) {
        leave();
        if (!document.hidden) void showMessagePopup(localize(errors.ended));
        return;
      }
    }
    dock.hidden = true;
    if (!dialog.open) dialog.showModal();
    clearPause();
    if (live?.exchange) void live.exchange();
    else if (live) void pump(live);
  }
  function toChat() {
    if (!pause) suspend();
    if (!pause) return;
    dock.hidden = false;
    showRemaining();
    pause.countdown ??= setInterval(showRemaining, 1000);
    dialog.close();
    showChat();
  }
  chat.onclick = toChat;
  back.onclick = restore;
  el("#endPausedDesktop").onclick = disconnect;
  document.addEventListener("visibilitychange", () => {
    if (!dialog.open) {
      if (pause && Date.now() >= pause.until) expirePause();
      return;
    }
    if (document.hidden) suspend();
    else void restore();
  });
  window.addEventListener("pagehide", leave);

  async function readFrame(session) {
    const {lease, sequence} = session;
    const initialView = view;
    const zoomed = scale > 1;
    const mode = zoomed ? "zoomQuality" : "fitQuality";
    const preferred = zoomed || innerWidth >= 760 ? "native" : "balanced";
    let quality = session[mode] || preferred;
    // Only reads can recover. Require a fresh picture before making the controls live again.
    const retries = [250, 500, 1000, 2000];
    let delay = 0;
    while (true) {
      if (delay) {
        await new Promise(resolve => setTimeout(resolve, delay));
        if (session !== live) throw Error("ended");
        if (pause) await pause.visible;
        if (session !== live || document.hidden) throw Error("ended");
        if (initialView !== view) return null;
      }
      try {
        // Include transfer and decode time in the age of the picture a gesture targets.
        const requestedAt = performance.now();
        const missing = viewport.hidden || !image.hasAttribute("src");
        // Empty polls don't measure image transfer speed. Try one real picture
        // when still, so a transient slowdown doesn't leave text blurry.
        const probe = !delay && session.idle >= 5 && !session.probed && !session.queue.length &&
          (quality !== preferred || session.imageTime >= 2000);
        if (probe) {
          session.probed = true;
          quality = preferred;
        }
        const packet = await request("frame", {lease, sequence, binary:true, zoomed,
          compact:quality !== "native", detail:quality === "balanced", refresh:!!delay || missing || probe,
          freshView:session.recovery || undefined});
        // Screen Sharing may need a new capture even on the last network retry.
        if (packet.state === "refreshing") {
          if (session !== live || initialView !== view) return null;
          // The Mac is still responding. Waiting for pixels does not renew
          // the host lease, which bounds recovery and checks revocation.
          // A stale picture cannot be a target for new or queued gestures.
          discardInput(session);
          intro.hidden = false;
          notice.textContent = localize("Opening the shared display…");
          delay = 250;
          continue;
        }
        return {...packet, requestedAt, mode, quality, probe};
      } catch (error) {
        if (session !== live || error.message === "denied" || error.message === "rejected") throw error;
        if (initialView !== view) return null;
        quality = "small";
        // Only a read failed. Cancel unsent keys, never retry an input request.
        discardInput(session);
        if (!delay && initialView === view) session.recovery++;
        if (!retries.length) break;
        delay = retries.shift();
        connect.hidden = true;
        intro.hidden = false;
        notice.textContent = localize("Reconnecting…");
      }
    }
    return initialView === view ? {state:"offline"} : null;
  }
  function displayFrame(blob) {
    const previous = image.src;
    image.src = URL.createObjectURL(blob);
    URL.revokeObjectURL(previous);
    return image.decode();
  }
  async function pump(session) {
    if (session.busy || session.finishing || point || session !== live || pause || document.hidden) return;
    const requestedView = view;
    session.busy = true;
    clearTimeout(session.timer);
    const start = performance.now();
    // Keep input ordered. A lost response must never replay a key, click or Resume.
    // Sustained typing must still get fresh visual feedback within the host's input window.
    // A new capture cannot renew a gesture made against an old picture.
    const head = session.queue[0];
    if (head && start - head.frame.requestedAt > inputWindow(head.command)) {
      discardInput(session);
    }
    // Drain keys from the previous picture and complete queued submissions
    // before refreshing. Start earlier on slow links, reserving delivery time
    // for the queue and a following key when typing isn't already coalesced.
    const next = session.queue[0];
    const target = next?.frame;
    let refresh = false;
    if (target && !isTap(next.command) && target === session.frame && session.sequence !== target.sequence &&
        (target.submitted || !session.queue.some(item => item.command.kind === "return"))) {
      const age = start - target.requestedAt;
      const windowMs = 3000 - target.readTime;
      const writes = session.queue.length + (next.batched ? 0 : 1);
      // Give discrete edits (such as Backspace) a full window after display.
      const due = next.command.kind === "text" ? Math.min(1100, windowMs / 2) : 1100 + target.readTime;
      refresh = age >= due && age + writes * session.writeTime < windowMs;
    }
    const input = refresh ? null : session.queue.shift();
    try {
      session.sending = !!input;
      const packet = input ? await requestWithReceipt("input", {
        lease:session.lease, sequence:session.sequence, frame:input.frame.sequence, input:input.command, reportStale:true,
        verifyTap:isTap(input.command) || undefined,
      }) : await readFrame(session);
      session.sending = false;
      if (session !== live) return;
      if (input && isTap(input.command)) viewport.removeAttribute("aria-busy");
      if (input) session.writeTime = performance.now() - start;
      if (!packet) {
        session.busy = false;
        return pump(session);
      }
      if (input && packet.state === "stale") {
        // The Mac rejected the input before dispatch. Never replay it or the
        // following keys (especially Return) against a different picture.
        discardInput(session);
        reportDropped(input.continuation ? partialText :
          packet.reason === "unsupportedText" ? invalidText :
          isTap(input.command) ? "Tap not sent. Check the updated screen and try again." : undefined);
        session.sequence = packet.sequence;
        session.busy = false;
        return pump(session);
      }
      if (packet.state === "paused" && requestedView !== view) {
        if (input) reportDropped();
        session.busy = false;
        return pump(session);
      }
      if (packet.state !== "connected") return reset(errors[packet.state]);
      session.sequence = packet.sequence;
      // A discarded key must not rearm the slow read that caused it to expire.
      if (input) session.probed = false;
      if (input?.command.kind === "return") input.frame.submitted = true;
      // Consume any in-flight acknowledgement, but never display pre-switch pixels.
      if (packet.image && requestedView === view) {
        try { await displayFrame(packet.image); }
        catch (error) { if (requestedView === view) throw error; }
        if (session !== live) return;
      }
      if (requestedView !== view) {
        session.busy = false;
        return pump(session);
      }
      // A shared picture can predate even a fast, empty poll. Leave room
      // for input delivery and never give a cached picture a new lifetime.
      const capturedAt = input ? 0 : packet.requestedAt - (packet.age || 0);
      const age = performance.now() - capturedAt;
      const budget = 3000 - age;
      // Slow downloads can still support host-verified taps. Never stretch
      // the keyboard deadline or make an expired shared capture interactive.
      if (!input && budget <= 250 && (age >= tapWindow - 250 || packet.age >= 2750 ||
          (session.queue.length && !isTap(session.queue[0].command)))) {
        discardInput(session);
        session.idle = 0;
        // The Mac is responding. Let its existing lease bound recovery.
        if (performance.now() - packet.requestedAt >= 1000) {
          // Recover controls quickly first. If even the later native probe
          // expires, try the middle size before settling for the smallest.
          session[packet.mode] = packet.probe && packet.mode === "zoomQuality" ? "balanced" : "small";
        }
        intro.hidden = false;
        notice.textContent = localize("Reconnecting…");
        session.busy = false;
        return pump(session);
      }
      if (!input && packet.remaining != null && Number.isFinite(Number(packet.remaining))) {
        sessionTime.textContent = clock(Number(packet.remaining) * 1000 - (performance.now() - packet.requestedAt));
      }
      if (packet.image) {
        intro.hidden = true;
        controls.hidden = !!session.finishing;
        viewport.hidden = false;
        el("#desktopTimeout").hidden = chat.hidden = Boolean(ticket);
        exit.textContent = localize("Disconnect");
      }
      if (!input) {
        const elapsed = performance.now() - packet.requestedAt;
        // An empty poll can be much quicker than the next picture after typing.
        if (packet.image) {
          session.imageTime = elapsed;
          // Give a still picture more time, but keep typing responsive on slow links.
          // The first capture also pays for opening the display. Let the
          // next frame measure sustained throughput before cutting detail.
          const slow = elapsed >= (packet.probe || !session.frame ? 2000 : 1000);
          // A 1440px fit image could be larger than a small Mac's native
          // image. Only use the intermediate fallback for a zoomed picture.
          const intermediate = packet.quality === "native" && packet.mode === "zoomQuality" &&
            (budget > 250 || packet.probe);
          session[packet.mode] = slow ? (intermediate ? "balanced" : "small") : packet.quality;
          if (packet.probe && !slow) session.probed = false;
        }
        session.frame = {sequence:packet.sequence, requestedAt:capturedAt,
          readTime:Math.max(elapsed, session.imageTime)};
        session.idle = packet.image ? 0 : session.idle + 1;
        handoff.hidden = !ticket || viewport.hidden;
        if (!handoff.hidden) {
          hint.textContent = localize(packet.ready ? "Return control to Reflexio." : "Waiting for provider access");
          resume.hidden = !packet.ready;
          resume.disabled = !!session.queue.length || !!session.finishing;
        }
      }
      session.busy = false;
      // Include transfer time in idle polling. If a read alone takes a third
      // of the three-second target window, retain the full idle gap for input
      // instead of immediately blocking it behind another long read.
      const elapsed = performance.now() - start;
      let interval = Math.max(35, 100 - elapsed);
      if (session.idle >= 5) {
        const period = document.activeElement === keyboard ? 400 : 1000;
        interval = elapsed >= 1000 ? 1000 : Math.max(35, period - elapsed);
      }
      if (!input) interval = Math.min(interval, Math.max(35, budget - 500));
      session.timer = setTimeout(() => pump(session), session.queue.length || input ? 0 : interval);
    } catch {
      if (live === session) reset(errors.interrupted);
    }
  }
  // A held press can finish after recovery. Require a new gesture on
  // the refreshed controls while preserving keyboard and voice activation.
  function onPress(button, action) {
    let space;
    button.onkeydown = key => {
      if (key.repeat && (key.key === " " || key.key === "Enter")) key.preventDefault();
      else if (key.key === " ") space = pressedControl = {button};
    };
    button.onkeyup = key => {
      if (key.key !== " ") return;
      if (!space || pressedControl !== space) key.preventDefault();
      else pressedControl = null;
      space = null;
    };
    button.onpointerdown = () => { pressedControl = {button, frame:live?.frame}; };
    button.onpointercancel = () => { pressedControl = null; };
    button.onclick = event => {
      const press = pressedControl;
      pressedControl = null;
      const pointer = event.detail || event.pointerType;
      if (pointer && press?.button !== button) return;
      return action(pointer ? press.frame : live?.frame);
    };
  }
  onPress(resume, async () => {
    const session = live;
    if (!session || session.finishing || point || session.queue.length || resume.disabled || resume.hidden) return;
    resume.disabled = true;
    // Finish the current read before returning control. Never race a queued gesture.
    session.finishing = true;
    controls.hidden = true;
    while (session === live && session.busy) await new Promise(resolve => setTimeout(resolve, 25));
    if (session !== live) return;
    clearTimeout(session.timer);
    try {
      const result = await request("resume", {lease:session.lease, sequence:session.sequence});
      if (session !== live) return;
      if (result.state === "resumed") { session.ended = true; dialog.close(); }
      else reset(errors[result.state]);
    } catch {
      if (session === live) {
        dialog.close();
        void showMessagePopup(localize("Couldn’t confirm Resume. Check the chat before trying again."));
      }
    }
  });
  // A rejected or unconfirmed credential needs a manual correction.
  let manualMacLogin = false;
  function signIn(session, {viewer, offer, account}, startView) {
    title.textContent = localize("Mac · Screen Sharing");
    const native = session.pauseSetup && window.webkit?.messageHandlers?.macLogin;
    const frame = session.login = node("iframe");
    // A late start reply can predate revocation during a switch.
    frame.hidden = startView !== view;
    frame.title = localize("Mac sign-in");
    frame.setAttribute("sandbox","allow-scripts");
    frame.allow = "camera 'none'; microphone 'none'; geolocation 'none'; clipboard-read 'none'; clipboard-write 'none'";
    const {port1,port2} = new MessageChannel();
    session.port = port1;
    session.timeout = setTimeout(() => reset(errors.interrupted), 8000);
    // Serialize the one submission with heartbeats. Never retry a sign-in.
    let pending;
    async function exchange() {
      if (session !== live || session.busy || pause || document.hidden) return;
      clearTimeout(session.timer);
      const requestedView = view;
      session.busy = true;
      if (pending && pending.view !== view) return reset(errors.ended);
      const response = pending?.data;
      if (response) session.signedIn = true;
      pending = undefined;
      try {
        const result = await requestWithReceipt("sign-in", {lease:session.lease, sequence:session.sequence, response});
        if (session !== live) return;
        session.busy = false;
        if (result.state === "paused" && requestedView !== view && !response) {
          if (!pause) void exchange();
          return;
        }
        session.sequence = result.sequence;
        if (result.state === "waiting" && !response) {
          if (requestedView !== view) return exchange();
          if (session.login && frame.hidden) {
            if (native) showPhoneLogin();
            else port1.postMessage(view);
          }
          session.timer = setTimeout(exchange, pending ? 0 : 3000);
        } else if (result.state === "opening" || result.state === "verifying") {
          if (result.state === "opening" && !session.opening) {
            session.opening = true;
            notice.textContent = localize("Opening the shared display…");
          }
          session.timer = setTimeout(exchange, 250);
        } else if (result.state === "connected" && session.signedIn) {
          manualMacLogin = false;
          session.exchange = null;
          clearLogin(session);
          notice.textContent = localize("Opening the shared display…");
          void pump(session);
        } else reset(errors[result.state]);
      } catch { if (session === live) reset(errors.interrupted); }
    }
    session.exchange = exchange;
    port1.onmessage = ({data}) => {
      if (session !== live || !session.login || session.signedIn) return;
      if (data === true) {
        clearTimeout(session.timeout);
        exit.textContent = localize("Disconnect");
        if (frame.hidden) return void exchange();
        intro.hidden = true;
        session.timer = setTimeout(exchange, 3000);
      } else if (typeof data === "number") {
        // Expose the form only after it knows which view may submit.
        if (data !== view || pause || document.hidden) return;
        frame.hidden = false;
        intro.hidden = true;
      } else if (typeof data?.response === "string") {
        if (frame.hidden || document.hidden || data.view !== view) return reset(errors.ended);
        pending = {data:data.response, view};
        clearLogin(session);
        notice.textContent = localize("Verifying Mac sign-in…");
        intro.hidden = false;
        clearTimeout(session.timer);
        void exchange();
      } else reset(errors.interrupted);
    };
    function showPhoneLogin() {
      if (pause || document.hidden || session.phoneLogin) return;
      frame.hidden = false;
      const current = view;
      const opening = session.phoneLogin = native.postMessage({action:"open", lease:session.lease, manual:manualMacLogin ? "yes" : "no"});
      opening.catch(() => null).then(response => {
        if (session !== live || opening !== session.phoneLogin || current !== view) return;
        session.phoneLogin = null;
        if (!response) return leave();
        manualMacLogin = true;
        port2.postMessage({response, view:current});
      });
    }
    if (native) {
      clearTimeout(session.timeout);
      exit.textContent = localize("Disconnect");
      if (frame.hidden) void exchange();
      else {
        showPhoneLogin();
        session.timer = setTimeout(exchange, 3000);
      }
      return;
    }
    frame.onload = () => {
      if (session === live) frame.contentWindow.postMessage({offer, account, view, acknowledgeView:true, labels:{
        title:frame.title, name:localize("Mac account name"), password:localize("Mac password"),
        hint:localize("Use Password AutoFill or enter your Mac login. The lock screen may ask again. macOS may lock the Mac on disconnect or leave it unlocked."),
        submit:localize("Sign in"),
      }}, "*", [port2]);
    };
    frame.srcdoc = viewer;
    dialog.append(frame);
  }
  connect.onclick = start;
  async function start() {
    // A previous task may finish stopping after the phone has left the app.
    // Keep Start available instead of requesting verification in the background.
    if (document.hidden) return;
    if (!ticket && !el("#stop").hidden) { notice.textContent = localize(errors.busy); return; }
    const attempt = ++generation;
    let verifying = false;
    connect.hidden = connect.disabled = true;
    notice.textContent = localize("Connecting…");
    try {
      const challenge = await request("challenge", {sharedDisplay:true});
      if (pause) await pause.visible;
      if (generation !== attempt) return;
      if (document.hidden) return reset(initial);
      if (challenge.state) return reset(errors[challenge.state]);
      verifying = true;
      const response = await navigator.credentials.get({publicKey:
        PublicKeyCredential.parseRequestOptionsFromJSON(challenge.publicKey)});
      if (pause) await pause.visible;
      if (generation !== attempt) return;
      if (document.hidden) return reset(initial);
      verifying = false;
      notice.textContent = localize(challenge.signIn ? "Connecting to Screen Sharing…" : "Waiting for the Mac…");
      const startView = view;
      const result = await requestWithReceipt("start", {response, signIn:challenge.signIn, ticket:ticket || undefined,setupTopic});
      if (pause) await pause.visible;
      if (generation !== attempt || document.hidden) {
        if (result.lease) void release(result);
        if (generation === attempt) leave();
        return;
      }
      if (!result.lease) return reset(errors[result.state]);
      live = {lease: result.lease, pauseSetup:result.pauseSetup, recovery:view - startView, sequence: 0, queue: [], idle:0};
      if (result.displays > 1) title.textContent = localize("Mac · All displays");
      if (result.viewer && challenge.signIn) signIn(live, result, startView);
      else void pump(live);
    } catch (error) {
      if (generation !== attempt) return;
      if (verifying) {
        reset("Passkey verification didn’t finish. Try again.");
        notice.textContent += " " + localize("If verification fails, retry and choose your device passcode if offered. Your device may require biometrics.");
      } else if (error.message === "denied") reset("Access denied. Check Remote desktop in Devices on the Mac.");
      else reset(errors.offline);
    }
  }
  function send(command, frame = live?.frame) {
    if (!live || live.finishing || viewport.hidden || pause || document.hidden) return;
    // Reserve room for the whole paste before sending its first part. Avoid
    // allocating an unbounded array for a clipboard full of text.
    const typing = command.kind === "text";
    const letters = typing && command.text.length <= 2 * textPacket * queueLimit
      ? Array.from(command.text) : null;
    const packets = letters ? Math.ceil(letters.length / textPacket) : 1;
    if (typing && (!letters || live.queue.length + packets > queueLimit)) {
      reportDropped("Text not sent. Try a shorter paste.");
      return;
    }
    if (live.queue.length >= queueLimit || performance.now() - frame.requestedAt > inputWindow(command)) {
      // Nothing in this queue has been sent. Drop it and refresh on the same lease.
      discardInput(live);
      reportDropped();
      void pump(live);
      return;
    }
    if (isTap(command)) viewport.setAttribute("aria-busy", "true");
    resume.disabled = true;
    dropped.hidden = true;
    live.idle = 0;
    if (letters) preview("text", command.text);
    const tail = live.queue.at(-1);
    if (letters && tail?.command.kind === "text" && tail.frame === frame &&
        Array.from(tail.command.text).length + letters.length <= textPacket) {
      tail.command.text += command.text;
      tail.batched = true;
    } else if (packets > 1) {
      for (let i = 0; i < letters.length; i += textPacket) {
        const text = letters.slice(i, i + textPacket).join("");
        live.queue.push({command:{kind:"text", text}, frame, batched:true, continuation:i > 0});
      }
    } else live.queue.push({command, frame});
    void pump(live);
  }
  function toggle(button) {
    const on = button.getAttribute("aria-pressed") !== "true";
    button.setAttribute("aria-pressed", String(on));
    return on;
  }
  const touches = new Map();
  let scale = 1, pinch;
  function clearTouches() {
    touches.clear();
    pinch = null;
  }
  function resetZoom() {
    scale = 1;
    image.style.width = "";
  }
  function magnify(next, x, y, dx = 0, dy = 0) {
    const rect = image.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const u = (x - dx - rect.left) / rect.width;
    const v = (y - dy - rect.top) / rect.height;
    if (live && (scale > 1) !== (next > 1)) {
      live.idle = 0;
      live.probed = false;
    }
    scale = Math.max(1, Math.min(12, next));
    image.style.width = (scale * 100) + "%";
    zoom.setAttribute("aria-pressed", String(scale > 1));
    const resized = image.getBoundingClientRect();
    viewport.scrollBy(resized.left + u * resized.width - x, resized.top + v * resized.height - y);
  }
  onPress(zoom, () => {
    const rect = viewport.getBoundingClientRect();
    magnify(scale > 1 ? 1 : 4, rect.left + rect.width / 2, rect.top + rect.height / 2);
    if (live) void pump(live);
  });
  onPress(double, () => toggle(double));
  function fingers() {
    const [a,b] = touches.values();
    return {x:(a.x+b.x)/2, y:(a.y+b.y)/2, distance:Math.max(1, Math.hypot(a.x-b.x, a.y-b.y))};
  }
  viewport.onpointerdown = event => {
    if (!event.isTrusted || !live || live.finishing || pause || !live.frame) return;
    viewport.setPointerCapture(event.pointerId);
    const start = {x:event.clientX, y:event.clientY, id:event.pointerId, frame:live.frame,
      pendingTap:viewport.hasAttribute("aria-busy")};
    touches.set(event.pointerId, start);
    if (touches.size === 1 && event.isPrimary) {
      point = event.target === image ? start : null;
    } else {
      // No finger in a pinch may turn into a remote tap or scroll.
      point = null;
      if (touches.size === 2) pinch = fingers();
    }
  };
  viewport.onpointermove = event => {
    const previous = touches.get(event.pointerId);
    if (!previous) return;
    const x = event.clientX, y = event.clientY;
    touches.set(event.pointerId, {x,y});
    if (touches.size === 2 && pinch) {
      const pair = fingers();
      magnify(scale * pair.distance / pinch.distance, pair.x, pair.y, pair.x-pinch.x, pair.y-pinch.y);
      pinch = pair;
    } else if (touches.size === 1 && scale > 1) {
      if (point && Math.hypot(x-point.x, y-point.y) <= 8) return;
      point = null;
      viewport.scrollBy(previous.x-x, previous.y-y);
    }
  };
  viewport.onpointercancel = () => {
    clearTouches();
    point = null;
    if (live) void pump(live);
  };
  viewport.onpointerup = event => {
    touches.delete(event.pointerId);
    if (!point || point.id !== event.pointerId) {
      if (!touches.size && live) void pump(live);
      return;
    }
    const start = point;
    point = null;
    const rect = image.getBoundingClientRect();
    const delta = Math.round(event.clientY - start.y);
    const scroll = Math.abs(delta) > 8;
    // A repeat can span either a download or the original acknowledgement.
    // Release must restart the pump even when this touch produces no input.
    if ((!scroll && start.pendingTap) || (scale > 1 && (scroll || Math.abs(event.clientX - start.x) > 8))) {
      if (live) void pump(live);
      return;
    }
    const kind = scroll ? "scroll" : double.getAttribute("aria-pressed") === "true" ? "double" : "tap";
    double.setAttribute("aria-pressed", "false");
    send({kind, x:(start.x-rect.left)/rect.width, y:(start.y-rect.top)/rect.height,
      delta:Math.max(-600, Math.min(600, delta))}, start.frame);
  };
  // The phone can't know whether a remote field is a password field. Never
  // retain masked characters, even for a later reveal. Echo new keys only.
  const echo = el("#desktopEcho");
  function clearTyping() {
    echo.textContent = keyboard.value = "";
    reveal.setAttribute("aria-pressed", "false");
  }
  reveal.addEventListener("pointerdown", event => event.preventDefault());
  onPress(reveal, () => {
    const show = reveal.getAttribute("aria-pressed") !== "true";
    clearTyping();
    reveal.setAttribute("aria-pressed", String(show));
    keyboard.focus();
  });
  const segmenter = Intl.Segmenter && new Intl.Segmenter(undefined, {granularity:"grapheme"});
  function characters(text) {
    return segmenter ? Array.from(segmenter.segment(text), part => part.segment) : Array.from(text);
  }
  function preview(kind, text = "") {
    if (kind !== "text" && kind !== "backspace") return clearTyping();
    // Segment across events so an accent or emoji modifier can extend
    // the last character. In masked mode the previous text is only bullets.
    const letters = characters(echo.textContent + text);
    if (kind === "backspace") letters.pop();
    echo.textContent = reveal.getAttribute("aria-pressed") === "true"
      ? letters.slice(-1024).join("") : "•".repeat(Math.min(letters.length, 1024));
    echo.scrollLeft = echo.scrollWidth;
  }
  keyboard.onblur = clearTyping;
  keyboard.oninput = event => {
    if (event.isComposing) return;
    const text = keyboard.value;
    keyboard.value = "";
    if (!event.isTrusted || !text || pause || viewport.hidden) return;
    // Match the Mac's printable-text boundary. An unsupported character
    // must never turn a local edit into a failed remote command.
    if (/[^\p{L}\p{M}\p{N}\p{P}\p{S} ]/u.test(text)) {
      reportDropped(invalidText);
      return;
    }
    send({kind:"text", text});
  };
  keyboard.onkeydown = event => {
    const kind = {Enter:"return", Backspace:"backspace", Tab:"tab", ArrowUp:"up", ArrowDown:"down", ArrowLeft:"left", ArrowRight:"right"}[event.key];
    if (kind && event.isTrusted && !event.isComposing && !event.shiftKey) {
      event.preventDefault();
      preview(kind);
      send({kind});
    }
  };
  controls.querySelectorAll("[data-remote-key]").forEach(button => {
    // Keep the iPhone keyboard and its preview in place for accessory keys.
    button.addEventListener("pointerdown", event => event.preventDefault());
    onPress(button, frame => {
      const kind = button.dataset.remoteKey;
      preview(kind);
      send({kind}, frame);
    });
  });
  function hostStatus(result) {
    banner.hidden = !result.active;
    // A verified viewer may suggest navigation only. The owner still opens
    // and reviews the plan on the host. Never call settings APIs by relay.
    const button = el("#remoteSetup");
    button.hidden = !result.active || !result.setupTopic;
    button.dataset.topic = result.setupTopic || "";
  }
  banner.querySelector("button").onclick = async () => {
    try {
      hostStatus(await request("end"));
    } catch {
      showMessagePopup(localize("Couldn’t disconnect. Move the mouse on this Mac to stop control."));
    }
  };
  let recovering = false;
  function recover(needed, requestId = "") {
    recoveryTicket = needed ? requestId : "";
    if (dialog.open && ticket && ticket !== recoveryTicket && !live?.finishing) {
      // Stop, expiry or provider completion invalidated this specific handoff.
      ticket = "";
      leave();
      void showMessagePopup(localize("This request is no longer waiting. Check the chat."));
    }
    recovering = needed;
    recovery.hidden = !approved || !needed;
  }
  return {open, recover, scope, grantSwitch, signInGrant, presence(state) {
    if (local && typeof state.desktopActive === "boolean") {
      banner.hidden = !state.desktopActive;
      monitor ??= setInterval(async () => {
        try { hostStatus(await request("status")); }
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
      if (changed && !approved && pause) leave();
      openButton.hidden = false;
      recover(recovering, recoveryTicket);
      if (dialog.open && (changed || !approved)) {
        if (changed && !approved) reset(initial);
        showSetup();
      }
    }
  }};
};
