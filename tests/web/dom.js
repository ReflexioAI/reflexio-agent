import { readdirSync, readFileSync } from "node:fs";
import { JSDOM } from "jsdom";

const interfaces = new URL("../../src/reflexio_agent/interfaces/", import.meta.url);

export function chatDocument(script) {
  const html = readFileSync(new URL("chat.html", interfaces), "utf8").replace(
    /<!-- ([a-z]+)\.([a-z]+) -->/g, (_, page, part) =>
      readFileSync(new URL("views/" + page + "/" + part + ".html", interfaces), "utf8"));
  const dom = new JSDOM(html, {
    runScripts: "outside-only",
    url: "http://localhost/",
  });
  const directory = new URL("assets/locales/", interfaces);
  const catalogs = Object.fromEntries(readdirSync(directory).map(file => [
    file.slice(0, -5), JSON.parse(readFileSync(new URL(file, directory), "utf8")),
  ]));
  dom.window.interfaceLocales = catalogs;
  dom.window.eval(readFileSync(new URL("assets/language.js", interfaces), "utf8"));
  dom.window.eval(readFileSync(new URL("assets/" + script, interfaces), "utf8"));
  return dom;
}
