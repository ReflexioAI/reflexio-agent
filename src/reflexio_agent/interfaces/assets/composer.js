/* exported createComposer, setupModels */
window.additionalProviders = {
  minimax: "MiniMax API", "minimax-plan": "MiniMax Token Plan", glm: "GLM API",
  deepseek: "DeepSeek API", kimi: "Kimi API", "kimi-code": "Kimi Code"
};
function createComposer(api, canSendDictation, canLearn) {
  const byId = (id) => document.getElementById(id);
  const status = byId("composerStatus"), mic = byId("dictate");
  const discardButton = byId("discardRecording");
  const bar = byId("voiceBar"), finishButton = byId("finishRecording");
  const wave = byId("voiceWave"), voiceHint = byId("voiceHint");
  const draft = document.querySelector("#chat form textarea");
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
  let active;
  let microphoneLabel = "Start recording";
  function labelMicrophone(label) {
    microphoneLabel = label;
    label = localize(label);
    mic.title = label;
    mic.setAttribute("aria-label", label);
  }

  // Open the level meter before recording starts: attaching a second audio graph to a live
  // microphone can restart the input device and drop the first seconds of the recording.
  function openMeter(job) {
    try {
      job.context = new AudioContext({sinkId: {type: "none"}});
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

  const preview = byId("dictationPreview"), learn = byId("learnWord");
  const insert = byId("insertSpeech");
  let recognized = "";
  function offerInsert(name) {
    if (!name) {
      status.textContent = localize("No writable field. Check Accessibility or copy the draft.");
      return;
    }
    insert.hidden = false;
    insert.textContent = localize("Insert into") + " " + name;
    insert.onclick = async () => {
      const value = draft.value;
      insert.disabled = true;
      try {
        const ok = await window.reflexioInsert("insert", value);
        if (ok && draft.value === value) {
          draft.value = "";
          draft.dispatchEvent(new Event("input", {bubbles:true}));
        } else if (!ok) status.textContent = localize("Text kept in draft. Check the selection or copy it manually.");
      } finally {
        insert.disabled = false;
        insert.hidden = true;
      }
    };
  }
  function resetTranscript() {
    preview.textContent = "";
    recognized = "";
    learn.hidden = true;
  }

  // Previews are disposable. MediaRecorder remains authoritative, so packet
  // loss, a busy model or a word across a boundary cannot corrupt a draft.
  function monitor(job) {
    if (job.target !== draft || localStorage.liveDictation === "off" || !job.context?.createScriptProcessor) return;
    const rate = job.context.sampleRate;
    const processor = job.processor = job.context.createScriptProcessor(4096, 1, 1);
    let samples = [], quiet = 0, busy = false, spoken = false;
    processor.onaudioprocess = async event => {
      if (job !== active || job.recorder?.state !== "recording") return;
      const block = event.inputBuffer.getChannelData(0);
      if (block.some(v => Math.abs(v) > 0.015)) {
        quiet = 0;
        spoken = true;
      } else quiet += block.length;
      const step = rate / 16000;
      for (let i = 0; i < block.length; i += step) samples.push(Math.max(-32768, Math.min(32767, block[Math.floor(i)] * 32768)));
      if (samples.length > 320000) samples.splice(0, samples.length - 320000);
      if (!spoken || busy || samples.length < 16000 || (quiet < rate / 2 && samples.length < 80000)) return;
      const body = new Int16Array(samples);
      samples = quiet < rate / 2 ? samples.slice(-4800) : [];
      spoken = false;
      busy = true;
      try {
        const response = await api("/dictation", {method: "POST", signal: job.abort.signal, body,
          headers: {"Content-Type": "application/octet-stream", "X-Reflexio-Voice": "preview"}});
        if (!response.ok) return;
        const {text} = await response.json();
        if (text && job === active && job.recorder.state === "recording") {
          preview.textContent = (preview.textContent + " " + text).trim();
          preview.scrollTop = preview.scrollHeight;
        }
      } catch {
        // Stop still transcribes the complete recording.
      } finally { busy = false; }
    };
    job.source.connect(processor);
    processor.connect(job.context.destination);
  }

  draft.addEventListener("input", () => {
    learn.hidden = true;
    if (!draft.value) {
      if (!insert.hidden) void window.reflexioInsert("cancel");
      insert.hidden = true;
      recognized = "";
    }
    if (!recognized || !draft.value || !canLearn || !insert.hidden) return;
    const tokens = value => value.match(/[\p{L}\p{M}\d'-]+/gu) || [];
    const before = tokens(recognized), after = tokens(draft.value);
    if (before.length !== after.length) return;
    const edits = after.filter((word, i) => word !== before[i]);
    if (edits.length !== 1 || !/^[\p{L}][\p{L}\p{M}'-]{1,47}$/u.test(edits[0])) return;
    learn.textContent = localize("Add to vocabulary") + " · " + edits[0];
    learn.hidden = false;
    learn.onclick = async () => {
      learn.disabled = true;
      try {
        await canLearn(edits[0]);
        resetTranscript();
      } catch (error) { status.textContent = error.message; }
      finally { learn.disabled = false; }
    };
  });

  function release(job, {keepStream = false} = {}) {
    if (!keepStream) {
      clearTimeout(job.timer);
      clearTimeout(job.probe);
      cancelAnimationFrame(job.frame);
    }
    if (job.context && job.context.state !== "closed") {
      job.processor?.disconnect();
      job.source?.disconnect();
      void job.context.close();
    }
    job.context = job.analyser = null;
    if (!keepStream) job.stream?.getTracks().forEach(track => track.stop());
  }

  function discard() {
    resetTranscript();
    if (!insert.hidden || active?.destination) void window.reflexioInsert("cancel");
    insert.hidden = true;
    const job = active;
    active = null;
    if (job) {
      void window.reflexioInsert?.("recording", false);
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

  // Only bias recognition with a few terms from this draft and conversation.
  // Never take vocabulary from tool output, attachments or another app's input.
  function dictationHeaders({target = draft, destination, interim = ""} = {}) {
    const names = target.value.match(/\b[A-Z][a-zA-Z]{2,24}\b/g)?.slice(-6) || [];
    if (destination === undefined && target === draft && !byId("chat").hidden) {
      const recent = document.querySelectorAll("#chat article > section[data-kind=user] > p");
      const answers = document.querySelectorAll("#chat article > section[data-kind=assistant] p");
      const question = answers[answers.length - 1]?.innerText.slice(-300).trim() || "";
      const topics = new Set();
      const previous = Array.from(recent).slice(-3).reverse().map(p => p.innerText);
      for (const text of [interim, ...previous]) {
        const words = text.slice(-500);
        for (const match of words.matchAll(/\b([a-zA-Z]{3,24})(?=\.[a-z]{2,10}\b)|(?<=\s)([A-Z][a-zA-Z]{2,24})\b/g)) {
          if (match[2] && /[.!?]\s*$/.test(words.slice(0, match.index))) continue;
          const name = match[1] || match[2];
          if (topics.has(name.toLowerCase())) continue;
          topics.add(name.toLowerCase());
          // A clarification may supply a more useful phrase than a name alone.
          const phrase = question.endsWith("?") &&
            question.match(new RegExp("\\b" + name + " [a-z]{3,20}\\b", "i"))?.[0];
          names.push(phrase || name);
        }
      }
    }
    const terms = [...new Set(names)].slice(0, 6).join(",");
    return {"Content-Type": "application/octet-stream", ...(terms && {"X-Reflexio-Terms": terms})};
  }

  async function finish(job, blob) {
    release(job);
    if (active !== job) return;
    const headers = dictationHeaders({target: job.target, destination: job.destination, interim: preview.textContent});
    preview.textContent = "";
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
        headers, body: pcm });
      const data = await response.json();
      if (active !== job) return;
      if (!response.ok) throw Error(data.error || localize("Could not transcribe recording."));
      job.feedback.textContent = data.text ? "" : localize("No speech detected.");
      if (data.text) {
        submit = job.send && canSendDictation();
        const input = job.target;
        input.value += (input.value && !/\s$/.test(input.value) ? " " : "") + data.text;
        if (job.destination !== undefined) {
          offerInsert(job.destination);
          job.destination = undefined;
        }
        if (!submit && input === draft && input.value === data.text) recognized = input.value;
        input.dispatchEvent(new Event("input", {bubbles:true}));
      }
    } catch (err) {
      if (active === job) job.feedback.textContent = err.message;
    } finally {
      if (active === job) {
        if (job.destination) void window.reflexioInsert("cancel");
        bar.hidden = true;
        active = null;
        void window.reflexioInsert?.("recording", false);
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

  async function startRecording(sendOnStop, target = draft, feedback = status, destination) {
    discard();
    const job = { abort: new AbortController(), sendOnStop, target, feedback, destination };
    labelFinish(sendOnStop);
    active = job;
    void window.reflexioInsert?.("recording", true);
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
      void api("/dictation-prepare", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"}).catch(() => {});
      try { monitor(job); } catch { /* Batch-only audio device. */ }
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
  });
  function toggleDictation(destination) {
    if (active) finishButton.click();
    else if (destination !== undefined && !canSendDictation()) {
      void window.reflexioInsert("cancel");
      status.textContent = localize("Finish this draft or reply before dictating into another app.");
    } else if (!mic.hidden) void startRecording(destination === undefined && canSendDictation(), draft, status, destination);
  }
  return {
    discard, toggleDictation, dictationHeaders,
    recordWithContext() { if (!active && !mic.hidden) void startRecording(false); },
    recordingTask: () => active?.target !== undefined && active.target !== draft,
    cancelTask() { if (active && active.target !== draft) discard(); },
    recordTask(input, feedback) {
      if (active && active.target !== draft) finishButton.click();
      else if (!active && !mic.hidden) void startRecording(false, input, feedback);
    },
  };
}


function setupModels(api, post, current, local, refreshSettings) {
  const byId = id => document.getElementById(id);
  const custom = byId("customModel"), draft = document.querySelector("#chat form textarea");
  const picker = byId("modelPicker");
  const names = {
    "gpt-4o-mini": "GPT-4o mini", "gpt-5-mini": "GPT-5 mini", "gpt-5": "GPT-5",
    "gpt-6.2-sol": "GPT-6.2 Sol", "gpt-6.2-astra": "GPT-6.2 Astra",
    "claude-sonnet-4-6": "Sonnet 4.6", "claude-opus-4-6": "Opus 4.6",
    "MiniMax-M3": "MiniMax M3", "MiniMax-M3.1-Flash": "MiniMax M3.1 Flash",
    "deepseek-flash": "DeepSeek Flash", "deepseek-v4-pro": "DeepSeek V4 Pro",
    "glm-5.3-flash": "GLM 5.3 Flash", "glm-5.4": "GLM 5.4",
    "kimi-k3": "Kimi K3", "kimi-k3.1-pro": "Kimi K3.1 Pro",
    "kimi-for-coding": "Kimi for Coding", k3: "Kimi K3", "k3-256k": "Kimi K3 256K"
  };
  const modelRow = byId("pickModel"), effortRow = byId("pickEffort"), panel = byId("choicePanel");
  let menu, model, effort, currentRow;
  const levelLabel = value => localize(value === "default" ? "Auto" : value[0].toUpperCase() + value.slice(1));
  const knownName = id => Object.hasOwn(names, id) && names[id];
  const modelLabel = id => (!menu.custom && knownName(id)) || id || localize("Model ID");
  const levels = () => Object.hasOwn(menu.models, model) ? menu.models[model] : [];

  function updateSummary() {
    byId("modelName").textContent = modelLabel(model);
    effortRow.hidden = !levels().length;
    byId("levelName").textContent = effortRow.hidden ? "" : levelLabel(effort);
  }
  function closePanel(focus = false) {
    const row = currentRow;
    currentRow = null;
    panel.hidden = true;
    row?.setAttribute("aria-expanded", "false");
    if (focus) row?.focus();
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
        error.textContent = "";
        save.disabled = false;
        updateSummary();
        closePanel(true);
      };
      list.append(option);
    }
    panel.hidden = false;
    (editing ? custom : list.querySelector('[aria-pressed=true]') || list.firstChild)?.focus();
  }
  modelRow.onclick = () => openPanel(modelRow);
  effortRow.onclick = () => openPanel(effortRow);
  byId("choiceBack").onclick = () => closePanel(true);
  custom.oninput = () => { model = custom.value.trim(); save.disabled = !model; updateSummary(); };
  picker.onkeydown = e => {
    if (e.key === "Escape" || (e.key === "Enter" && e.target === custom)) {
      e.preventDefault();
      if (currentRow) closePanel(true);
      else picker.close();
    }
    if (["ArrowDown", "ArrowUp"].includes(e.key) && e.target.closest("#choiceList")) {
      e.preventDefault();
      (e.key === "ArrowDown" ? e.target.nextElementSibling || e.target.parentElement.firstChild :
        e.target.previousElementSibling || e.target.parentElement.lastChild).focus();
    }
  };

  const scope = byId("modelScope"), provider = byId("modelProvider");
  const notice = byId("modelNotice"), error = byId("modelError"), save = byId("saveModel");
  const providers = {chatgpt: "ChatGPT", openai: "OpenAI", anthropic: "Claude", ...window.additionalProviders};
  const next = new Map();
  let base, snapshot, menus, source, loading = 0, opening = 0;
  const reset = byId("resetModel");
  const key = id => "chat-model." + id;
  const same = (a, b) => a && b && a.provider === b.provider && a.endpoint === b.endpoint && a.account === b.account;
  const compact = m => ({provider: m.provider, endpoint: m.endpoint, account: m.account, model: m.model,
    effort: m.effort ?? (m.models && Object.hasOwn(m.models, m.model) && m.models[m.model].includes("medium") ? "medium" : "default")});
  function stored(id) {
    try { return JSON.parse(localStorage.getItem(key(id))); }
    catch { return null; }
  }
  function selection(id = current()) {
    const choice = next.get(id) || stored(id);
    if (choice && !base) return choice;
    if (choice && base) {
      if (same(choice, base)) return choice.switchFrom ? compact(choice) : choice;
      if (choice.switchFrom && same(choice.switchFrom, base)) return {...choice, switchFrom: compact(base)};
    }
    // Let the server reject a stale override instead of silently routing to another provider.
    return choice || (base && {...compact(base), followDefault: true});
  }
  function describe(choice) {
    if (!choice) return localize("Model unavailable");
    return [providers[choice.provider], knownName(choice.model) || choice.model,
      choice.effort !== "default" && levelLabel(choice.effort)].filter(Boolean).join(" · ");
  }
  function sync() {
    if (byId("defaultModelName")) byId("defaultModelName").textContent = describe(base && compact(base));
    byId("chatModel").textContent = describe(selection());
    if (notice.dataset.session !== current()) notice.hidden = true;
  }
  function unavailable() {
    closePanel();
    scope.disabled = provider.disabled = modelRow.disabled = save.disabled = true;
    effortRow.hidden = reset.hidden = true;
    error.textContent = localize("Model unavailable");
  }
  async function loadModels() {
    const version = ++loading;
    try {
      const response = await api("/models");
      if (!response.ok) throw Error(localize("Could not load model choices."));
      const value = await response.json();
      if (version !== loading) return;
      base = value;
      if (!picker.open) setChoice(value, compact(value));
    } catch (err) {
      if (version !== loading) return;
      base = null;
      byId("modelName").textContent = localize("Model unavailable");
      unavailable();
      byId("composerStatus").textContent = err.message;
    }
    sync();
  }
  function setChoice(options, choice) {
    save.disabled = effortRow.disabled = modelRow.disabled = false;
    error.textContent = "";
    reset.hidden = scope.value !== "session" || !(stored(current()) || next.has(current()));
    menu = options;
    model = choice.model;
    effort = choice.effort;
    custom.value = model;
    closePanel();
    updateSummary();
    byId("modelWarning").textContent = same(menu, picker.open ? snapshot : base) ? "" :
      localize("This provider will receive your messages and relevant chat history.");
  }
  function selectScope() {
    const choice = scope.value === "default" ? compact(snapshot) :
      scope.value === "session" ? stored(current()) || compact(snapshot) : selection();
    const available = menus[choice.provider];
    const valid = same(available, choice) && (!choice.switchFrom || same(choice.switchFrom, snapshot));
    provider.value = valid ? choice.provider : snapshot.provider;
    setChoice(menus[provider.value], valid ? choice : compact(snapshot));
  }
  provider.onchange = () => setChoice(menus[provider.value], compact(menus[provider.value]));
  scope.onchange = selectScope;

  function announce(value, label, undo) {
    const id = current();
    notice.dataset.session = id;
    notice.querySelector("span").textContent = label + " · " + describe(value);
    notice.hidden = false;
    const button = byId("undoModel");
    button.disabled = false;
    button.onclick = async () => {
      button.disabled = true;
      try {
        await undo();
        notice.hidden = true;
        sync();
      } catch (err) {
        notice.querySelector("span").textContent = err.message;
      }
    };
  }
  async function changeDefault(value, expected) {
    const result = await post("/model-default", {base: expected, selection: value});
    ++loading;
    base = result;
    if (byId("preferences")?.hidden === false) await refreshSettings().catch(err => { byId("feedback").textContent = err.message; });
  }
  async function apply(clear = false) {
    if (save.disabled || !model.trim() || !snapshot || !base) return;
    picker.inert = true;
    save.disabled = true;
    const id = current(), mode = scope.value;
    const old = compact(snapshot), prior = stored(id), pending = next.get(id);
    const value = clear ? old : {...compact(menu), model, effort};
    if (!clear && !same(menu, snapshot)) value.switchFrom = old;
    try {
      if (mode === "default") {
        await changeDefault(value, old);
      } else if (mode === "once") next.set(id, value);
      else {
        if (clear) localStorage.removeItem(key(id));
        else localStorage.setItem(key(id), JSON.stringify(value));
        next.delete(id);
      }
      if (source && source === draft.value) {
        draft.value = "";
        draft.dispatchEvent(new Event("input"));
      }
      picker.close();
      const fromSettings = byId("preferences")?.hidden === false;
      if (fromSettings) byId("modelSettings").after(notice);
      else byId("sessionLinks").before(notice);
      announce(value, scope.selectedOptions[0].textContent, async () => {
        if (mode === "default") await changeDefault(old, compact(value));
        else {
          if (pending) next.set(id, pending);
          else next.delete(id);
          if (mode === "session") {
            if (prior) localStorage.setItem(key(id), JSON.stringify(prior));
            else localStorage.removeItem(key(id));
          }
        }
      });
      sync();
      if (!fromSettings) draft.focus();
    } catch (err) { error.textContent = err.message; }
    finally { picker.inert = false; save.disabled = false; }
  }

  // Only standalone directives enter the picker. Ordinary prompts remain chat messages.
  function command(text) {
    const query = text.trim().toLowerCase().replace(/[.!?]$/, "");
    if (!/^\/model(?:\s|$)/.test(query) &&
        !/^(?:please )?(?:switch to|use|make|set) (?:a faster model|(?:low|medium|high) reasoning effort|(?:gpt[- ][\w.-]+|claude|sonnet|opus|chatgpt)(?: (?:sol|astra|mini|sonnet|opus|[\d.]+))*)(?: (?:for (?:this|the next) (?:chat|task|analysis|message|conversation|session)|my default(?: model)?))?$/.test(query)) return false;
    void open(/default/.test(query) ? "default" : /(?:message|task|analysis)$/.test(query) ? "once" : "session", text);
    return true;
  }
  function preselect(text) {
    const query = text.toLowerCase().replace(/[.!?]$/, "");
    const match = query.match(/\b(low|medium|high)\b/);
    const normalize = s => s.toLowerCase().replace(/[\s.-]/g, "");
    const requested = query.includes("faster model") ? {chatgpt:"sol",openai:"gpt-5-mini",anthropic:"sonnet", deepseek:"deepseek-flash", glm:"glm-5.3-flash", minimax:"MiniMax-M3.1-Flash"}[menu.provider] || "" :
      query.replace(/^(?:please )?(?:\/model|switch to|use|make|set)\s*/, "").replace(/ (?:for |my default).*$/, "").replace(/[.!?]$/, "");
    const candidates = [menu, ...Object.values(menus).filter(m => m.provider !== menu.provider)].flatMap(m => Object.keys(m.models).map(id => ({m, id})));
    const target = candidates.find(({id}) => [id, knownName(id)].some(x => x && normalize(x) === normalize(requested))) ||
      candidates.find(({m,id}) => /^(claude|opus|sonnet|chatgpt|sol|astra)$/.test(requested) && (normalize(id).includes(normalize(requested)) || providers[m.provider].toLowerCase() === requested));
    if (match && levels().includes(match[1])) {
      effort = match[1];
      updateSummary();
    } else if (target) {
      provider.value = target.m.provider;
      setChoice(target.m, {...compact(target.m), model: target.id, effort: target.m.models[target.id].includes("medium") ? "medium" : "default"});
    } else if (requested) {
      error.textContent = localize("Model unavailable");
      save.disabled = true;
    }
  }
  async function open(mode = "session", text = "", suggest = true) {
    const token = ++opening;
    closePanel();
    byId("modelWarning").textContent = "";
    byId("providerChoice").hidden = true;
    reset.hidden = effortRow.hidden = true;
    effortRow.disabled = false;
    source = text;
    error.textContent = "";
    save.disabled = modelRow.disabled = true;
    scope.disabled = provider.disabled = true;
    picker.showModal();
    await loadModels();
    if (!picker.open || token !== opening) return;
    if (!base) return unavailable();
    let extra;
    if (local) {
      try {
        const response = await api("/model-options");
        if (response.ok) extra = await response.json();
      } catch { /* Session choices still work without account management. */ }
    }
    if (!picker.open || token !== opening) return;
    if (!base) return unavailable();
    snapshot = base;
    menus = {...extra, [base.provider]: base};
    provider.replaceChildren(...Object.keys(menus).map(k => new Option(providers[k], k)));
    byId("providerChoice").hidden = provider.length < 2;
    scope.querySelector('[value="default"]').disabled = !extra;
    scope.value = mode;
    scope.disabled = byId("preferences")?.hidden === false;
    selectScope();
    provider.disabled = save.disabled = modelRow.disabled = false;
    if (text && suggest) preselect(text.trim());
    if (mode === "default" && !extra) {
      modelRow.disabled = effortRow.disabled = true;
      error.textContent = localize("Open Settings on the agent host to manage saved accounts.");
      save.disabled = true;
    }
    modelRow.focus();
  }
  function sent(id, session, choice, consumed = true) {
    const pending = next.get(id);
    if (same(pending, choice) && pending.model === choice.model && pending.effort === choice.effort) {
      if (consumed) next.delete(id);
      else if (!id && session) {
        next.set(session, pending);
        next.delete(id);
      }
    }
    // A retry branches the conversation. Keep the original chat's choice too.
    const override = stored(id);
    if (session && session !== id && override) {
      localStorage.setItem(key(session), JSON.stringify(override));
      if (!id) localStorage.removeItem(key(id));
    }
    notice.hidden = true;
    sync();
  }
  byId("chatModel").onclick = () => { byId("hostDetails").hidePopover(); void open(); };
  if (byId("modelSettingsButton")) byId("modelSettingsButton").onclick = () => void open("default");
  byId("cancelModel").onclick = () => picker.close();
  save.onclick = () => apply();
  reset.onclick = () => { setChoice(snapshot, compact(snapshot)); void apply(true); };
  picker.onclose = () => { if (!picker.open) { ++opening; closePanel(); source = ""; } };
  document.addEventListener("interface-language-change", () => { if (menu) updateSummary(); sync(); });
  return {open, command, sent, sync, selection, loadModels};
}
