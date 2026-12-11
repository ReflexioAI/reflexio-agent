/* exported createChatFind */
function createChatFind(chat, transcript) {
  const button = chat.querySelector("#findInChat"), bar = chat.querySelector("#chatFind");
  const query = bar.querySelector("input"), status = bar.querySelector('[role="status"]');
  const steps = Array.from(bar.querySelectorAll("[data-find]"));
  let matches = [], current = 0;

  function find(text) {
    const escape = value => value.replace(/[.*+?^$\\{}()|[\]]/g, "\\$&");
    const literal = new RegExp(escape(text), "giu");
    const prose = new RegExp(text.split(/[ \t\r\n\f]+/).map(escape).join("[ \\t\\r\\n\\f]+"), "giu");
    const found = [];
    for (const body of transcript.querySelectorAll(
      'section[data-kind="assistant"], section[data-kind="user"] > p'
    )) {
      const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
      let block, parts = [], content = "";
      function addMatches() {
        let part = 0;
        const pattern = block?.matches("pre") ? literal : prose;
        for (const hit of content.matchAll(pattern)) {
          const end = hit.index + hit[0].length;
          while (parts[part].end <= hit.index) part++;
          const start = parts[part];
          while (parts[part].end < end) part++;
          const finish = parts[part];
          const range = new Range();
          range.setStart(start.node, hit.index - start.offset);
          range.setEnd(finish.node, end - finish.offset);
          found.push(range);
        }
      }
      while (walker.nextNode()) {
        const node = walker.currentNode;
        const parent = node.parentElement;
        if (!node.length || parent.closest(".reply-actions, .code-toolbar, .code-preview-body, .previewing > pre, [hidden]")) continue;
        const next = parent.closest("p, li, pre, h1, h2, h3, h4, h5, h6, th, td") || body;
        if (next !== block) {
          addMatches();
          block = next;
          parts = [];
          content = "";
        }
        parts.push({node, offset: content.length, end: content.length + node.length});
        content += node.data;
      }
      addMatches();
    }
    return found;
  }

  function draw(reveal) {
    const active = matches[current];
    for (const step of steps) step.disabled = matches.length < 2;
    const text = active
      ? localize("{current} of {total}").replace("{current}", current + 1).replace("{total}", matches.length)
      : query.value.trim() ? localize("No matches") : "";
    if (text !== status.textContent) status.textContent = text;
    if (CSS.highlights) {
      const all = new Highlight(), selected = new Highlight();
      for (const range of matches) all.add(range);
      if (active) selected.add(active);
      selected.priority = 1;
      CSS.highlights.set("chat-matches", all);
      CSS.highlights.set("chat-current-match", selected);
    }
    if (active && reveal) {
      const code = active.startContainer.parentElement.closest(".code-card pre");
      if (code) {
        const match = active.getBoundingClientRect(), view = code.getBoundingClientRect();
        if (match.top < view.top || match.bottom > view.bottom) code.scrollTop += match.top - view.top;
        if (match.left < view.left || match.right > view.right) code.scrollLeft += match.left - view.left;
      }
      const match = active.getBoundingClientRect(), view = transcript.getBoundingClientRect();
      transcript.scrollTop += match.top - view.top - (view.height - match.height) / 2;
    }
  }

  function refresh(reveal = false) {
    if (bar.hidden) return;
    const text = query.value.trim();
    matches = text ? find(text) : [];
    current = Math.min(current, Math.max(0, matches.length - 1));
    draw(reveal);
  }
  function step(delta) {
    if (!matches.length) return;
    current = (current + delta + matches.length) % matches.length;
    draw(true);
  }
  function close(restoreFocus = false) {
    if (bar.hidden) return;
    bar.hidden = true;
    query.value = status.textContent = "";
    current = 0;
    matches = [];
    CSS.highlights?.delete("chat-matches");
    CSS.highlights?.delete("chat-current-match");
    if (restoreFocus) button.focus();
  }
  function open() {
    bar.hidden = false;
    query.select();
    query.focus();
    refresh();
  }
  for (const control of steps) control.onclick = () => step(Number(control.dataset.find));
  bar.querySelector("[data-close]").onclick = () => close(true);
  query.oninput = () => { current = 0; refresh(true); };
  bar.onkeydown = event => {
    if (event.isComposing) return;
    if (event.key === "Escape") {
      event.preventDefault();
      close(true);
    } else if (event.target === query && event.key === "Enter") {
      event.preventDefault();
      step(event.shiftKey ? -1 : 1);
    }
  };
  button.onclick = open;
  document.addEventListener("keydown", event => {
    if (event.defaultPrevented || event.isComposing || chat.hidden || !transcript.childElementCount ||
        document.querySelector("dialog[open], :popover-open") ||
        !(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey || event.key.toLowerCase() !== "f") return;
    event.preventDefault();
    open();
  });
  return {refresh, close};
}
