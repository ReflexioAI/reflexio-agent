/* exported setupProfile, devicePosition, deviceCity, phoneCityAccess */
/* global showMessagePopup */
// A saved choice is scoped to this installation, server, viewer and AI connection.
// Device authorization is independent and can disappear while a fix is pending.
function phoneCityAccess() {
  const {cityChoice = "auto", locationState:status} = document.documentElement.dataset;
  const saved = /^[a-f0-9]{64}$/.test(cityChoice) ? cityChoice : "";
  const mode = saved ? "auto" : cityChoice;
  const available = ["ask", "auto"].includes(mode) && !["restricted","denied"].includes(status)
    && !!navigator.geolocation && location.protocol === "https:";
  return {mode, saved, status, available};
}

function devicePosition() {
  return new Promise((resolve, reject) =>
    navigator.geolocation.getCurrentPosition(resolve, reject, {timeout: 12000}));
}

function nearbyCity({latitude, longitude}, cities) {
  // Approximate local distances in km, wrapping longitude at the date line.
  const scale = Math.cos(latitude * Math.PI / 180);
  let best = 20, result = "";
  for (const [lat, lon, name] of cities) {
    const delta = Math.abs(lon - longitude);
    const distance = 111 * Math.hypot(lat - latitude, Math.min(delta, 360 - delta) * scale);
    // The index is ordered by population. Break ties within a kilometer by size.
    if (distance < best) {
      best = Math.floor(distance);
      result = {name, lat, lon};
    }
  }
  return result;
}

// Only the public list of city centers is shared between lookups. Always
// match a new position on the device, including after a change of city.
let cityIndex;
async function deviceCity(api, coords) {
  if (coords.accuracy > 10000) return "";
  if (!cityIndex) {
    const response = await api("/profile-cities", {signal: AbortSignal.timeout(12000)});
    if (!response.ok) return "";
    cityIndex = await response.json();
  }
  return nearbyCity(coords, cityIndex);
}

function setupProfileWeather(el) {
  const row = el("#deviceWeather");
  const [current, low, icon, high] = row.querySelector(".weather-values").children;
  let active, controller, day;
  return async (city, opened, country) => {
    const today = new Date().toDateString();
    if (!city || city !== active || today !== day) {
      controller?.abort();
      active = null;
      row.hidden = true;
    }
    if (!city || !opened || active) return;
    active = city;
    day = today;
    const fahrenheit = country ? country === "USA" : city.name.endsWith(", USA");
    const params = new URLSearchParams({
      latitude: city.lat.toFixed(2), longitude: city.lon.toFixed(2),
      current: "temperature_2m,weather_code,is_day", daily: "temperature_2m_max,temperature_2m_min",
      temperature_unit: fahrenheit ? "fahrenheit" : "celsius", forecast_days: "1", timezone: "auto",
    });
    controller = new AbortController();
    const {signal} = controller;
    try {
      const response = await fetch("https://api.open-meteo.com/v1/forecast?" + params, {
        credentials: "omit", referrerPolicy: "no-referrer", redirect: "error",
        signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
      });
      if (!response.ok) throw Error();
      const {current: now, daily} = await response.json();
      if (signal.aborted) return;
      const values = [now.temperature_2m, daily.temperature_2m_min[0], daily.temperature_2m_max[0]];
      if (!values.every(Number.isFinite)) throw Error();
      const [temp, min, max] = values.map(value => Math.round(value) + "°");
      const [condition, image] = JSON.parse(row.dataset.conditions)[now.weather_code] || ["", "not-available"];
      current.textContent = temp + (fahrenheit ? "F" : "C");
      low.textContent = "↓" + min;
      high.textContent = "↑" + max;
      const night = now.is_day === 0 && image.endsWith("-day");
      icon.src = "/assets/weather/" + (night ? "night" : image) + ".svg";
      icon.alt = condition;
      row.title = [condition, "Open-Meteo"].filter(Boolean).join(" · ");
      row.hidden = false;
    } catch {
      if (!signal.aborted) active = null;
    }
  };
}

