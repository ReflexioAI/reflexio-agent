"""Host-only task relationships, occurrence history and delegation decisions."""

from datetime import date, datetime, timedelta

NUMBERS = {
    "actual": 1440,
    "minutes": 1440,
    "weekly": 7,
    "minimum": 1440,
    "review_days": 365,
    "target": 10**9,
    "progress": 10**9,
    "interval": 525600,
}
TEXT = {
    "parent": 500,
    "after": 500,
    "condition": 1000,
    "unit": 40,
    "source": 500,
    "note": 500,
    "context": 2000,
    "planned": 16,
    "flex_from": 5,
    "flex_to": 5,
    "preferred": 5,
    "reminder": 5,
    "until": 10,
    "review_on": 10,
}
PRIVATE = (
    set(NUMBERS)
    | set(TEXT)
    | {
        "history",
        "paused",
        "reply",
        "report",
        "review",
        "pause_requested",
        "retry_at",
        "retries",
        "matched",
        "source_id",
        "block",
        "undo_slot",
        "timer",
        "spent",
        "locked",
    }
)


def fields(args):
    result = {}
    for key, maximum in NUMBERS.items():
        if key in args:
            value = args[key]
            if type(value) is not int or not 0 <= value <= maximum:
                raise ValueError(key)
            if key == "actual" and not value:
                raise ValueError(key)
            result[key] = value
    for key, limit in TEXT.items():
        if key in args:
            value = args[key]
            if not isinstance(value, str) or len(value) > limit:
                raise ValueError(key)
            if value and key in ("until", "review_on"):
                value = date.fromisoformat(value).isoformat()
            if value and key in ("flex_from", "flex_to", "preferred", "reminder"):
                value = datetime.strptime(value, "%H:%M").strftime("%H:%M")
            if value and key == "planned":
                value = datetime.strptime(value, "%Y-%m-%dT%H:%M").isoformat(timespec="minutes")
            result[key] = value.strip()
    for key in ("review", "paused", "locked"):
        if key in args:
            if type(args[key]) is not bool:
                raise ValueError(key)
            result[key] = args[key]
    return result


def validate(identity, saved, changes, records, store):
    meta = saved | changes
    if meta.get("flex_from") and meta.get("flex_to") and meta["flex_from"] >= meta["flex_to"]:
        raise ValueError("Invalid window")
    if meta.get("locked") and not meta.get("planned"):
        raise ValueError("Choose a planned time to lock.")
    for key in ("parent", "after"):
        if key not in changes or not changes[key]:
            continue
        other = changes[key]
        seen = {identity}
        while other:
            if other in seen or other not in records:
                raise ValueError("Invalid task relationship.")
            seen.add(other)
            other = store.get(other, {}).get(key)
    if meta.get("condition") or meta.get("interval"):
        if (
            not meta.get("condition")
            or meta.get("interval", 0) < 15
            or meta.get("owner") != "reflexio"
        ):
            raise ValueError("Delegate the monitor and choose an interval of at least 15 minutes.")


def log(meta, event, detail="", run=""):
    at = datetime.now().isoformat(timespec="minutes")
    return [*meta.get("history", [])[-99:], dict(at=at, event=event, detail=detail[:3000], run=run)]


def advance(saved, changes, current, skip, next_date):
    meta = saved | changes
    history = log(meta, "Skipped" if skip else "Completed", current["due"])
    if current.get("repeat") and current.get("due") and not saved.get("paused"):
        day = date.fromisoformat(current["due"])
        # Avoid spending unbounded time on long-stale imports.
        day = max(day, date.today() - timedelta(days=100))
        if saved.get("until", "") > day.isoformat():
            day = date.fromisoformat(saved["until"]) - timedelta(days=1)
        while day < date.today() - timedelta(days=1):
            missed = next_date(current["repeat"], day + timedelta(days=1))
            if missed >= date.today().isoformat():
                break
            history = log({"history": history}, "Missed", missed)
            day = date.fromisoformat(missed)
    changes.update(
        history=history,
        planned="",
        reply="",
        locked=False,
        block=0,
        timer="",
        spent=0,
        undo_slot=None,
    )


def decision(action, data, saved, changes):
    state = saved.get("state")
    if (
        saved.get("owner") != "reflexio"
        or data.get("run") != saved.get("run")
        or state
        not in ("Needs input", "Needs approval", "Ready for review", "Blocked", "Paused", "Queued")
    ):
        raise ValueError("Refresh Tasks.")
    answer = data.get("answer", "").strip()
    if action == "accept":
        if state != "Ready for review":
            raise ValueError("Review the result first.")
        changes["history"] = log(saved, "Accepted", run=saved["run"])
        return "complete"
    if action == "approve":
        if state != "Needs approval" or not saved.get("report"):
            raise ValueError("Review the request first.")
        answer = "I approve only the specific step requested above. Keep all existing permissions."
    elif not answer or len(answer) > 3000:
        raise ValueError("Provide a response.")
    changes.update(
        reply=answer,
        state="Queued",
        start="",
        paused=False,
        until="",
        history=log(
            saved, "Approved" if action == "approve" else "Responded", answer, saved["run"]
        ),
    )
    return "edit"


def outcome(message, ok, item):
    body, _, marker = message.strip().rpartition("\n")
    if not ok or not body.strip() or (len(body) > 8000 and marker == "TASK_APPROVAL"):
        return "Blocked", message
    if marker == "TASK_INPUT":
        return "Needs input", body
    if marker == "TASK_APPROVAL":
        return "Needs approval", body
    if item.get("condition"):
        if marker == "TASK_WAIT":
            return "Monitoring", body
        if marker != "TASK_MATCH":
            return "Blocked", message
    elif marker != "TASK_COMPLETED":
        return "Blocked", message
    return ("Ready for review" if item.get("review") else "Completed"), body


def elapsed(saved):
    seconds = datetime.now().timestamp() - datetime.fromisoformat(saved["timer"]).timestamp()
    return min(1440, saved.get("spent", 0) + max(1, round(seconds / 60)))
