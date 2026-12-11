"""Prepare a bounded host command batch for the active approval policy."""

import json
import os
import platform
import shutil
import socket
from pathlib import Path

from reflexio_agent.tools.shell import command

# Trust applies to specific system commands with fixed, read-only argument lists.
TRUSTED_ARGUMENTS = {
    "df": {("-h",), ("-h", ".")},
    "du": {("-sh", ".")},
    "git": {("--version",)},
    "ls": {(), ("-a",), ("-l",), ("-la",), ("-al",)},
    "pmset": {("-g", "batt")},
    "pwd": {(), ("-P",)},
    "sw_vers": {(), ("-productVersion",)},
    "uname": {(), ("-a",), ("-m",), ("-r",), ("-s",)},
    "uptime": {()},
    "whoami": {()},
}


def can_trust(details):
    commands = details["commands"]
    for executable, *args in commands:
        path = Path(executable)
        if path.parent not in {Path("/bin"), Path("/usr/bin")} or tuple(
            args
        ) not in TRUSTED_ARGUMENTS.get(path.name, ()):
            return False
    return bool(commands)


def operating_system():
    name = platform.system()
    return "macOS" if name == "Darwin" else name


def execute(args, approve, check, event):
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
    approve(details, check)
    results = []
    for argv in commands:
        check()
        event("host_command", {"cwd": str(cwd), "argv": argv})
        result = command(argv, timeout=30, cwd=cwd, env=env, check=check, limit=8192)
        results.append(result)
        if result["returncode"]:
            break
    return results
