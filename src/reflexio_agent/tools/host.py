"""Prepare a bounded host command batch for the active approval policy."""

import json
import platform
import shutil
import socket
from pathlib import Path

import httpx

from reflexio_agent.configuration import host_search_path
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
        guide = "action-review.md" if "tool" in details else "host-review.md"
        prompt = Path(__file__).with_name(guide).read_text(encoding="utf-8")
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


def requires_operator(details):
    # These entry points run outside Computer Use. A command approval cannot
    # substitute for a verified app, window or site. Keep indirect input manual.
    return any(
        Path(argv[0]).resolve().name.casefold()
        in {
            "env",
            "nice",
            "nohup",
            "xargs",
            "timeout",
            "time",
            "command",
            "exec",
            "setsid",
            "arch",
            "sudo",
            "sh",
            "bash",
            "zsh",
            "dash",
            "fish",
            "open",
            "xdg-open",
            "osascript",
            "automator",
            "shortcuts",
            "cliclick",
            "xdotool",
            "ydotool",
        }
        for argv in details.get("commands", ())
    )


def prepare(args):
    cwd = Path(args.get("cwd", str(Path.home()))).expanduser().resolve(strict=True)
    if not cwd.is_dir():
        raise ValueError("Choose an existing host directory.")
    env = {"HOME": str(Path.home()), "PATH": host_search_path()}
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
            if len(argv) == 1 and " " in argv[0]:
                raise ValueError(
                    'Use separate strings like ["printf", "hello"]. '
                    "Keep actual paths containing spaces together."
                )
            raise ValueError(f"Host executable not found: {argv[0]}")
        commands.append([resolved, *argv[1:]])
    details = {"host": socket.gethostname(), "cwd": str(cwd), "commands": commands}
    if len(json.dumps(details)) > 8192:
        raise ValueError("Host command request exceeds the approval display limit.")
    return details, env


class Progress:
    """One active turn only. Compare resolved commands and actual outputs."""

    def __init__(self):
        self.results = {}
        self.repeated = 0
        self.stalled = None
        self.uncertain = set()

    def start(self, cwd, commands):
        self.repeated = 0
        if any((cwd, tuple(argv)) in self.uncertain for argv in commands):
            raise ValueError(
                "Command outcome unknown. Inspect its effect. Do not repeat in this turn."
            )
        if self.stalled == (cwd, commands):
            raise ValueError(
                "This batch already returned unchanged results twice. Reuse them or "
                "inspect a different signal. For intentional polling use a bounded wait."
            )

    def observe(self, key, result):
        if result.get("exception_info"):
            return
        self.uncertain.discard(key)
        if self.results.get(key) == result:
            self.repeated += 1
        self.results[key] = result


def execute(args, approve, check, event, *, progress=None):
    details, env = prepare(args)
    cwd, commands = details["cwd"], details["commands"]
    if progress:
        progress.start(cwd, commands)
    approve(details, check)
    results = []
    for argv in commands:
        check()
        event("host_command", {"cwd": str(cwd), "argv": argv})
        key = cwd, tuple(argv)
        if progress:
            progress.uncertain.add(key)
        result = command(argv, timeout=30, cwd=cwd, env=env, check=check, limit=8192, tail=True)
        if progress:
            progress.observe(key, result)
        results.append(result)
        if result["returncode"]:
            break
    if progress:
        progress.stalled = (cwd, commands) if progress.repeated == len(commands) else None
    return results
