/* exported createVoiceService */
// The caller owns the interaction (preview, editable draft or a hands-free turn).
// Capture, recognition, vocabulary, pronunciation and voice selection are shared.
function createVoiceService(api) {
  const draft = document.querySelector("#chat form textarea");
  const synth = window.speechSynthesis;
  async function microphone({live = false} = {}) {
    const preferred = localStorage.microphone;
    const stream = await navigator.mediaDevices.getUserMedia({audio: {
      echoCancellation: true, noiseSuppression: true,
      ...(preferred && {deviceId: {ideal: preferred}}),
    }});
    void api("/dictation-prepare", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({live, localVoice: live && localStorage.speechEngine !== "system"})}).catch(() => {});
    return stream;
  }

  function pcm16(samples) {
    return Int16Array.from(samples, v => Math.max(-32768, Math.min(32767, v * 32768)));
  }

  // Only bias recognition with a few terms from this draft and conversation.
  // Never take vocabulary from tool output, attachments or another app's input.
  function dictationHeaders({target = draft, destination, domain, apps, preview} = {}) {
    const names = [];
    if (domain) names.push(domain);
    // A partial name can prime the local decoder, never select an app for input.
    if (apps?.length && preview) {
      const words = text => text.toLowerCase().match(/[\p{L}\p{N}]{3,}/gu) || [];
      const tokens = new Set(words(preview));
      for (const app of apps) {
        if (app.length <= 48 && /^[\p{L}\p{N} .'-]+$/u.test(app) &&
            words(app).some(word => tokens.has(word))) names.push(app);
        if (names.length === 3) break;
      }
    }
    const contexts = destination === undefined ? [target.value.slice(-500)] : [];
    let question = "";
    if (destination === undefined && target === draft && !document.querySelector("#chat").hidden) {
      const recent = document.querySelectorAll("#chat article > section[data-kind=user] > p");
      const answers = document.querySelectorAll("#chat article > section[data-kind=assistant] p");
      question = answers[answers.length - 1]?.innerText.slice(-300).trim() || "";
      contexts.push(...Array.from(recent).slice(-3).reverse().map(p => p.innerText.slice(-500)));
    }
    const topics = new Set(names.map(name => name.toLowerCase()));
    // Keep multi-word names intact. Sentence starters are usually verbs.
    const candidates = /(?<![\p{L}\d_@])(?:([a-zA-Z]{3,24})(?=\.[a-z]{2,10}\b)|\p{Lu}[\p{L}\p{M}]{1,23})(?![\p{L}\d_@])/gu;
    for (const words of contexts) {
      let lastEnd = -1;
      const found = [];
      for (const match of words.matchAll(candidates)) {
        const name = match[0];
        if (!match[1] && /(?:^|[.!?])\s*$/.test(words.slice(0, match.index)) &&
            !/[a-z][A-Z]|^[A-Z]{2,}/.test(name)) continue;
        if (!match[1] && words[lastEnd] === " " && match.index === lastEnd + 1 &&
            found.at(-1).length + name.length < 48) {
          found[found.length - 1] += " " + name;
          lastEnd = -1;
        } else {
          found.push(name);
          lastEnd = match[1] ? -1 : match.index + name.length;
        }
      }
      for (const name of found) {
        if (topics.has(name.toLowerCase())) continue;
        topics.add(name.toLowerCase());
        const phrase = question.endsWith("?") &&
          question.match(new RegExp("\\b" + name + " [a-z]{3,20}\\b", "i"))?.[0];
        names.push(phrase || name);
        if (names.length === 6) break;
      }
      if (names.length === 6) break;
    }
    const terms = names.map(name => encodeURIComponent(name).replaceAll("%20", " ")).join(",");
    return {"Content-Type": "application/octet-stream", ...(terms && {"X-Reflexio-Terms": terms})};
  }

  async function transcribe(body, signal, mode, context) {
    const headers = mode.endsWith("preview")
      ? {"Content-Type": "application/octet-stream"} : dictationHeaders(context);
    if (mode) headers["X-Reflexio-Voice"] = mode;
    const response = await api("/dictation", {method: "POST", signal, headers, body});
    const data = await response.json();
    if (!response.ok) throw Error(data.error || localize("Could not transcribe recording."));
    return data.text.trim();
  }

  function locale(text) {
    if (/\p{Script=Han}/u.test(text) && !/[\p{Script=Hiragana}\p{Script=Katakana}]/u.test(text)) return "zh-CN";
    const language = document.documentElement.lang || navigator.language;
    return navigator.language.split("-")[0] === language ? navigator.language : language;
  }

  function passages(text, limit, separateSentences = false) {
    const plain = text.replace(/!?\[([^\]\n]+)\]\(https?:\/\/[^\s)]+\)/gu, "$1")
      .replace(/^\s*(?:#{1,6}|[-*+])\s+/gmu, "")
      .replace(/\*\*([^*\n]+)\*\*/gu, "$1").replace(/`([^`\n]+)`/gu, "$1")
      .replace(/\s+/gu, " ").trim();
    const segments = Intl.Segmenter ? new Intl.Segmenter(locale(plain), {granularity: "sentence"}).segment(plain)
      : [{segment: plain}];
    const parts = [];
    let current = "";
    for (let {segment} of segments) {
      if (current && (separateSentences || current.length + segment.length > limit)) {
        parts.push(current.trim());
        current = "";
      }
      while (segment.length > limit) {
        const head = segment.slice(0, limit);
        const pause = Math.max(head.lastIndexOf(", "), head.lastIndexOf("，"));
        const cut = pause > limit / 2 ? pause + 1 : head.lastIndexOf(" ") > 0
          ? head.lastIndexOf(" ") : /[\uD800-\uDBFF]$/.test(head) ? limit - 1 : limit;
        parts.push(segment.slice(0, cut).trim());
        segment = segment.slice(cut).trimStart();
      }
      current += segment;
    }
    if (current.trim()) parts.push(current.trim());
    return parts;
  }

  function canonical(tag) {
    try { return new Intl.Locale(tag.replaceAll("_", "-")).maximize().baseName; }
    catch { return ""; }
  }

  function deviceVoice(locale, enhancedOnly = false, exact = false) {
    const voices = synth?.getVoices?.() || [];
    const language = locale.split("-")[0].toLowerCase();
    const target = exact && locale.includes("-") ? canonical(locale) : null;
    if (target === "") return undefined;
    const quality = voice => /premium/i.test(voice.name) ? 3 :
      /enhanced|natural|neural/i.test(voice.name) ? 2 : 0;
    return voices.filter(v => v.localService && (!enhancedOnly || quality(v)) &&
      (target ? canonical(v.lang) === target
        : v.lang.split(/[-_]/)[0].toLowerCase() === language)).sort((a, b) =>
      quality(b) - quality(a) || Number(b.default) - Number(a.default) ||
      Number(b.lang === locale) - Number(a.lang === locale))[0];
  }

  async function fetchSpeech(engine, text, signal, lang) {
    const response = await api("/speech", {method: "POST", signal,
      headers: {"Content-Type": "application/json"}, body: JSON.stringify({engine, text, lang})});
    if (!response.ok) {
      const error = Error((await response.json()).error || "Speech unavailable");
      error.status = response.status;
      throw error;
    }
    return response.blob();
  }

  function playback(failed) {
    return createVoicePlayback({fetchSpeech, deviceVoice, passages, locale}, failed);
  }
  return {microphone, pcm16, transcribe, locale, passages, canonical, deviceVoice, fetchSpeech, playback};
}

// Companion never opts a user into sending automatic replies to a cloud voice.
function createVoicePlayback({fetchSpeech, deviceVoice, passages, locale}, failed) {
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
    queue[0]?.abort?.abort();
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
  function useLocal(language) {
    return localStorage.speechEngine !== "system" && /^(en|zh)\b/i.test(language);
  }
  // Only prepare the next sentence, and only once playback has started.
  // It owns its request so ending this clip doesn't cancel the next one.
  function prepareNext() {
    const item = queue[0];
    if (!current?.playing || !item || item.wav || !useLocal(item.language)) return;
    item.abort = new AbortController();
    item.wav = localClip(item.text, item.abort.signal).catch(() => null);
  }
  function next() {
    if (!queue.length) return;
    if (current) return prepareNext();
    const item = queue.shift();
    const neural = useLocal(item.language);
    if (!neural) item.abort?.abort();
    play(item.text, item.language, neural, true, neural ? item : null);
  }
  function play(text, locale, neural, retry, prepared) {
    const clip = current = {abort: prepared?.abort || new AbortController()};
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
      prepareNext();
    };
    async function local() {
      try {
        // A first-use model download may take much longer than one conversation turn.
        const deadline = Math.max(6000, text.length * 75);
        clip.timer = setTimeout(error, retry && deviceVoice(locale) ? deadline : 90000);
        const wav = await (prepared?.wav || localClip(text, signal));
        if (current !== clip) return;
        if (!wav) return error();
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
      const neural = useLocal(locale(text));
      for (const part of passages(text, neural ? 120 : 240, neural)) {
        queue.push({text: part, language: locale(part)});
      }
      next();
    }
  };
}
