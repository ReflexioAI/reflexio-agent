"""Find excerpts at read time. No separate store of past messages."""

import json
import re
from contextlib import suppress
from heapq import nlargest
from uuid import UUID

from reflexio_agent.components import digest
from reflexio_agent.context.lexical import _runs
from reflexio_agent.core.attachments import ATTACHED
from reflexio_agent.core.sessions import CORRECTION, run_completed

# Limit both disk reads and the amount of historical text sent to a provider.
MAX_CHATS = 50
TAIL = 256 * 1024
MAX_EXCERPT = 500
STOP = set(
    "about and are can did for from have how our that the this what when where with you".split()
)


def terms(text):
    result = set()
    for latin, word in _runs(text):
        if latin:
            if len(word) >= 3 and word not in STOP:
                result.add(word.removesuffix("s") if len(word) > 4 else word)
        else:
            result.update(word[i : i + 2] for i in range(len(word) - 1))
    return result


def journals(current):
    for folder in current.parent.iterdir():
        with suppress(OSError, ValueError):
            if folder == current or str(UUID(folder.name)) != folder.name:
                continue
            path = folder / "events.jsonl"
            if folder.is_symlink() or path.is_symlink() or not path.is_file():
                continue
            if not any(
                (folder / flag).exists() for flag in ("deleted", "archived", "delete-pending")
            ):
                yield path.stat().st_mtime_ns, path


def tail(path):
    with path.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, 2) - TAIL))
        if stream.tell():
            stream.readline()
        lines = stream.read(TAIL).split(b"\n")[:-1]
    return list(map(json.loads, lines))


def messages(path):
    yield from eligible(tail(path))


def eligible(events, *, include_slash=False):
    allowed, users = set(), {}
    for event in events:
        run = event["run"]
        if (
            event["kind"] == "started"
            and "command" not in event["data"]
            and "locked_voice" not in event["data"]
        ):
            allowed.add(run)
        elif event["kind"] == "user" and run in allowed:
            # Terminal text attachments can be inline without an attachment event.
            if (
                include_slash or not event["data"].lstrip().startswith("/")
            ) and not ATTACHED.search(event["data"]):
                users[run] = [event]
        elif event["kind"] == "direction" and run in users:
            if ATTACHED.search(event["data"]):
                users.pop(run)
                continue
            users[run].append(event)
        elif event["kind"] in ("attachment", "document_attachment"):
            users.pop(run, None)
        elif run_completed(event) and run in users:
            turn = users.pop(run)
            yield {**turn[-1], "data": CORRECTION.join(row["data"] for row in turn)}


def related(session, query, scope="other", *, linked=None, pinned=()):
    if scope == "linked" and linked:
        scope = "current" if linked == session.id else "other"
    else:
        linked = None
    if scope not in ("current", "other", "all"):
        raise ValueError("Use current, other or all")
    if not isinstance(query, str) or len(query) > 300 or not ((wanted := terms(query)) or pinned):
        raise ValueError("Supply specific chat keywords (up to 300 characters)")
    history = session.events()
    local_ids = {e["id"] for e in history}
    seen = set()
    matches = {}
    sources = []
    if scope != "other" and not any(
        (session.path / flag).exists() for flag in ("archived", "delete-pending")
    ):
        sources.append((session.log, eligible(history)))
    if scope != "current":
        candidates = journals(session.path)
        if linked:
            candidates = ((time, path) for time, path in candidates if path.parent.name == linked)
        sources.extend((path, messages(path)) for _, path in nlargest(MAX_CHATS, candidates))
    for path, events in sources:
        with suppress(OSError, ValueError, KeyError, AttributeError, TypeError):
            for event in events:
                if event["id"] in seen or (path != session.log and event["id"] in local_ids):
                    continue
                seen.add(event["id"])
                data = event["data"]
                # Retry embeds the corrections in one prompt. For both formats,
                # score and cite the ordered revisions together.
                if event["kind"] == "direction" or CORRECTION in data:
                    # Trim oldest revisions first. Never drop a later correction
                    # to fit a matching but superseded fact.
                    revisions = data.split(CORRECTION)
                    text = revisions.pop()
                    while (
                        revisions
                        and len(revisions[-1]) + len(CORRECTION) + len(text) <= MAX_EXCERPT
                    ):
                        text = revisions.pop() + CORRECTION + text
                    parts = [text]
                else:
                    parts = re.split(r"\n+|(?<=[。！？])|(?<=[.!?])\s+", data)
                for part in parts:
                    text = part.strip()
                    if not 0 < len(text) <= MAX_EXCERPT or text.endswith(("?", "？")):
                        continue
                    score = len(wanted & terms(text))
                    if score >= max(1, min(2, len(wanted))) or (
                        pinned and [path.parent.name, event["id"], digest(text)] in pinned
                    ):
                        # On resume rank eligible pins and matches together by recency.
                        if pinned:
                            score = 1
                        record = (score, float(event["time"]), path.parent.name, event["id"])
                        matches[text] = max(matches.get(text, record), record)
    return [
        dict(session=sid, message=mid, time=stamp, excerpt=text)
        for text, (_, stamp, sid, mid) in nlargest(4, matches.items(), key=lambda item: item[1])
    ]
