"""Content-addressed artifacts and a hash-linked, host-owned decision ledger."""

import json
from pathlib import Path
from typing import Any

from .models import digest


def write_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


class Store:
    def __init__(self, root: Path):
        self.root = root
        (root / "artifacts").mkdir(parents=True, exist_ok=True)
        self.ledger = root / "ledger.jsonl"
        self.previous = ""
        self.heads = {""}
        self.used = 0
        if self.ledger.exists():
            for line in self.ledger.read_text().splitlines():
                event = json.loads(line)
                event_id = event.pop("id")
                if event.get("parent") != self.previous or digest(event) != event_id:
                    raise ValueError("Ledger integrity check failed")
                self.previous = event_id
                self.heads.add(event_id)
                if event["kind"] == "request":
                    self.used = event["used"]

    def artifact(self, kind: str, value: Any, parents: tuple[str, ...] = ()) -> str:
        payload = {"kind": kind, "parents": parents, "value": value}
        if any(not (self.root / "artifacts" / f"{p}.json").exists() for p in parents):
            raise ValueError("Artifact parent is missing")
        identity = digest(payload)
        path = self.root / "artifacts" / f"{identity}.json"
        if not path.exists():
            write_json(path, payload)
        elif digest(json.loads(path.read_text())) != identity:
            raise ValueError("Artifact integrity check failed")
        return identity

    def event(self, kind: str, **details: Any) -> None:
        event = {"kind": kind, "parent": self.previous, **details}
        identity = digest(event)
        with self.ledger.open("a") as handle:
            handle.write(json.dumps({**event, "id": identity}, allow_nan=False) + "\n")
        self.previous = identity
        self.heads.add(identity)
        if kind == "request":
            self.used = details["used"]

    def checkpoint(self, value: Any) -> None:
        write_json(self.root / "checkpoint.json", {"ledger_head": self.previous, **value})

    def load(self) -> dict[str, Any]:
        value = json.loads((self.root / "checkpoint.json").read_text())
        if value["ledger_head"] not in self.heads:
            raise ValueError("Checkpoint does not belong to this ledger")
        return value
