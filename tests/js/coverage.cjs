// Instrument a disposable copy so browser tests exercise the real web service and templates.
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const { instrument, compactCounters, originalCoverage, typed } = require("./instrument.cjs");
const { createCoverageMap } = require("istanbul-lib-coverage");
const { createContext } = require("istanbul-lib-report");
const reports = require("istanbul-reports");

const root = path.resolve(__dirname, "../..");
const temp = fs.mkdtempSync(path.join(os.tmpdir(), "reflexio-js-"));
const data = path.join(temp, "coverage");
const map = createCoverageMap({});
const scriptExtension = /\.(?:[cm]?[jt]s|[jt]sx)$/;
function copyTree(relative) {
  for (const entry of fs.readdirSync(path.join(root, relative), { withFileTypes: true })) {
    if (["node_modules", "__pycache__"].includes(entry.name)) continue;
    const file = path.join(relative, entry.name);
    const dest = path.join(temp, file);
    if (entry.isDirectory()) {
      fs.mkdirSync(dest);
      copyTree(file);
    } else if (scriptExtension.test(file) && !/\.d\.[cm]?ts$/.test(file)) {
      const code = instrument(map, fs.readFileSync(path.join(root, file), "utf8"), file);
      fs.writeFileSync(dest, compactCounters(code));
    } else if (file.endsWith(".html")) {
      const html = fs.readFileSync(path.join(root, file), "utf8");
      let inline = 0;
      const output = html.replace(/(<script\b[^>]*>)([\s\S]*?)(<\/script>)/gi, (tag, open, body, close, offset) => {
        if (!body.trim() || /\bsrc\s*=/.test(open)) return tag;
        const prefix = "\n".repeat(html.slice(0, offset).split("\n").length - 1);
        const key = inline++ ? file + "#" + inline : file;
        return open + compactCounters(instrument(map, prefix + body, key)) + close;
      });
      fs.writeFileSync(dest, output);
    } else {
      fs.copyFileSync(path.join(root, file), dest);
    }
  }
}

function run(command, args) {
  const result = spawnSync(command, args, {
    cwd: root, stdio: "inherit",
    env: { ...process.env, REFLEXIO_JS_ROOT: temp, REFLEXIO_JS_DATA: data,
      PYTHONPATH: [path.join(temp, "src"), __dirname, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter) },
  });
  if (result.error) throw result.error;
  if (result.status !== 0) throw Error(command + " tests failed");
}

async function main() {
  fs.mkdirSync(data);
  fs.mkdirSync(path.join(temp, "src"));
  copyTree("src");
  run("uv", ["run", "--locked", "pytest", "-m", "browser", "-p", "browser_coverage", "-q", ...process.argv.slice(2)]);
  run(process.execPath, ["--test", "tests/js/**/*.test.{js,cjs,mjs,ts,cts,mts}"]);
  // Every document runs the same instrumented copy. Add hits by counter ID
  // without rebuilding and matching the same source maps for every page.
  for (const file of fs.readdirSync(data)) {
    const snapshot = JSON.parse(fs.readFileSync(path.join(data, file), "utf8"));
    for (const [name, hits] of Object.entries(snapshot)) {
      const target = map.fileCoverageFor(name);
      for (const kind of ["s", "f"]) {
        for (const id in hits[kind]) {
          if (!Object.hasOwn(target[kind], id)) throw Error("Unknown counter in " + name);
          target[kind][id] += hits[kind][id];
        }
      }
      for (const id in hits.b) {
        const counts = hits.b[id];
        if (target.b[id].length !== counts.length) throw Error("Branch mismatch in " + name);
        for (let i = 0; i < counts.length; i++) target.b[id][i] += counts[i];
      }
    }
  }
  const original = await originalCoverage(map);
  const context = createContext({ dir: path.join(root, "coverage-js"), coverageMap: original });
  reports.create("text", {maxCols: 160}).execute(context);
  reports.create("json").execute(context);
  for (const file of original.files().sort()) {
    const summary = original.fileCoverageFor(file).toSummary();
    for (const metric of ["statements", "lines"]) {
      const { covered, total } = summary[metric];
      if (total && 10 * covered <= 9 * total) {
        console.error(file + " " + metric + " coverage " + covered + "/" + total + " must exceed 90%");
        process.exitCode = 1;
      }
    }
  }
  for (const [name, isTypeScript] of [["JavaScript", false], ["TypeScript", true]]) {
    const group = createCoverageMap(original.toJSON());
    group.filter(file => typed.test(file) === isTypeScript);
    if (!group.files().length) continue;
    const summary = group.getCoverageSummary();
    for (const metric of ["statements", "lines"]) {
      if (summary[metric].pct < 91) {
        console.error(name + " " + metric + " coverage " + summary[metric].pct + "% is below 91%");
        process.exitCode = 1;
      }
    }
  }
}

main().finally(() => fs.rmSync(temp, { recursive: true, force: true }));
