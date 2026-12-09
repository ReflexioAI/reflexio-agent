"""Install user-selected revisions with optimistic conflict detection and undo."""

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from filelock import FileLock

from reflexio_agent.configuration import home
from reflexio_agent.skills import metadata
from reflexio_agent.workflows import steps

FILES = {
    "skills": "SKILL.md",
    "memory": "note.md",
    "tools": "tool.sh",
    "workflows": "workflow.json",
    "subagents": "instructions.md",
}


def target(kind: str, name: str) -> Path:
    if kind not in FILES or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("Invalid component kind or name")
    base = home() / kind
    path = base / name / FILES[kind]
    if kind == "memory" and not path.exists():
        path = base / (name + ".md")
    if path.resolve() != path:
        raise ValueError("Component paths must be local files")
    return path


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest() if value is not None else None


def propose(kind, name, body, evidence, *, expected: str | None = "current"):
    path = target(kind, name)
    if body is not None:
        if not isinstance(body, str) or not 0 < len(body) <= 50000:
            raise ValueError("Invalid component body")
        if kind == "skills":
            metadata(name, body)
        if kind == "workflows":
            steps(body)
    old = path.read_text() if path.exists() else None
    identity = str(uuid4())
    record: dict[str, Any] = dict(
        id=identity,
        kind=kind,
        name=name,
        body=body,
        previous=old,
        base=digest(old) if expected == "current" else expected,
        evidence=evidence,
    )
    folder = home() / "learning" / "candidates"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / identity).write_text(json.dumps(record))
    return identity


def apply(identity):
    with FileLock(str(home() / "changes.lock")):
        item = json.loads((home() / "learning" / "candidates" / str(UUID(identity))).read_text())
        _write(item["kind"], item["name"], item["body"], item["base"])
        return item


def undo(identity):
    item = json.loads((home() / "learning" / "candidates" / str(UUID(identity))).read_text())
    return apply(
        propose(
            item["kind"],
            item["name"],
            item["previous"],
            ["undo", identity],
            expected=digest(item["body"]),
        )
    )


def _write(kind, name, body, expected, *, backup=False):
    path = target(kind, name)
    old = path.read_text() if path.exists() else None
    if digest(old) != expected:
        raise ValueError("Component changed since proposal")
    if backup and old is not None and old != body:
        revision = home() / "history" / "memory" / name / (expected + ".md")
        if revision.resolve() != revision:
            raise ValueError("Memory history must use local files")
        revision.parent.mkdir(parents=True, exist_ok=True)
        tmp = revision.with_name(uuid4().hex)
        tmp.write_text(old)
        os.replace(tmp, revision)
    path.parent.mkdir(parents=True, exist_ok=True)
    if body is None:
        path.unlink(missing_ok=True)
    else:
        tmp = path.with_name(uuid4().hex)
        tmp.write_text(body)
        os.replace(tmp, path)


def save_memory(name, body, expected):
    if body is not None and (not isinstance(body, str) or not 0 < len(body) <= 50000):
        raise ValueError("Invalid memory text")
    with FileLock(str(home() / "changes.lock")):
        _write("memory", name, body, expected, backup=True)
