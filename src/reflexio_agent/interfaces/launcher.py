"""Direct actions selected in the host launcher. Never accept a path or a command line."""

import secrets
import stat
import subprocess
import threading
import time
from collections import OrderedDict
from pathlib import Path

import yaml

from reflexio_agent.configuration import read_config
from reflexio_agent.interfaces.workspace_files import SUPPORTED, version
from reflexio_agent.tools import desktop_apps
from reflexio_agent.tools.shell import command

# Opening an arbitrary program, script, bundle or internet shortcut is not a document action.
DOCUMENTS = SUPPORTED | {".md", ".key", ".epub"}
STALE = "Search again. This result is no longer available."


def config():
    # An optional local matcher must never prevent the chat page from opening.
    try:
        data = read_config()
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, yaml.YAMLError):
        return {}


def revision(path):
    if (
        not path.is_absolute()
        or any(p.startswith(".") or p.lower().endswith(".app") for p in path.parts)
        or path.is_relative_to(Path.home() / "Library")
        or path.parts[1:2] in {("System",), ("private",), ("Library",)}
        or path.resolve(strict=True) != path
    ):
        return None
    info = path.lstat()
    if stat.S_ISDIR(info.st_mode) and not path.suffix:
        return version(info)
    if stat.S_ISREG(info.st_mode) and not info.st_mode & 0o111 and path.suffix.lower() in DOCUMENTS:
        return version(info)
    return None


def spotlight(query, contents, *, partial=False):
    terms = query.replace("*", " ").split()
    if not terms or len(query) > 256 or not query.isprintable():
        return []
    field = "kMDItemTextContent" if contents else "kMDItemFSName"
    clauses = []
    for word in terms:
        term = word.replace("\\", "\\\\").replace('"', '\\"')
        # A leading wildcard forces an expensive scan. Prefer Spotlight's
        # word-prefix index and retry infix searches only on a miss.
        clauses.append(f'{field} == "*{term}*"cd' if partial else f'{field} == "{term}*"cdw')
    result = command(["/usr/bin/mdfind", "-0", " && ".join(clauses)], timeout=3, limit=262144)
    # mdfind terminates every path with NUL. Never act on a partial record.
    paths = result["output"].split("\0")[:-1]
    if result["returncode"] and not paths:
        raise ValueError("Spotlight search unavailable.")
    if not paths and not partial:
        return spotlight(query, contents, partial=True)
    return [Path(p) for p in paths[:300] if p.isprintable()]


class Launcher:
    def __init__(self, permissions):
        self.permissions = permissions
        self.lock = threading.Lock()
        self.results = OrderedDict()
        self.slots = threading.BoundedSemaphore(3)

    def search(self, query, contents):
        if not self.slots.acquire(timeout=0.5):
            raise ValueError("Spotlight is busy. Try again.")
        try:
            hits = []
            for path in spotlight(query, contents):
                try:
                    stamp = revision(path)
                except (OSError, RuntimeError):
                    continue
                if not stamp:
                    continue
                token = secrets.token_hex(16)
                with self.lock:
                    self.results[token] = (path, stamp, time.monotonic())
                    if len(self.results) > 512:
                        self.results.popitem(last=False)
                hits.append({"title": path.name, "path": str(path), "token": token})
                if len(hits) == 32:
                    break
            return hits
        finally:
            self.slots.release()

    def perform(self, action, target, authorized):
        def check():
            if not authorized():
                raise InterruptedError(STALE)

        if action == "app":

            def approve(_kind, name, _details):
                if self.permissions.read()["apps"].get(name) == "block":
                    raise ValueError("App blocked in Computer Use.")

            # This is a human selecting an installed app, never an agent approval.
            # Reuse canonical resolution, bundle verification and OS launch.
            return desktop_apps.open_app(target, approve, check)

        with self.lock:
            entry = self.results.get(target)
        if not entry or action not in {"open", "reveal", "preview"}:
            raise ValueError(STALE)
        path, stamp, created = entry
        check()
        if time.monotonic() - created > 180 or revision(path) != stamp:
            raise ValueError(STALE)
        if action == "preview":
            preview = subprocess.Popen(
                ["/usr/bin/qlmanage", "-p", str(path)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            threading.Thread(target=preview.wait, daemon=True).start()
        else:
            args = ["/usr/bin/open"]
            if action == "reveal":
                args.append("-R")
            if command([*args, str(path)], timeout=5)["returncode"]:
                raise ValueError(STALE)
        return {"ok": True}
