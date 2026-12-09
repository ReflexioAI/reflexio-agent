import { expect, test, vi } from "vitest";
import { chatDocument } from "../dom.js";

test("saving a profile updates the greeting and account menu", async () => {
  const { window } = chatDocument("profile.js");
  const profile = { name: "", email: "", about: "", avatar: "" };
  const post = vi.fn(async (_path, changes) => ({ ...profile, ...changes }));
  const el = selector => window.document.querySelector(selector);
  try {
    window.setupProfile(el, async () => Response.json(profile), post, () => {});
    await vi.waitFor(() => expect(el("#profileFields").disabled).toBe(false));
    el("#profileName").value = "David Yang";
    el("#profileForm").dispatchEvent(new window.Event("submit", { cancelable: true }));
    await vi.waitFor(() => expect(el("#greeting").textContent).toContain("Hey David,"));
    expect(post).toHaveBeenCalledWith("/profile", { name: "David Yang" });
    expect(el("#editProfile strong").textContent).toBe("David Yang");
  } finally {
    window.close();
  }
});
