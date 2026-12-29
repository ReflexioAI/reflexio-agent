"""Portable working files, private immutable snapshots. Writers hold changes.lock."""

import json
import logging
import time
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from pathlib import Path
from uuid import uuid4

from reflexio_agent.components import _replace_text, digest, target
from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal

_pending: ContextVar[tuple | None] = ContextVar("learning_revision", default=None)


@contextmanager
def decision(key, head, origin, sources, *, turn=None):
    token = _pending.set((key, head, origin, sources, turn))
    try:
        yield
    finally:
        _pending.reset(token)


def directory():
    return internal(home(), "history") / "revisions"


def _local(path: Path):
    if path.resolve() != path:
        raise ValueError("Revision history must use local files")
    return path


def history(kind, name):
    target(kind, name)
    path = _local(directory() / kind / (name + ".json"))
    rows = json.loads(path.read_text()) if path.exists() else []
    if not isinstance(rows, list) or any(
        not isinstance(r, dict)
        or not {"identity", "revision", "digest", "since"} <= r.keys()
        or not isinstance(r["since"], (int, float))
        for r in rows
    ):
        raise ValueError("Invalid revision history")
    return rows


def observe(kind, name, body, *, origin="external", sources=(), journals=(), since=None, turn=None):
    """Record a transition once. Restoring identical bytes creates a fresh generation."""
    rows = history(kind, name)
    latest = rows[-1] if rows else {}
    fingerprint = digest(body)
    if latest.get("digest") == fingerprint:
        return latest
    if fingerprint:
        blob = _local(directory() / "objects" / fingerprint)
        if not blob.exists():
            _replace_text(blob, body)
    row = dict(
        identity=latest.get("identity") or uuid4().hex,
        revision=uuid4().hex,
        parent=latest.get("revision"),
        digest=fingerprint,
        origin=origin,
        sources=list(sources),
        since=since if since is not None and not rows else time.time(),
    )
    if turn is not None:
        row["turn"] = turn
    if origin == "undo" and len(rows) >= 2 and rows[-2]["digest"] == fingerprint:
        journals = rows[-2].get("journals", ())
    if journals:
        row["journals"] = sorted(set(journals))
    _replace_text(directory() / kind / (name + ".json"), json.dumps([*rows, row]))
    return row


def published(kind, name, body, **options):
    pending = _pending.get()
    if pending and pending[0] == (kind, name) and pending[2] == "extractor":
        options["turn"] = pending[4]
    # The working file is already committed. Preserve the undo receipt even if
    # indexing fails. A later catalog scan reconciles the observed working copy.
    for _ in range(2):
        try:
            return observe(kind, name, body, **options)
        except OSError:
            # Retry while the write lock still identifies this exact revision.
            continue
        except ValueError:
            break
    logging.getLogger(__name__).warning("Could not index a committed %s revision", kind)


def reconcile(entries, kinds):
    result = {}
    for (kind, name), body in entries.items():
        try:
            path = target(kind, name)
            result[kind, name] = observe(kind, name, body, since=path.stat().st_mtime)
        except (OSError, ValueError):
            logging.getLogger(__name__).warning("Skipping unavailable %s revision", kind)
    for kind in kinds:
        for path in (directory() / kind).glob("*.json"):
            if (kind, path.stem) not in entries:
                with suppress(ValueError, OSError):
                    if not target(kind, path.stem).exists():
                        result[kind, path.stem] = observe(kind, path.stem, None)
    return result


def matches_proposal(item, head, created):
    if item.get("base") != head.get("digest"):
        return False
    if "base_revision" in item:
        return item["base_revision"] == head.get("revision", "absent")
    # Pre-upgrade proposals have a digest but no generation. A later observed
    # transition invalidates them even when the original bytes were restored.
    return head.get("since", 0) <= created


def check(kind, name, previous, expected=None):
    """A content digest alone misses edit → restore during a pending decision."""
    current = observe(kind, name, previous)
    pending = _pending.get()
    if pending and pending[0] == (kind, name):
        _, head, origin, sources, _ = pending
        if kind == "subagents":
            from reflexio_agent.subagents.library import info

            if info(name)["retired"]:
                raise ValueError("Specialist retired during learning")
        if current.get("revision") != (head or {}).get("revision"):
            raise ValueError("Component revision changed during learning")
        return origin, sources
    if expected and current.get("revision", "absent") != expected:
        raise ValueError("Component changed since proposal")
    return "manual", ()


def snapshot(row):
    fingerprint = row["digest"]
    if not fingerprint:
        return None
    blob = _local(directory() / "objects" / fingerprint)
    body = blob.read_text()
    if digest(body) != fingerprint:
        raise ValueError("Damaged revision snapshot")
    return body
