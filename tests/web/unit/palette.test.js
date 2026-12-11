import assert from "node:assert/strict";
import { test } from "node:test";
import { chatDocument } from "../dom.js";

test("ranks title matches above detail and keyword matches", () => {
  const { window } = chatDocument("palette.js");
  try {
    const rank = (item, query) => window.rankPaletteItem(item, query);
    const voice = { title: "Voice", detail: "Read aloud playback voice", keywords: ["speech"] };
    assert.equal(rank(voice, ""), 3);
    assert.equal(rank(voice, "voi"), 0);
    assert.equal(rank({ title: "Use dark theme" }, "dark the"), 1);
    assert.equal(rank({ title: "Toggle sidebar" }, "bar"), 2);
    assert.equal(rank(voice, "speech"), 3);
    assert.equal(rank(voice, "speech missing"), null);
    // The host already matched chat messages, so a chat needs no local match.
    assert.equal(rank({ title: "Plan", matched: true }, "elsewhere"), 3);
  } finally {
    window.close();
  }
});

test("formats compact ages", () => {
  const { window } = chatDocument("palette.js");
  try {
    const now = 10 * 86400000;
    const age = ms => window.formatPaletteAge(now - ms, now);
    assert.equal(window.formatPaletteAge(0, now), "");
    assert.equal(age(30000), "<1m");
    assert.equal(age(5 * 60000), "5m");
    assert.equal(age(3 * 3600000), "3h");
    assert.equal(age(3 * 86400000), "3d");
  } finally {
    window.close();
  }
});
