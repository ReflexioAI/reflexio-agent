/* exported createComposer */
function createComposer(api, canSendDictation) {
  const byId = (id) => document.getElementById(id);
  const custom = byId("customModel");
  const status = byId("composerStatus"), mic = byId("dictate");
  const discardButton = byId("discardRecording");
  const bar = byId("voiceBar"), finishButton = byId("finishRecording");
  const wave = byId("voiceWave"), voiceHint = byId("voiceHint");
  const draft = document.querySelector("#chat textarea");
  if (!CSS.supports("field-sizing", "content")) {
    function fitDraft() {
      draft.style.height = "auto";
      if (draft.value && draft.clientWidth) draft.style.height = draft.scrollHeight + "px";
    }
    draft.addEventListener("input", fitDraft);
    let width;
    new ResizeObserver(([entry]) => {
      if (entry.contentRect.width !== width) {
        width = entry.contentRect.width;
        fitDraft();
      }
    }).observe(draft);
  }
  draft.form.addEventListener("click", event => {
    if (bar.hidden && event.target.matches("form, footer, .composer-options, .compose-actions")) {
      draft.focus();
    }
  });
  const send = document.querySelector("#chat button[type=submit]");
  const picker = byId("modelPicker");
  const names = {
    "gpt-4o-mini": "GPT-4o mini", "gpt-5-mini": "GPT-5 mini", "gpt-5": "GPT-5",
    "gpt-6.2-sol": "GPT-6.2 Sol", "gpt-6.2-astra": "GPT-6.2 Astra",
    "claude-sonnet-4-6": "Sonnet 4.6", "claude-opus-4-6": "Opus 4.6"
  };
  const summary = picker.querySelector("summary"), panels = picker.querySelector(".picker-panels");
  const modelRow = byId("pickModel"), effortRow = byId("pickEffort"), panel = byId("choicePanel");
  let menu, active, model, effort, currentRow;
  const levelLabel = value => localize(value === "default" ? "Auto" : value[0].toUpperCase() + value.slice(1));
  const modelLabel = id => (!menu.custom && names[id]) || id || localize("Model ID");
  const levels = () => menu.models[model] || [];

  function updateSummary() {
    byId("modelName").textContent = modelRow.querySelector("span").textContent = modelLabel(model);
    effortRow.hidden = !levels().length;
    effortRow.querySelector("span").textContent = levelLabel(effort);
    byId("levelName").textContent = effortRow.hidden ? "" : levelLabel(effort);
  }
  function closePanel(focus = false) {
    const row = currentRow;
    currentRow = null;
    panel.hidden = true;
    row?.setAttribute("aria-expanded", "false");
    if (focus) row?.focus();
  }
  function position() {
    if (!picker.open) return;
    const rect = picker.closest("footer").getBoundingClientRect();
    const below = rect.top < 245 && innerHeight - rect.bottom > rect.top;
    panels.classList.toggle("below", below);
    panels.classList.toggle("compact", rect.width < 500);
    panels.style.setProperty("--picker-height", Math.max(1, (below ? innerHeight - rect.bottom : rect.top) - 12) + "px");
  }
  function openPanel(row) {
    closePanel();
    currentRow = row;
    row.setAttribute("aria-expanded", "true");
    const models = row === modelRow, editing = models && menu.custom;
    byId("choiceTitle").textContent = models ? localize("Model") : localize("Reasoning effort");
    byId("customField").hidden = !editing;
    const list = byId("choiceList");
    list.replaceChildren();
    const options = models ? Object.keys(menu.models) : [...levels(), "default"];
    if (!editing) for (const value of options) {
      const option = document.createElement("button");
      option.type = "button";
      option.textContent = models ? modelLabel(value) : levelLabel(value);
      option.setAttribute("aria-pressed", String(value === (models ? model : effort)));
      option.onclick = () => {
        if (models && model !== value) {
          model = value;
          effort = levels().includes("medium") ? "medium" : "default";
        } else if (!models) effort = value;
        updateSummary();
        closePanel(true);
      };
      list.append(option);
    }
    panel.hidden = false;
    position();
    (editing ? custom : list.querySelector('[aria-pressed=true]') || list.firstChild)?.focus();
  }
  modelRow.onclick = () => openPanel(modelRow);
  effortRow.onclick = () => openPanel(effortRow);
  byId("choiceBack").onclick = () => closePanel(true);
  custom.oninput = () => { model = custom.value.trim(); updateSummary(); };
  picker.ontoggle = () => picker.open ? position() : closePanel();
  window.addEventListener("resize", position);
  document.addEventListener("pointerdown", e => {
    if (!picker.contains(e.target)) picker.open = false;
  });
  picker.addEventListener("focusout", e => {
    if (e.relatedTarget && !picker.contains(e.relatedTarget)) picker.open = false;
  });
  picker.onkeydown = e => {
    if (e.key === "Escape" || (e.key === "Enter" && e.target === custom)) {
      e.preventDefault();
      if (currentRow) closePanel(true);
      else { picker.open = false; summary.focus(); }
    }
    if (["ArrowDown", "ArrowUp"].includes(e.key) && e.target.closest("#choiceList")) {
      e.preventDefault();
      (e.key === "ArrowDown" ? e.target.nextElementSibling || e.target.parentElement.firstChild :
        e.target.previousElementSibling || e.target.parentElement.lastChild).focus();
    }
  };

  let microphoneLabel = "Start recording";
  function labelMicrophone(label) {
    microphoneLabel = label;
    label = localize(label);
    mic.title = label;
    mic.setAttribute("aria-label", label);
  }

  async function loadModels() {
    try {
      const response = await api("/models");
      if (!response.ok) throw Error(localize("Could not load model choices."));
      const next = await response.json();
      const same = menu?.provider === next.provider && menu.endpoint === next.endpoint && menu.account === next.account;
      menu = next;
      if (!same || (!menu.custom && !Object.hasOwn(menu.models, model))) {
        model = menu.model;
        effort = levels().includes("medium") ? "medium" : "default";
      }
      if (!levels().includes(effort)) effort = "default";
      custom.value = model;
      modelRow.disabled = false;
      closePanel();
      updateSummary();
    } catch (err) {
      menu = null;
      closePanel();
      byId("modelName").textContent = localize("Model unavailable");
      modelRow.querySelector("span").textContent = byId("levelName").textContent = "";
      modelRow.disabled = effortRow.hidden = true;
      status.textContent = err.message;
    }
  }

  function selection() {
    return menu && { provider: menu.provider, endpoint: menu.endpoint, account: menu.account, model, effort };
  }

  // Open the level meter before recording starts: attaching a second audio graph to a live
  // microphone can restart the input device and drop the first seconds of the recording.
  function openMeter(job) {
    try {
      job.context = new AudioContext();
      const analyser = job.context.createAnalyser();
      analyser.fftSize = 1024;
      job.source = job.context.createMediaStreamSource(job.stream);
      job.source.connect(analyser);
      job.analyser = analyser;
      job.context.resume().catch(() => {});
    } catch {
      // The recorder can keep capturing audio without a level meter.
      release(job, {keepStream: true});
    }
  }

  // A microphone that is still waking up (Bluetooth headsets, macOS voice processing) delivers
  // exact digital silence, while a live one always has some noise. Wait for that before telling
  // the user to speak. Without a running meter, or if the input stays silent, stop waiting.
  function whenLive(job, ready) {
    const started = performance.now();
    const samples = job.analyser && new Float32Array(job.analyser.fftSize);
    function probe() {
      if (active !== job || job.recorder.state !== "recording") return;
      const running = job.context?.state === "running";
      if (running) job.analyser.getFloatTimeDomainData(samples);
      const waited = performance.now() - started;
      if ((running && samples.some(value => value !== 0)) || waited >= (running ? 3000 : 500)) ready();
      else job.probe = setTimeout(probe, 20);
    }
    probe();
  }

  function showWave(job) {
    const analyser = job.analyser;
    const samples = new Float32Array(analyser.fftSize);
    const levels = [];
    const pen = wave.getContext("2d");
    pen.clearRect(0, 0, wave.width, wave.height);
    let last = 0;
    function draw(time) {
      if (time - last >= 32) {
        last = time;
        const width = wave.clientWidth;
        const count = Math.ceil(width / 5);
        analyser.getFloatTimeDomainData(samples);
        let energy = 0;
        for (const value of samples) energy += value * value;
        levels.push(Math.min(1, 4 * Math.sqrt(energy / samples.length)));
        if (levels.length > count) levels.splice(0, levels.length - count);
        if (wave.width !== width) wave.width = width;
        pen.clearRect(0, 0, width, wave.height);
        pen.fillStyle = getComputedStyle(wave).color;
        for (let i = 0; i < count; i++) {
          const level = levels[i - count + levels.length] || 0;
          const height = Math.max(2, Math.round(level * (wave.height - 2)));
          pen.fillRect(i * 5, (wave.height - height) / 2, 2, height);
        }
      }
      job.frame = requestAnimationFrame(draw);
    }
    job.frame = requestAnimationFrame(draw);
  }

  function release(job, {keepStream = false} = {}) {
    if (!keepStream) {
      clearTimeout(job.timer);
      clearTimeout(job.probe);
      cancelAnimationFrame(job.frame);
    }
    if (job.context && job.context.state !== "closed") {
      job.source?.disconnect();
      void job.context.close();
    }
    job.context = job.analyser = null;
    if (!keepStream) job.stream?.getTracks().forEach(track => track.stop());
  }

  function discard() {
    const job = active;
    active = null;
    if (job) {
      job.abort.abort();
      if (job.recorder?.state === "recording") job.recorder.stop();
      release(job);
    }
    bar.hidden = true;
    delete draft.form.dataset.startingMic;
    delete draft.form.dataset.listening;
    send.disabled = false;
    mic.disabled = false;
    labelMicrophone("Start recording");
    if (job) job.feedback.textContent = "";
    else status.textContent = "";
  }

  async function finish(job, blob) {
    release(job);
    if (active !== job) return;
    delete draft.form.dataset.startingMic;
    delete draft.form.dataset.listening;
    voiceHint.textContent = "";
    finishButton.disabled = true;
    mic.disabled = true;
    labelMicrophone("Transcribing…");
    job.feedback.textContent = localize("Transcribing locally. First use downloads the speech model.");
    let submit = false;

    try {
      // decodeAudioData resamples to the context rate. Mix all channels into mono.
      const decoder = new OfflineAudioContext(1, 1, 16000);
      const buffer = await decoder.decodeAudioData(await blob.arrayBuffer());
      const samples = new Float32Array(Math.min(buffer.length, 120 * 16000));
      for (let ch = 0; ch < buffer.numberOfChannels; ch++) {
        const channel = buffer.getChannelData(ch);
        for (let i = 0; i < samples.length; i++) samples[i] += channel[i] / buffer.numberOfChannels;
      }
      const pcm = Int16Array.from(samples, v => Math.max(-32768, Math.min(32767, v * 32768)));
      const response = await api("/dictation", { method: "POST", signal: job.abort.signal,
        headers: { "Content-Type": "application/octet-stream" }, body: pcm });
      const data = await response.json();
      if (active !== job) return;
      if (!response.ok) throw Error(data.error || localize("Could not transcribe recording."));
      if (data.text) {
        submit = job.send && canSendDictation();
        const input = job.target;
        input.value += (input.value && !/\s$/.test(input.value) ? " " : "") + data.text;
        input.dispatchEvent(new Event("input", {bubbles:true}));
      }
      job.feedback.textContent = data.text ? "" : localize("No speech detected.");
    } catch (err) {
      if (active === job) job.feedback.textContent = err.message;
    } finally {
      if (active === job) {
        bar.hidden = true;
        active = null;
        job.target.focus();
        send.disabled = false;
        mic.disabled = false;
        labelMicrophone("Start recording");
        if (submit) draft.form.requestSubmit();
      }
    }
  }

  mic.hidden = !(window.isSecureContext &&
    typeof navigator.mediaDevices?.getUserMedia === "function" &&
    typeof window.MediaRecorder === "function" &&
    typeof window.OfflineAudioContext === "function");

  function labelFinish(sendOnStop) {
    finishButton.title = localize(sendOnStop ? "Stop and send" : "Stop and transcribe");
    finishButton.setAttribute("aria-label", finishButton.title);
    finishButton.textContent = sendOnStop ? finishButton.title : "■";
    finishButton.toggleAttribute("data-send", Boolean(sendOnStop));
  }

  async function startRecording(sendOnStop, target = draft, feedback = status) {
    discard();
    const job = { abort: new AbortController(), sendOnStop, target, feedback };
    labelFinish(sendOnStop);
    active = job;
    send.disabled = true;
    mic.disabled = true;
    bar.hidden = false;
    wave.hidden = true;
    voiceHint.hidden = false;
    draft.form.dataset.startingMic = "";
    finishButton.disabled = true;
    discardButton.focus();
    labelMicrophone("Starting microphone…");
    voiceHint.textContent = job.feedback.textContent = localize("Starting microphone…");
    try {
      // Prefer the microphone chosen in Settings; "ideal" falls back to the default when it's gone.
      const preferred = localStorage.microphone;
      const stream = await navigator.mediaDevices.getUserMedia({audio: preferred ? {deviceId: {ideal: preferred}} : true});
      if (active !== job) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      job.stream = stream;
      openMeter(job);
      const recorder = job.recorder = new MediaRecorder(stream);
      const chunks = [];
      recorder.ondataavailable = e => chunks.push(e.data);
      recorder.onstop = () => finish(job, new Blob(chunks, {type: recorder.mimeType}));
      recorder.onerror = () => {
        if (active === job) { discard(); job.feedback.textContent = localize("Microphone recording failed."); }
      };
      // Capture starts now so nothing is lost; the controls say "Recording" once sound arrives.
      recorder.onstart = () => whenLive(job, () => {
        delete draft.form.dataset.startingMic;
        draft.form.dataset.listening = "";
        finishButton.disabled = false;
        finishButton.focus();
        voiceHint.textContent = localize("Recording…");
        job.feedback.textContent = localize("Recording from your default microphone…");
        if (job.analyser) {
          showWave(job);
          wave.hidden = false;
          voiceHint.hidden = true;
        }
      });
      recorder.start();
      job.timer = setTimeout(() => { if (recorder.state === "recording") recorder.stop(); }, 120000);
    } catch (err) {
      if (active === job) {
        discard();
        job.feedback.textContent = err.name === "NotAllowedError" ? localize("Allow microphone access to record.") : err.message;
      }
    }
  }
  mic.onclick = () => startRecording(false);
  finishButton.onclick = () => {
    if (active?.recorder?.state === "recording") {
      active.send = active.sendOnStop;
      finishButton.disabled = true;
      active.recorder.stop();
    }
  };
  discardButton.onclick = () => { discard(); draft.focus(); };
  window.addEventListener("pagehide", discard);
  document.addEventListener("interface-language-change", () => {
    labelMicrophone(microphoneLabel);
    labelFinish(active?.sendOnStop);
    if (menu) updateSummary();
  });
  function toggleDictation() {
    if (active) finishButton.click();
    else if (!mic.hidden) void startRecording(canSendDictation());
  }
  return {
    loadModels, selection, discard, toggleDictation,
    recordingTask: () => active?.target !== undefined && active.target !== draft,
    cancelTask() { if (active && active.target !== draft) discard(); },
    recordTask(input, feedback) {
      if (active && active.target !== draft) finishButton.click();
      else if (!active && !mic.hidden) void startRecording(false, input, feedback);
    },
  };
}
