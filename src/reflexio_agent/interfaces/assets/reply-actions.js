/* exported previewText, copyChatText, createReplyActions */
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

function createReplyActions(retry, engineSelect, fetchClip, insertQuote) {
  const synth = window.speechSynthesis;
  // Chromium may populate the voice list asynchronously after the first query.
  synth?.getVoices?.();
  let reading = null;
  function updateButtons(root = document) {
    for (const button of root.querySelectorAll("button[data-speech]")) {
      button.hidden = engineSelect.value === "system" && (!synth || !window.SpeechSynthesisUtterance);
      const state = reading?.id === button.dataset.speech ? (reading.paused ? "resume" : "pause") : "read";
      button.dataset.state = state;
      const label = localize({read: "Read aloud", pause: "Pause reading", resume: "Resume reading"}[state]);
      button.setAttribute("aria-label", label);
      if (button.lastElementChild?.className === "reply-tip") button.lastElementChild.textContent = label;
      if (state !== "read" && reading.message !== undefined) {
        button.parentElement.querySelector('[role="status"]').textContent = localize(reading.message);
      }
    }
  }
  function stop() {
    if (!reading) { updateButtons(); return; }
    const current = reading;
    reading = null;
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

  function deviceVoice(locale, enhancedOnly = false) {
    const voices = synth?.getVoices?.() || [];
    const language = locale.split("-")[0].toLowerCase();
    const quality = voice => /premium/i.test(voice.name) ? 3 :
      /enhanced|natural|neural/i.test(voice.name) ? 2 : 0;
    return voices.filter(v => v.localService && (!enhancedOnly || quality(v)) &&
      v.lang.split(/[-_]/)[0].toLowerCase() === language).sort((a, b) =>
      quality(b) - quality(a) || Number(b.default) - Number(a.default) ||
      Number(b.lang === locale) - Number(a.lang === locale))[0];
  }

  function speak(id, text, feedback) {
    if (reading?.id === id) {
      reading.paused = !reading.paused;
      if (reading.audio) {
        if (reading.paused) reading.audio.pause();
        else if (reading.url) { reading.status(""); void reading.audio.play().catch(reading.fail); }
      } else if (reading.paused) synth.pause();
      else synth.resume();
      updateButtons();
      return;
    }
    stop();
    const splitLong = sentence => sentence.match(/[\s\S]{1,180}(?:\s+|$)|[\s\S]{1,180}/gu) || [];
    text = text.replace(/\s+/gu, " ").trim();
    const locale = navigator.language;
    const chunks = Intl.Segmenter
      ? Array.from(new Intl.Segmenter(locale, {granularity: "sentence"}).segment(text),
        part => splitLong(part.segment)).flat()
      : splitLong(text);
    const engine = engineSelect.value;
    const status = message => {
      const button = document.querySelector(`button[data-speech="${CSS.escape(id)}"]`);
      if (reading?.id === id) reading.message = message;
      (button?.parentElement.querySelector('[role="status"]') || feedback).textContent = localize(message);
    };
    if (engine !== "system") {
      const audio = new Audio();
      const passages = [];
      for (const part of chunks) {
        if (!part.trim()) continue;
        if (passages.length && passages.at(-1).length + part.length <= 500) {
          passages[passages.length - 1] += part;
        } else passages.push(part.trimStart());
      }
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
        if (current.index === passages.length) { stop(); return; }
        status(engine === "local" ? "Preparing local voice…" : "Preparing voice…");
        try {
          const clip = await fetchClip(engine, passages[current.index++], current.abort.signal);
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
    const preferred = deviceVoice(locale, true);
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
      if (preferred) utterance.voice = preferred;
      current.utterance = utterance;
      utterance.onend = next;
      utterance.onerror = () => {
        if (reading !== current) return;
        stop();
        status("Read aloud unavailable");
      };
      synth.speak(utterance);
    }
    synth.resume();
    next();
    updateButtons();
  }

  function add(section, event, promptId, runStart) {
    const row = document.querySelector("#replyActions").content.firstElementChild.cloneNode(true);
    const again = row.querySelector("[data-retry]");
    again.hidden = !promptId;
    again.onclick = () => retry(event.id, promptId, runStart);
    if (event.kind === "finished") {
      row.replaceChildren(again);
    } else {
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
      voice.dataset.speech = event.id;
      voice.onclick = () => {
        const content = section.cloneNode(true);
        for (const card of content.querySelectorAll(".code-card:is(.previewing, .awaiting-preview):has(.document-preview)")) {
          card.replaceWith(document.createTextNode(previewText(card) + " "));
        }
        for (const controls of content.querySelectorAll(
          ".reply-actions, .code-toolbar, :is(.previewing, .awaiting-preview) > pre, template"
        )) controls.remove();
        for (const block of content.querySelectorAll("p,li,h1,h2,h3,h4,pre,br")) block.append("\n");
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
    updateButtons(row);
  }
  return {add, stop, updateButtons, speak, deviceVoice};
}
