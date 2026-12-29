/* global previewText */
/* exported createChatFind */
function createChatFind(chat, transcript) {
  const bar = chat.querySelector("#chatFind");
  const query = bar.querySelector("input"), status = bar.querySelector('[role="status"]');
  const steps = Array.from(bar.querySelectorAll("[data-find]"));
  let matches = [], current = 0;

  function searchable(parent, getStyle) {
    if (parent.classList.contains("preview-caption")) return true;
    if (parent.closest(".reply-actions, .code-toolbar, .code-preview-body:not(.automatic-preview > *), .previewing > pre, [hidden]")) return false;
    for (let detail = parent.closest("details:not([open])"); detail;
      detail = detail.parentElement.closest("details:not([open])")) {
      if (!detail.querySelector(":scope > summary")?.contains(parent)) return false;
    }
    const rich = parent.closest(".rich-reply");
    if (rich) {
      if (getStyle(parent).visibility !== "visible") return false;
      for (let element = parent; element !== rich; element = element.parentElement) {
        if (getStyle(element).display === "none") return false;
      }
    }
    return true;
  }

  function find(text) {
    const escape = value => value.replace(/[.*+?^$\\{}()|[\]]/g, "\\$&");
    const literal = new RegExp(escape(text), "giu");
    const prose = new RegExp(text.split(/[ \t\r\n\f]+/).map(escape).join("[ \\t\\r\\n\\f]+"), "giu");
    // Show the matching text beside the isolated frame during search.
    for (const frame of transcript.querySelectorAll('.code-preview-body > iframe[sandbox=""]')) {
      if (frame.nextElementSibling) continue;
      const caption = document.createElement("div");
      caption.className = "preview-caption";
      caption.textContent = previewText(frame.closest(".code-card"));
      frame.after(caption);
    }
    const found = [];
    const styles = new WeakMap();
    const getStyle = element => {
      if (!styles.has(element)) styles.set(element, getComputedStyle(element));
      return styles.get(element);
    };
    for (const body of transcript.querySelectorAll(
      'section:is([data-kind="assistant"], [data-kind="draft"]), section[data-kind="user"] > p'
    )) {
      const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT,
        node => node.nodeType === Node.TEXT_NODE || node.tagName === "BR" ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP);
      let block, parts = [], content = "";
      function addMatches() {
        let part = 0;
        const pattern = block?.closest("pre") ? literal : prose;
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
        if (!searchable(parent, getStyle)) continue;
        let next = parent;
        while (next !== body && /^(inline|contents)$/.test(getStyle(next).display)) next = next.parentElement;
        if (next !== block) {
          addMatches();
          block = next;
          parts = [];
          content = "";
        }
        if (node.nodeType === Node.TEXT_NODE) {
          if (!node.length) continue;
          parts.push({node, offset: content.length, end: content.length + node.length});
          content += node.data;
        } else {
          content += "\n";
        }
      }
      addMatches();
    }
    return found;
  }

  function draw(reveal) {
    const active = matches[current];
    const caption = active?.startContainer.parentElement.closest(".preview-caption");
    for (const item of transcript.querySelectorAll(".preview-caption")) item.hidden = item !== caption;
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
      for (let element = active.startContainer.parentElement; element && element !== transcript; element = element.parentElement) {
        const style = getComputedStyle(element);
        if (!["auto", "scroll"].includes(style.overflowX) && !["auto", "scroll"].includes(style.overflowY)) continue;
        const match = active.getBoundingClientRect(), view = element.getBoundingClientRect();
        if (match.top < view.top || match.bottom > view.bottom) element.scrollTop += match.top - view.top;
        let left = view.left, right = view.right;
        if (element.classList.contains("reply-table")) {
          const cell = active.startContainer.parentElement.closest("td, th");
          const label = cell?.parentElement.firstElementChild;
          if (label && cell !== label && getComputedStyle(label).position === "sticky") {
            const edge = label.getBoundingClientRect();
            if (style.direction === "rtl") right = edge.left;
            else left = edge.right;
          }
        }
        if (match.left < left || match.right > right) element.scrollLeft += match.left - left;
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
    for (const item of transcript.querySelectorAll(".preview-caption")) item.remove();
    query.value = status.textContent = "";
    current = 0;
    matches = [];
    CSS.highlights?.delete("chat-matches");
    CSS.highlights?.delete("chat-current-match");
    if (restoreFocus) chat.querySelector("form textarea").focus();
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
  return {open, refresh, close};
}
