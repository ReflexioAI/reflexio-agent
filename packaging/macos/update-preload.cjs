/* global window, document */
const {ipcRenderer} = require("electron");

window.addEventListener("DOMContentLoaded", () => {
  const primary = document.querySelector("#primary");
  const details = document.querySelector("#details");
  details.onclick = () => ipcRenderer.send("update-action", "details");
  window.addEventListener("keydown", event => {
    if (event.key === "Escape") window.close();
  });
  ipcRenderer.on("update-state", (_, {title, detail, action, notes}) => {
    document.querySelector("h1").textContent = title;
    document.querySelector("p").textContent = detail;
    document.querySelector("progress").hidden = Boolean(action);
    details.hidden = !notes;
    primary.hidden = !action;
    primary.textContent = action || "";
    primary.onclick = () => ipcRenderer.send("update-action", action);
    if (action) primary.focus();
  });
});
