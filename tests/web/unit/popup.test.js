import assert from "node:assert/strict";
import { test } from "node:test";
import { chatDocument } from "../dom.js";

for (const choice of ["accept", "cancel"]) {
  test(`confirm dialog resolves ${choice} and removes itself`, async t => {
    const { window } = chatDocument("popup.js");
    t.after(() => window.close());
    // jsdom does not implement the native dialog methods.
    window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
    const result = window.showMessagePopup("<b>Remove attachment?</b>", "Remove");
    const dialog = window.document.querySelector("dialog[open]");
    assert.equal(dialog.querySelector("p").textContent, "<b>Remove attachment?</b>");
    assert.equal(dialog.querySelector("b"), null);
    assert.equal(dialog.querySelector("[value=accept]").textContent, "Remove");
    dialog.returnValue = choice;
    dialog.dispatchEvent(new window.Event("close"));
    assert.equal(await result, choice === "accept");
    assert.equal(dialog.isConnected, false);
  });
}
