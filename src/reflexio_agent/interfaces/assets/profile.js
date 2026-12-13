/* exported setupProfile */
/* global showMessagePopup */
function setupProfile(el, api, post, showProfile) {
  const menu = el("#accountMenu");
  const fields = el("#profileFields");
  const status = el("#profileStatus");
  const save = el("#profileForm button[type=submit]");
  let saved, avatar = "", loading = 0, busy = false;

  let clockTimer;
  function updateClock() {
    const now = new Date();
    const lang = document.documentElement.lang;
    const date = new Intl.DateTimeFormat(lang, {month: "2-digit", day: "2-digit"}).format(now);
    const weekday = new Intl.DateTimeFormat(lang, {weekday: "short"}).format(now);
    const time = new Intl.DateTimeFormat(lang, {
      hour: "2-digit", minute: "2-digit", timeZoneName: "shortGeneric",
    }).format(now);
    const clock = el("#deviceTime");
    clock.dateTime = now.toISOString();
    clock.textContent = `${date}-${weekday} ${time}`;
    clockTimer = setTimeout(updateClock, 60000 - now.getTime() % 60000);
  }
  async function regionName() {
    // Keep the region local to the device showing the clock. Never infer it from a language alone.
    const code = window.reflexioRegion ? await window.reflexioRegion() : new Intl.Locale(navigator.language).region;
    if (!code) return "";
    return new Intl.DisplayNames(document.documentElement.lang, {type: "region", fallback: "none"}).of(code);
  }
  let detailRequest = 0;
  menu.addEventListener("beforetoggle", async event => {
    clearTimeout(clockTimer);
    const request = ++detailRequest;
    const region = el("#deviceRegion"), city = el("#deviceCity");
    function detail(row, text) {
      row.querySelector("span").textContent = text || "";
      row.hidden = !text;
    }
    detail(region, "");
    detail(city, "");
    if (event.newState !== "open") return;
    updateClock();
    const [name, place] = await Promise.all([
      regionName().catch(() => ""),
      window.reflexioPrivacy?.timeZoneCity?.().catch(() => ""),
    ]);
    if (request !== detailRequest) return;
    detail(region, name);
    detail(city, place);
  });

  function paintAvatar(badge, name, photo) {
    badge.replaceChildren();
    if (photo) {
      const img = document.createElement("img");
      img.alt = "";
      img.src = photo;
      badge.append(img);
    } else if (name.trim()) {
      badge.textContent = name.trim().split(/\s+/u).slice(0, 2).map(w => Array.from(w)[0]).join("").toLocaleUpperCase();
    } else {
      badge.textContent = localize("Me");
    }
  }
  function drawLabels() {
    const name = saved.name || localize("Your profile");
    const firstName = saved.name.trim().split(/\s+/u)[0];
    for (const toggle of document.querySelectorAll(".account-toggle")) toggle.title = name;
    el(".sidebar-account .account-name").textContent = name;
    el("#greeting").textContent = firstName ? localize("Hey {name}, what’s on your mind?").replace("{name}", () => firstName) : localize("What’s on your mind?");
    el("#editProfile strong").textContent = name;
    el("#editProfile small").textContent = saved.email || localize("Edit profile");
  }
  document.addEventListener("interface-language-change", () => { if (saved) drawLabels(); });
  function draw() {
    drawLabels();
    for (const badge of document.querySelectorAll(".account-toggle .avatar, #editProfile .avatar")) {
      paintAvatar(badge, saved.name, saved.avatar);
    }
    el("#profileName").value = saved.name;
    el("#profileEmail").value = saved.email;
    el("#profileAbout").value = saved.about;
    avatar = saved.avatar;
    preview();
  }
  function preview() {
    paintAvatar(el(".avatar-editor .avatar"), el("#profileName").value, avatar);
    el("#removeAvatar").hidden = !avatar;
    save.hidden = !Object.keys(profileChanges()).length;
  }
  function profileChanges() {
    const values = {name: el("#profileName").value, email: el("#profileEmail").value, about: el("#profileAbout").value, avatar};
    return Object.fromEntries(Object.entries(values).filter(([key, value]) => saved?.[key] !== value));
  }
  async function load() {
    const request = ++loading;
    fields.disabled = true;
    save.hidden = true;
    try {
      const response = await api("/profile");
      if (!response.ok) throw Error("Could not load profile.");
      const profile = await response.json();
      if (request !== loading) return;
      saved = profile;
      draw();
      fields.disabled = false;
    } catch {
      if (request === loading) status.textContent = localize("Could not load profile. Reopen it to retry.");
    }
  }
  function open() {
    if (!el("#profilePage").hidden) return;
    showProfile();
    if (!busy) {
      status.textContent = "";
      void load();
    }
  }
  el("#editProfile").onclick = el("#profileNav").onclick = open;
  fields.oninput = () => { status.textContent = ""; preview(); };
  el("#removeAvatar").onclick = () => { avatar = ""; preview(); };
  el("#avatarFile").onchange = async event => {
    const file = event.target.files[0];
    if (!file) return;
    event.target.value = "";
    busy = fields.disabled = true;
    try {
      if (file.size > 8 * 1024 * 1024 || !["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
        throw Error("Choose a PNG, JPEG or WebP photo under 8 MB.");
      }
      const bitmap = await createImageBitmap(file);
      try {
        const size = Math.min(bitmap.width, bitmap.height);
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 160;
        canvas.getContext("2d").drawImage(bitmap, (bitmap.width-size)/2, (bitmap.height-size)/2, size, size, 0, 0, 160, 160);
        avatar = canvas.toDataURL("image/png");
      } finally {
        bitmap.close();
      }
      preview();
      status.textContent = "";
    } catch (err) {
      status.textContent = err.message || localize("Could not read photo.");
    } finally {
      busy = fields.disabled = false;
    }
  };
  el("#profileForm").onsubmit = async event => {
    event.preventDefault();
    if (fields.disabled) return;
    const changes = profileChanges();
    if (!Object.keys(changes).length) return;
    busy = fields.disabled = true;
    try {
      saved = await post("/profile", changes);
      draw();
      status.textContent = localize("Profile saved.");
    } catch {
      status.textContent = localize("Could not save profile. Please try again.");
    } finally {
      busy = fields.disabled = false;
    }
  };

  const themes = Array.from(menu.querySelectorAll("[data-theme]"));
  function markTheme() {
    for (const button of themes) {
      button.setAttribute("aria-pressed", String(button.dataset.theme === document.documentElement.dataset.theme));
    }
  }
  for (const button of themes) {
    button.onclick = async () => {
      for (const item of themes) item.disabled = true;
      try {
        document.documentElement.dataset.theme = await post("/appearance", {theme: button.dataset.theme});
        markTheme();
      } catch {
        void showMessagePopup("Could not save appearance.");
      } finally {
        for (const item of themes) item.disabled = false;
      }
    };
  }
  markTheme();
  void load();
}
