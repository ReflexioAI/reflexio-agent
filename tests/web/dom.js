import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";

const interfaces = new URL("../../src/reflexio_agent/interfaces/", import.meta.url);

export function chatDocument(script) {
  const dom = new JSDOM(readFileSync(new URL("chat.html", interfaces), "utf8"), {
    runScripts: "outside-only",
    url: "http://localhost/",
  });
  dom.window.eval(readFileSync(new URL("assets/language.js", interfaces), "utf8"));
  dom.window.eval(readFileSync(new URL("assets/" + script, interfaces), "utf8"));
  return dom;
}
