// Only the app's local second-instance channel can request a restart.
// Never accept a URL, installer, output path or renderer message.
const {randomUUID} = require("node:crypto");
const {readFileSync, writeFileSync, unlinkSync} = require("node:fs");
const {join} = require("node:path");

function singleInstance(app, show, update, argv = process.argv.slice(1)) {
  const id = argv.length === 1 && argv[0] === "--update-and-restart" ? randomUUID() : null;
  const path = key => join(app.getPath("userData"), "update-" + key + ".result");
  const primary = app.requestSingleInstanceLock(id ? {updateId:id} : {});
  if (!id && primary) {
    app.on("second-instance", (_, _args, _cwd, data) => {
      const key = data?.updateId;
      if (typeof key !== "string" || !/^[a-f0-9-]{36}$/.test(key)) return show();
      update((ok, message) => {
        try {
          writeFileSync(path(key), JSON.stringify({ok, message}), {flag:"wx", mode:0o600});
        } catch { /* The requester will report an unknown result. */ }
      });
    });
    return true;
  }
  if (!id) app.quit();
  else if (primary) {
    console.error("Start Reflexio Agent before requesting an update.");
    app.exit(1);
  } else {
    const deadline = Date.now() + 30 * 60_000;
    const poll = setInterval(() => {
      let result;
      try { result = JSON.parse(readFileSync(path(id), "utf8")); }
      catch {
        if (Date.now() < deadline) return;
        result = {ok:false, message:"Update status unknown. Check the installed version before retrying."};
      }
      clearInterval(poll);
      try { unlinkSync(path(id)); } catch { /* No reply. */ }
      console.log(result.message);
      app.exit(result.ok ? 0 : 1);
    }, 250);
  }
  return false;
}

module.exports = {singleInstance};
