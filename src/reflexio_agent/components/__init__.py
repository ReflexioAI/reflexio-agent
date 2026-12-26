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
from reflexio_agent.configuration.storage import internal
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
    if kind == "generated":
        # Internal revision namespace only. Never expose JSON tools as Bash components.
        from reflexio_agent.tools.reusable import tool_path

        return tool_path(name, existing=True)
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


def propose(kind, name, body, evidence, **options):
    with FileLock(internal(home(), "changes.lock")):
        return propose_locked(kind, name, body, evidence, **options)


def propose_locked(
    kind,
    name,
    body,
    evidence,
    *,
    expected: str | None = "current",
    installed=False,
    turn=None,
    learned=False,
):
    path = target(kind, name)
    if body is not None:
        if not isinstance(body, str) or not 0 < len(body) <= 50000:
            raise ValueError("Invalid component body")
        if kind == "skills":
            metadata(name, body)
        if kind == "workflows":
            steps(body)
    old = path.read_text() if path.exists() else None
    folder = internal(home(), "learning") / "candidates"
    identity = str(uuid4())
    record: dict[str, Any] = dict(
        id=identity,
        kind=kind,
        name=name,
        body=body,
        previous=old,
        base=digest(old) if expected == "current" else expected,
        evidence=evidence,
        installed=installed,
    )
    if digest(old) == record["base"]:
        from reflexio_agent.components.revisions import observe

        head = observe(kind, name, old, since=path.stat().st_mtime if old is not None else None)
        # Distinguish a never-installed name from an observed deletion.
        record["base_revision"] = head.get("revision", "absent")
    if installed and kind == "subagents" and body is None:
        activity = path.with_name("activity.json")
        if activity.is_file() and activity.resolve() == activity:
            record["previous_activity"] = json.loads(activity.read_text())
    if turn is not None:
        record["turn"] = turn
    if learned:
        record["learned"] = True
    _replace_text(folder / identity, json.dumps(record))
    return identity


def _latest(kind, name):
    folder = internal(home(), "learning") / "candidates"
    latest = None
    for path in folder.iterdir() if folder.is_dir() else ():
        try:
            record = json.loads(path.read_text())
            stamp = path.stat().st_mtime_ns
        except (OSError, ValueError):
            continue
        # Only applied changes count; a pending proposal has not changed the skill.
        if (
            isinstance(record, dict)
            and record.get("installed")
            and record.get("kind") == kind
            and record.get("name") == name
            and (latest is None or stamp > latest[0])
        ):
            latest = (stamp, record)
    return latest


def managed(kind, name, revision):
    """All installed working files are eligible regardless of authorship."""
    path = target(kind, name)
    return bool(revision and path.is_file() and digest(path.read_text()) == revision)


def learned_revision(name, revision, before=None):
    """Whether the latest change to a skill was an automatic install that left `revision`.

    A later /undo or manual edit is not a learned revision, so queued learning cannot
    overwrite it. Deletions count: a learned revocation leaves the revision None. The
    install must come from a turn that started `before` the turn now learning.
    """
    latest = _latest("skills", name)
    if latest is None:
        return False
    record = latest[1]
    evidence = record.get("evidence")
    undone = isinstance(evidence, list) and evidence[:1] == ["undo"]
    body = record.get("body")
    turn = record.get("turn")
    return (
        bool(record.get("installed"))
        and not undone
        and isinstance(turn, (int, float))
        and before is not None
        and turn < before
        # The install happened after this turn started, so it is not an older restored state.
        and latest[0] / 1e9 > before
        and (body is None or isinstance(body, str))
        and digest(body) == revision
    )


def undone_since(name, since, kind="skills"):
    """Whether the user undid an automatic change to this component after `since`."""
    folder = internal(home(), "learning") / "candidates"
    for path in folder.iterdir() if folder.is_dir() else ():
        try:
            record = json.loads(path.read_text())
            stamp = path.stat().st_mtime
        except (OSError, ValueError):
            continue
        evidence = record.get("evidence") if isinstance(record, dict) else None
        if (
            isinstance(evidence, list)
            and evidence[:1] == ["undo"]
            and record.get("installed")
            and record.get("kind") == kind
            and record.get("name") == name
            and stamp > since
        ):
            return True
    return False


def install_learned_skill(name, body, evidence, expected, turn=None, guard=None):
    return install_learned("skills", name, body, evidence, expected, turn, guard)


def install_learned(kind, name, body, evidence, expected, turn, guard):
    """Install a learned component now and keep its change record for /show and /undo.

    `turn` is the source turn's start time, so a later job can tell which turn came first.
    """
    with FileLock(internal(home(), "changes.lock")):
        path = target(kind, name)
        old = path.read_text() if path.exists() else None
        if guard is not None:
            guard(digest(old))  # Under the same lock as the write.
        if digest(old) != expected:
            raise ValueError("Component changed during learning")
        if old == body:
            return None
        identity = propose_locked(
            kind, name, body, evidence, expected=expected, installed=True, turn=turn, learned=True
        )
        try:
            _write(kind, name, body, expected, learned=True)
        except Exception:
            # The component did not change, so its record must not count as installed.
            (internal(home(), "learning") / "candidates" / identity).unlink(missing_ok=True)
            raise
        return identity


