import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";

const directory = new URL("../../../src/reflexio_agent/interfaces/assets/locales/", import.meta.url);
const fields = text => (text.match(/\{\w+\}/g) ?? []).sort();

test("locale catalogs keep shared labels and interpolation fields", () => {
  const reference = JSON.parse(readFileSync(new URL("es.json", directory), "utf8")).messages;
  const keys = Object.keys(reference).sort();
  for (const file of readdirSync(directory)) {
    const tag = file.slice(0, -5);
    const {label, messages} = JSON.parse(readFileSync(new URL(file, directory), "utf8"));
    assert.equal(Intl.getCanonicalLocales(tag)[0], tag);
    assert.ok(label.trim(), tag);
    if (tag === "en") continue;
    assert.deepEqual(Object.keys(messages).sort(), keys, tag);
    for (const key of keys) {
      assert.ok(messages[key].trim(), `${tag}: ${key}`);
      assert.deepEqual(fields(messages[key]), fields(key), `${tag}: ${key}`);
    }
  }
});
