import json
import os
import time
from pathlib import Path
from uuid import UUID, uuid4

from filelock import FileLock

from reflexio_agent.configuration import home


class Session:
    def __init__(self, identity: str):
        self.id = str(UUID(identity))
        self.path = home() / "sessions" / self.id
        self.path.mkdir(parents=True, exist_ok=True)
        self.log = self.path / "events.jsonl"
        self.writer = FileLock(str(self.path / "writer.lock"))

    def events(self):
        with self.writer:
            if not self.log.exists():
                return []
            data = self.log.read_bytes()
            return [json.loads(line) for line in data.split(b"\n")[:-1]]

    def add(self, run: str, kind: str, data):
        with self.writer:
            events = self.events()
            item = dict(
                schema=1,
                seq=len(events) + 1,
                id=str(uuid4()),
                run=run,
                kind=kind,
                data=data,
                time=time.time(),
            )
            with self.log.open("ab+") as stream:
                stream.seek(0)
                existing = stream.read()
                stream.truncate(existing.rfind(b"\n") + 1)
                stream.write((json.dumps(item) + "\n").encode())
                stream.flush()
                os.fsync(stream.fileno())
            return item

    def artifact(self, data: bytes, suffix: str) -> Path:
        folder = self.path / "artifacts"
        folder.mkdir(exist_ok=True)
        path = folder / (uuid4().hex + suffix)
        path.write_bytes(data)
        return path


def sidebar_sessions(query: str = "", *, include_updated: bool = False):
    needle = query.strip().casefold()
    root = home()
    rows = []
    for folder in (root / "sessions").glob("*"):
        try:
            if str(UUID(folder.name)) != folder.name or not folder.is_dir():
                continue
        except ValueError:
            continue
        title = None
        snippet = None
        try:
            with (folder / "events.jsonl").open("rb") as journal:
                updated = os.fstat(journal.fileno()).st_mtime_ns
                for line in journal:
                    if not line.endswith(b"\n"):
                        break  # A turn may still be appending its last event.
                    event = json.loads(line)
                    if event["kind"] not in {"user", "assistant"} or not isinstance(
                        event["data"], str
                    ):
                        continue
                    message = " ".join(event["data"].split())
                    if title is None and event["kind"] == "user":
                        title = message[:100] or "New chat"
                    if needle and snippet is None and needle in message.casefold():
                        snippet = message[:180]
                    if title is not None and (not needle or snippet is not None):
                        break
        except FileNotFoundError:
            updated = folder.stat().st_mtime_ns
        title = title or "New chat"
        if needle and snippet is None and needle not in title.casefold():
            continue
        rows.append(
            (
                updated,
                {
                    "id": folder.name,
                    "title": title,
                    **({"updated_ms": updated // 1_000_000} if include_updated else {}),
                    **({"snippet": snippet} if snippet else {}),
                    "pinned": (root / "pins" / folder.name).is_file(),
                },
            )
        )
    return [row for _, row in sorted(rows, key=lambda pair: pair[0], reverse=True)]


def pin_session(identity, pinned):
    if not isinstance(identity, str) or not isinstance(pinned, bool):
        raise ValueError("Expected a session ID and pin state.")
    identity = str(UUID(identity))
    root = home()
    if not (root / "sessions" / identity).is_dir():
        raise FileNotFoundError(identity)
    marker = root / "pins" / identity
    if pinned:
        marker.parent.mkdir(exist_ok=True)
        marker.touch()
    else:
        marker.unlink(missing_ok=True)
