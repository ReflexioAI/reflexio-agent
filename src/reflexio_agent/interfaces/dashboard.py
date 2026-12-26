"""Read, filter and delete what the dashboard shows: sessions and saved components."""

import json
import shutil
import time
from pathlib import Path
from stat import S_ISREG
from threading import Lock
from uuid import UUID

from filelock import FileLock, Timeout

from reflexio_agent.components import FILES, digest, revisions, save_memory, target
from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.core.sessions import TITLE_FILE, change_session, run_failed
from reflexio_agent.tools.reusable import families, inventory, tool_path

MAX_BODY = 200_000
PAGE_SIZE = 50
MAX_PAGE = 100
DAY_MS = 86_400_000
# The overview charts a year, so older activity is not sent to the browser.
HISTORY_MS = 400 * DAY_MS
SESSION_STATUSES = ("active", "pinned", "archived", "all")
SORTS = ("recent", "oldest", "name", "turns")
SOURCES = ("all", "installed", "generated")
# Search reads this much of each session's messages; the rest of a long chat is not indexed.
SEARCH_TEXT = 20_000
SEARCHED = ("id", "title", "preview", "text")
# Fields the table does not show, kept out of page responses.
INTERNAL = {"messages", "tool_times", "text"}


class StaleSelection(ValueError):
    """The rows matching a filter changed after the user confirmed deleting them."""


_journals: dict[str, tuple[tuple[int, int], dict | None]] = {}
_journals_lock = Lock()


def entries(kind, *, grouped=False):
    folder = home() / kind
    paths = folder.glob("*.md" if kind == "memory" else "*/" + FILES[kind])
    names = [(path.stem if kind == "memory" else path.parent.name, "installed") for path in paths]
    if kind == "tools":
        names.extend((name, "generated") for name in inventory())
    items = [item for name, source in names if (item := entry(kind, name, source, detail=False))]
    if grouped and kind == "tools":
        by_name = {item["name"]: item for item in items if item["source"] == "generated"}
        for family in families().values():
            if not family.members.keys() <= by_name.keys():
                continue
            members = [by_name[name] for name in family.members]
            latest = max(members, key=lambda m: m["updated"])
            items = [i for i in items if i not in members]
            items.append(
                dict(
                    latest,
                    id="family/" + family.name,
                    name=family.name,
                    variants=members,
                    size=sum(m["size"] for m in members),
                )
            )
    return sorted(items, key=lambda item: (-item["updated"], item["name"], item["source"]))


def entry(kind, name, source, *, detail=True):
    try:
        path = component_path(kind, name, source)
        info = path.stat()
        if not S_ISREG(info.st_mode) or info.st_size > MAX_BODY:
            return None
        item = {
            "id": f"{source}/{name}",
            "name": name,
            "source": source,
            "updated": info.st_mtime,
            "updated_ms": info.st_mtime_ns // 1_000_000,
            "size": info.st_size,
        }
        if detail:
            with path.open("rb") as stream:
                body = stream.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                return None
            item["body"] = body.decode()
        return item
    except (OSError, ValueError):
        return None


def component_path(kind, name, source) -> Path:
    if kind == "tools" and source == "generated":
        return tool_path(name, existing=True)
    return target(kind, name)


