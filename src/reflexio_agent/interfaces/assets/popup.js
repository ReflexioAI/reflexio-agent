/* exported showMessagePopup */
function showMessagePopup(message, confirmLabel) {
  const dialog = document.querySelector("#messagePopup").content.firstElementChild.cloneNode(true);
  dialog.querySelector("p").textContent = message;
  dialog.setAttribute("aria-label", confirmLabel ? "Confirm action" : "Message");
  dialog.querySelector("[value=cancel]").hidden = !confirmLabel;
  dialog.querySelector("[value=accept]").textContent = confirmLabel || "Close";
  document.body.append(dialog);
  const result = new Promise(resolve => {
    dialog.addEventListener("close", () => {
      dialog.remove();
      resolve(dialog.returnValue === "accept");
    }, { once: true });
  });
  dialog.showModal();
  return result;
}
