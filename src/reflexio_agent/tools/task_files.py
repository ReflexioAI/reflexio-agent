"""One iCalendar VTODO per file. Files never grant execution or session access."""

import os
from datetime import date, datetime, time
from typing import Any
from uuid import uuid4

import vobject

from reflexio_agent.configuration import home
from reflexio_agent.tools import personal_files, vault

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
RULES = {
    "daily": "FREQ=DAILY",
    "weekdays": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
    "weekends": "FREQ=WEEKLY;BYDAY=SA,SU",
    **{day: "FREQ=WEEKLY;BYDAY=" + day[:2].upper() for day in WEEKDAYS},
}


def read(content):
    text = content.decode("utf-8-sig")
    uid = personal_files.identity("tasks", text)
    calendar: Any = vobject.readOne(text)
    todo = calendar.vtodo
    due = todo.getChildValue("due")
    clock = ""
    if isinstance(due, datetime):
        due = due.astimezone() if due.tzinfo else due
        clock = due.strftime("%H:%M")
        due = due.date()
    created = todo.getChildValue("created") or todo.getChildValue("dtstamp")
    rule = todo.getChildValue("rrule")
    repeat = next((name for name, value in RULES.items() if value == rule), "")
    status = todo.getChildValue("status", "")
    if not isinstance(uid, str) or len(uid) > 500 or not uid.isprintable():
        raise ValueError("Invalid UID.")
    item = {
        "id": uid,
        "revision": vault.revision(content),
        "title": todo.getChildValue("summary") or uid,
        "location": todo.getChildValue("location", ""),
        "content": todo.getChildValue("description", ""),
        "done": status in ("COMPLETED", "CANCELLED")
        or (not status and "completed" in todo.contents),
        "in_progress": status == "IN-PROCESS",
        "created_at": created.timestamp() if created else 0,
        "created": created.astimezone().date().isoformat() if created else "",
        "due": due.isoformat() if due else "",
        "time": clock,
        "priority": int(todo.getChildValue("priority", 0)),
        "flagged": todo.getChildValue("x-reflexio-flagged") == "TRUE",
        "tags": [tag for line in todo.contents.get("categories", []) for tag in line.value],
        "repeat": repeat,
    }
    return item, calendar


def scan(check=None):
    records = {}
    duplicates = set()
    skipped = 0
    with vault.directory(home(), ("tasks",), create=True) as fd:
        for name in sorted(os.listdir(fd)):
            if name.startswith(".") or not name.lower().endswith(".ics"):
                continue
            if check:
                check()
            try:
                vault.note_parts(name)
                raw, _ = vault.read_note(fd, name)
                item, calendar = read(raw)
            except Exception:
                # A partial sync or an unrelated calendar must not hide the other tasks.
                skipped += 1
                continue
            uid = item["id"]
            if uid in records:
                duplicates.add(uid)
                skipped += 1
            records[uid] = (item, calendar, name)
    for uid in duplicates:
        del records[uid]
    return records, skipped + len(duplicates)


def download(uid):
    records, _ = scan()
    if uid not in records:
        raise ValueError("Refresh Tasks.")
    item, _, name = records[uid]
    with vault.directory(home(), ("tasks",)) as fd:
        raw, _ = vault.read_note(fd, name)
    if vault.revision(raw) != item["revision"]:
        raise ValueError("Refresh Tasks.")
    return {"name": name, "text": raw.decode()}


def save(record, op, data):
    now = datetime.now(vobject.icalendar.utc)
    if record:
        item, calendar, name = record
        uid = item["id"]
        request = {"op": "delete" if op == "delete" else "update", "revision": item["revision"]}
    else:
        uid = str(uuid4())
        name = uid + ".ics"
        calendar = vobject.iCalendar()
        todo = calendar.add("vtodo")
        todo.add("uid").value = uid
        todo.add("created").value = now
        todo.add("status").value = "NEEDS-ACTION"
        request = {"op": "create"}
    request["path"] = "tasks/" + name
    if op != "delete":
        update(calendar.vtodo, op, data, now)
        try:
            request["content"] = calendar.serialize()
        except Exception as error:
            raise ValueError("Cannot update this calendar file.") from error
        if personal_files.identity("tasks", request["content"]) != uid:
            raise ValueError("Keep the same task UID.")
    result = vault.operate(home(), request, extension=".ics")
    return uid, result.get("revision")


def update(todo, op, data, now):
    def put(key, value):
        todo.contents.pop(key, None)
        if value:
            todo.add(key).value = value

    put("sequence", str(int(todo.getChildValue("sequence", "0")) + 1))
    put("dtstamp", now)
    put("last-modified", now)
    for field, key in (
        ("location", "location"),
        ("title", "summary"),
        ("content", "description"),
        ("tags", "categories"),
    ):
        if field in data:
            put(key, data[field])
    if "in_progress" in data:
        put("status", "IN-PROCESS" if data["in_progress"] else "NEEDS-ACTION")
    if "priority" in data:
        put("priority", str(data["priority"]))
    if "flagged" in data:
        put("x-reflexio-flagged", "TRUE" if data["flagged"] else "")
    if "repeat" in data:
        put("rrule", RULES.get(data["repeat"]))
    if "due" in data:
        due = date.fromisoformat(data["due"]) if data["due"] else None
        clock = data.get("time")
        if due and clock:
            due = datetime.combine(due, time.fromisoformat(clock))
        if due and "duration" in todo.contents:
            raise ValueError("Edit tasks with a duration in your calendar app.")
        put("due", due)
    if op in ("complete", "reopen"):
        put("status", "COMPLETED" if op == "complete" else "NEEDS-ACTION")
        put("completed", now if op == "complete" else None)
        put("percent-complete", "100" if op == "complete" else "0")
