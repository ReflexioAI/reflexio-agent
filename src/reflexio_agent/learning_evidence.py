"""Select evidence by capability. Only the host can expand a review to other chats."""

import json
import re
from contextlib import contextmanager, suppress
from heapq import nlargest
from pathlib import Path

from filelock import FileLock, Timeout

from reflexio_agent.components import digest
from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.context import Catalog
from reflexio_agent.context.budget import CapacityError

USES = {
    "rules_used": "skills",
    "skill_used": "skills",
    "specialist_used": "subagents",
    "memory_used": "memory",
    "tool_used": "tools",
    "workflow_used": "workflows",
}
FEEDBACK = re.compile(
    r"\b(wrong|incorrect|instead|next time|fix|should|missed|forget|remove|actually|no longer"
    r"|now prefer|changed)\b|下次|改为|错误|现在|不再",
    re.I,
)


WITHDRAWAL = re.compile(
    r"\b(?:cancel (?:that|it|the (?:change|request))|never ?mind|leave (?:it|that) "
    r"(?:as (?:it )?is|alone|unchanged)|disregard (?:that|my last)|do not (?:change|delete|remove)|"
    r"don['’]t (?:change|delete|remove))\b|取消|算了|不要改|不要删除",
    re.I,
)


def available(folder: Path):
    return (
        (folder / "events.jsonl").is_file()
        and not (folder / "events.jsonl").is_symlink()
        and not folder.is_symlink()
        and not any((folder / flag).exists() for flag in ("deleted", "archived", "delete-pending"))
    )


def _read(path, cutoff):
    from reflexio_agent.context.related import TAIL, eligible

    with path.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, 2) - TAIL))
        if stream.tell():
            stream.readline()
        rows = [json.loads(line) for line in stream.read(TAIL).split(b"\n")[:-1]]
    # A queued job can have an older cutoff than an already published decision.
    rows = [
        r
        for r in rows
        if r["time"] <= cutoff or r["kind"] in {"tuning_checked", "tuning_attempted"}
    ]
    turns = {r["run"] for r in eligible(rows, include_slash=True)}
    for r in rows:
        if r["kind"] in {"tuning_checked", "tuning_attempted"}:
            yield r
        elif r["run"] in turns:
            if r["kind"] in USES or r["kind"] == "finished":
                yield r
            elif r["kind"] in {"user", "direction"} and not r["data"].lstrip().startswith("/"):
                yield r


@contextmanager
def review_pool(session, events, cutoff):
    """One bounded sweep per host. Branches retain the original event IDs."""
    from reflexio_agent.context.related import MAX_CHATS, journals

    root = internal(home(), "learning")
    root.mkdir(exist_ok=True)
    lock = FileLock(root / "review.lock", timeout=0)
    try:
        lock.acquire()
    except Timeout as exc:
        raise CapacityError("another review is running") from exc
    try:
        rows = {e["id"]: {**e, "journal": session.id, "local": True} for e in events}
        for e in session.events():
            if e["kind"] in {"tuning_attempted", "tuning_checked"}:
                rows.setdefault(e["id"], {**e, "journal": session.id, "local": True})
        if available(session.path):
            for _, path in nlargest(MAX_CHATS, journals(session)):
                with suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
                    for e in list(_read(path, cutoff)):
                        rows.setdefault(e["id"], {**e, "journal": path.parent.name})
        # Absolute ordering is independent of the session issuing /tune.
        ordered = sorted(rows.values(), key=lambda e: (e["time"], e["seq"]))
        yield [{**e, "local_seq": e["seq"], "seq": i} for i, e in enumerate(ordered, 1)]
    finally:
        lock.release()


def current(row, head):
    return row.get("time", float("inf")) >= head.get("since", 0)


def names(text, name):
    pattern = re.escape(name).replace(r"\-", "[- ]")
    return re.search(rf"(?<![\w-]){pattern}(?![\w-])", text, re.I)


def generations(kind, data, catalog):
    """Attach the exact observed generation, even when the same bytes recur later."""
    stamps = {}
    for use in data if kind == "rules_used" else [data]:
        head = catalog.lineage.get((USES[kind], use["name"]))
        if head and head["digest"] == use["revision"]:
            stamps[use["name"]] = head["revision"]
    return stamps


def targets(evidence, catalog, automatic):
    """Only receipts for live revisions qualify. Facts can change without a lookup."""
    selected = {}
    feedback = [e for e in evidence if e["kind"] == "user"]
    for event in reversed(evidence):
        kind = USES.get(event["kind"])
        if not kind:
            continue
        for use in event["data"] if event["kind"] == "rules_used" else [event["data"]]:
            key = kind, use["name"]
            head = catalog.lineage.get(key, {})
            stamp = event.get("generations", {}).get(use["name"])
            body = catalog.entries.get(key)
            if (
                body
                and use["revision"] == digest(body)
                and (stamp == head.get("revision") if stamp else current(event, head))
            ):
                selected.setdefault(key, []).append(event["id"])
    notes = {k: b for k, b in catalog.entries.items() if k[0] == "memory"}
    # One retrieval per sweep, even across many journals.
    query = "\n".join(
        row["data"][-6000:]
        for row in feedback[-60:]
        if not automatic or FEEDBACK.search(row["data"])
    )[-6000:]
    if notes and query:
        for kind, name, _ in Catalog.select(notes, query, limit=8):
            if not automatic or names(query, name):
                selected.setdefault((kind, name), [])
    return selected


def relevant(evidence, key, uses, head, last, automatic, body):
    """Preserve use → feedback ordering. Cross-chat feedback must identify its target."""
    kind, name = key
    from reflexio_agent.context.related import terms

    ids = set(uses)
    receipts = [e for e in evidence if e["id"] in ids]

    subject = terms(body[:6000]) if kind == "memory" else set()
    feedback = []
    for row in evidence:
        if row["kind"] != "user" or row.get("seq", 1) <= last or not current(row, head):
            continue
        text = row["data"]
        named = names(text, name)
        if WITHDRAWAL.search(text):
            # A retraction can refer to an earlier request without repeating its name.
            feedback = [e for e in feedback if not named and e.get("journal") != row.get("journal")]
            continue
        earlier = [e for e in receipts if e.get("seq", 0) < row.get("seq", 1)]
        same = any(e.get("journal") == row.get("journal") for e in earlier)
        if receipts and not earlier and kind != "memory":
            continue
        if (
            row.get("journal")
            and not same
            and not named
            and not (
                kind == "memory" and row.get("local") and not automatic and subject & terms(text)
            )
        ):
            continue
        if row.get("journal") and not named and same and not FEEDBACK.search(text):
            continue
        if automatic and not named and not FEEDBACK.search(text):
            continue
        feedback.append(row)
    if not feedback:
        return []
    # Keep the latest copy of repeated feedback and a bounded set of matching uses.
    unique = {e["data"]: e for e in feedback}
    # Preserve the latest correction, then explicit references, then generic feedback.
    latest = feedback[-1]

    def rank(row):
        return row is latest, bool(names(row["data"], name)), row.get("seq", 1)

    rows = nlargest(12, unique.values(), key=rank)
    earlier = [r for r in receipts if r.get("seq", 0) < latest.get("seq", 1)]
    rows.extend(earlier[-8:])
    selected = {r["id"] for r in rows}
    return [r for r in evidence if r["id"] in selected]
