function createComposer(api) {
  const byId = (id) => document.getElementById(id);
  const model = byId("model"), custom = byId("customModel"), effort = byId("effort");
  const status = byId("composerStatus"), mic = byId("dictate");
  const discardButton = byId("discardRecording"), player = byId("recording");
  const draft = document.querySelector("textarea");
  const send = document.querySelector("#chat button[type=submit]");
  let menu, active;

  function updateEfforts() {
    const levels = menu.models[model.value] || [];
    effort.replaceChildren(new Option("Default", "default"), ...levels.map(
      (level) => new Option(level[0].toUpperCase() + level.slice(1), level)
    ));
    effort.disabled = !levels.length;
  }

  async function loadModels() {
    try {
      const response = await api("/models");
      if (!response.ok) throw Error("Could not load model choices.");
      const next = await response.json();
      const previous = menu && selection();
      menu = next;
      model.replaceChildren(...Object.keys(menu.models).map((id) => new Option(id, id)));
      model.disabled = false;
      model.hidden = menu.custom;
      model.parentElement.hidden = menu.custom;
      custom.hidden = !menu.custom;
      custom.value = model.value = menu.model;
      const same = previous?.provider === menu.provider && previous.endpoint === menu.endpoint;
      if (same && (menu.custom || Object.hasOwn(menu.models, previous.model))) {
        if (menu.custom) custom.value = previous.model;
        else model.value = previous.model;
      }
      updateEfforts();
      if (same && Array.from(effort.options).some(o => o.value === previous.effort)) {
        effort.value = previous.effort;
      }
    } catch (err) {
      menu = null;
      model.disabled = effort.disabled = true;
      status.textContent = err.message;
    }
  }

  function selection() {
    if (!menu) return null;
    return { provider: menu.provider, endpoint: menu.endpoint,
      model: menu.custom ? custom.value.trim() : model.value, effort: effort.value };
  }
  model.onchange = updateEfforts;

  function release(job) {
    clearTimeout(job.timer);
    job.stream?.getTracks().forEach(track => track.stop());
  }

  function discard() {
    const job = active;
    active = null;
    if (job) {
      job.abort.abort();
      if (job.recorder?.state === "recording") job.recorder.stop();
      release(job);
      if (job.url) URL.revokeObjectURL(job.url);
    }
    player.pause();
    player.removeAttribute("src");
    player.load();
    discardButton.hidden = player.hidden = true;
    send.disabled = false;
    mic.disabled = false;
    mic.textContent = "Dictate";
    status.textContent = "";
  }

  async function finish(job, blob) {
    release(job);
    if (active !== job) return;
    mic.disabled = true;
    mic.textContent = "Transcribing…";
    status.textContent = "Transcribing locally. First use downloads the speech model.";
    job.url = URL.createObjectURL(blob);
    player.src = job.url;
    player.hidden = false;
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
      if (!response.ok) throw Error(data.error || "Could not transcribe recording.");
      if (data.text) {
        draft.value += (draft.value && !/\s$/.test(draft.value) ? " " : "") + data.text;
        draft.focus();
      }
      status.textContent = data.text ? "Transcript added to draft." : "No speech detected.";
    } catch (err) {
      if (active === job) status.textContent = err.message;
    } finally {
      if (active === job) {
        send.disabled = false;
        mic.disabled = false;
        mic.textContent = "Dictate";
      }
    }
  }

  mic.onclick = async () => {
    if (active?.recorder?.state === "recording") {
      active.recorder.stop();
      mic.disabled = true;
      return;
    }
    discard();
    const job = { abort: new AbortController() };
    active = job;
    send.disabled = true;
    mic.disabled = true;
    discardButton.hidden = false;
    status.textContent = "Waiting for microphone permission…";
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
        throw Error("This browser cannot record audio. Open Reflexio on localhost or in the desktop app.");
      }
      const stream = await navigator.mediaDevices.getUserMedia({audio: true});
      if (active !== job) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      job.stream = stream;
      const recorder = job.recorder = new MediaRecorder(stream);
      const chunks = [];
      recorder.ondataavailable = e => chunks.push(e.data);
      recorder.onstop = () => finish(job, new Blob(chunks, {type: recorder.mimeType}));
      recorder.onerror = () => {
        if (active === job) { discard(); status.textContent = "Microphone recording failed."; }
      };
      recorder.start();
      job.timer = setTimeout(() => { if (recorder.state === "recording") recorder.stop(); }, 120000);
      mic.disabled = false;
      mic.textContent = "Finish dictation";
      status.textContent = "Recording from your default microphone…";
    } catch (err) {
      if (active === job) {
        discard();
        status.textContent = err.name === "NotAllowedError" ? "Allow microphone access to dictate." : err.message;
      }
    }
  };
  discardButton.onclick = discard;
  window.addEventListener("pagehide", discard);
  return { loadModels, selection, discard };
}