function setupProfileRegion(el, api, menu, available) {
  const row = el("#deviceRegion"), label = row.querySelector("span");
  const locationMode = el("#profileCity"), status = el("#profileCityStatus");
  const retry = el("#profileCityRetry");
  const nativePosition = window.reflexioPrivacy?.profilePosition;
  const showWeather = setupProfileWeather(el);
  const lifetime = 30 * 60000;
  let country, city = "", expires = 0, timer, request = 0, opened = false;
  let pending, permission;

  function draw() {
    clearTimeout(timer);
    const text = opened ? city.name || country || "" : "";
    showWeather(locationMode.value === "weather" && city, opened && country !== undefined, country);
    label.textContent = label.title = text;
    row.hidden = !text;
    if (city) timer = setTimeout(() => {
      clear();
      if (opened) void refresh();
    }, Math.max(0, expires - Date.now()));
  }
  function clear() {
    request++;
    pending = null;
    retry.hidden = true;
    city = status.textContent = "";
    draw();
  }
  async function locate(current) {
    const position = nativePosition ? await nativePosition(locationMode.value) : await devicePosition();
    if (current !== request) return "";
    if (!position.coords) throw position;
    return deviceCity(api, position.coords);
  }
  async function refresh() {
    if (!locationMode.value || locationMode.value === "off" || pending || (city && Date.now() < expires)) return;
    city = "";
    draw();
    const current = ++request;
    status.textContent = localize("Loading…");
    retry.hidden = true;
    let message = "No nearby city found. Try again with a more accurate location.";
    pending = locate(current).catch(error => {
      if (error?.cancelled) return null;
      if (error?.code === 1 && nativePosition) {
        // The app-wide preference bridge shipped with in-process Core Location.
        message = desktopMode ? "Allow Reflexio Agent in System Settings → Privacy & Security → Location Services." :
          "Allow Reflexio Location in System Settings → Privacy & Security → Location Services.";
      } else if (error?.code === 3) {
        message = "Location timed out. Check your connection and retry.";
      } else {
        message = "City unavailable. Check location access on this device.";
      }
      return "";
    });
    const result = await pending;
    if (current !== request) return;
    pending = null;
    if (result === null) {
      clear();
      retry.hidden = false;
      return;
    }
    city = result;
    expires = Date.now() + lifetime;
    status.textContent = city.name || localize(message);
    retry.hidden = Boolean(city);
    draw();
  }
  const desktopMode = window.reflexioPrivacy?.profileLocationMode;
  function browserMode() {
    if (localStorage.profileCity !== "true") return "off";
    return localStorage.profileWeather === "true" ? "weather" : "city";
  }
  function saveBrowserMode(mode) {
    // Older renderers still read two switches on this origin.
    try {
      if (mode === "weather") localStorage.profileWeather = "true";
      else localStorage.removeItem("profileWeather");
      localStorage.profileCity = String(mode !== "off");
    } catch (error) {
      // Removing stale opt-ins still works when the origin is out of space.
      if (mode === "off") localStorage.removeItem("profileCity");
      else if (!desktopMode) throw error;
    }
  }
  function applyMode(mode) {
    locationMode.value = mode;
    if (mode === "off") clear();
    else draw();
  }
  async function restoreMode() {
    locationMode.disabled = true;
    try {
      const saved = await desktopMode();
      // Only migrate a choice from this local chat when no app preference exists.
      const mode = saved ?? browserMode();
      if (saved === null && localStorage.profileCity !== undefined) await desktopMode(mode);
      if (mode !== "weather" && localStorage.profileCity === "true") saveBrowserMode(mode);
      applyMode(mode);
      if (opened || !el("#personalPage").hidden) void refresh();
    } catch {
      locationMode.selectedIndex = -1;
      status.textContent = localize("Unavailable");
    } finally {
      locationMode.disabled = false;
    }
  }
  applyMode(available && !desktopMode ? browserMode() : "off");
  if (available) {
    if (desktopMode) void restoreMode();
    retry.onclick = refresh;
    locationMode.onchange = async () => {
      const mode = locationMode.value;
      // Saving a desktop mode cancels any outstanding native request.
      if (desktopMode && pending) clear();
      applyMode(mode);
      if (desktopMode) {
        locationMode.disabled = true;
        try {
          await desktopMode(mode);
        } catch {
          applyMode("off");
          locationMode.selectedIndex = -1;
          status.textContent = localize("Could not save profile. Please try again.");
          return;
        } finally {
          locationMode.disabled = false;
        }
      }
      saveBrowserMode(mode);
      if (mode !== "off" && retry.hidden) void refresh();
    };
    if (!desktopMode) window.addEventListener("storage", event => {
      if (event.key === "profileWeather" || event.key === "profileCity" || event.key === null) {
        applyMode(browserMode());
        if (opened || !el("#personalPage").hidden) void refresh();
      }
    });
    if (!nativePosition) navigator.permissions?.query({name: "geolocation"}).then(value => {
      permission = value;
      permission.onchange = () => {
        if (permission.state !== "granted") clear();
      };
    }).catch(() => {});
  }
  menu.addEventListener("beforetoggle", async event => {
    opened = event.newState === "open";
    if (city && Date.now() >= expires) clear();
    draw();
    if (!opened) return;
    void refresh();
    try {
      const code = window.reflexioRegion ? await window.reflexioRegion() : new Intl.Locale(navigator.language).region;
      country = JSON.parse(row.dataset.countries)[code] || "";
    } catch { country = ""; }
    draw();
  });
}

