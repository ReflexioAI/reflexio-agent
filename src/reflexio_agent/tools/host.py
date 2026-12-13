"""Prepare a bounded host command batch for the active approval policy."""

import json
import os
import platform
import shutil
import socket
from pathlib import Path

import httpx

from reflexio_agent.tools.shell import command


def review(details, user_request, requests, *, prior_approvals=()):
    if requests.left <= 1:
        return "unavailable"
    batch = json.dumps(details)
    if requests.secret and json.dumps(requests.secret)[1:-1] in batch:
        return "ask"
    payload = json.dumps(
        {
            "request": user_request,
            "host_os": operating_system(),
            "prior_approvals": prior_approvals,
            **details,
        }
    )
    if requests.secret:
        payload = payload.replace(json.dumps(requests.secret)[1:-1], "[redacted]")
    try:
        prompt = Path(__file__).with_name("host-review.md").read_text(encoding="utf-8")
        result = requests.ask(
            [{"role": "system", "content": prompt}, {"role": "user", "content": payload}],
            "host_review",
        )
    except InterruptedError:
        raise
    except (
        httpx.HTTPError,
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ):
        return "unavailable"
    if isinstance(result, dict) and set(result) == {"decision"}:
        decision = result["decision"]
        if decision in ("allow", "ask", "block"):
            return decision
    return "unavailable"


def operating_system():
    name = platform.system()
    return "macOS" if name == "Darwin" else name


def prepare(args):
    cwd = Path(args.get("cwd", str(Path.home()))).expanduser().resolve(strict=True)
    if not cwd.is_dir():
        raise ValueError("Choose an existing host directory.")
    paths = [part for part in os.get_exec_path() if os.path.isabs(part)]
    env = {
        "HOME": str(Path.home()),
        "PATH": os.pathsep.join(
            dict.fromkeys([*paths, "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"])
        ),
    }
    batch = args.get("commands")
    if not isinstance(batch, list) or not 1 <= len(batch) <= 8:
        raise ValueError("Provide one to eight commands as argument lists.")
    commands = []
    for argv in batch:
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            raise ValueError("Each command needs an executable and a list of string arguments.")
        if not argv[0] or any("\0" in a for a in argv):
            raise ValueError("Invalid host command argument.")
        exe = argv[0]
        if "/" in exe:
            exe = str(cwd / exe)
        resolved = shutil.which(exe, path=env["PATH"])
        if not resolved:
            raise ValueError(f"Host executable not found: {argv[0]}")
        commands.append([resolved, *argv[1:]])
    details = {"host": socket.gethostname(), "cwd": str(cwd), "commands": commands}
    if len(json.dumps(details)) > 8192:
        raise ValueError("Host command request exceeds the approval display limit.")
    return details, env


def execute(args, approve, check, event):
    details, env = prepare(args)
    cwd, commands = details["cwd"], details["commands"]
    approve(details, check)
    results = []
    for argv in commands:
        check()
        event("host_command", {"cwd": str(cwd), "argv": argv})
        result = command(argv, timeout=30, cwd=cwd, env=env, check=check, limit=8192, tail=True)
        results.append(result)
        if result["returncode"]:
            break
    return results
