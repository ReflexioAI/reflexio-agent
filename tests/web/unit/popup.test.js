import { expect, test } from "vitest";
import { chatDocument } from "../dom.js";

test.each(["accept", "cancel"])("confirm dialog resolves %s and removes itself", async choice => {
  const { window } = chatDocument("popup.js");
  try {
    // jsdom does not implement the native dialog methods.
    window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
    const result = window.showMessagePopup("<b>Remove attachment?</b>", "Remove");
    const dialog = window.document.querySelector("dialog[open]");
    expect(dialog.querySelector("p").textContent).toBe("<b>Remove attachment?</b>");
    expect(dialog.querySelector("b")).toBeNull();
    expect(dialog.querySelector("[value=accept]").textContent).toBe("Remove");
    dialog.returnValue = choice;
    dialog.dispatchEvent(new window.Event("close"));
    expect(await result).toBe(choice === "accept");
    expect(dialog.isConnected).toBe(false);
  } finally {
    window.close();
  }
});
