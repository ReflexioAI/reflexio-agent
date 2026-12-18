/* exported createLiveCompanion */
function createLiveCompanion({bridge, api, post, el, draft, localize, showMessagePopup, canShare, busy}) {
  const choose = el("#liveChoose"), picker = el("#livePicker"), options = el("#liveOptions");
  const strip = el("#liveStrip"), label = el("#liveLabel"), image = el("#liveImage");
  const pause = el("#livePause"), voice = el("#liveVoice"), caption = el("#liveCaption");
  const modes = [{
    name: "gmail", label: "Gmail",
    start: /^(?:(?:can|could|would) you )?(?:please[, ]+)?(?:open|launch|go to|navigate to|bring up) (?:(?:the |my )?(?:google chrome|chrome|browser)[,. ]+(?:and |then )*(?:open |go to |navigate to )?)?(?:my )?g[ -]?mail\b/i,
    exit: /^(?:exit|leave|stop) g[ -]?mail mode[.!]?$/i,
  }];
  let selection, active, microphone, reading, speaking = false, opening = false;
  const request = (action, params = {}) => post("/window-share", {action, ...params});
  // An inline editor on a hidden page may still have the open attribute.
  const dialogOpen = () => [...document.querySelectorAll("dialog[open]")].some(dialog => dialog.getClientRects().length);
  const occupied = () => !el("#attachment").hidden || !el("#voiceBar").hidden;
  const offscreen = () => (document.hidden && !microphone?.compact) || el("#chat").hidden ||
    (!microphone?.standalone && el("#companionBar").hidden);

  function suspend(reason = "") {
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
    label.textContent = reason || localize("Sharing paused");
    label.title = label.textContent;
    strip.dataset.state = "paused";
    stopVoice();
  }

  function unshare() {
    selection = null;
    suspend();
    strip.hidden = true;
    choose.hidden = !canShare;
  }

  async function poll(job) {
    const timeout = setTimeout(() => {
      if (active === job) suspend(localize("Sharing timed out. Check the connection."));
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
        await bridge.request("point", Math.round(x + frame.point[0] * width / 100),
          Math.round(y + frame.point[1] * height / 100));
      } else if (job.marked) await bridge.request("clear");
      job.marked = !!frame.point;
      if (active === job) job.timer = setTimeout(() => void poll(job), 420);
    } catch (error) {
      if (active === job) suspend(error.message);
    } finally {
      clearTimeout(timeout);
    }
  }

  async function start(windowChoice) {
    pause.disabled = true;
    selection = windowChoice;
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
      label.textContent = localize("Sharing") + " · " + windowChoice.title;
      label.title = label.textContent;
      pause.textContent = localize("Pause");
      await poll(active);
    } catch (error) {
      if (selection === windowChoice) {
        unshare();
        void showMessagePopup(error.message);
      }
    } finally {
      pause.disabled = false;
    }
  }
  choose.hidden = !canShare;
  choose.onclick = async () => {
    if (occupied()) return showMessagePopup(localize("Finish the current recording or attachment first."));
    choose.disabled = true;
    try {
      const choices = await request("list");
      if (offscreen()) return;
      if (!choices.length) return showMessagePopup(localize("Open a supported Mac app with a visible, titled window first."));
      options.replaceChildren(...choices.map(item => new Option(item.title, item.id)));
      picker.returnValue = "";
      picker.onclose = () => {
        if (picker.returnValue === "share" && !offscreen()) void start(choices[options.selectedIndex]);
      };
      picker.showModal();
    } catch (error) {
      void showMessagePopup(error.message);
    } finally {
      choose.disabled = false;
    }
  };
  pause.onclick = () => active ? suspend() : start(selection);
  el("#liveEnd").onclick = unshare;

  function silence() {
    if (speaking) window.speechSynthesis.cancel();
    speaking = false;
    reading = null;
  }
  function iconState(job) {
    const stop = el("#stop");
    const failed = stop.hasAttribute("data-failed") && stop.dataset.run !== job.previousFailure;
    if (failed || occupied() || dialogOpen()) return job.standalone ? "stop" : "off";
    if (active || document.querySelector(
      '#hostApproval:not([hidden]), #previewDock[data-pending-frame], ' +
      '#previewDock:not([hidden]), section[data-kind="browser_request"] button:not([disabled])')) return "off";
    return window.speechSynthesis?.speaking ? "speaking" :
      busy() || !stop.hidden || job.finishing ? "working" : "listening";
  }

  function pauseMicrophone(job) {
    if (job.paused) return;
    job.paused = true;
    for (const track of job.stream.getTracks()) track.enabled = false;
    // An utterance straddling a permission decision must never become a command.
    job.blocks = [];
    job.quiet = job.voiced = 0;
    job.finishing = false;
  }

  async function updateIcon(job) {
    if (job !== microphone) return;
    const state = iconState(job);
    if (state === "stop") return stopVoice();
    if (job.standalone && state === "off") pauseMicrophone(job);
    if (job.painting || (state === job.state && (!job.paused || state === "off"))) return;
    job.painting = true;
    job.compact = true;
    try {
      const shown = await bridge.request("voice", state);
      if (microphone !== job) return;
      if (!shown) return stopVoice();
      job.state = state;
      job.compact = state !== "off";
      if (job.standalone && job.compact) {
        // A second approval can arrive while the native window is being created.
        const current = iconState(job);
        if (current === "stop") return stopVoice();
        if (current === "off") return pauseMicrophone(job);
        if (job.paused) {
          job.paused = false;
          for (const track of job.stream.getTracks()) track.enabled = true;
          caption.textContent = listeningLabel(job);
        }
      }
    } catch {
      if (job === microphone) stopVoice();
    } finally {
      job.painting = false;
    }
  }
  function stopVoice() {
    opening = false;
    silence();
    const job = microphone;
    microphone = null;
    document.body.classList.remove("voice-companion");
    choose.hidden = !canShare || !!active;
    if (job) {
      clearInterval(job.icon);
      job.approvals?.disconnect();
      if (job.compact) void bridge.request("voice", "off");
      job.abort.abort();
      void job.reader?.cancel().catch(() => {});
      job.stream?.getTracks().forEach(track => track.stop());
      job.processor?.disconnect();
      void job.context?.close();
    }
    voice.textContent = localize("Voice chat");
    voice.setAttribute("aria-pressed", "false");
    caption.hidden = true;
    caption.textContent = "";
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
    if (prompt?.data !== reading.prompt) return;
    if (reading.run && reading.run !== run) return silence();
    reading.run = run;
    const final = rows.findLast(row => row.kind === "assistant" && row.run === run);
    // A correction may reach the journal just before the superseded draft clears.
    const delegated = rows.some(row => row.run === run && row.kind === "tool_started" &&
      ["delegate", "workflow"].includes(row.data));
    if (!final && (reading.redirect || delegated)) return;
    const text = final?.data ?? rows.findLast(row => row.kind === "draft")?.data ?? "";
    if (!text || !text.startsWith(reading.said)) return;
    const tail = text.slice(reading.said.length);
    const clause = final ? tail : tail.match(/^[\s\S]*[.!?。！？](?:\s|$)/u)?.[0];
    if (clause && window.speechSynthesis) {
      const localVoice = window.speechSynthesis.getVoices().find(v => v.localService &&
        v.lang.startsWith(document.documentElement.lang.split("-")[0]));
      if (!localVoice && final && !window.speechSynthesis.getVoices().length) {
        if (reading.waiting) return;
        const pending = reading;
        pending.waiting = true;
        window.speechSynthesis.addEventListener?.("voiceschanged", () => {
          if (reading === pending) reply(rows);
        }, {once: true});
        return;
      }
      if (localVoice) {
        // Keep offsets in the original reply, but don't read formatting aloud.
        const spoken = clause.replace(/\*\*([^*\n]+)\*\*/gu, "$1").replace(/`([^`\n]+)`/gu, "$1");
        const utterance = new SpeechSynthesisUtterance(spoken);
        utterance.voice = localVoice;
        speaking = true;
        window.speechSynthesis.speak(utterance);
        reading.said += clause;
      }
    }
    if (final) reading = null;
  }

  function listeningLabel(job) {
    return (job.mode ? job.mode.label + " · " : "") + localize("Listening…");
  }

  async function transcribe(job, final) {
    job.pending = true;
    const blocks = job.blocks;
    const pcm = new Int16Array(blocks.length * 2048);
    blocks.forEach((block, i) => pcm.set(block, i * 2048));
    try {
      const response = await api("/dictation", {method: "POST", signal: job.abort.signal,
        headers: {"Content-Type": "application/octet-stream", "X-Reflexio-Voice": "live"}, body: pcm});
      const data = await response.json();
      if (microphone !== job || job.blocks !== blocks) return;
      if (!response.ok) throw Error(data.error || localize("Could not transcribe recording."));
      const text = data.text.trim();
      if (!job.finishing) caption.textContent = text || listeningLabel(job);
      if (final && text) {
        if (/^((stop|end|exit) (voice|companion)( chat| mode)?|(return|go back) to (the )?(main )?chat)[.!]?$/i.test(text))
          return stopVoice();
        const stop = el("#stop");
        if (job.run !== stop.dataset.run || job.redirect === stop.hidden ||
            offscreen() || draft.value || occupied() || busy() || dialogOpen()) {
          stopVoice();
          return showMessagePopup(text);
        }
        if (job.mode?.exit.test(text)) {
          job.mode = null;
          choose.hidden = !canShare;
          return;
        }
        draft.value = text;
        draft.dispatchEvent(new Event("input", {bubbles: true}));
        if (text.startsWith("/")) return stopVoice();
        reading = {before: stop.hidden ? stop.dataset.run : "", said: "", prompt: text,
          redirect: !stop.hidden, run: stop.hidden ? null : stop.dataset.run};
        if (!job.companion && !active && !job.mode && stop.hidden && canShare) {
          const mode = modes.find(item => item.start.test(text));
          if (mode) {
            job.mode = {...mode, key: mode.name + ":" + crypto.randomUUID()};
            choose.hidden = true;
          }
        }
        job.submitting = true;
        try { draft.form.requestSubmit(); } finally { job.submitting = false; }
      }
    } catch (error) {
      if (microphone === job && job.blocks === blocks) {
        stopVoice();
        void showMessagePopup(error.message);
      }
    } finally {
      job.pending = false;
      if (final && job.blocks === blocks) {
        job.blocks = [];
        job.quiet = job.voiced = 0;
        job.finishing = false;
        if (microphone === job && !job.paused) {
          for (const track of job.stream.getTracks()) track.enabled = true;
          caption.textContent = listeningLabel(job);
        }
      } else if (job.finishing && microphone === job) void transcribe(job, true);
    }
  }

  // 128 ms blocks. Interim transcripts are display-only. A silence boundary commits speech.
  function audio(job, samples) {
    if (job.finishing || microphone !== job) return;
    if (job.paused) return;
    const loud = samples.reduce((sum, v) => sum + v * v, 0) > samples.length * 0.0001;
    if (job.mode && !job.blocks.length) {
      // Never steer an in-flight action or queue a send before the draft is visible.
      if (busy() || !el("#stop").hidden || job.discard) {
        // Discard the entire utterance, including any tail after the action finishes.
        job.discard = loud ? 7 : Math.max(0, (job.discard || 0) - 1);
        caption.textContent = job.mode.label + " · " + localize("Working…");
        return;
      }
      if (!job.pending) caption.textContent = listeningLabel(job);
    }
    if (loud) job.voiced++;
    if (!loud && !job.blocks.length) return;
    if (loud && job.voiced === 3) silence();
    if (loud && !job.blocks.length) {
      const stop = el("#stop");
      job.run = stop.dataset.run;
      job.redirect = !stop.hidden;
      caption.textContent = listeningLabel(job);
    }
    job.blocks.push(Int16Array.from(samples, v => Math.max(-32768, Math.min(32767, v * 32768))));
    job.quiet = loud ? 0 : job.quiet + 1;
    if (job.blocks.length > 230) {
      stopVoice();
      void showMessagePopup(localize("Please pause between requests. No message was sent."));
    } else if (job.quiet >= 7) {
      if (job.voiced < 3) {
        job.blocks = [];
        job.quiet = job.voiced = 0;
        return;
      }
      job.finishing = true;
      for (const track of job.stream.getTracks()) track.enabled = false;
      caption.textContent = localize("Transcribing… Microphone paused");
      if (!job.pending) void transcribe(job, true);
    } else if (!job.pending && job.blocks.length % 12 === 0) void transcribe(job, false);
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
      : localize("Speak in short turns. A floating icon replaces the panel. Click it or say “End voice” to stop. After a pause, your words are sent to chat or redirect the current task. Replies play aloud on supported devices. Use headphones to prevent feedback. Saying “Open Gmail” starts Gmail mode in connected Chrome. A separate send command can send a draft to yourself.");
    const accepted = await showMessagePopup(message, localize("Start voice chat"));
    if (accepted && shortcut) localStorage.voiceShortcutConsent = "yes";
    return accepted;
  }
  async function startVoice(source = "panel") {
    if (microphone || opening) return stopVoice();
    const standalone = source !== "panel";
    if (occupied() || draft.value || (selection && (standalone || !active))) return showMessagePopup(
      localize("Finish your draft or resume sharing first."));
    window.speechSynthesis?.getVoices();
    opening = true;
    const accepted = standalone || await confirmVoice();
    if (!accepted || !opening || el("#chat").hidden || (!standalone && offscreen())) {
      opening = false;
      return;
    }
    opening = false;
    const job = microphone = {abort: new AbortController(), blocks: [], quiet: 0, voiced: 0,
      standalone, companion: source === "companion", compact: standalone};
    document.body.classList.toggle("voice-companion", job.companion);
    job.previousFailure = document.querySelector("#stop[data-failed]")?.dataset.run;
    voice.textContent = localize("End voice");
    voice.setAttribute("aria-pressed", "true");
    caption.hidden = false;
    caption.textContent = localize("Starting microphone…");
    try {
      if (standalone) {
        const shown = await bridge.request("voice", "starting");
        if (microphone !== job) return;
        if (!shown) {
          stopVoice();
          return showMessagePopup(localize("Leave full screen to use Companion."));
        }
      }
      const stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true,
        noiseSuppression: true, ...(localStorage.microphone && {deviceId: {ideal: localStorage.microphone}})}});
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
        caption.textContent = listeningLabel(job);
        if (!active) {
          if (standalone) {
            job.approvals = new MutationObserver(() => void updateIcon(job));
            job.approvals.observe(el("#chat"), {childList: true, subtree: true,
              attributeFilter: ["hidden", "open", "disabled", "data-pending-frame"]});
          }
          job.icon = setInterval(() => void updateIcon(job), 150);
          void updateIcon(job);
        }
      }
    } catch {
      if (microphone === job) {
        stopVoice();
        void showMessagePopup(localize("Allow microphone access to record."));
      }
    }
  }
  voice.onclick = () => startVoice();
  new MutationObserver(() => { if (offscreen()) end(); }).observe(el("#chat"), {attributes:true, attributeFilter:["hidden"]});
  document.addEventListener("visibilitychange", () => { if (document.hidden && !microphone?.compact) end(); });
  bridge.onHidden?.(end);
  window.addEventListener("pagehide", end);
  return {end, silence, dialogOpen, confirmShortcut: () => confirmVoice(true),
    startShortcut: () => startVoice("shortcut"), startCompanion: () => startVoice("companion"),
    computerOnly: () => !!microphone?.companion,
    task: () => microphone?.submitting && microphone.mode?.key, listening: () => !!microphone, reply, key: () => active?.key};
}
