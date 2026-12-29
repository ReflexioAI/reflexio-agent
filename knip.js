import { readFileSync, readdirSync } from "node:fs";

const ui = "src/reflexio_agent/interfaces";
// Classic browser scripts are loaded by the page, outside the module graph.
const scripts = readdirSync(ui).filter(file => file.endsWith(".html")).flatMap(file => {
  const html = readFileSync(`${ui}/${file}`, "utf8");
  return Array.from(html.matchAll(/<script\b[^>]*\bsrc=["'](\/[^"']+\.js)["']/gi),
    match => ui + match[1]).filter(path => path !== `${ui}/assets/locales.js`);
});

export default {
  entry: [
    ...scripts,
    `${ui}/views/*/view.js`,
    `${ui}/desktop_window.cjs`,
    `${ui}/desktop_preload.cjs`,
    `${ui}/companion_panel.cjs`,
    "packaging/macos/mac.cjs",
    "packaging/macos/update-preload.cjs",
    "cloud/apps/relay/owner.cjs",
  ],
  // Electron and the staged app supply these at runtime.
  ignoreDependencies: ["electron"],
  ignoreUnresolved: ["./installer.node", "./desktop_window.cjs"],
  ignoreBinaries: ["uv"],
};
