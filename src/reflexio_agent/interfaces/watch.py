"""Restore just the approved standalone Watch while the paired owner server is active."""

import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path
from uuid import UUID

from filelock import FileLock, Timeout

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.interfaces import watch_relay

# The existing pilot approval and disable switch stay in place across upgrades.
here = Path.home() / "Library/Application Support/Reflexio/Watch"


def binding(root):
    if not internal(root, "owner-relay").is_file():
        raise ValueError("Owner relay disabled")
    owner = json.loads(internal(root, "owner.json").read_text())
    device = json.loads((root / "remote/watch.link").read_text())
    pilot = json.loads((root / "remote/watch.json").read_text())
    origin = "https://relay.reflexio.ai"
    if (
        owner["origin"] != origin + ":9443"
        or not owner["credential"]
        or not owner["id"]
        or device["url"] != origin
        or pilot["url"] != origin
        or device["admission"]
        != hashlib.sha256(b"rx1:route" + bytes.fromhex(pilot["key"])).hexdigest()
    ):
        raise ValueError("Unexpected pairing")
    session = root / "sessions" / str(UUID(device["session"]))
    if session.name != device["session"] or not session.is_dir() or (session / "deleted").exists():
        raise ValueError("Session unavailable")
    return hashlib.sha256(
        json.dumps([owner["id"], owner["credential"], device], sort_keys=True).encode()
    ).hexdigest(), device


def status(message):
    (here / "status").write_text(message + "\n")


class Guard:
    def __init__(self, root, expected):
        self.root = root
        self.expected = expected

    def revoked(self):
        return (
            (here / "disabled").exists()
            or (here / "approved").read_text().strip() != self.expected
            or binding(self.root)[0] != self.expected
        )

    def is_set(self):
        try:
            if self.revoked():
                return True
            with FileLock(internal(self.root, "service.lock"), timeout=0):
                return True
        except Timeout:
            return False
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            return True


def prepare():
    try:
        from reflexio_agent.interfaces import dictation

        start = time.monotonic()
        dictation.prepare()
        note = f"Speech model loaded in {time.monotonic() - start:.1f}s"
    except Exception as exc:
        note = "Speech preparation failed: " + type(exc).__name__
    (here / "speech-status").write_text(note + "\n")


def runtime_id():
    info = Path(sys.executable).stat()
    return info.st_dev, info.st_ino, info.st_mtime_ns


def main():
    os.umask(0o077)
    if not (here / "approved").is_file():
        return
    root = home()
    expected = (here / "approved").read_text().strip()
    runtime = runtime_id()
    guard = Guard(root, expected)
    while True:
        try:
            accepted, device = binding(root)
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            status("Stopped. Pairing unavailable.")
            return
        if accepted != expected or (here / "disabled").exists():
            status("Stopped. Pairing changed or access was disabled.")
            return
        if runtime_id() != runtime:
            os.execv(
                sys.executable,
                [sys.executable, "-I", "-B", "-m", "reflexio_agent.interfaces.watch"],
            )
        if guard.is_set():
            status("Waiting for Reflexio Agent")
            while guard.is_set():
                time.sleep(5)
                try:
                    if guard.revoked():
                        status("Stopped. Pairing changed or access was disabled.")
                        return
                except (OSError, KeyError, TypeError, ValueError, AttributeError):
                    status("Stopped. Pairing unavailable.")
                    return
            # Reload the app runtime after a desktop restart or update.
            os.execv(
                sys.executable,
                [sys.executable, "-I", "-B", "-m", "reflexio_agent.interfaces.watch"],
            )
        with FileLock(root / "remote/watch.json.listener", timeout=0):
            status("Connecting")
            threading.Thread(target=prepare, daemon=True).start()
            watch_relay.listen(
                root / "remote/watch.link",
                device,
                False,
                guard,
                status,
                restart=lambda: runtime_id() != runtime,
            )


if __name__ == "__main__":
    main()
