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

module.exports = { instrument, originalCoverage, typed };
