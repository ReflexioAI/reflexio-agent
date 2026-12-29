/* exported createLiveCompanion */
function createLiveCompanion({bridge, post, el, draft, localize, showMessagePopup, canShare, busy,
  voiceService, stopReading, session, workingContext, pageLabel, sendSpeech, finishSpeech}) {
  const choose = el("#liveChoose"), picker = el("#livePicker"), options = el("#liveOptions");
  const strip = el("#liveStrip"), label = el("#liveLabel"), image = el("#liveImage");
  const pause = el("#livePause"), voice = el("#liveVoice"), caption = el("#liveCaption");
  const modes = [{
    name: "gmail", label: "Gmail",
    start: /^(?:(?:can|could|would) you )?(?:please[, ]+)?(?:open|launch|go to|navigate to|bring up) (?:(?:the |my )?(?:google chrome|chrome|browser)[,. ]+(?:and |then )*(?:open |go to |navigate to )?)?(?:my )?g[ -]?mail\b/i,
    exit: /^(?:exit|leave|stop) g[ -]?mail mode[.!]?$/i,
  }];
  let selection, active, microphone, reading, opening = false, overlay = false;
  const request = (action, params = {}) => post("/window-share", {action, ...params});
  // An inline editor on a hidden page may still have the open attribute.
  const dialogOpen = (contextual = microphone?.detached) => [...document.querySelectorAll("dialog[open]")].some(dialog =>
    dialog.getClientRects().length && !(contextual && dialog.matches("#taskEditor:not(.quick), #dashboardDrawer")));
  const occupied = () => !el("#attachment").hidden || !el("#voiceBar").hidden;
  const offscreen = () => !microphone?.detached && ((document.hidden && !microphone?.locked) || el("#chat").hidden ||
    (!microphone?.standalone && el("#companionBar").hidden));

  // Keep the original composer, transcript and approval controls. Only their
  // presentation changes when the same window floats above another app.
  const chat = el("#chat"), bar = el("#companionBar"), dismiss = el("#dismissReply");
  const activity = el("#runActivity"), placeholder = draft.placeholder;
  let dismissed, lastHeight;
  function fit() {
    if (bar.hidden) return;
    const height = dialogOpen() || document.querySelector(":popover-open") ? 490 :
      Math.ceil(chat.getBoundingClientRect().height) + (el("#commandMenu").hidden ? 0 : 260);
    if (height !== lastHeight || innerHeight > height) {
      lastHeight = height;
      void bridge.request("fit", height);
    }
  }
  const size = new ResizeObserver(fit), layers = new MutationObserver(fit);
  function showTurn(run, pending) {
    if (bar.hidden) return;
    chat.classList.toggle("show-turn", !!pending || (!!run && run !== dismissed));
    choose.disabled = !el("#stop").hidden || !!selection;
    choose.title = localize(el("#stop").hidden ? "Share" : "Finish the current task, recording or attachment first.");
    dismiss.hidden = !!pending;
  }
  dismiss.onclick = () => {
    dismissed = el("#stop").dataset.run;
    chat.classList.remove("show-turn");
    void bridge.request("clear");
  };
  function panel(open) {
    size.disconnect();
    layers.disconnect();
    document.removeEventListener("toggle", fit, true);
    window.removeEventListener("resize", fit);
    document.body.classList.toggle("companion", open);
    bar.hidden = el("#expandChat").hidden = !open;
    draft.placeholder = open ? localize("Ask Reflexio") + "…" : placeholder;
    if (open) {
      draft.before(stage, activity);
      dismissed = el("#stop").hidden ? el("#stop").dataset.run : undefined;
      showTurn(el("#stop").dataset.run, chat.querySelector('[data-kind=browser_request] button:enabled'));
      lastHeight = 0;
      size.observe(chat);
      layers.observe(document.body, {subtree: true, attributeFilter: ["open", "popover"]});
      layers.observe(el("#commandMenu"), {attributeFilter: ["hidden"]});
      document.addEventListener("toggle", fit, true);
      window.addEventListener("resize", fit);
    } else {
      el("#chatFind").before(stage);
      el("#controlRecovery").before(activity);
      dismiss.hidden = true;
      chat.classList.remove("show-turn");
    }
  }

  function suspend(reason = "", {keepVoice = false} = {}) {
    const previous = active;
    active = null;
    if (previous) {
      clearTimeout(previous.timer);
      void request("stop", {key: previous.key}).catch(() => {});
      void bridge.request("clear");
    }
    image.removeAttribute("src");
    image.hidden = true;
    pause.textContent = localize("Resume");
    label.textContent = localize("Paused");
    el("#shareReason").textContent = reason || localize("Sharing paused");
    strip.title = el("#shareReason").textContent;
    strip.setAttribute("aria-haspopup", "dialog");
    strip.setAttribute("aria-label", strip.title);
    strip.dataset.state = "paused";
    if (keepVoice && microphone) updateStage(microphone);
    else stopVoice();
  }

  function unshare(keepVoice = false) {
    selection = null;
    if (actions.open) actions.close();
    suspend("", {keepVoice});
    strip.hidden = true;
    choose.hidden = false;
    choose.disabled = !el("#stop").hidden;
  }

  async function poll(job) {
    const timeout = setTimeout(() => {
      if (active === job) suspend(localize("Sharing timed out. Check the connection."), {keepVoice: true});
    }, 3000);
    try {
      const panel = await bridge.request("panel");
      if (active !== job) return;
      if (!panel || offscreen()) return unshare();
      const frame = await request("poll", {key: job.key, revision: job.revision, panel});
      if (active !== job) return;
      if (frame.image) {
        if (!job.revision) void bridge.request("avoid", frame.bounds);
        job.revision = frame.revision;
        image.src = "data:image/png;base64," + frame.image;
        image.hidden = false;
      }
      if (frame.point) {
        const [x, y, width, height] = frame.bounds;
        const size = frame.point.length === 4 ?
          [Math.ceil(frame.point[2] * width / 100), Math.ceil(frame.point[3] * height / 100)] : [];
        await bridge.request("point", Math.round(x + frame.point[0] * width / 100),
          Math.round(y + frame.point[1] * height / 100), ...size);
      } else if (job.marked) await bridge.request("clear");
      job.marked = !!frame.point;
      if (active === job) job.timer = setTimeout(() => void poll(job), 420);
    } catch (error) {
      if (active === job) suspend(error.message, {keepVoice: true});
    } finally {
      clearTimeout(timeout);
    }
  }

  async function start(windowChoice) {
    choose.disabled = strip.disabled = true;
    selection = windowChoice;
    el("#shareTitle").textContent = windowChoice.title;
    if (microphone) updateStage(microphone);
    try {
      const {key} = await request("start", {key: windowChoice.id});
      if (selection !== windowChoice || offscreen()) {
        await request("stop", {key});
        return;
      }
      active = {key, revision: ""};
      choose.hidden = true;
      strip.hidden = false;
      strip.dataset.state = "live";
      // macOS lists “App — Document - App”. Put the document in the short label.
      const [app, ...parts] = windowChoice.title.split(" — ");
      const title = parts.join(" — ");
      label.textContent = (title.endsWith(" - " + app) ? title.slice(0, -app.length - 3) : title) || app;
      el("#shareReason").textContent = "";
      strip.removeAttribute("aria-haspopup");
      strip.title = localize("Stop sharing") + " · " + windowChoice.title;
      strip.setAttribute("aria-label", strip.title);
      pause.textContent = localize("Pause");
      if (overlay) suspend("", {keepVoice: true});
      else void poll(active);
    } catch (error) {
      if (selection === windowChoice) {
        if (microphone) {
          choose.hidden = true;
          strip.hidden = false;
          suspend(error.message, {keepVoice: true});
        } else unshare();
        void showMessagePopup(error.message);
      }
    } finally {
      choose.disabled = !el("#stop").hidden;
      strip.disabled = false;
    }
  }
  const actions = el("#shareActions"), confirm = picker.querySelector('[value="share"]');
  let listing;
  choose.onclick = async () => {
    if (occupied()) return showMessagePopup(localize("Finish the current recording or attachment first."));
    const token = listing = {};
    confirm.disabled = true;
    confirm.hidden = el("#liveWindows").hidden = !canShare;
    options.replaceChildren(new Option(localize("Loading…")));
    options.disabled = true;
    el("#shareError").textContent = "";
    el("#shareOnce").hidden = !!microphone;
    picker.querySelector('[value="dictate"]').hidden = el("#dictate").hidden;
    picker.returnValue = "";
    picker.showModal();
    if (!canShare) return;
    try {
      const choices = await request("list");
      if (listing !== token || !picker.open || offscreen()) return;
      if (!choices.length) throw new Error(localize("Open a supported Mac app with a visible, titled window first."));
      options.replaceChildren(...choices.map(item => new Option(item.title, item.id)));
      options.disabled = confirm.disabled = false;
    } catch (error) {
      if (listing !== token) return;
      options.replaceChildren();
      el("#shareError").textContent = error.message;
    }
  };
  picker.onclose = () => {
    listing = null;
    if (picker.returnValue === "share" && !confirm.disabled && !offscreen()) {
      void start({id: options.value, title: options.selectedOptions[0].text});
    }
  };
  function manageShare(event) {
    event.preventDefault();
    if (selection) actions.showModal();
  }
  actions.querySelector(".close-icon").onclick = () => actions.close();
  strip.oncontextmenu = manageShare;
  strip.onkeydown = event => {
    if (event.shiftKey && event.key === "F10") manageShare(event);
  };
  strip.onclick = event => {
    if (!active) return manageShare(event);
    // Speech begun while looking at a window cannot become an unscoped command.
    if (microphone) {
      if (microphone.blocks.length) microphone.discard = 7;
      resetTurn(microphone);
    }
    unshare(true);
  };
  pause.onclick = () => {
    actions.close();
    if (active) suspend("", {keepVoice: true});
    else if (selection) void start(selection);
  };
  el("#liveEnd").onclick = () => unshare(!!active);

  const stage = el("#voiceStage"), speaker = el("#voiceSpeaker"), bars = el("#voiceBars");
  const status = el("#composerStatus");
  const playback = voiceService.playback(() => {
    reading = null;
    if (microphone) notice(microphone, localize("Audio playback failed"));
  });
  function notice(job, message = "") {
    if (message || (job.notice && status.textContent === job.notice)) status.textContent = message;
    job.notice = message;
  }
  for (let i = 0; i < 31; i++) {
    const bar = document.createElement("i");
    bar.style.setProperty("--peak", (0.35 + 0.65 * Math.sin(Math.PI * i / 30)) *
      (0.45 + 0.55 * Math.cos(i * 0.78) ** 2));
    bar.style.animationDelay = -i * 0.115 + "s";
    bars.append(bar);
  }
  function silence() {
    playback.stop();
    reading = null;
  }
  // A rejected send leaves the generated text in the composer. Keep it in the
  // error dialog for review, without blocking the next utterance or retrying it.
  function submissionError(spoken) {
    // Detached speech never enters the composer. Recover the transcript
    // directly, including after a failed correction to a running turn.
    if (spoken) return message => message + "\n\n" + spoken;
    const job = microphone;
    if (!job?.submitting) return;
    const text = draft.value;
    return message => {
      if (job !== microphone || draft.value !== text) return message;
      silence();
      draft.value = "";
      draft.dispatchEvent(new Event("input", {bubbles: true}));
      return message + "\n\n" + text;
    };
  }
  function voiceState(job) {
    const stop = el("#stop");
    if (!job.stream) return "starting";
    // Losing a shared window must never turn a scoped voice command into
    // an unscoped request. Stay muted until the user resumes the share.
    if (overlay || (selection && !active) || occupied() || dialogOpen()) return "paused";
    if (document.querySelector(
      '#hostApproval:not([hidden]), #previewDock[data-pending-frame], ' +
      '#previewDock:not([hidden]), section[data-kind="browser_request"] button:not([disabled])')) return "paused";
    if (job.boundary && job.pending) return "transcribing";
    if (job.voiced >= 2 && job.quiet < 3) return "user";
    return playback.state() || (busy() || !stop.hidden ? "working" : "listening");
  }
  // Use a modal so the browser keeps focus inside the review, makes other
  // pages inert and restores the active control when the review ends.
  const review = document.createElement("dialog");
  review.className = "companion-review";
  review.setAttribute("aria-label", localize("Companion"));
  review.oncancel = event => {
    event.preventDefault();
    stopVoice();
  };
  function showReview(request) {
    if (request && !review.open) {
      chat.before(review);
      review.append(chat);
      review.showModal();
      request.tabIndex = -1;
      request.focus();
    } else if (!request && review.open) {
      review.close();
      review.replaceWith(chat);
    }
  }
  function updateStage(job) {
    if (job !== microphone) return;
    const failure = el("#stop[data-failed]")?.dataset.run;
    if (failure && failure !== job.previousFailure) {
      job.previousFailure = failure;
      silence();
      if (job.redirect) resetTurn(job);
    }
    if (reading?.pending && performance.now() >= reading.playAt) {
      const text = reading.pending;
      reading.said += text;
      reading.pending = "";
      playback.say(text);
    }
    const state = voiceState(job);
    // An approval pauses capture independently of a reply still playing.
    const paused = state === "paused";
    const display = paused && playback.state() === "speaking" ? "speaking" : state;
    const running = !el("#stop").hidden;
    const target = (job.detached && !job.locked && (document.hasFocus() ? pageLabel() : job.app)) || "Companion";
    showReview(job.detached && chat.hidden && chat.querySelector(
      '#hostApproval:not([hidden]), section[data-kind="browser_request"]:has(button:enabled)'));
    if (paused === job.paused && display === stage.dataset.state && job.displayedMode === job.mode &&
        job.target === target && running === job.running && job.displayedNotice === job.notice) return;
    job.displayedNotice = job.notice;
    job.target = target;
    job.running = running;
    job.displayedMode = job.mode;
    if (job.mode) stage.dataset.mode = job.mode.label;
    else delete stage.dataset.mode;
    stage.dataset.state = display;
    if (paused !== job.paused && job.stream) {
      job.paused = paused;
      voiceButton(true, paused);
      // Discard speech straddling an approval, including pending transcripts.
      resetTurn(job);
      for (const track of job.stream.getTracks()) track.enabled = !job.paused;
      if (job.paused && job.standalone && !overlay) void bridge.request("present");
    }
    const labels = {starting: "Starting microphone…", listening: "Listening…", user: "You",
      transcribing: "Transcribing…", working: "Waiting for reply…", paused: "Paused",
      preparing: "Preparing voice…", speaking: "Reflexio"};
    speaker.textContent = (job.mode ? job.mode.label + " · " : "") + localize(labels[display]);
    if (job.detached) void bridge.request("status", {state:display, label:speaker.textContent,
      target, running, notice:job.notice, theme:document.documentElement.dataset.theme,
      stop:localize("Stop"), end:localize("End voice")});
  }
  function stopVoice() {
    opening = false;
    silence();
    const job = microphone;
    microphone = null;
    stage.hidden = true;
    for (const button of document.querySelectorAll(".spoken-phrase button")) button.disabled = false;
    choose.hidden = !!selection;
    if (job) {
      if (job.call) void request("voice-end", {key: job.call}).catch(() => {});
      clearTimeout(job.heartbeat);
      notice(job);
      cancelBoundary(job);
      clearInterval(job.refresh);
      clearTimeout(job.visibility);
      clearTimeout(job.startup);
      job.approvals?.disconnect();
      job.abort.abort();
      void job.reader?.cancel().catch(() => {});
      job.stream?.getTracks().forEach(track => track.stop());
      job.processor?.disconnect();
      void job.context?.close();
    }
    voiceButton(false);
    caption.hidden = true;
    caption.textContent = "";
    showReview(null);
    // Cancel a pending load before a second start can acquire a panel.
    if (job?.presenting) void bridge.request("end-panel");
    if (job?.detached) {
      el("#openCompanion").setAttribute("aria-pressed","false");
      void bridge.request("restore");
    }
    if (job?.compact) {
      panel(false);
      void bridge.request("restore");
    }
  }
  function end() {
    if (picker.open) picker.close("cancel");
    unshare();
  }

  // Stream speech in complete clauses. Never read an earlier turn or tool output.
  function reply(rows) {
    if (!microphone || !reading) return;
    const run = rows.findLast(row => row.kind === "started")?.run;
    if (!run || run === reading.before) return;
    const prompt = rows.findLast(row => row.run === run && ["user", "direction"].includes(row.kind));
    if (prompt?.data !== reading.prompt) {
      reading.pending = "";
      return;
    }
    if (reading.run && reading.run !== run) return silence();
    reading.run = run;
    const final = rows.findLast(row => row.kind === "assistant" && row.run === run);
    // A correction may reach the journal just before the superseded draft clears.
    const delegated = rows.some(row => row.run === run && row.kind === "tool_started" &&
      ["delegate", "workflow"].includes(row.data));
    const text = final?.data ?? rows.findLast(row => row.kind === "draft")?.data ?? "";
    if ((!final && (reading.redirect || delegated)) || !text || !text.startsWith(reading.said)) {
      reading.pending = "";
      return;
    }
    if (final && microphone.detached && finishSpeech(reading.ref, text)) {
      reading = null;
      return;
    }
    if (!final && microphone.detached && text.startsWith("/settings")) return;
    const tail = text.slice(reading.said.length);
    // A streaming chunk can end at the dot in a domain or decimal.
    const clause = final ? tail : tail.match(/^[\s\S]*(?:\.\s|[!?。！？](?:\s|$))/u)?.[0];
    if (clause) {
      reading.said += clause;
      playback.say(clause);
    }
    // Allow a brief gap for the next token. Repainting the same draft
    // must not postpone playback indefinitely.
    const pending = !final && text.endsWith(".") ? text.slice(reading.said.length) : "";
    if (pending !== reading.pending) {
      reading.pending = pending;
      reading.playAt = performance.now() + 400;
    }
    if (final) reading = null;
  }

  function listeningLabel(job) {
    return (job.mode ? job.mode.label + " · " : "") + localize("Listening…");
  }

  function cancelBoundary(job) {
    clearTimeout(job.boundary?.timer);
    job.boundary = null;
  }

  function resetTurn(job) {
    cancelBoundary(job);
    caption.removeAttribute("data-interim");
    caption.textContent = listeningLabel(job);
    job.domain = "";
    job.preview = "";
    job.apps = [];
    job.lead = [];
    job.blocks = [];
    job.quiet = job.voiced = 0;
  }

  function commit(job, boundary, text) {
    if (microphone !== job || job.boundary !== boundary || job.paused) return;
    resetTurn(job);
    if (!text) return;
    if (/^((stop|end|exit) (voice|companion)( chat| mode)?|(return|go back) to (the )?(main )?chat)[.!]?$/i.test(text))
      return stopVoice();
    const stop = el("#stop");
    if (offscreen()) return stopVoice();
    // The same task may have completed during recognition. Its correction
    // is now a follow-up. Never redirect a different run or replay a failure.
    const completed = job.companion && job.redirect && stop.hidden && !stop.hasAttribute("data-failed");
    if (job.run !== stop.dataset.run || (job.redirect === stop.hidden && !completed) ||
        (!job.detached && draft.value) || occupied() || busy() || dialogOpen() ||
        (job.detached && !job.locked && !job.redirect && JSON.stringify(job.ref) !== JSON.stringify(workingContext()))) {
      return showMessagePopup(text);
    }
    if (job.locked && !stop.hidden) return;
    if (job.companion && job.redirect && /^(stop|cancel)[.!]?$/i.test(text)) {
      if (!stop.hidden) stop.click();
      return;
    }
    if (job.mode?.exit.test(text)) {
      job.mode = null;
      caption.textContent = listeningLabel(job);
      choose.hidden = false;
      return;
    }
    if (!job.detached) {
      draft.value = text;
      draft.dispatchEvent(new Event("input", {bubbles: true}));
    }
    if (text.startsWith("/")) return stopVoice();
    reading = {before: stop.hidden ? stop.dataset.run : "", said: "", prompt: text, ref:job.ref,
      redirect: !stop.hidden, run: stop.hidden ? null : stop.dataset.run};
    if (!job.companion && !active && !job.mode && stop.hidden && canShare) {
      const mode = modes.find(item => item.start.test(text));
      if (mode) {
        job.mode = {...mode, key: mode.name + ":" + crypto.randomUUID()};
        caption.textContent = listeningLabel(job);
        choose.hidden = true;
      }
    }
    job.submitting = true;
    try { if (job.detached) void sendSpeech(text); else draft.form.requestSubmit(); } finally { job.submitting = false; }
  }

  // A quiet stretch starts recognition, not a send. Keep recording while the
  // recognizer runs. A new syllable invalidates both the result and its timer.
  async function transcribe(job, boundary) {
    job.pending = true;
    const blocks = job.blocks;
    const pcm = new Int16Array(blocks.length * 2048);
    blocks.forEach((block, i) => pcm.set(block, i * 2048));
    try {
      const text = await voiceService.transcribe(pcm, job.abort.signal,
        boundary ? "live" : "live-preview", {domain: job.domain, apps: job.apps, preview: job.preview});
      if (microphone !== job || job.blocks !== blocks || (boundary && boundary !== job.boundary)) return;
      caption.toggleAttribute("data-interim", !!text);
      caption.textContent = text || listeningLabel(job);
      if (!boundary) {
        job.preview = text;
        return;
      }

      // A completed clause may identify a site across a thinking pause.
      // Don't feed uncertain preview spellings back into the recognizer.
      job.domain = text.match(/(?<![\w@.])[a-zA-Z]{3,24}(?=\.[a-z]{2,10}\b)/)?.[0];
      const words = text.replace(/[\s\p{P}]+$/gu, "");
      const filler = /^(?:(?:and|or|but|an|u[mh]+|er+|i mean)\b[\s,]*|然后|那个|嗯|呃)+$/iu.test(words);
      const unfinished = filler || /(?:\b(?:and|or|but|because|then|u[mh]+|i mean|let me think)|然后|还有|那个|嗯|呃)$/iu.test(words);
      // Measure silence from the audio, including time spent decoding. Leave
      // room for a correction when the speaker trails off mid-thought.
      const pause = unfinished ? 3200 : /[?？]$/u.test(text) ? 700 :
        /[.!。！]$/u.test(text) ? 1000 : 1600;
      const delay = pause - (performance.now() - boundary.at);
      boundary.timer = setTimeout(() => commit(job, boundary, filler ? "" : text), Math.max(0, delay));
    } catch (error) {
      // Previews are optional. A failed final discards this recording only.
      if (boundary && microphone === job && job.blocks === blocks && boundary === job.boundary) {
        resetTurn(job);
        notice(job, error.message);
      }
    } finally {
      job.pending = false;
      if (microphone === job && job.boundary && job.boundary !== boundary) {
        void transcribe(job, job.boundary);
      }
    }
  }

  // 128 ms blocks. Retain two quiet blocks ahead of the onset for soft consonants.
  function audio(job, samples) {
    if (microphone !== job || job.paused || job.locking) return;
    const level = Math.sqrt(samples.reduce((sum, v) => sum + v * v, 0) / samples.length);
    const loud = level > Math.max(job.blocks.length ? 0.003 : 0.005, job.noise * 1.8);
    if (!loud && !job.blocks.length) job.noise += (level - job.noise) * 0.2;
    if (job.boundary) {
      if (!loud) return;
      cancelBoundary(job);
    }
    if (loud) bars.style.setProperty("--level", Math.min(1, level * 11));
    if ((job.mode || job.discard) && !job.blocks.length) {
      // Never steer an in-flight action or queue a send before the draft is visible.
      if (busy() || !el("#stop").hidden || job.discard) {
        // Discard the entire utterance, including any tail after the action finishes.
        job.discard = loud ? 7 : Math.max(0, (job.discard || 0) - 1);
        if (job.mode) caption.textContent = job.mode.label + " · " + (el("#runActivity").hidden ? localize("Waiting for reply…") : el("#runActivity").textContent);
        return;
      }
      if (!job.pending) caption.textContent = listeningLabel(job);
    }
    if (loud) job.voiced++;
    const block = voiceService.pcm16(samples);
    if (!loud && !job.blocks.length) {
      job.lead.push(block);
      if (job.lead.length > 2) job.lead.shift();
      return;
    }
    if (loud && job.voiced === 2) {
      // Locked calls can't redirect an active turn. Keep its answer audible.
      if (!job.locked || !job.redirect) silence();
      if (job.companion && !job.redirect && !job.locked) {
        job.focus = null;
        job.ref = job.detached ? workingContext() : undefined;
        job.app = null;
        const blocks = job.blocks;
        // Local only. A late observation cannot migrate to another utterance.
        if (!job.ref) void request("focus", {key: session()}).then(result => {
          if (job.blocks !== blocks) return;
          job.focus = result.key;
          job.app = result.app;
          job.apps = result.apps;
        }).catch(() => {});
      }
    }
    if (loud && !job.blocks.length) {
      notice(job);
      job.blocks.push(...job.lead);
      job.lead = [];
      const stop = el("#stop");
      job.run = stop.dataset.run;
      job.redirect = !stop.hidden;
      caption.textContent = listeningLabel(job);
    }
    job.blocks.push(block);
    job.quiet = loud ? 0 : job.quiet + 1;
    if (job.blocks.length > 230) {
      resetTurn(job);
      job.discard = 7;
      notice(job, localize("Please pause between requests. No message was sent."));
    } else if (job.quiet >= 4) {
      if (job.voiced < 2) return resetTurn(job);
      job.boundary = {at: performance.now() - job.quiet * 128};
      if (!job.pending) void transcribe(job, job.boundary);
    } else if (loud && !job.pending && job.blocks.length % 12 === 0) void transcribe(job);
  }

  // Creating an output AudioContext can block the renderer longer than a
  // window-share heartbeat. Read the microphone track directly when available.
  async function readTrack(job) {
    const block = new Float32Array(2048);
    let index = 0, phase = 0, total = 0, count = 0;
    while (microphone === job) {
      const {value: frame, done} = await job.reader.read();
      if (done) break;
      try {
        const channels = frame.numberOfChannels;
        const samples = new Float32Array(frame.numberOfFrames);
        frame.copyTo(samples, {planeIndex: 0, format: "f32-planar"});
        if (channels > 1) {
          const plane = new Float32Array(samples.length);
          for (let c = 1; c < channels; c++) {
            frame.copyTo(plane, {planeIndex: c, format: "f32-planar"});
            for (let i = 0; i < samples.length; i++) samples[i] += plane[i];
          }
        }
        // Average into the same 16 kHz blocks used for endpoint detection.
        // Carry the fractional position across device buffers (e.g. 44.1 kHz).
        for (const sample of samples) {
          phase += 16000;
          total += sample / channels;
          count++;
          while (phase >= frame.sampleRate) {
            phase -= frame.sampleRate;
            block[index++] = total / count;
            if (index === block.length) {
              audio(job, block);
              index = 0;
            }
            if (phase < frame.sampleRate) total = count = 0;
          }
        }
      } finally {
        frame.close();
      }
    }
    if (microphone === job) stopVoice();
  }

  voice.hidden = !navigator.mediaDevices?.getUserMedia || !window.AudioContext;
  async function confirmVoice(shortcut = false) {
    if (shortcut && localStorage.voiceShortcutConsent === "yes") return true;
    const message = shortcut
      ? localize("This shortcut starts listening in a new chat. Pausing sends your words or redirects a running task. Replies play aloud. Press the shortcut again or say “End voice” to stop.")
      : localize("Speak in short turns. Click the waveform or the message box, or say “End voice” to stop. After a pause, your words are sent to chat or redirect the current task. Replies play aloud on supported devices. Use headphones to prevent feedback. Saying “Open Gmail” starts Gmail mode in connected Chrome. A separate send command can send a draft to yourself.");
    const accepted = await showMessagePopup(message, localize("Start voice chat"));
    if (accepted && shortcut) localStorage.voiceShortcutConsent = "yes";
    return accepted;
  }
  // macOS can hide the app without a BrowserWindow hide event. With
  // background throttling disabled, document.hidden also stays false.
  async function checkVisibility(job) {
    const visible = await bridge.request("visible").catch(() => false);
    if (microphone !== job) return;
    if (!visible && !job.locked && !job.locking) return end();
    job.visibility = setTimeout(() => checkVisibility(job), 250);
  }
  async function checkCall(job) {
    clearTimeout(job.heartbeat);
    const attempt = job.checking = Symbol();
    // A stalled local service must not leave an unattended microphone open.
    job.heartbeat = setTimeout(() => { if (microphone === job) end(); }, 4000);
    const status = await request("voice-check", {key: job.call}).catch(() => null);
    if (microphone !== job || job.checking !== attempt) return;
    if (!status || ((job.locked || job.locking) && !status.locked)) return end();
    if (status.locked && !job.locked) {
      silence();
      resetTurn(job);
      if (!job.stream) return end();
      job.apps = job.focus = job.ref = job.app = null;
      job.locked = true;
      job.locking = false;
    }
    clearTimeout(job.heartbeat);
    job.heartbeat = setTimeout(() => checkCall(job), 1000);
  }
  async function startVoice(source = "panel") {
    if (microphone || opening) return stopVoice();
    const standalone = source !== "panel";
    if (occupied() || (draft.value && (source !== "companion" || !bridge.onPanelAction)) || (selection && (standalone || !active))) return showMessagePopup(
      localize("Finish your draft or resume sharing first."));
    window.speechSynthesis?.getVoices();
    opening = true;
    const accepted = standalone || await confirmVoice();
    if (!accepted || !opening || (source !== "companion" && el("#chat").hidden) || (!standalone && offscreen())) {
      opening = false;
      return;
    }
    opening = false;
    const job = microphone = {abort: new AbortController(), lead: [], blocks: [], noise: 0, quiet: 0, voiced: 0,
      standalone, paused: false, companion: source === "companion"};
    stopReading();
    stage.hidden = job.companion && !!bridge.onPanelAction;
    for (const button of document.querySelectorAll(".spoken-phrase button")) button.disabled = true;
    // Bringing a background window forward refocuses its last text field.
    // Keep that focus event distinct from a user switching to typing.
    if (standalone && (!job.companion || !bridge.onPanelAction)) {
      el("#endVoice").focus({preventScroll: true});
    }
    job.previousFailure = document.querySelector("#stop[data-failed]")?.dataset.run;
    voiceButton(true);
    caption.hidden = false;
    caption.removeAttribute("data-interim");
    updateStage(job);
    try {
      if (standalone) {
        // A global shortcut can start while the main window is minimized.
        job.presenting = job.companion && !!bridge.onPanelAction;
        const shown = await bridge.request("present", job.companion ? "companion" : "chat");
        job.presenting = false;
        if (microphone !== job) {
          if (shown === "floating" && !microphone) void bridge.request("restore");
          return;
        }
        if (!shown) return stopVoice();
        if (shown === "detached") {
          job.detached = true;
          stage.hidden = true;
          el("#openCompanion").setAttribute("aria-pressed","true");
          job.target = null;
          updateStage(job);
        }
        if (shown === "floating") {
          job.compact = true;
          panel(true);
          choose.hidden = true;
        }
      }
      if (job.companion && bridge.onScreenLock) {
        const call = await request("voice-start", {key: session() || ""});
        if (microphone !== job) {
          void request("voice-end", {key: call.key}).catch(() => {});
          return;
        }
        job.call = call.key;
        void checkCall(job);
      }
      void checkVisibility(job);
      job.startup = setTimeout(() => {
        if (microphone !== job) return;
        stopVoice();
        void showMessagePopup(localize("Microphone unavailable. Check your audio input and try again."));
      }, 20000);
      const stream = await voiceService.microphone({live: true});
      if (microphone !== job) return stream.getTracks().forEach(track => track.stop());
      job.stream = stream;
      const track = stream.getAudioTracks?.()[0];
      if (track && window.MediaStreamTrackProcessor) {
        job.reader = new window.MediaStreamTrackProcessor({track}).readable.getReader();
        void readTrack(job).catch(() => {
          if (microphone === job) stopVoice();
        });
      } else {
        const context = job.context = new AudioContext({sampleRate: 16000, sinkId: {type: "none"}});
        const processor = job.processor = context.createScriptProcessor(2048, 1, 1);
        processor.onaudioprocess = e => audio(job, e.inputBuffer.getChannelData(0));
        context.createMediaStreamSource(stream).connect(processor);
        processor.connect(context.destination);
        await context.resume();
      }
      if (microphone === job) {
        clearTimeout(job.startup);
        caption.textContent = listeningLabel(job);
        job.approvals = new MutationObserver(() => updateStage(job));
        // Application dialogs live outside #chat. Mute before the next audio callback.
        job.approvals.observe(document.body, {childList: true, subtree: true,
          attributeFilter: ["hidden", "open", "disabled", "data-failed", "data-pending-frame"]});
        job.refresh = setInterval(() => updateStage(job), 100);
        updateStage(job);
      }
    } catch (error) {
      if (microphone === job) {
        stopVoice();
        void showMessagePopup(error.detail?.error ? localize(error.detail.error) :
          localize("Allow microphone access to record."));
      }
    }
  }
  function voiceButton(on, paused = false) {
    voice.querySelector("span").textContent = localize(on ? (paused ? "Paused" : "Mic on") : "Voice");
    voice.setAttribute("aria-pressed", String(on));
    voice.title = localize(on ? "End voice" : "Start voice chat");
    voice.setAttribute("aria-label", voice.title);
  }
  voiceButton(false);
  voice.onclick = () => startVoice();
  el("#endVoice").onclick = () => { stopVoice(); draft.focus(); };
  function useKeyboard() {
    if (microphone) stopVoice();
  }
  // A focused composer can receive a pointer or a keystroke without a new focus event.
  draft.addEventListener("pointerdown", useKeyboard);
  // A dialog may restore focus to the previous element as it closes.
  draft.addEventListener("focus", () => { if (!microphone?.paused) useKeyboard(); });
  draft.addEventListener("beforeinput", useKeyboard);
  document.addEventListener("keydown", event => {
    if (microphone && event.key === "Escape" && !event.defaultPrevented && !dialogOpen()) {
      event.preventDefault();
      stopVoice();
    }
  });
  new MutationObserver(() => {
    if (offscreen()) end();
    if (chat.hidden && !bar.hidden) {
      panel(false);
      void bridge.request("close");
    }
  }).observe(chat, {attributes:true, attributeFilter:["hidden"]});
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && !microphone?.detached && !microphone?.locked && !microphone?.locking) end();
  });
  bridge.onScreenLock?.(() => {
    const job = microphone;
    if (!job?.call || !job.stream) return end();
    if (job.locked || job.locking) return;
    job.locking = true;
    silence();
    resetTurn(job);
    void checkCall(job);
  });
  bridge.onHidden?.(end);
  bridge.onPanelAction?.(action => {
    if (!microphone?.detached) return;
    if (action === "end") stopVoice();
    if (action === "stop" && !el("#stop").hidden) el("#stop").click();
  });
  bridge.onOverlay?.(shown => {
    overlay = shown;
    if (shown && active) suspend("", {keepVoice: true});
    if (microphone) updateStage(microphone);
  });
  window.addEventListener("pagehide", end);
  return {panel, showTurn, end, silence, submissionError, dialogOpen, confirmShortcut: () => confirmVoice(true),
    startShortcut: () => startVoice("shortcut"), startCompanion: () => startVoice("companion"),
    detached: () => !!microphone?.detached,
    workingContext: () => microphone?.submitting && !microphone.locked ? microphone.ref : undefined,
    computerOnly: () => !!microphone?.companion && (!microphone.detached || microphone.submitting),
    call: () => microphone?.call ? {voice_call: microphone.call, locked_voice: !!microphone.locked} : {},
    focusKey: () => microphone?.submitting && !microphone.redirect && microphone.focus,
    task: () => microphone?.submitting && microphone.mode?.key, listening: () => !!microphone, reply, key: () => active?.key};
}
