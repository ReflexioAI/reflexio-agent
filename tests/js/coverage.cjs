// Instrument a disposable copy so browser tests exercise the real web service and templates.
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const { createInstrumenter } = require("istanbul-lib-instrument");
const { createCoverageMap } = require("istanbul-lib-coverage");
const { createContext } = require("istanbul-lib-report");
const reports = require("istanbul-reports");

const root = path.resolve(__dirname, "../..");
const temp = fs.mkdtempSync(path.join(os.tmpdir(), "reflexio-js-"));
const data = path.join(temp, "coverage");
const map = createCoverageMap({});
const scriptExtension = /\.(?:[cm]?[jt]s|[jt]sx)$/;
const typed = /\.(?:[cm]?ts|tsx)$/;

function instrument(source, filename, typescript = false) {
  const collector = createInstrumenter({
    compact: true,
    parserPlugins: [...(typescript ? ["typescript"] : []), ...(/x$/.test(filename) ? ["jsx"] : [])],
  });
  const code = collector.instrumentSync(source, filename);
  map.addFileCoverage(collector.lastFileCoverage());
  if (!typescript) return code;
  return require("@babel/core").transformSync(code, {
    filename, configFile: false, babelrc: false,
    plugins: [[require("@babel/plugin-transform-typescript"), { isTSX: filename.endsWith("tsx") }]],
  }).code;
}

function copyTree(relative) {
  for (const entry of fs.readdirSync(path.join(root, relative), { withFileTypes: true })) {
    if (["node_modules", "__pycache__"].includes(entry.name)) continue;
    const file = path.join(relative, entry.name);
    const dest = path.join(temp, file);
    if (entry.isDirectory()) {
      fs.mkdirSync(dest);
      copyTree(file);
    } else if (scriptExtension.test(file) && !/\.d\.[cm]?ts$/.test(file)) {
      fs.writeFileSync(dest, instrument(fs.readFileSync(path.join(root, file), "utf8"), file, typed.test(file)));
    } else if (file.endsWith(".html")) {
      const html = fs.readFileSync(path.join(root, file), "utf8");
      let inline = 0;
      const output = html.replace(/(<script\b[^>]*>)([\s\S]*?)(<\/script>)/gi, (tag, open, body, close, offset) => {
        if (!body.trim() || /\bsrc\s*=/.test(open)) return tag;
        const prefix = "\n".repeat(html.slice(0, offset).split("\n").length - 1);
        const key = inline++ ? file + "#" + inline : file;
        return open + instrument(prefix + body, key) + close;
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

try {
  fs.mkdirSync(data);
  for (const dir of ["src", "desktop"]) {
    fs.mkdirSync(path.join(temp, dir));
    copyTree(dir);
  }
  run("uv", ["run", "--locked", "pytest", "-p", "browser_coverage", "-q", ...process.argv.slice(2)]);
  run(process.execPath, ["--test", "tests/js/desktop.test.cjs"]);
  for (const file of fs.readdirSync(data)) map.merge(JSON.parse(fs.readFileSync(path.join(data, file), "utf8")));
  const context = createContext({ dir: path.join(root, "coverage-js"), coverageMap: map });
  reports.create("text", {maxCols: 160}).execute(context);
  reports.create("json").execute(context);
  for (const [name, isTypeScript] of [["JavaScript", false], ["TypeScript", true]]) {
    const group = createCoverageMap(map.toJSON());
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
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
