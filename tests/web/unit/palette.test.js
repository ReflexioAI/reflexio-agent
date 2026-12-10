import { expect, test } from "vitest";
import { chatDocument } from "../dom.js";

test("ranks title matches above detail and keyword matches", () => {
  const { window } = chatDocument("palette.js");
  try {
    const rank = (item, query) => window.rankPaletteItem(item, query);
    const voice = { title: "Voice", detail: "Read aloud playback voice", keywords: ["speech"] };
    expect(rank(voice, "")).toBe(3);
    expect(rank(voice, "voi")).toBe(0);
    expect(rank({ title: "Use dark theme" }, "dark the")).toBe(1);
    expect(rank({ title: "Toggle sidebar" }, "bar")).toBe(2);
    expect(rank(voice, "speech")).toBe(3);
    expect(rank(voice, "speech missing")).toBeNull();
    // The host already matched chat messages, so a chat needs no local match.
    expect(rank({ title: "Plan", matched: true }, "elsewhere")).toBe(3);
  } finally {
    window.close();
  }
});

test("formats compact ages", () => {
  const { window } = chatDocument("palette.js");
  try {
    const now = 10 * 86400000;
    const age = ms => window.formatPaletteAge(now - ms, now);
    expect(window.formatPaletteAge(0, now)).toBe("");
    expect(age(30000)).toBe("<1m");
    expect(age(5 * 60000)).toBe("5m");
    expect(age(3 * 3600000)).toBe("3h");
    expect(age(3 * 86400000)).toBe("3d");
  } finally {
    window.close();
  }
});
