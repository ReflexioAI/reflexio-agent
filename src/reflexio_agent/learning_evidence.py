"""Select evidence by capability. Only the host can expand a review to other chats."""

import json
import re
from contextlib import contextmanager, suppress
from heapq import nlargest
from pathlib import Path

from filelock import FileLock, Timeout

from reflexio_agent.components import _replace_text, digest
from reflexio_agent.configuration import home, read_config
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


def recall_enabled():
    # Queued work can outlive the configuration captured by the chat.
    return read_config().get("chat_recall", True) is True


def _boundary(rows, active=None):
    # An unanswered turn may already contain a correction. It cannot be used
    # as evidence yet, but its journal cannot authorize an older decision.
    finished = {e["run"] for e in rows if e["kind"] == "finished"}
    through = rows[0]["seq"] - 1 if rows else 0
    for e in rows:
        # A late usage event from a queued job can follow a newer, unseen turn.
        if e["seq"] != through + 1:
            break
        if e["kind"] in {"user", "direction"} and e["run"] != active and e["run"] not in finished:
            break
        through = e["seq"]
    return through


def _tail(path):
    from reflexio_agent.context.related import TAIL

    with path.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, 2) - TAIL))
        if stream.tell():
            stream.readline()
        return stream.read(TAIL).split(b"\n")[:-1]


def unchanged(folder, through):
    """Recheck the evidence boundary without resending or storing new chat content."""
    if not available(folder):
        raise ValueError("Evidence no longer available")
    for line in reversed(_tail(folder / "events.jsonl")):
        event = json.loads(line)
        if event["seq"] <= through:
            return True
        if event["kind"] in {"user", "direction"}:
            return False
    return through == 0


def newer_feedback(watch, name, sources):
    """Another conversation may have corrected this target during the call."""
    from reflexio_agent.context.related import MAX_CHATS, journals

    local, cutoff, unfinished = watch
    for modified, path in nlargest(MAX_CHATS, journals(home() / "sessions" / local)):
        journal = path.parent.name
        if journal in sources or (modified < cutoff * 1e9 and journal not in unfinished):
            continue
        with suppress(FileNotFoundError):
            for line in reversed(_tail(path)):
                event = json.loads(line)
                if event["time"] <= cutoff and event["seq"] <= unfinished.get(
                    journal, event["seq"]
                ):
                    break
                if event["kind"] in {"user", "direction"} and names(event["data"], name):
                    return True
    return False


def _eligible(rows, active=None):
    from reflexio_agent.context.related import eligible
    from reflexio_agent.core.sessions import TASK_ENVELOPE

    # The one-shot CLI learns after a successful answer, just before recording finished.
    runs = {
        r["run"]
        for r in eligible(rows, include_slash=True)
        if not r["data"].startswith(TASK_ENVELOPE)
    }
    if active and not any(e["run"] == active and e["kind"] == "finished" for e in rows):
        completed = [e for e in rows if e["run"] == active]
        if list(
            eligible(
                [*completed, {"run": active, "kind": "finished", "data": "complete"}],
                include_slash=True,
            )
        ):
            runs.add(active)
    for r in rows:
        if r["kind"] in {"tuning_checked", "tuning_attempted"}:
            yield r
        elif r["run"] in runs:
            if r["kind"] in USES or r["kind"] == "finished":
                yield r
            elif r["kind"] in {"user", "direction"} and not r["data"].lstrip().startswith("/"):
                yield r


class ReviewBusy(CapacityError):
    """A competing sweep temporarily owns the review lock."""


