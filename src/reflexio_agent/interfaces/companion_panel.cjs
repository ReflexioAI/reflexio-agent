/* global window, document */
// The panel has no connection to the server. Render only local status strings.
const {ipcRenderer} = require("electron");
window.addEventListener("DOMContentLoaded", () => {
  document.body.innerHTML = `
    <style>
      body { color-scheme: light dark; background: light-dark(#f5f1e9,#22211f); color: light-dark(#201e1b,#f7f5f1);
        -webkit-app-region:drag; user-select:none; margin:0; padding:0 10px;
        display:flex; height:56px; gap:8px; align-items:center; font:15px system-ui; }
      span { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; flex:1 }
      button { font:inherit; -webkit-app-region:no-drag; border:none; color:inherit; background:transparent;
        border-radius:50%; width:38px; height:38px; cursor:pointer }
      button:hover { background:color-mix(in srgb,currentColor 10%,transparent) }
      #end { font-size:25px }
      div { display:flex; gap:3px; width:40px; align-items:center; justify-content:center }
      i { width:3px; border-radius:4px; height:10px; background:currentColor }
      i:nth-child(2n) { height:18px; animation-delay:-.3s }
      i:nth-child(3) { height:25px; animation-delay:-.5s }
      [data-state=paused] div { opacity:.4 }
      @media (prefers-reduced-motion:no-preference) {
        [data-state=user] i, [data-state=speaking] i { animation-name:wave; animation-duration:.55s; animation-iteration-count:infinite; animation-direction:alternate }
        @keyframes wave { to { transform:scaleY(.35) } }
      }
    </style>
    <div aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></div>
    <span role="status">Companion</span>
    <button id="stop" hidden>■</button>
    <button id="end" aria-label="End voice">×</button>`;
  for (const button of document.querySelectorAll("button")) {
    button.onclick = () => ipcRenderer.send("reflexio:panel-action", button.id);
  }
  ipcRenderer.on("reflexio:status", (_, {state, label, target, running, stop, end, theme, notice}) => {
    document.body.dataset.state = state;
    document.body.style.colorScheme = theme === "system" ? "light dark" : theme;
    const status = document.querySelector("span");
    status.textContent = notice || [target, state !== "listening" && label].filter(Boolean).join(" · ");
    status.title = notice || "";
    status.setAttribute("aria-label", notice || target + " · " + label);
    for (const [id, name] of Object.entries({stop, end})) {
      const button = document.getElementById(id);
      button.setAttribute("aria-label", name);
      button.title = name;
    }
    document.getElementById("stop").hidden = !running;
  });
});