function setupProfile(el, api, post, showProfile, available, renderMemories, workspace = true) {
  const menu = el("#accountMenu");
  const fields = el("#profileFields");
  const status = el("#profileStatus");
  const save = el("#profileForm button[type=submit]");
  const nameField = el("#profileName");
  let saved, avatar = "", loading = 0, busy = false;
  let nameTimer, composing = false, pendingName = false;

  let clockTimer;
  function updateClock() {
    const now = new Date();
    const lang = document.documentElement.lang;
    const date = new Intl.DateTimeFormat(lang, {weekday: "short", month: "short", day: "numeric"}).format(now);
    const timeWithZone = timeZoneName => new Intl.DateTimeFormat(lang, {
      hour: "numeric", minute: "2-digit", timeZoneName,
    }).format(now);
    const compact = timeWithZone("shortGeneric");
    const time = compact.length > 14 ? timeWithZone("shortOffset") : compact;
    const clock = el("#deviceTime");
    clock.dateTime = now.toISOString();
    clock.textContent = `${date} · ${time}`;
    clockTimer = setTimeout(updateClock, 60000 - now.getTime() % 60000);
  }
  if (fields) setupProfileRegion(el, api, menu, available);
  menu.addEventListener("beforetoggle", event => {
    clearTimeout(clockTimer);
    if (event.newState === "open") updateClock();
  });

  function paintAvatar(badge, name, photo) {
    badge.replaceChildren();
    // Stable across devices. The host supplies an opaque color seed.
    const hue = parseInt(saved.seed || "54", 16) % 360;
    badge.style.background = `linear-gradient(135deg, hsl(${hue} 42% 90%), hsl(${hue + 45} 52% 73%))`;
    badge.style.color = `hsl(${hue} 28% 19%)`;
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
    el("#editProfile small").textContent = localize("Edit profile");
  }
  document.addEventListener("interface-language-change", () => { if (saved) drawLabels(); });
  function draw(badge = false, keepDraft = false) {
    drawLabels();
    for (const image of document.querySelectorAll(".account-toggle .avatar, #editProfile .avatar")) {
      paintAvatar(image, saved.name, saved.avatar);
    }
    if (!fields || badge) return;
    if (!keepDraft) {
      nameField.value = saved.name;
      avatar = saved.avatar;
    }
    el("#profileReload").hidden = true;
    const undo = el("#profileUndo");
    undo.onclick = () => commit({ action: "undo", ...saved.undo });
    preview();
    renderMemories?.(saved, commit);
  }
  function preview() {
    const name = nameField.value;
    paintAvatar(el(".avatar-editor .avatar"), name, avatar);
    el("#removeAvatar").hidden = !avatar;
    const clean = name.trim() === saved.name && avatar === saved.avatar;
    save.hidden = el("#profileCancel").hidden = clean;
    syncMemoryAccess();
    el("#profileUndo").hidden = !clean || !saved.undo;
  }
  async function load(badge = false) {
    const request = ++loading;
    if (fields) fields.disabled = true;
    try {
      const response = await api(badge ? "/profile?badge=1" : "/profile");
      if (fields && request === loading && response.status === 403) {
        status.textContent = localize("Full workspace access required.");
        return;
      }
      if (!response.ok) throw Error("Could not load profile.");
      const profile = await response.json();
      if (request !== loading) return;
      saved = profile;
      draw(badge);
      if (fields && !badge) {
        fields.disabled = false;
        status.textContent = "";
      }
    } catch {
      if (fields && request === loading) status.textContent = localize("Could not load profile. Reopen it to retry.");
    }
  }
  function open() {
    if (!workspace || !el("#profilePage").hidden) return;
    showProfile();
    if (!busy && save.hidden && !el("#profileEditor")) {
      status.textContent = "";
      void load();
    }
  }
  function cancelName() {
    clearTimeout(nameTimer);
    pendingName = false;
  }
  function flushName() {
    if (!pendingName || composing || busy || fields.disabled || !workspace) return;
    cancelName();
    const name = nameField.value.trim();
    if (name !== saved.name) void commit({action:"identity", revision:saved.revision, name}, true);
  }
  function syncMemoryAccess() {
    // Saving redraws this list. Do not open an editor until the last response.
    el("#profileMemories").inert = busy || !save.hidden;
  }
  function lockEditor(locked, autosave = false) {
    busy = locked;
    syncMemoryAccess();
    // A background save must not dismiss the keyboard or move the caret.
    fields.disabled = locked && !autosave;
    for (const control of fields.querySelectorAll("#profileActions button, #avatarFile, #removeAvatar")) {
      control.disabled = locked && autosave;
    }
  }
  async function commit(changes, autosave = false) {
    if (busy || fields.disabled || !workspace) return;
    const request = ++loading;
    lockEditor(true, autosave);
    status.textContent = localize("Saving…");
    try {
      const result = await post("/profile", changes);
      if (request !== loading) return;
      if (autosave && avatar === saved.avatar) avatar = result.avatar;
      saved = result;
      draw(false, autosave);
      status.textContent = save.hidden ? localize("Profile saved.") : "";
    } catch (err) {
      if (request !== loading) return;
      cancelName();
      el("#profileReload").hidden = err.status !== 409;
      status.textContent = localize(err.status === 409 ?
        "Memory changed. Reload to see the latest version." : "Could not save profile. Please try again.");
      status.scrollIntoView?.({block:"nearest"});
    } finally {
      if (request === loading) {
        lockEditor(false);
        if (autosave) flushName();
      }
    }
  }
  if (fields) bindEditor();
  function bindEditor() {
    el("#editProfile").onclick = el("#profileNav").onclick = open;
    function queueName() {
      status.textContent = "";
      preview();
      clearTimeout(nameTimer);
      pendingName = true;
      if (!composing) nameTimer = setTimeout(flushName, 750);
    }
    nameField.oninput = queueName;
    nameField.addEventListener("compositionstart", () => { composing = true; clearTimeout(nameTimer); });
    nameField.addEventListener("compositionend", () => { composing = false; queueName(); });
    const page = el("#profilePage");
    new MutationObserver(() => { if (page.hidden) flushName(); }).observe(page, {attributes:true, attributeFilter:["hidden"]});
    document.addEventListener("visibilitychange", () => { if (document.hidden) flushName(); });
    window.addEventListener("pagehide", flushName);
    el("#profileCancel").onclick = () => { cancelName(); status.textContent = ""; draw(); };
    el("#profileReload").onclick = () => { cancelName(); status.textContent = ""; void load(); };
    el("#removeAvatar").onclick = () => { avatar = ""; preview(); };
    el("#avatarFile").onchange = async event => {
      const file = event.target.files[0];
      if (!file) return;
      event.target.value = "";
      const request = ++loading;
      lockEditor(true);
      try {
        if (file.size > 8 * 1024 * 1024 || !["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
          throw Error("Choose a PNG, JPEG or WebP photo under 8 MB.");
        }
        const bitmap = await createImageBitmap(file);
        try {
          if (request !== loading) return;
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
        if (request === loading) status.textContent = err.message || localize("Could not read photo.");
      } finally {
        if (request === loading) {
          lockEditor(false);
          flushName();
        }
      }
    };
    el("#profileForm").onsubmit = async event => {
      event.preventDefault();
      if (fields.disabled || busy || composing) return;
      if (save.hidden) return;
      cancelName();
      const name = nameField.value.trim();
      await commit({action:"identity", revision:saved.revision,
        ...(name !== saved.name && {name}), ...(avatar !== saved.avatar && {avatar, photoRevision:saved.photoRevision})});
    };
  }
  const themes = Array.from(menu.querySelectorAll("[data-theme]"));
  function markTheme() {
    for (const button of themes) {
      button.setAttribute("aria-pressed", String(button.dataset.theme === document.documentElement.dataset.theme));
    }
  }
  document.addEventListener("owner-renewed", markTheme);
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
  function access(enabled) {
    workspace = enabled;
    if (fields) el("#profileNav").hidden = el("#editProfile").hidden = !enabled;
    if (enabled) return void load(!fields || el("#profilePage").hidden);
    // Invalidate in-flight reads, photo decodes and writes before clearing the UI.
    loading++;
    cancelName();
    composing = false;
    if (fields) lockEditor(false);
    saved = {name: "", avatar: ""};
    draw();
    if (fields) {
      fields.disabled = true;
      status.textContent = "";
      el("#profileMemories").replaceChildren();
    }
  }
  document.addEventListener("workspace-access", event => access(event.detail));
  access(workspace);
}
