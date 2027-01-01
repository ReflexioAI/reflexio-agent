"""Restore just the approved standalone Watch while the paired owner server is active."""

import hashlib
import json
import logging
import threading
from pathlib import Path
from uuid import UUID

from filelock import FileLock, Timeout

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
    def __init__(self, root, expected, stopped):
        self.root = root
        self.expected = expected
        self.stopped = stopped

    def is_set(self):
        try:
            return (
                self.stopped.is_set()
                or (here / "disabled").exists()
                or (here / "approved").read_text().strip() != self.expected
                or binding(self.root)[0] != self.expected
            )
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            return True


def start(stack, root, owner, demo):
    # Only the running service knows whether owner initialization succeeded.
    # A stored pairing or a service lock alone says nothing about local-only mode.
    if demo or not owner or owner.origin != "https://relay.reflexio.ai:9443":
        return
    if not (here / "approved").is_file():
        return
    stopped = threading.Event()
    stack.callback(stopped.set)
    threading.Thread(target=serve, args=(root, stopped), name="watch", daemon=True).start()


def serve(root, stopped):
    try:
        expected, device = binding(root)
        guard = Guard(root, expected, stopped)
        if guard.is_set():
            return
        with FileLock(root / "remote/watch.json.listener", timeout=0):
            status("Connecting")
            watch_relay.listen(root / "remote/watch.link", device, False, guard, status)
    except (OSError, KeyError, TypeError, ValueError, AttributeError, Timeout):
        logging.getLogger(__name__).warning("Watch listener unavailable")