def _journal(path: Path) -> dict | None:
    """Summarize one session journal, reusing the last summary while the file is unchanged."""
    info = path.stat()
    key = (info.st_mtime_ns, info.st_size)
    with _journals_lock:
        cached = _journals.get(str(path))
    if cached and cached[0] == key:
        return cached[1]
    created = model = opening = first = None
    messages: list[int] = []
    tools: list[int] = []
    text: list[str] = []
    size = 0
    with path.open("rb") as journal:
        for line in journal:
            if not line.endswith(b"\n"):
                break  # A turn may still be appending its last event.
            try:
                event = json.loads(line)
                kind, data, moment = event["kind"], event["data"], event["time"]
                moment = int(float(moment) * 1000)
            except (ValueError, KeyError, TypeError):
                continue
            if created is None:
                created = moment
            if kind == "user":
                messages.append(moment)
            elif kind == "tool_started":
                tools.append(moment)
            elif kind == "started" and isinstance(data, dict):
                if isinstance(data.get("model"), str):
                    model = data["model"]
                data = data.get("command")
            # A run that failed before any message still lists the chat, as the sidebar does.
            shown = kind in {"user", "direction", "assistant", "notice", "started"} or run_failed(
                event
            )
            if not shown or not isinstance(data, str):
                continue
            if kind in {"user", "direction", "assistant"} and size < SEARCH_TEXT:
                text.append(data[: SEARCH_TEXT - size].casefold())
                size += len(text[-1])
            if line_text := " ".join(data.split())[:160]:
                first = first or line_text
                if kind == "user" and opening is None:
                    opening = line_text
    summary = (
        None
        if first is None
        else {
            "created_ms": created,
            "updated_ms": info.st_mtime_ns // 1_000_000,
            "turns": len(messages),
            "tools": len(tools),
            "model": model,
            "preview": opening or first,
            "messages": messages,
            "tool_times": tools,
            "text": "\n".join(text),
        }
    )
    with _journals_lock:
        _journals[str(path)] = (key, summary)
    return summary


def session_rows():
    """Every session with content, including archived ones, newest activity first."""
    root = home()
    rows, seen = [], set()
    for folder in (root / "sessions").glob("*"):
        try:
            if str(UUID(folder.name)) != folder.name or folder.is_symlink() or not folder.is_dir():
                continue
            if (folder / "deleted").exists():
                continue
            seen.add(str(folder / "events.jsonl"))
            summary = _journal(folder / "events.jsonl")
        except (ValueError, OSError):
            continue
        if summary is None:
            continue
        try:
            title = (folder / TITLE_FILE).read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            title = ""
        rows.append(
            {
                "id": folder.name,
                "title": title or summary["preview"],
                **summary,
                "pinned": (internal(root, "pins") / folder.name).is_file(),
                "archived": (folder / "archived").exists(),
            }
        )
    with _journals_lock:
        for path in _journals.keys() - seen:
            del _journals[path]
    rows.sort(key=lambda row: row["updated_ms"], reverse=True)
    return rows


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _choice(value, choices):
    return value if value in choices else choices[0]


def matches(kind, params, *, every=None):
    """Rows of one dashboard page that pass its filters, in the requested order."""
    needle = str(params.get("q") or "").strip().casefold()
    start, end = _number(params.get("from")), _number(params.get("to"))
    sort = _choice(params.get("sort"), SORTS)
    if kind == "sessions":
        status = _choice(params.get("status"), SESSION_STATUSES)
        model = params.get("model") or ""
        rows = [
            row
            for row in (every if every is not None else session_rows())
            if (
                status == "all"
                or (status == "archived") == row["archived"]
                and (status != "pinned" or row["pinned"])
            )
            and (not model or row["model"] == model)
            and (not needle or any(needle in str(row[field]).casefold() for field in SEARCHED))
        ]
    else:
        source = _choice(params.get("source"), SOURCES)
        rows = [
            row
            for row in (
                every if every is not None else entries(kind, grouped=params.get("grouped") == "1")
            )
            if (source == "all" or row["source"] == source)
            and (
                not needle
                or needle in row["name"].casefold()
                or any(needle in m["name"].casefold() for m in row.get("variants", ()))
            )
        ]
    if start is not None:
        rows = [row for row in rows if row["updated_ms"] >= start]
    if end is not None:
        rows = [row for row in rows if row["updated_ms"] <= end]
    if sort == "oldest":
        rows.sort(key=lambda row: row["updated_ms"])
    elif sort == "name":
        rows.sort(key=lambda row: str(row.get("title") or row["name"]).casefold())
    elif sort == "turns" and kind == "sessions":
        rows.sort(key=lambda row: row["turns"], reverse=True)
    return rows


