"""One-time, local Mac requests. Shortcut authors control the app and data scope."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from reflexio_agent.configuration import home
from reflexio_agent.configuration.permissions import PERSONAL, PermissionRules
from reflexio_agent.tools.shell import command

REGION = """ObjC.import("Foundation");
const locale = $.NSLocale.currentLocale;
JSON.stringify({locale: locale.localeIdentifier.js, metric: locale.usesMetricSystem,
    timeZone: $.NSTimeZone.localTimeZone.name.js, currency: locale.currencyCode.js})"""


def enabled():
    rules = PermissionRules(home()).read()["personal"]
    return [key for key in PERSONAL if rules.get(key) == "ask"]


def execute(args, approve, check):
    if sys.platform != "darwin":
        raise ValueError("Personal data requires a Mac.")
    op, source = args["op"], args["source"]
    key = f"{op}:{source}"
    if op == "read" and set(args) == {"op", "source"}:
        change = ""
    elif op == "update" and set(args) == {"op", "source", "text"}:
        change = args["text"]
        if (
            not isinstance(change, str)
            or not change.strip()
            or len(change) > 1000
            or "\0" in change
        ):
            raise ValueError("Provide the exact update as 1–1000 characters of text.")
    else:
        raise ValueError("Use read without text or update with text.")
    if key not in enabled():
        raise ValueError("Access is off. See Settings → Computer Use → Personal data.")
    name = PERSONAL[key]
    approve("personal", {"name": name, "text": change}, None)
    check()
    if key not in enabled():
        raise ValueError("Personal access was turned off.")
    if key == "read:region":
        result = command(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", REGION], timeout=10, check=check
        )
        if result["returncode"]:
            raise ValueError("Could not read Mac regional settings.")
        return json.loads(result["output"])
    with TemporaryDirectory() as folder:
        output = Path(folder, "result.txt")
        argv = [
            "/usr/bin/shortcuts",
            "run",
            name,
            "-o",
            str(output),
            "--output-type",
            "public.plain-text",
        ]
        if change:
            path = Path(folder, "update.txt")
            path.write_text(change)
            argv.extend(["-i", str(path)])
        result = command(argv, timeout=60, check=check)
        if result["returncode"]:
            raise ValueError(
                f"Could not confirm {name}. Check Shortcuts and permissions on the Mac. "
                "An update may have run. Verify before retrying."
            )
        if not output.is_file() or not output.stat().st_size:
            if change:
                return {
                    "status": "Shortcut finished without confirming the change. Verify in the app."
                }
            raise ValueError(f"Configure {name} to return a text summary.")
        with output.open("rb") as stream:
            data = stream.read(8193)
        if len(data) > 8192:
            raise ValueError("Shortcut result exceeded 8 KiB. Check the app before retrying.")
        return {"shortcut_output": data.decode(errors="replace")}
