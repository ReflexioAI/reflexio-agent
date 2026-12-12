import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { Script } from "node:vm";

// A syntax error in one browser script stops the page's later scripts, so check them
// all in seconds instead of waiting for the browser suite to fail.
const interfaces = fileURLToPath(new URL("../../../src/reflexio_agent/interfaces/", import.meta.url));
const assets = join(interfaces, "assets");

function compiles(source, filename) {
  try {
    new Script(source, { filename });
  } catch (error) {
    assert.fail(`${filename}: ${error.message}`);
  }
}

test("every browser asset script parses", () => {
  const scripts = readdirSync(assets).filter(name => name.endsWith(".js"));
  assert.ok(scripts.length > 0);
  for (const name of scripts) compiles(readFileSync(join(assets, name), "utf8"), name);
});

test("every inline page script parses", () => {
  const pages = readdirSync(interfaces).filter(name => name.endsWith(".html"));
  let inline = 0;
  for (const page of pages) {
    const html = readFileSync(join(interfaces, page), "utf8");
    for (const [, source] of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) {
      inline += 1;
      compiles(source, `${page} inline script ${inline}`);
    }
  }
  assert.ok(inline > 0);
});
