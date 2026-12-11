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
    "memory": "{name}.md",
    "tools": "tool.sh",
    "workflows": "workflow.json",
    "subagents": "instructions.md",
}


def target(kind: str, name: str) -> Path:
    if kind not in FILES or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("Invalid component kind or name")
    base = home() / kind
    folder = base if kind == "memory" else base / name
    path = folder / FILES[kind].format(name=name)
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
    folder = home() / "learning" / "candidates"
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
    _replace_text(folder / identity, json.dumps(record))
    return identity


def stage_learned_skill(name, body, evidence, expected):
    with FileLock(str(home() / "changes.lock")):
        path = target("skills", name)
        old = path.read_text() if path.exists() else None
        if digest(old) != expected:
            raise ValueError("Component changed during learning")
        folder = home() / "learning" / "candidates"
        if _has_matching_proposal(folder, name, body, expected):
            return None
        return propose("skills", name, body, evidence, expected=expected)


def _has_matching_proposal(folder, name, body, expected):
    for path in folder.iterdir() if folder.is_dir() else ():
        try:
            if str(UUID(path.name)) != path.name or path.is_symlink():
                continue
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and (
            record.get("kind"),
            record.get("name"),
            record.get("body"),
            record.get("base"),
        ) == ("skills", name, body, expected):
            return True
    return False


def apply(identity):
    with FileLock(str(home() / "changes.lock")):
        item = json.loads((home() / "learning" / "candidates" / str(UUID(identity))).read_text())
        _write(
            item["kind"], item["name"], item["body"], item["base"], backup=item["kind"] == "memory"
        )
        return item


def show(identity):
    if identity.startswith("memory/"):
        return target("memory", identity.removeprefix("memory/")).read_text()
    return (home() / "learning" / "candidates" / str(UUID(identity))).read_text()


def undo(identity):
    if identity.startswith("memory/"):
        name = identity.removeprefix("memory/")
        with FileLock(str(home() / "changes.lock")):
            path = target("memory", name)
            _recover_history(name, digest(path.read_text() if path.exists() else None))
            marker = _history_file(name, "latest.json")
            if not marker.is_file():
                raise ValueError("No recorded memory change to undo.")
            change = json.loads(marker.read_text())
            previous = change["before"]
            body = None
            if previous is not None:
                if not re.fullmatch("[0-9a-f]{64}", previous):
                    raise ValueError("Invalid memory history.")
                body = _history_file(name, previous + ".md").read_text()
                if digest(body) != previous:
                    raise ValueError("Saved memory revision has changed.")
            _write("memory", name, body, change["after"])
            marker.unlink()
            return {"kind": "memory", "name": name}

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
    if old == body:
        return
    if backup:
        _recover_history(name, expected)
        if old is not None:
            _replace_text(_history_file(name, expected + ".md"), old)
        _replace_text(
            _history_file(name, "pending.json"),
            json.dumps({"before": expected, "after": digest(body)}),
        )
    if body is None:
        path.unlink(missing_ok=True)
    else:
        _replace_text(path, body)
    if backup:
        os.replace(_history_file(name, "pending.json"), _history_file(name, "latest.json"))


def _recover_history(name, current):
    pending = _history_file(name, "pending.json")
    if pending.is_file():
        if json.loads(pending.read_text())["after"] == current:
            os.replace(pending, _history_file(name, "latest.json"))
        else:
            pending.unlink()


def _history_file(name, filename):
    path = home() / "history" / "memory" / name / filename
    if path.resolve() != path:
        raise ValueError("Memory history must use local files")
    return path


def _replace_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(uuid4().hex)
    try:
        tmp.write_text(text)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save_memory(name, body, expected):
    if body is not None and (not isinstance(body, str) or not 0 < len(body) <= 50000):
        raise ValueError("Invalid memory text")
    with FileLock(str(home() / "changes.lock")):
        _write("memory", name, body, expected, backup=True)