def page(kind, params):
    """One page of filtered rows, how many match, and totals for the stat cards."""
    every = (
        session_rows()
        if kind == "sessions"
        else entries(kind, grouped=params.get("grouped") == "1")
    )
    rows = matches(kind, params, every=every)
    offset = max(0, int(_number(params.get("offset")) or 0))
    limit = min(MAX_PAGE, max(1, int(_number(params.get("limit")) or PAGE_SIZE)))
    week_ago = time.time() * 1000 - 7 * DAY_MS
    if kind == "sessions":
        stats = {
            "sessions": len(every),
            "turns": sum(row["turns"] for row in every),
            "tools": sum(row["tools"] for row in every),
        }
        models = sorted({row["model"] for row in every if row["model"]})
        items = [
            {key: value for key, value in row.items() if key not in INTERNAL}
            for row in rows[offset : offset + limit]
        ]
    else:
        stats = {
            "total": len(every),
            "recent": sum(row["updated_ms"] >= week_ago for row in every),
            "latest_ms": max((row["updated_ms"] for row in every), default=None),
        }
        models = []
        items = rows[offset : offset + limit]
        if any("variants" in row for row in every):
            stats["grouped"] = True
    return {"matched": len(rows), "items": items, "stats": stats, "models": models}


def overview():
    """Activity timestamps for the overview charts; the browser buckets them in its time zone."""
    since = time.time() * 1000 - HISTORY_MS
    rows = session_rows()
    return {
        "sessions": [row["created_ms"] for row in rows if row["created_ms"] >= since],
        "messages": [moment for row in rows for moment in row["messages"] if moment >= since],
        "tools": [moment for row in rows for moment in row["tool_times"] if moment >= since],
        "components": {
            kind: [row["updated_ms"] for row in entries(kind, grouped=kind == "tools")]
            for kind in ("tools", "skills", "memory", "subagents", "workflows")
        },
    }


def delete(kind, ids=None, params=None, expected=None):
    """Delete the given rows, or every row matching the filters. Returns deleted and skipped IDs.

    With filters, `expected` is the count the user confirmed; a different match raises
    StaleSelection so a changed list is never deleted unseen.
    """
    if ids is None:
        ids = [row["id"] for row in matches(kind, params or {})]
        if any(identity.startswith("family/") for identity in ids):
            raise StaleSelection("Choose an individual tool to delete.")
        if expected is not None and len(ids) != expected:
            raise StaleSelection("The list changed. Review it and try again.")
    deleted, skipped = [], []
    for identity in dict.fromkeys(ids):
        try:
            if kind == "sessions":
                change_session(identity, "delete")
            else:
                _delete_component(kind, identity)
            deleted.append(identity)
        except (Timeout, ValueError, OSError):
            skipped.append(identity)
    return {"deleted": deleted, "skipped": skipped}


def _delete_component(kind, identity):
    source, _, name = str(identity).partition("/")
    if source not in SOURCES[1:] or (source == "generated" and kind != "tools"):
        raise ValueError("Unknown item.")
    path = component_path(kind, name, source)
    if not path.is_file():
        raise FileNotFoundError(identity)
    if kind == "memory":
        # Memory keeps an undo history, so remove it the same way an edit would.
        save_memory(name, None, digest(path.read_text()))
        return
    with FileLock(internal(home(), "changes.lock"), timeout=5):
        if source == "generated":
            path.unlink()
            revisions.published("generated", name, None, origin="manual")
            return
        folder = path.parent
        if folder.parent != home() / kind or folder.is_symlink():
            raise ValueError("Unknown item.")
        tracked = kind in FILES and path == target(kind, name)
        if tracked:
            # An explicit deletion remains available when the index is damaged.
            revisions.published(kind, name, path.read_text())
        shutil.rmtree(folder)
        if tracked:
            revisions.published(kind, name, None, origin="manual")
