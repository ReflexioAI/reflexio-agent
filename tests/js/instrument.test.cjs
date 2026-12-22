const assert = require("node:assert/strict");
const test = require("node:test");
const vm = require("node:vm");
const { createCoverageMap } = require("istanbul-lib-coverage");
const { instrument, compactCounters, originalCoverage } = require("./instrument.cjs");

const filename = "src/theme.ts";
const theme = [
  "type ThemeName = string;",
  "",
  "enum Theme {",
  "  Light,",
  "  Dark,",
  "}",
].join("\n");

test("an unexecuted enum counts against both TypeScript coverage thresholds", async () => {
  const map = createCoverageMap({});
  instrument(map, theme, filename);
  const file = (await originalCoverage(map)).fileCoverageFor(filename);
  for (const metric of ["lines", "statements"]) {
    assert.ok(file.toSummary()[metric].total > 0);
    assert.equal(file.toSummary()[metric].pct, 0);
  }
  const lines = file.getLineCoverage();
  assert.equal(lines[1], undefined);
  assert.equal(lines[4], 0);
  assert.equal(lines[5], 0);
});

test("runtime hits map to their original TypeScript lines", async () => {
  const map = createCoverageMap({});
  const source = theme + "\nfunction label(value: Theme): ThemeName {\n" +
    '  if (value === Theme.Dark) return "night";\n  return "day";\n}\nlabel(Theme.Dark)';
  const sandbox = {};
  const code = instrument(map, source, filename);
  assert.equal(vm.runInNewContext(code, sandbox), "night");
  const compact = {};
  assert.equal(vm.runInNewContext(compactCounters(code), compact), "night");
  const counters = compact.__coverage__[filename];
  assert.equal(counters.statementMap, undefined);
  const original = sandbox.__coverage__[filename];
  assert.equal(counters.hash, original.hash);
  for (const key of ["s", "f", "b"]) {
    assert.equal(JSON.stringify({ ...counters[key] }), JSON.stringify(original[key]));
  }
  map.merge(sandbox.__coverage__);
  const lines = (await originalCoverage(map)).fileCoverageFor(filename).getLineCoverage();
  assert.equal(lines[1], undefined);
  assert.ok(lines[8] > 0);
  assert.equal(lines[9], 0);
});
