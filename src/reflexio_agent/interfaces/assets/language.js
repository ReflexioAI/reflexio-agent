/* global interfaceLocales */
/* exported localize, setupLanguage, isInterfaceLanguage, interfaceLanguageNames */

function isInterfaceLanguage(value) {
  return value === "system" || Object.hasOwn(interfaceLocales, value);
}

function interfaceLanguageNames() {
  const names = new Intl.DisplayNames("en", {type: "language"});
  return Object.entries(interfaceLocales).flatMap(([tag, locale]) => [locale.label, names.of(tag)]);
}

function systemLanguage() {
  for (const tag of [navigator.language, ...navigator.languages]) {
    const locale = new Intl.Locale(tag);
    const script = locale.maximize().script;
    for (const code of [locale.baseName, `${locale.language}-${script}`, locale.language]) {
      if (Object.hasOwn(interfaceLocales, code)) return code;
    }
  }
  return "en";
}

function localize(message) {
  const messages = interfaceLocales[document.documentElement.lang]?.messages;
  return messages && Object.hasOwn(messages, message) ? messages[message] : message;
}

function setupLanguage(override) {
  const key = "interfaceLanguage";
  const picker = document.getElementById(key);
  const status = document.getElementById("languageStatus");
  let preference = override ?? localStorage.getItem(key);
  if (!isInterfaceLanguage(preference)) preference = "system";
  for (const [tag, locale] of Object.entries(interfaceLocales)) {
    if (!picker) break;
    const option = new Option(locale.label, tag);
    option.lang = tag;
    option.translate = false;
    picker.add(option);
  }

  // Record only text from the static page, before any chat content is rendered.
  const bindings = [];
  const messages = new Set(Object.values(interfaceLocales).flatMap(locale => Object.keys(locale.messages)));
  function bind(read, write) {
    const original = read();
    const message = original.trim();
    if (!messages.has(message)) return;
    let previous = original;
    bindings.push(() => {
      if (read() !== previous) return;
      previous = original.replace(message, () => localize(message));
      write(previous);
    });
  }

  function collect(root) {
    const text = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (text.nextNode()) {
      const node = text.currentNode;
      if (!node.parentElement?.closest("script, style, code, kbd, [translate=no]")) {
        bind(() => node.data, value => { node.data = value; });
      }
    }
    const elements = root.querySelectorAll("[aria-label], [title], [placeholder], [alt]");
    for (const element of root instanceof Element ? [root, ...elements] : elements) {
      for (const name of ["aria-label", "title", "placeholder", "alt"]) {
        if (element.hasAttribute(name) && !element.closest("[translate=no]")) {
          bind(() => element.getAttribute(name), value => element.setAttribute(name, value));
        }
      }
    }
    for (const template of root.querySelectorAll("template")) collect(template.content);
  }

  function apply() {
    const language = preference === "system" ? systemLanguage() : preference;
    const changed = document.documentElement.lang !== language;
    document.documentElement.lang = language;
    if (picker) picker.value = preference;
    for (const binding of bindings) binding();
    if (changed) document.dispatchEvent(new Event("interface-language-change"));
  }

  // The iPhone shell adds controls at document end. Never rescan chat or profile data.
  if (!document.documentElement.hasAttribute("data-phone-layout")) {
    window.addEventListener("load", () => {
      if (!document.documentElement.hasAttribute("data-phone-layout")) return;
      const controls = "#phonePermissions, #phonePermissions + button, #phoneDisconnect, " +
        "#phoneDisconnect + details > summary, button.phone-action";
      for (const control of document.querySelectorAll(controls)) collect(control);
      apply();
    }, {once: true});
  }
  collect(document.documentElement);
  apply();
  picker?.addEventListener("change", () => {
    try {
      localStorage.setItem(key, picker.value);
    } catch {
      picker.value = preference;
      status.textContent = localize("Language preference could not be saved.");
      return;
    }
    preference = picker.value;
    status.textContent = "";
    apply();
  });
  window.addEventListener("languagechange", apply);
}