@contextmanager
def review_pool(session, events, cutoff, *, shared=True, active=None):
    """One bounded sweep per host. Branches retain the original event IDs."""
    from reflexio_agent.context.related import MAX_CHATS, journals

    root = internal(home(), "learning")
    root.mkdir(exist_ok=True)
    lock = FileLock(root / "review.lock", timeout=0)
    try:
        lock.acquire()
    except Timeout as exc:
        raise ReviewBusy("another review is running") from exc
    try:
        ends = {session.id: _boundary(events, active)}
        unfinished = {}
        rows = {
            e["id"]: {**e, "journal": session.id, "local": True} for e in _eligible(events, active)
        }
        for e in session.events():
            if e["kind"] in {"tuning_attempted", "tuning_checked"}:
                rows.setdefault(e["id"], {**e, "journal": session.id, "local": True})
        shared = shared and available(session.path) and recall_enabled()
        if shared:
            for _, path in nlargest(MAX_CHATS, journals(session.path)):
                with suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
                    journal = path.parent.name
                    raw = [json.loads(line) for line in _tail(path)]
                    # Check future changes against the raw cursor, even when the final
                    # turn is ineligible. Newer decisions can supersede a delayed job.
                    past = [e for e in raw if e["time"] <= cutoff]
                    ends[journal] = _boundary(past)
                    if past and ends[journal] < past[-1]["seq"]:
                        unfinished[journal] = ends[journal]
                    source = [
                        e
                        for e in raw
                        if e["time"] <= cutoff
                        or e["kind"] in {"tuning_checked", "tuning_attempted"}
                    ]
                    for e in list(_eligible(source)):
                        row = rows.setdefault(e["id"], {**e, "journal": journal})
                        if row["journal"] != journal:
                            row.setdefault("branches", set()).add(journal)
        # Absolute ordering is independent of the session issuing /tune.
        ordered = sorted(rows.values(), key=lambda e: (e["time"], e["seq"]))
        if ordered:
            watch = (session.id, cutoff, unfinished) if shared else None
            ordered[0]["scope"] = (session.id, ends, watch)
        yield [{**e, "local_seq": e["seq"], "seq": i} for i, e in enumerate(ordered, 1)]
    finally:
        lock.release()


def _index(marker):
    path = internal(home(), "learning") / "reviewed" / marker["kind"] / (marker["name"] + ".json")
    if path.resolve() != path:
        raise ValueError("Invalid learning index")
    return path


def reviewed(marker):
    """Remember exact feedback IDs independently of the issuing chat's history."""
    path = _index(marker)
    if path.is_file():
        record = json.loads(path.read_text())
        if record["generation"] == marker.get("generation"):
            return set(record["events"])
    return set()


def complete(requests, checked):
    # Store neither excerpts nor other chat identifiers in the reviewing chat.
    journals = checked.pop("journals", {})
    checked.pop("watch", None)
    ids = checked.pop("visible", ())
    if journals and "generation" in checked:
        try:
            completed = reviewed(checked).union(ids)
            _replace_text(
                _index(checked),
                json.dumps(dict(generation=checked["generation"], events=sorted(completed))),
            )
        except (OSError, ValueError):
            # A component may already be committed. Preserve its result and undo ID.
            requests.event(
                "learning_warning",
                "Could not save review progress. Feedback may be reviewed again.",
            )
            return
    requests.event("tuning_checked", checked)


def current(row, head):
    return row.get("time", float("inf")) >= head.get("since", 0)


def names(text, name):
    pattern = re.escape(name).replace(r"\-", "[- ]")
    return re.search(rf"(?<![\w-]){pattern}(?![\w-])", text, re.I)


def generations(kind, data, catalog):
    """Attach the exact observed generation, even when the same bytes recur later."""
    stamps = {}
    for use in data if kind == "rules_used" else [data]:
        component = (
            "generated" if kind == "tool_used" and use.get("source") == "generated" else USES[kind]
        )
        head = catalog.lineage.get((component, use["name"]))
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
            key = (
                ("generated" if kind == "tools" and use.get("source") == "generated" else kind),
                use["name"],
            )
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


def journals_for(row):
    return {row.get("journal"), *row.get("branches", ())}


