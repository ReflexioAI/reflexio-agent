/* exported createLiveCompanion */
// Companion never opts a user into sending automatic replies to a cloud voice.
function createVoicePlayback(fetchSpeech, deviceVoice, failed) {
  const synth = window.speechSynthesis;
  const queue = [];
  let current;
  function clear() {
    const clip = current;
    current = null;
    if (!clip) return;
    clearTimeout(clip.timer);
    clip.abort.abort();
    if (clip.utterance) synth.cancel();
    if (clip.audio) {
      clip.audio.pause();
      URL.revokeObjectURL(clip.url);
    }
  }
  function stop() {
    queue.length = 0;
    clear();
  }
  async function localClip(text, signal) {
    // Aborting a previous request does not stop synthesis already running on the host.
    // The preparation timer aborts this signal if the host stays busy.
    for (let delay = 200; ; delay = Math.min(3200, delay * 2)) {
      signal.throwIfAborted();
      try {
        return await fetchSpeech("local", text, signal);
      } catch (error) {
        if (error.status !== 409) throw error;
        await new Promise(resolve => setTimeout(resolve, delay));
      }
    }
  }
  function next() {
    if (!queue.length || current) return;
    const locale = document.documentElement.lang || navigator.language;
    const neural = localStorage.speechEngine !== "system" && /^(en|zh)\b/i.test(locale);
    play(queue.shift(), locale, neural, true);
  }
  function play(text, locale, neural, retry) {
    const clip = current = {abort: new AbortController()};
    const signal = clip.abort.signal;
    const finish = () => {
      if (current !== clip) return;
      clear();
      next();
    };
    const error = () => {
      if (current !== clip) return;
      // Never replay a partially spoken passage on the other engine.
      if (retry && !clip.started) {
        clear();
        return play(text, locale, !neural, false);
      }
      stop();
      failed();
    };
    const started = () => {
      if (current !== clip) return;
      clearTimeout(clip.timer);
      clip.started = clip.playing = true;
      clip.timer = setTimeout(error, 90000);
    };
    async function local() {
      try {
        // A first-use model download may take much longer than one conversation turn.
        clip.timer = setTimeout(error, retry && deviceVoice(locale) ? 6000 : 90000);
        const wav = await localClip(text, signal);
        if (current !== clip) return;
        clip.url = URL.createObjectURL(wav);
        const audio = clip.audio = new Audio(clip.url);
        audio.onplaying = started;
        audio.onwaiting = () => { clip.playing = false; };
        audio.onended = finish;
        audio.onerror = error;
        clearTimeout(clip.timer);
        clip.timer = setTimeout(error, 6000);
        await audio.play();
      } catch { error(); }
    }
    function device() {
      if (current !== clip || clip.utterance) return;
      clearTimeout(clip.timer);
      const voice = deviceVoice(locale);
      if (!voice || !window.SpeechSynthesisUtterance) return error();
      const utterance = clip.utterance = new SpeechSynthesisUtterance(text);
      utterance.voice = voice;
      utterance.onstart = started;
      utterance.onend = () => {
        clip.utterance = null;
        if (!clip.started) return error();
        finish();
      };
      utterance.onerror = error;
      clip.timer = setTimeout(error, 2500);
      try { synth.speak(utterance); } catch { error(); }
    }
    if (neural) return void local();
    if (synth && !synth.getVoices().length) {
      synth.addEventListener("voiceschanged", device, {once: true, signal});
      clip.timer = setTimeout(device, 500);
    } else device();
  }
  return {
    stop,
    state: () => current?.playing ? "speaking" : current ? "preparing" : "",
    say(text) {
      const plain = text.replace(/\*\*([^*\n]+)\*\*/gu, "$1").replace(/`([^`\n]+)`/gu, "$1").trim();
      // Bound device utterances and stay below the local speech endpoint limit.
      for (const part of plain.match(/[\s\S]{1,240}(?:\s|$)|[\s\S]{1,240}/gu) || []) {
        if (part.trim()) queue.push(part.trim());
      }
      next();
    }
  };
}

function createLiveCompanion({bridge, api, post, el, draft, localize, showMessagePopup, canShare, busy,
  fetchSpeech, stopReading, dictationHeaders, deviceVoice}) {
  const choose = el("#liveChoose"), picker = el("#livePicker"), options = el("#liveOptions");
  const strip = el("#liveStrip"), label = el("#liveLabel"), image = el("#liveImage");
  const pause = el("#livePause"), voice = el("#liveVoice"), caption = el("#liveCaption");
  const modes = [{
    name: "gmail", label: "Gmail",
    start: /^(?:(?:can|could|would) you )?(?:please[, ]+)?(?:open|launch|go to|navigate to|bring up) (?:(?:the |my )?(?:google chrome|chrome|browser)[,. ]+(?:and |then )*(?:open |go to |navigate to )?)?(?:my )?g[ -]?mail\b/i,
    exit: /^(?:exit|leave|stop) g[ -]?mail mode[.!]?$/i,
  }];
  let selection, active, microphone, reading, opening = false;
  const request = (action, params = {}) => post("/window-share", {action, ...params});
  // An inline editor on a hidden page may still have the open attribute.
  const dialogOpen = () => [...document.querySelectorAll("dialog[open]")].some(dialog => dialog.getClientRects().length);
  const occupied = () => !el("#attachment").hidden || !el("#voiceBar").hidden;
  const offscreen = () => document.hidden || el("#chat").hidden ||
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

  const stage = el("#voiceStage"), speaker = el("#voiceSpeaker"), bars = el("#voiceBars");
  const playback = createVoicePlayback(fetchSpeech, deviceVoice, () => {
    stopVoice();
    void showMessagePopup(localize("Audio playback failed"));
  });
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
  function voiceState(job) {
    const stop = el("#stop");
    const failed = stop.hasAttribute("data-failed") && stop.dataset.run !== job.previousFailure;
    if (!job.stream) return "starting";
    if (failed || occupied() || dialogOpen()) return job.standalone ? "stop" : "paused";
    if (document.querySelector(
      '#hostApproval:not([hidden]), #previewDock[data-pending-frame], ' +
      '#previewDock:not([hidden]), section[data-kind="browser_request"] button:not([disabled])')) return "paused";
    if (job.boundary && job.pending) return "transcribing";
    if (job.voiced >= 2 && job.quiet < 3) return "user";
    return playback.state() || (busy() || !stop.hidden ? "working" : "listening");
  }
  function updateStage(job) {
    if (job !== microphone) return;
    const state = voiceState(job);
    if (state === "stop") return stopVoice();
    // An approval pauses capture independently of a reply still playing.
    const paused = state === "paused";
    const display = paused && playback.state() === "speaking" ? "speaking" : state;
    if (paused === job.paused && display === stage.dataset.state && job.displayedMode === job.mode) return;
    job.displayedMode = job.mode;
    if (job.mode) stage.dataset.mode = job.mode.label;
    else delete stage.dataset.mode;
    stage.dataset.state = display;
    if (paused !== job.paused) {
      job.paused = paused;
      // Discard speech straddling an approval, including pending transcripts.
      resetTurn(job);
      for (const track of job.stream.getTracks()) track.enabled = !job.paused;
      caption.removeAttribute("data-interim");
      caption.textContent = listeningLabel(job);
      if (job.paused && job.standalone) void bridge.request("present");
    }
    const labels = {starting: "Starting microphone…", listening: "Listening…", user: "You",
      transcribing: "Transcribing…", working: "Working…", paused: "Paused",
      preparing: "Preparing voice…", speaking: "Reflexio"};
    speaker.textContent = (job.mode ? job.mode.label + " · " : "") + localize(labels[display]);
  }
  function stopVoice() {
    opening = false;
    silence();
    const job = microphone;
    microphone = null;
    stage.hidden = true;
    el("#openCompanion").setAttribute("aria-pressed", "false");
    choose.hidden = !canShare || !!active;
    if (job) {
      cancelBoundary(job);
      clearInterval(job.refresh);
      clearTimeout(job.startup);
      job.approvals?.disconnect();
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
    if (clause) {
      reading.said += clause;
      playback.say(clause);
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
    job.interim = "";
    job.lead = [];
    job.blocks = [];
    job.quiet = job.voiced = 0;
  }

  function commit(job, boundary, text) {
    if (microphone !== job || job.boundary !== boundary || job.paused) return;
    resetTurn(job);
    caption.removeAttribute("data-interim");
    caption.textContent = listeningLabel(job);
    if (!text) return;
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
      caption.textContent = listeningLabel(job);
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
        caption.textContent = listeningLabel(job);
        choose.hidden = true;
      }
    }
    job.submitting = true;
    try { draft.form.requestSubmit(); } finally { job.submitting = false; }
  }

  // A quiet stretch starts recognition, not a send. Keep recording while the
  // recognizer runs. A new syllable invalidates both the result and its timer.
  async function transcribe(job, boundary) {
    job.pending = true;
    const blocks = job.blocks;
    const pcm = new Int16Array(blocks.length * 2048);
    blocks.forEach((block, i) => pcm.set(block, i * 2048));
    try {
      const response = await api("/dictation", {method: "POST", signal: job.abort.signal,
        headers: {...dictationHeaders({interim: job.interim}), "X-Reflexio-Voice": "live"}, body: pcm});
      const data = await response.json();
      if (microphone !== job || job.blocks !== blocks || (boundary && boundary !== job.boundary)) return;
      if (!response.ok) throw Error(data.error || localize("Could not transcribe recording."));
      const text = data.text.trim();
      // Preserve names across a thinking pause as hints, never as committed text.
      job.interim = text;
      caption.toggleAttribute("data-interim", !!text);
      caption.textContent = text || listeningLabel(job);
      if (!boundary) return;

      const words = text.replace(/[\s\p{P}]+$/gu, "");
      const filler = /^(?:(?:and|or|but|an|u[mh]+|er+|i mean)\b[\s,]*|然后|那个|嗯|呃)+$/iu.test(words);
      const unfinished = filler || /(?:\b(?:and|or|but|because|then|u[mh]+|i mean|let me think)|然后|还有|那个|嗯|呃)$/iu.test(words);
      // Credit time spent decoding. Never commit a standalone hesitation.
      const delay = (unfinished ? 2300 : 700) - (performance.now() - boundary.at);
      boundary.timer = setTimeout(() => commit(job, boundary, filler ? "" : text), Math.max(0, delay));
    } catch (error) {
      if (microphone === job && job.blocks === blocks && (!boundary || boundary === job.boundary)) {
        stopVoice();
        void showMessagePopup(error.message);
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
    if (microphone !== job || job.paused) return;
    const level = Math.sqrt(samples.reduce((sum, v) => sum + v * v, 0) / samples.length);
    const loud = level > Math.max(job.blocks.length ? 0.003 : 0.005, job.noise * 1.8);
    if (!loud && !job.blocks.length) job.noise += (level - job.noise) * 0.2;
    if (job.boundary) {
      if (!loud) return;
      cancelBoundary(job);
    }
    if (loud) bars.style.setProperty("--level", Math.min(1, level * 11));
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
    const block = Int16Array.from(samples, v => Math.max(-32768, Math.min(32767, v * 32768)));
    if (!loud && !job.blocks.length) {
      job.lead.push(block);
      if (job.lead.length > 2) job.lead.shift();
      return;
    }
    if (loud && job.voiced === 2) silence();
    if (loud && !job.blocks.length) {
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
      stopVoice();
      void showMessagePopup(localize("Please pause between requests. No message was sent."));
    } else if (job.quiet >= 7) {
      if (job.voiced < 2) return resetTurn(job);
      job.boundary = {at: performance.now()};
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
    const job = microphone = {abort: new AbortController(), lead: [], blocks: [], noise: 0, quiet: 0, voiced: 0,
      standalone, paused: false, companion: source === "companion"};
    stopReading();
    stage.hidden = false;
    // Bringing a background window forward refocuses its last text field.
    // Keep that focus event distinct from a user switching to typing.
    if (standalone) el("#endVoice").focus({preventScroll: true});
    el("#openCompanion").setAttribute("aria-pressed", String(job.companion));
    job.previousFailure = document.querySelector("#stop[data-failed]")?.dataset.run;
    voice.textContent = localize("End voice");
    voice.setAttribute("aria-pressed", "true");
    caption.hidden = false;
    caption.removeAttribute("data-interim");
    updateStage(job);
    try {
      if (standalone) {
        // A global shortcut can start while the main window is minimized.
        const shown = await bridge.request("present");
        if (microphone !== job) return;
        if (!shown) return stopVoice();
      }
      job.startup = setTimeout(() => {
        if (microphone !== job) return;
        stopVoice();
        void showMessagePopup(localize("Microphone unavailable. Check your audio input and try again."));
      }, 20000);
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
        clearTimeout(job.startup);
        caption.textContent = listeningLabel(job);
        job.approvals = new MutationObserver(() => updateStage(job));
        job.approvals.observe(el("#chat"), {childList: true, subtree: true,
          attributeFilter: ["hidden", "open", "disabled", "data-pending-frame"]});
        job.refresh = setInterval(() => updateStage(job), 100);
        updateStage(job);
      }
    } catch {
      if (microphone === job) {
        stopVoice();
        void showMessagePopup(localize("Allow microphone access to record."));
      }
    }
  }
  voice.onclick = () => startVoice();
  el("#endVoice").onclick = () => { stopVoice(); draft.focus(); };
  function useKeyboard() {
    if (microphone) stopVoice();
  }
  // A focused composer can receive a pointer or a keystroke without a new focus event.
  draft.addEventListener("pointerdown", useKeyboard);
  draft.addEventListener("focus", useKeyboard);
  draft.addEventListener("beforeinput", useKeyboard);
  document.addEventListener("keydown", event => {
    if (microphone && event.key === "Escape" && !event.defaultPrevented && !dialogOpen()) {
      event.preventDefault();
      stopVoice();
    }
  });
  new MutationObserver(() => { if (offscreen()) end(); }).observe(el("#chat"), {attributes:true, attributeFilter:["hidden"]});
  document.addEventListener("visibilitychange", () => { if (document.hidden) end(); });
  bridge.onHidden?.(end);
  window.addEventListener("pagehide", end);
  return {end, silence, dialogOpen, confirmShortcut: () => confirmVoice(true),
    startShortcut: () => startVoice("shortcut"), startCompanion: () => startVoice("companion"),
    computerOnly: () => !!microphone?.companion,
    task: () => microphone?.submitting && microphone.mode?.key, listening: () => !!microphone, reply, key: () => active?.key};
}