def apply(identity, *, restore_activity=None, verified=None):
    with FileLock(internal(home(), "changes.lock")):
        path = internal(home(), "learning") / "candidates" / str(UUID(identity))
        original = path.read_text()
        item = json.loads(original)
        if verified is not None and verified != item:
            raise ValueError("Draft changed during verification")
        if "base_revision" not in item:
            from reflexio_agent.components import revisions

            history = revisions.history(item["kind"], item["name"])
            if history and not revisions.matches_proposal(item, history[-1], path.stat().st_mtime):
                raise ValueError("Component changed since proposal")
        if verified is not None and item["kind"] == "tools":
            # A JSON or standalone tool may have appeared while replay was running.
            from reflexio_agent.tools.reusable import available

            available(item["name"])
        # Only executable drafts use this flag for manual application. Skills
        # and specialists reserve it for automatic revision tracking.
        mark = item["kind"] in ("tools", "workflows") and not item.get("installed")
        if mark:
            item["installed"] = True
            _replace_text(path, json.dumps(item))
        try:
            _write(
                item["kind"],
                item["name"],
                item["body"],
                item["base"],
                backup=item["kind"] == "memory",
                restore_activity=restore_activity,
                generation=item.get("base_revision"),
                origin="undo" if item["evidence"][:1] == ["undo"] else "apply",
            )
        except Exception:
            if mark:
                _replace_text(path, original)
            raise
        return item


def show(identity):
    if identity.startswith("memory/"):
        return target("memory", identity.removeprefix("memory/")).read_text()
    return (internal(home(), "learning") / "candidates" / str(UUID(identity))).read_text()


def undo(identity, *, generation=None, authorize=None):
    if identity.startswith("memory/"):
        name = identity.removeprefix("memory/")
        with FileLock(internal(home(), "changes.lock")):
            if authorize:
                authorize()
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
            _write("memory", name, body, change["after"], origin="undo", generation=generation)
            marker.unlink()
            return {"kind": "memory", "name": name}

    item = json.loads(
        (internal(home(), "learning") / "candidates" / str(UUID(identity))).read_text()
    )
    reverse = propose(
        item["kind"],
        item["name"],
        item["previous"],
        ["undo", identity],
        expected=digest(item["body"]),
        # Undoing an automatic install is itself applied, so it is not a pending proposal.
        installed=bool(item.get("installed")),
    )
    try:
        return apply(reverse, restore_activity=item.get("previous_activity"))
    except Exception:
        # A failed undo leaves no record, so it cannot affect later revision checks.
        (internal(home(), "learning") / "candidates" / reverse).unlink(missing_ok=True)
        raise


def _write(
    kind,
    name,
    body,
    expected,
    *,
    backup=False,
    restore_activity=None,
    learned=False,
    generation=None,
    journals=(),
    origin=None,
):
    path = target(kind, name)
    old = path.read_text() if path.exists() else None
    if digest(old) != expected:
        raise ValueError("Component changed since proposal")
    from reflexio_agent.components import revisions

    if kind == "generated":
        from reflexio_agent.tools.reusable import check_description_change

        check_description_change(old, body)
    source, evidence = revisions.check(kind, name, old, generation)
    if old == body:
        return
    if old and kind != "memory" and len(old) > 50000:
        raise ValueError("Original component is too large for undo")
    if backup:
        _recover_history(name, expected)
        if old is not None:
            _replace_text(_history_file(name, expected + ".md"), old)
        _replace_text(
            _history_file(name, "pending.json"),
            json.dumps({"before": expected, "after": digest(body), "learned": learned}),
        )
    if kind == "subagents" and old is None:
        # A reused name can have orphaned state after a manual deletion.
        activity = path.with_name("activity.json")
        if restore_activity is None:
            activity.unlink(missing_ok=True)
        else:
            _replace_text(activity, json.dumps(restore_activity))
    if (path.read_text() if path.exists() else None) != old:
        raise ValueError("Component changed during write")
    if body is None:
        path.unlink(missing_ok=True)
        if kind == "subagents":
            path.with_name("activity.json").unlink(missing_ok=True)
    else:
        _replace_text(path, body)
    receipt = revisions.published(
        kind,
        name,
        body,
        origin=origin or ("learned" if learned and source == "manual" else source),
        sources=evidence,
        journals=journals,
    )
    if backup:
        os.replace(_history_file(name, "pending.json"), _history_file(name, "latest.json"))
    return receipt


def _recover_history(name, current):
    pending = _history_file(name, "pending.json")
    if pending.is_file():
        if json.loads(pending.read_text())["after"] == current:
            os.replace(pending, _history_file(name, "latest.json"))
        else:
            pending.unlink()


def _history_file(name, filename):
    path = internal(home(), "history") / "memory" / name / filename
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


def save_memory(name, body, expected, *, generation=None, journals=(), authorize=None):
    if body is not None and (not isinstance(body, str) or not 0 < len(body) <= 50000):
        raise ValueError("Invalid memory text")
    with FileLock(internal(home(), "changes.lock")):
        if authorize:
            authorize()
        return _write(
            "memory",
            name,
            body,
            expected,
            backup=True,
            learned=generation is None,
            generation=generation,
            journals=journals,
        )
