/* exported previewText, copyChatText, legacyPhrase, createReplyActions */
// Sandboxed documents have no accessible live DOM. Extract labels for Find
// and Read Aloud without mounting the markup or loading its resources.
function previewText(card) {
  const template = document.createElement("template");
  template.innerHTML = card.querySelector(":scope > pre").textContent;
  const fragment = template.content;
  const hidden = style => style.display === "none" || ["hidden", "collapse"].includes(style.visibility);
  const excluded = [...fragment.querySelectorAll("script, style, noscript, [hidden], [aria-hidden=true]")];
  // Resolve simple author rules in source order, then apply inline overrides.
  const styles = new Map();
  function apply(element, style) {
    const values = styles.get(element) || {};
    for (const property of ["display", "visibility"]) {
      if (style[property]) values[property] = style[property];
    }
    styles.set(element, values);
  }
  for (const style of fragment.querySelectorAll("style")) {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(style.textContent);
    for (const rule of sheet.cssRules) {
      if (!rule.selectorText || !(rule.style.display || rule.style.visibility)) continue;
      try {
        for (const element of fragment.querySelectorAll(rule.selectorText)) apply(element, rule.style);
      }
      catch { /* Some stylesheet selectors cannot be queried in a fragment. */ }
    }
  }
  for (const element of fragment.querySelectorAll("[style]")) apply(element, element.style);
  for (const [element, style] of styles) {
    if (hidden(style)) element.remove();
  }
  for (const element of excluded) element.remove();
  for (const details of fragment.querySelectorAll("details:not([open])")) {
    const summary = details.querySelector(":scope > summary");
    details.replaceChildren(summary || "");
  }
  const label = fragment.querySelector("[aria-label]")?.getAttribute("aria-label") ||
    fragment.querySelector("img[alt]")?.getAttribute("alt") || fragment.querySelector("svg title")?.textContent;
  for (const title of fragment.querySelectorAll("title")) title.remove();
  for (const block of fragment.querySelectorAll("text, div, p, li, h1, h2, h3, td, br")) block.append(" ");
  return fragment.textContent.trim() || label || "";
}

async function copyChatText(value, trigger) {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(value);
  const text = document.createElement("textarea");
  text.value = value;
  document.body.append(text);
  try {
    text.select();
    if (!document.execCommand("copy")) throw Error(localize("Copy failed"));
  } finally {
    text.remove();
    trigger.focus();
  }
}

