/* exported copyChatText, createReplyActions */
async function copyChatText(value, trigger) {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(value);
  const text = document.createElement("textarea");
  text.value = value;
  document.body.append(text);
  try {
    text.select();
    if (!document.execCommand("copy")) throw Error("Copy failed");
  } finally {
    text.remove();
    trigger.focus();
  }
}

function createReplyActions(retry) {
  const synth = window.speechSynthesis;
  let reading = null;
  function updateButtons(root = document) {
    for (const button of root.querySelectorAll("button[data-speech]")) {
      const state = reading?.id === button.dataset.speech ? (reading.paused ? "resume" : "pause") : "read";
      button.dataset.state = state;
      button.title = {read: "Read aloud", pause: "Pause reading", resume: "Resume reading"}[state];
      button.setAttribute("aria-label", button.title);
    }
  }
  function stop() {
    if (!reading) return;
    reading = null;
    synth.cancel();
    updateButtons();
  }
  window.addEventListener("pagehide", stop);

  function speak(id, text, feedback) {
    if (reading?.id === id) {
      reading.paused = !reading.paused;
      if (reading.paused) synth.pause();
      else synth.resume();
      updateButtons();
      return;
    }
    stop();
    const chunks = text.match(/[\s\S]{1,180}(?:\s+|$)|[\s\S]{1,180}/gu) || [];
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
      current.utterance = utterance;
      utterance.onend = next;
      utterance.onerror = () => {
        if (reading !== current) return;
        stop();
        feedback.textContent = "Read aloud unavailable";
      };
      synth.speak(utterance);
    }
    synth.resume();
    next();
    updateButtons();
  }

  function add(section, reply, canRetry) {
    const row = document.querySelector("#replyActions").content.firstElementChild.cloneNode(true);
    const feedback = row.querySelector('[role="status"]');
    row.querySelector("[data-copy]").onclick = async event => {
      try {
        await copyChatText(reply.data, event.currentTarget);
        feedback.textContent = "Copied";
      } catch { feedback.textContent = "Copy failed"; }
      setTimeout(() => { feedback.textContent = ""; }, 1800);
    };
    const voice = row.querySelector("[data-speech]");
    voice.hidden = !synth || !window.SpeechSynthesisUtterance;
    voice.dataset.speech = reply.id;
    voice.onclick = () => {
      const content = section.cloneNode(true);
      for (const controls of content.querySelectorAll(".reply-actions, .code-toolbar, .code-preview-body, template")) controls.remove();
      for (const block of content.querySelectorAll("p,li,h1,h2,h3,h4,pre,br")) block.append("\n");
      speak(reply.id, content.textContent.trim(), feedback);
    };
    const again = row.querySelector("[data-retry]");
    again.hidden = !canRetry;
    again.onclick = () => retry(reply.id);
    section.append(row);
    updateButtons(row);
  }
  return {add, stop};
}
