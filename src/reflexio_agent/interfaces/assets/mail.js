// Only journaled Gmail proposals can create a composer. Mail content is always plain text.
window.emailCard = function (event, delivery, id, {post, node, lineIcon, localize, showMessagePopup, canSend}) {
  const draft = event.data.result;
  const key = "email:" + id + ":" + event.id;
  const card = node("section", "");
  card.className = "email-card";
  card.dataset.eventId = event.id + ":" + (delivery?.status || "draft");
  card.dataset.replyLanguage = document.documentElement.lang;
  card.setAttribute("aria-label", localize("Email draft"));
  const bar = node("div", ""), title = node("strong", "");
  title.translate = false;
  bar.append(title);
  card.append(bar);
  const fields = {};
  function action(label, path) {
    const button = node("button", "");
    button.type = "button";
    button.title = localize(label);
    button.setAttribute("aria-label", button.title);
    button.append(lineIcon(path));
    bar.append(button);
    return button;
  }
  const undo = action("Restore original draft", "M9 5 4 10l5 5M4 10h10a6 6 0 0 1 0 12");
  const copy = action("Copy email", "M9 8h11v13H9zM15 5V3H4v12h2");
  const open = node("a", "");
  open.title = localize("Open in Gmail");
  open.setAttribute("aria-label", open.title);
  open.target = "_blank";
  open.rel = "noopener noreferrer";
  open.append(lineIcon("M13 3h8v8M21 3 10 14M9 5H4v15h15v-5"));
  bar.append(open);
  const send = action("Send email", "M21 3 3 10l8 3 3 8zM11 13 21 3");
  const status = node("small", "");
  status.setAttribute("role", "status");
  const from = node("div", "");
  from.append(node("span", localize("Sender")), document.createTextNode(draft.sender));
  card.append(from);
  const data = delivery || JSON.parse(sessionStorage.getItem(key)) || draft;
  for (const [name, label] of [["to","Recipient"], ["subject","Subject"], ["body","Message body"]]) {
    const row = node("label", "");
    const field = node(name === "body" ? "textarea" : "input", "");
    if (name === "to") field.type = "email";
    if (name !== "body") row.append(node("span", localize(label)));
    field.setAttribute("aria-label", localize(label));
    field.required = true;
    field.maxLength = name === "body" ? 30000 : 300;
    field.value = data[name];
    field.oninput = update;
    fields[name] = field;
    row.append(field);
    card.append(row);
  }
  card.append(status);
  function values() {
    return Object.fromEntries(Object.entries(fields).map(([name, field]) => [name, field.value.trim()]));
  }
  function update() {
    const message = values();
    const changed = Object.keys(fields).some(k => message[k] !== draft[k]);
    const separate = draft.thread && (message.to !== draft.to || message.subject !== draft.subject);
    title.textContent = message.subject || localize("Email draft");
    undo.disabled = !changed;
    undo.hidden = !!delivery;
    send.hidden = !canSend || draft.session !== id || !!delivery;
    send.disabled = Object.values(fields).some(field => !field.value.trim() || !field.validity.valid);
    for (const field of Object.values(fields)) field.readOnly = !!delivery;
    if (changed && !delivery) sessionStorage.setItem(key, JSON.stringify(message));
    else if (!delivery || delivery.status === "sent") sessionStorage.removeItem(key);
    const thread = delivery?.thread || draft.thread;
    open.hidden = !thread;
    if (thread) open.href = "https://mail.google.com/mail/?authuser=" + encodeURIComponent(draft.sender) + "#all/" + thread;
    status.textContent = delivery ? localize(delivery.status === "sent" ? "Sent" : delivery.status === "accepted" ? "Submitted to Outlook" : draft.accountKey ? "Check Sent before trying again." : "Check Sent in Gmail before trying again.")
      : separate ? localize("Changed recipient or subject. This will start a new conversation.") : "";
  }
  undo.onclick = () => {
    for (const name of Object.keys(fields)) fields[name].value = draft[name];
    update();
  };
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(fields.body.value);
      status.textContent = localize("Copied");
    } catch { status.textContent = localize("Copy failed"); }
  };
  send.onclick = async () => {
    const message = values();
    const preview = [localize("Sender") + " " + draft.sender, localize("Recipient") + " " + message.to,
      message.subject, "", message.body].join("\n");
    if (!await showMessagePopup(preview, localize("Send email")) || !card.isConnected) return;
    delivery = {status: "pending"};
    update();
    status.textContent = localize("Sending…");
    try {
      delivery = await post("/gmail-send", {id, event: event.id, sender: draft.sender, ...message});
      update();
    } catch (err) {
      if (err.status === 400) delivery = null;
      update();
      if (!delivery) status.textContent = err.message;
    }
  };
  update();
  return card;
};
