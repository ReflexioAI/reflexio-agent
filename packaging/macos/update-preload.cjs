/* global window, document */
const {ipcRenderer} = require("electron");

window.addEventListener("DOMContentLoaded", () => {
  const primary = document.querySelector("#primary");
  const details = document.querySelector("#details");
  const secondary = document.querySelector("#secondary");
  secondary.onclick = () => window.close();
  details.onclick = () => ipcRenderer.send("update-action", "details");
  window.addEventListener("keydown", event => {
    if (event.key === "Escape") window.close();
  });
  ipcRenderer.on("update-state", (_, {title, detail, action, notes, progress, secondary: label}) => {
    document.querySelector("h1").textContent = title;
    document.querySelector("p").textContent = detail;
    const bar = document.querySelector("progress");
    bar.hidden = Boolean(action);
    if (progress == null) bar.removeAttribute("value");
    else bar.value = progress;
    secondary.hidden = !label;
    secondary.textContent = label || "";
    details.hidden = !notes;
    primary.hidden = !action;
    primary.textContent = action || "";
    primary.onclick = () => ipcRenderer.send("update-action", action);
    if (label && progress == null) secondary.focus();
    else if (action) primary.focus();
  });
});