def relevant(evidence, key, uses, head, last, automatic, body, include=None):
    """Preserve use → feedback ordering. Cross-chat feedback must identify its target."""
    kind, name = key
    from reflexio_agent.context.related import terms

    ids = set(uses)
    receipts = []
    seen = set()

    subject = terms(body[:6000]) if kind == "memory" else set()
    feedback = []
    for row in evidence:
        if row["id"] in ids:
            receipts.append(row)
            seen.update(journals_for(row))
            continue
        if row["kind"] != "user" or row.get("seq", 1) <= last or not current(row, head):
            continue
        text = row["data"]
        named = names(text, name)
        if WITHDRAWAL.search(text):
            # Bind a withdrawal to its own clause. Another clause can correct
            # a different target, even when the two share the same journal.
            clauses = re.split(
                r"[.!?。！？,，;；\n]+|\b(?:but|instead|and (?=fix|update|change))\b",
                text,
                flags=re.I,
            )
            for clause in clauses:
                match = WITHDRAWAL.search(clause)
                if not match:
                    continue
                if names(clause, name):
                    qualifier = re.search(
                        r"\b(skill|tool|workflow|subagent|memory)\s+", clause, re.I
                    )
                    public_kind = "tool" if kind == "generated" else kind.rstrip("s")
                    if not qualifier or public_kind == qualifier[1].lower():
                        feedback.clear()
                elif re.match(
                    r"(?:$|(?:it|this|that|them|these|those)\b)",
                    clause[match.end() :].strip(),
                    re.I,
                ):
                    feedback = [
                        e for e in feedback if journals_for(e).isdisjoint(journals_for(row))
                    ]
            if not any(names(c, name) and not WITHDRAWAL.search(c) for c in clauses):
                continue
        same = not seen.isdisjoint(journals_for(row))
        if not receipts and kind != "memory":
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
        if (
            row.get("journal")
            and not row.get("local")
            and not named
            and same
            and not FEEDBACK.search(text)
        ):
            continue
        if automatic and not named and not FEEDBACK.search(text):
            continue
        feedback.append(row)
    # Keep the latest copy of repeated feedback and a bounded set of matching uses.
    unique = {e["data"]: e for e in feedback}
    feedback, prior = [], []
    for row in unique.values():
        (feedback if include is None or include(row) else prior).append(row)
    if not feedback:
        return []
    # Preserve the latest correction, then explicit references, then generic feedback.
    latest = max(feedback, key=lambda row: row.get("seq", 1))

    def rank(row):
        return row is latest, bool(names(row["data"], name)), row.get("seq", 1)

    rows = nlargest(12, feedback, key=rank)
    earliest = min(r.get("seq", 1) for r in rows)
    earlier = [r for r in receipts if r.get("seq", 0) < latest.get("seq", 1)]
    rows.extend(earlier[-8:])
    selected = {r["id"] for r in rows}
    # A smaller previous review may already have seen a more recent correction.
    # Retain it as context so an older statement cannot silently undo it.
    later = [r for r in prior if r["seq"] > earliest]
    latest_review = max(
        later, key=lambda r: (bool(FEEDBACK.search(r["data"])), r["seq"]), default=None
    )
    return [
        {**r, "kind": "reviewed"} if r is latest_review else r
        for r in evidence
        if r["id"] in selected or r is latest_review
    ]


def product_failure(error):
    return (
        isinstance(error, str)
        and bool(error)
        and not re.search(
            "declin|denied|revok|cancel|permission|blocked|disabled|"
            "expired|approval|changed direction|outcome unknown|page changed|"
            "request budget|repeated click",
            error,
            re.I,
        )
    )


def engineering_hint(history, feedback):
    """Two independent, unresolved failures can justify a question, never a job."""
    if not FEEDBACK.search(feedback) or WITHDRAWAL.search(feedback):
        return ""
    failures = []
    runs = set()
    observed = set()
    for row in reversed(history[-160:]):
        if row["kind"] != "tool_result" or row["run"] in runs:
            continue
        data = row["data"]
        value = data.get("result")
        if data.get("tool") == "inspect_execution":
            continue
        operation = data.get("tool"), data.get("op")
        if (
            data.get("tool") in {"browser", "vault", "tasks"}
            and data.get("op") in {"inspect", "list", "read", "search"}
            and isinstance(value, dict)
            and not value.get("error")
        ):
            # Inspection cannot establish that a write succeeded. A successful
            # retry of the read itself, however, supersedes its earlier error.
            observed.add(operation)
            continue
        if operation in observed:
            return ""
        runs.add(row["run"])
        if data.get("tool") not in {"tasks", "vault", "run_tool", "workflow", "browser"}:
            return ""
        error = value.get("error") if isinstance(value, dict) else None
        if error is True and data.get("failure_id"):
            error = data["failure_id"]
        elif not product_failure(error):
            return ""
        failures.append((operation, error))
        if len(failures) == 2:
            if failures[0] == failures[1]:
                return (
                    f"\nTwo separate turns reported the same {data['tool']} error. "
                    "If relevant, distinguish a personal configuration or learned component issue "
                    "from a reproducible product defect. For a possible defect propose a minimal "
                    "reproduction and expected behavior. Ask before starting any engineering work. "
                    "Keep private evidence out of the proposal."
                )
            break
    return ""
