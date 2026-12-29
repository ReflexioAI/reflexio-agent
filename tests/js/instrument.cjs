const path = require("node:path");
const ts = require("typescript");
const { createCoverageMap } = require("istanbul-lib-coverage");
const { createInstrumenter } = require("istanbul-lib-instrument");
const { createSourceMapStore } = require("istanbul-lib-source-maps");

const root = path.resolve(__dirname, "../..");
const typed = /\.(?:[cm]?ts|tsx)$/;

function instrument(map, source, filename) {
  let inputMap;
  if (typed.test(filename)) {
    // Enums and class parameter properties become executable statements during lowering.
    const output = ts.transpileModule(source, {
      fileName: filename,
      compilerOptions: {
        target: ts.ScriptTarget.ES2022,
        module: ts.ModuleKind.Preserve,
        jsx: ts.JsxEmit.ReactJSX,
        sourceMap: true,
        inlineSources: true,
      },
    });
    source = output.outputText;
    inputMap = JSON.parse(output.sourceMapText);
    inputMap.sources = [path.resolve(root, filename)];
  }
  const collector = createInstrumenter({
    compact: true,
    // Sandboxed pages forbid eval. Coverage must run under their shipped CSP.
    coverageGlobalScope: "globalThis",
    coverageGlobalScopeFunc: false,
    parserPlugins: /x$/.test(filename) ? ["jsx"] : [],
  });
  const code = collector.instrumentSync(source, filename, inputMap);
  // Seed the inventory so a new source file with no tests contributes zero hits.
  map.addFileCoverage(collector.lastFileCoverage());
  return code;
}

async function originalCoverage(map) {
  const mapped = await createSourceMapStore().transformCoverage(map);
  const original = createCoverageMap({});
  for (const file of mapped.files()) {
    const coverage = mapped.fileCoverageFor(file).toJSON();
    const relative = path.isAbsolute(file) ? path.relative(root, file) : file;
    original.addFileCoverage({ ...coverage, path: relative });
  }
  return original;
}

// The report keeps Istanbul's source locations. Pages only need the counters
// and hash. Limit the rewrite to the generated coverage function.
function compactCounters(code) {
  const file = ts.createSourceFile("instrumented.js", code, ts.ScriptTarget.Latest);
  const helper = file.statements.find(node =>
    ts.isFunctionDeclaration(node) && node.name?.text.startsWith("cov_"));
  for (const statement of helper?.body?.statements ?? []) {
    if (!ts.isVariableStatement(statement)) continue;
    const [variable] = statement.declarationList.declarations;
    if (variable.name.text !== "coverageData") continue;
    const data = variable.initializer;
    if (!data || !ts.isObjectLiteralExpression(data)) continue;
    const fields = data.properties.filter(field =>
      !["statementMap", "branchMap", "fnMap", "inputSourceMap"].includes(field.name.text));
    const values = fields.map(field => {
      // Dense IDs can travel as array indices on every console snapshot.
      const key = field.name.text;
      if (["s", "f", "b"].includes(key) && ts.isObjectLiteralExpression(field.initializer)) {
        const entries = field.initializer.properties;
        if (entries.every((entry, i) => entry.name.text === String(i))) {
          return key + ":[" + entries.map(entry => entry.initializer.getText(file)).join(",") + "]";
        }
      }
      return field.getText(file);
    });
    return code.slice(0, data.getStart(file)) + "{" + values.join(",") + "}" + code.slice(data.end);
  }
  return code;
}

module.exports = { instrument, compactCounters, originalCoverage, typed };