// Recover old single-button speech demos from their visible label. Never run
// generated JS in chat or give a preview access to the speech service.
function legacyPhrase(card) {
  const source = card.querySelector("pre").textContent;
  if (!source.includes("SpeechSynthesisUtterance") || /\bon\w+\s*=/i.test(
    source.replace(/<script\b[^>]*>[\s\S]*?<\/script\s*>/gi, "")
  )) return null;
  const template = document.createElement("template");
  template.innerHTML = source;
  const content = template.content;
  if (content.querySelectorAll("script").length !== 1 ||
      [...content.querySelectorAll("*")].some(node => [...node.attributes].some(attr => /^on/i.test(attr.name)))) return null;
  const script = content.querySelector("script").textContent;
  const literal = script.match(/\b(?:const|let|var)\s+(\w+)\s*=\s*new SpeechSynthesisUtterance\((['"])([^'"\\\n]{1,160})\2\)\s*;\s*\1\.lang\s*=\s*['"]([a-z]{2,3}(?:-[a-z]{2,8})*)['"]/i);
  for (const extra of content.querySelectorAll("meta, script, style, p[role=status]:empty")) extra.remove();
  const button = content.querySelector("button");
  if (!literal || !button || content.querySelectorAll("*").length !== 1 ||
      content.textContent.trim() !== button.textContent.trim()) return null;
  const label = button.textContent.trim().replace(/^🔊\s*/, "");
  if (!["“”", '""', "‘’", "''"].some(pair => label === "Play " + pair[0] + literal[3] + pair[1])) return null;
  // Only replace the simple Play template. Extra behavior belongs in the sandbox.
  const body = script.replace(literal[0], "UTTERANCE").replace(/\s+/g, "")
    .replace(/^(?:const|let|var)(?:\w+=document\.getElementById\(['"][\w-]+['"]\)[,;])+/, "")
    .replace(/\w+\.onerror=\(\)=>\{\w+\.textContent=(['"])[^'"]*\1;?\};/, "")
    .replace(/catch\(\w+\)\{\w+\.textContent=(['"])[^'"]*\1;?\}/, "")
    .replace(/\w+\.textContent=(?:''|"");/, "")
    .replace(/\w+\.rate=[\d.]+;/, "")
    .replace(/^(?:\w+\.onclick=\(\)=>\{)?(?:try\{)?UTTERANCE;(?:window\.)?/, "");
  const speak = `speechSynthesis.speak(${literal[1]})`;
  if (!body.startsWith(speak) || !/^[;}]*$/.test(body.slice(speak.length))) return null;
  const phrase = document.createElement("span");
  phrase.className = "spoken-phrase";
  phrase.lang = literal[4];
  phrase.textContent = literal[3];
  return phrase;
}

function createReplyActions(retry, engineSelect, voiceService, insertQuote) {
  const synth = window.speechSynthesis;
  // Chromium may populate the voice list asynchronously after the first query.
  synth?.getVoices?.();
  const recordings = window.chatRecordings(stop);
  let reading = null;
  function updateButtons(root = document) {
    recordings.check();
    for (const button of root.querySelectorAll("button[data-speech]")) {
      const phrase = button.closest(".spoken-phrase");
      if (phrase) button.disabled = !!document.querySelector("#voiceStage:not([hidden])");
      button.hidden = !phrase && engineSelect.value === "system" && (!synth || !window.SpeechSynthesisUtterance);
      const state = reading?.id === button.dataset.speech ? (reading.paused ? "resume" : "pause") : "read";
      button.dataset.state = state;
      const label = localize({read: "Read aloud", pause: "Pause reading", resume: "Resume reading"}[state]);
      button.setAttribute("aria-label", phrase ? label + " " + button.textContent : label);
      if (button.lastElementChild?.className === "reply-tip") button.lastElementChild.textContent = label;
      if (state !== "read" && reading.message !== undefined) {
        button.parentElement.querySelector('[role="status"]').textContent = localize(reading.message);
      }
    }
  }
  function stop() {
    recordings.stop();
    if (!reading) { updateButtons(); return; }
    const current = reading;
    reading = null;
    current.cancelWait?.();
    if (current.audio) {
      current.abort.abort();
      current.audio.onended = current.audio.onerror = null;
      current.audio.pause();
      current.audio.removeAttribute("src");
      current.audio.load();
      if (current.url) URL.revokeObjectURL(current.url);
      current.status("");
    } else synth.cancel();
    updateButtons();
  }
  window.addEventListener("pagehide", stop);

  function speak(id, text, feedback, lang) {
    if (reading?.id === id) {
      reading.paused = !reading.paused;
      if (reading.audio) {
        if (reading.paused) reading.audio.pause();
        else if (reading.url) { reading.status(""); void reading.audio.play().catch(reading.fail); }
      } else if (reading.pendingVoice) {
        if (!reading.paused) reading.pendingVoice();
      } else if (reading.paused) synth.pause();
      else synth.resume();
      updateButtons();
      return;
    }
    stop();
    // Untagged neural voices infer language from spelling, even for numbers.
    // Use the English pack only where that inference is unambiguous.
    const usePack = lang && engineSelect.value === "local" &&
      voiceService.canonical(lang) === "en-Latn-US" && /^[A-Za-z'’ -]+$/.test(text) && /[a-z]/i.test(text);
    const engine = lang ? (usePack ? "local" : "system") : engineSelect.value;
    const chunks = lang ? [text] : voiceService.passages(text, engine === "system" ? 180 : 500);
    feedback.textContent = "";
    if (!chunks.length) return;
    const status = message => {
      const button = document.querySelector(`button[data-speech="${CSS.escape(id)}"]`);
      if (reading?.id === id) reading.message = message;
      (button?.parentElement.querySelector('[role="status"]') || feedback).textContent = localize(message);
    };
    if (engine !== "system") {
      const audio = new Audio();
      const current = {id, paused: false, audio, abort: new AbortController(), status,
        url: "", index: 0, fail(error) {
          if (reading !== current || error?.name === "AbortError") return;
          if (error?.name === "NotAllowedError" && current.url) {
            current.paused = true;
            status("Press Resume reading to play.");
            updateButtons();
            return;
          }
          stop();
          status(error?.message || "Audio playback failed");
        }};
      reading = current;
      async function nextClip() {
        if (reading !== current) return;
        if (current.url) URL.revokeObjectURL(current.url);
        current.url = "";
        if (current.index === chunks.length) { stop(); return; }
        status(engine === "local" ? "Preparing local voice…" : "Preparing voice…");
        try {
          const clip = await voiceService.fetchSpeech(engine, chunks[current.index++], current.abort.signal, lang);
          if (reading !== current) return;
          current.url = URL.createObjectURL(clip);
          audio.src = current.url;
          status("");
          if (!current.paused) await audio.play();
        } catch (error) { current.fail(error); }
      }
      audio.onended = nextClip;
      audio.onerror = current.fail;
      updateButtons();
      void nextClip();
      return;
    }
    if (!synth || !window.SpeechSynthesisUtterance) return status("Read aloud unavailable");
    let preferred;
    const current = {id, paused: false, index: 0, utterance: null};
    reading = current;
    function next() {
      if (reading !== current) return;
      if (current.index === chunks.length) {
        reading = null;
        updateButtons();
        return;
      }
      const utterance = new SpeechSynthesisUtterance(chunks[current.index++]);
      if (lang) utterance.lang = lang;
      if (preferred) utterance.voice = preferred;
      current.utterance = utterance;
      utterance.onend = next;
      utterance.onerror = () => {
        if (reading !== current) return;
        stop();
        status("Read aloud unavailable");
      };
      try { synth.speak(utterance); }
      catch { utterance.onerror(); }
    }
    function start(expired = false) {
      if (reading !== current) return;
      preferred = lang ? voiceService.deviceVoice(lang, false, true)
        : voiceService.deviceVoice(voiceService.locale(text), true);
      if (lang && !preferred && !expired) return;
      current.cancelWait?.();
      if (lang && !preferred) {
        stop();
        return status("Read aloud unavailable");
      }
      if (current.paused) return;
      current.pendingVoice = null;
      synth.resume();
      next();
    }
    if (lang && !voiceService.deviceVoice(lang, false, true)) {
      current.pendingVoice = () => start(!current.cancelWait);
      status("Preparing voice…");
      const timer = setTimeout(() => start(true), 1000);
      const changed = () => start();
      synth.addEventListener("voiceschanged", changed);
      current.cancelWait = () => {
        clearTimeout(timer);
        synth.removeEventListener("voiceschanged", changed);
        current.cancelWait = null;
        status("");
      };
    } else start();
    updateButtons();
  }

  function preparePhrase(phrase, id) {
    const text = phrase.textContent;
    const play = document.querySelector("#replyActions").content.querySelector("[data-speech]").cloneNode(true);
    play.dataset.speech = id;
    play.append(text);
    const status = document.createElement("small");
    status.setAttribute("role", "status");
    play.onclick = () => {
      if (!document.querySelector("#voiceStage:not([hidden])")) speak(id, text, status, phrase.lang);
    };
    phrase.replaceChildren(play, status);
  }

  function add(section, event, promptId, runStart) {
    const row = document.querySelector("#replyActions").content.firstElementChild.cloneNode(true);
    const again = row.querySelector("[data-retry]");
    again.hidden = !promptId;
    again.onclick = () => retry(event.id, promptId, runStart);
    if (event.kind === "finished") {
      row.replaceChildren(again);
    } else {
      recordings.enhance(section);
      const feedback = row.querySelector('[role="status"]');
      const quote = row.querySelector("[data-quote]");
      quote.onmousedown = mouse => { if (mouse.button === 0) mouse.preventDefault(); };
      quote.onclick = () => {
        const selection = window.getSelection();
        const text = section.contains(selection?.anchorNode) && section.contains(selection.focusNode) &&
            ![selection.anchorNode, selection.focusNode].some(node => node.parentElement?.closest(".reply-actions, .code-toolbar"))
          ? selection.toString().trim() : "";
        const excerpt = text || event.data.trim();
        insertQuote(excerpt.length > 1000 ? excerpt.slice(0, 1000) + "…" : excerpt, section);
      };
      row.querySelector("[data-copy]").onclick = async click => {
        try {
          await copyChatText(event.data, click.currentTarget);
          feedback.textContent = localize("Copied");
        } catch { feedback.textContent = localize("Copy failed"); }
        setTimeout(() => { feedback.textContent = ""; }, 1800);
      };
      const voice = row.querySelector("[data-speech]");
      section.querySelectorAll(".spoken-phrase").forEach((phrase, index) =>
        preparePhrase(phrase, event.id + ":phrase:" + index));
      voice.dataset.speech = event.id;
      voice.onclick = () => {
        const content = section.cloneNode(true);
        for (const grid of content.querySelectorAll(".photo-grid")) grid.replaceWith(grid.dataset.descriptions + "\n");
        for (const card of content.querySelectorAll(".code-card.previewing:has(.document-preview)")) {
          card.replaceWith(document.createTextNode(previewText(card) + " "));
        }
        for (const controls of content.querySelectorAll(
          ".reply-actions, .spoken-phrase small, .recording small, .code-toolbar, .previewing > pre, template"
        )) controls.remove();
        for (const block of content.querySelectorAll("p,li,h1,h2,h3,h4,pre,br")) block.append("\n");
        for (const row of content.querySelectorAll("tr")) {
          row.replaceWith(Array.from(row.cells, cell => cell.textContent.trim()).join(", ") + ".\n");
        }
        const text = content.textContent.trim();
        if (text || reading?.id === event.id) speak(event.id, text, feedback);
        else feedback.textContent = localize("Read aloud unavailable");
      };
    }
    for (const button of row.querySelectorAll("button")) {
      button.removeAttribute("title");
      const tip = document.createElement("span");
      tip.className = "reply-tip";
      tip.setAttribute("aria-hidden", "true");
      tip.textContent = button.getAttribute("aria-label");
      button.append(tip);
      function position() {
        const box = button.getBoundingClientRect();
        tip.style.left = Math.max(6, Math.min(innerWidth - tip.offsetWidth - 6,
          box.left + (box.width - tip.offsetWidth) / 2)) + "px";
        tip.style.top = (box.bottom + tip.offsetHeight + 6 < innerHeight ?
          box.bottom + 5 : box.top - tip.offsetHeight - 5) + "px";
      }
      button.onpointerenter = button.onfocus = () => { tip.hidden = false; position(); };
      button.onpointerleave = button.onblur = () => { tip.hidden = true; };
      button.onkeydown = event => { if (event.key === "Escape") tip.hidden = true; };
      tip.hidden = true;
    }
    section.append(row);
    updateButtons(section);
  }
  function closePreview(card) {
    if (reading && card.querySelector("[data-speech]")?.dataset.speech === reading.id) stop();
  }
  return {add, stop, updateButtons, speak, closePreview};
}
