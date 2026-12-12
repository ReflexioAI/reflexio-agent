"""A single Apple Reminders list, shared with the Mac app."""

import hashlib
import json
from datetime import date, time, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from filelock import FileLock

from reflexio_agent.configuration import home, read_config
from reflexio_agent.configuration.setup import write_config
from reflexio_agent.tools.shell import command

DEFAULT = "reflexio"

# All input is JSON data, passed separately from the fixed automation script.
_SCRIPT = """
function run(argv) {
    const args = JSON.parse(argv[0]);
    const app = Application("Reminders");
    if (args.op === "lists") {
        return JSON.stringify(app.accounts().flatMap(account =>
            account.lists().map(list => ({
                id: list.id(), name: list.name(), account: account.name()
            }))));
    }
    if (args.op === "authorize") return JSON.stringify(app.lists.length);
    if (args.op === "exists") return JSON.stringify(app.lists.id().includes(args.list));
    if (args.op === "initialize") {
        const created = app.List({name: "Reflexio"});
        app.lists.push(created);
        return JSON.stringify(created.id());
    }
    const list = app.lists.byId(args.list);
    if (list.id() !== args.list) throw Error("Missing list");
    if (args.op === "show") {
        app.show(list);
        app.activate();
        return "{}";
    }
    function schedule(due) {
        const stamp = due && new Date(due - due.getTimezoneOffset() * 60000).toISOString();
        const clock = stamp && stamp.slice(11, 16);
        return {due: stamp ? stamp.slice(0, 10) : null,
            time: clock && clock !== "00:00" ? clock : ""};
    }
    if (args.op === "list") {
        const rows = list.reminders;
        const ids = rows.id(), titles = rows.name();
        const dates = rows.dueDate(), done = rows.completed();
        const notes = rows.body(), created = rows.creationDate();
        if ([titles, dates, done, notes, created].some(values => values.length !== ids.length) ||
            JSON.stringify(ids) !== JSON.stringify(rows.id())) throw Error("List changed");
        const offset = args.offset || 0;
        if (offset && ids[offset - 1] !== args.previous) throw Error("List changed");
        const items = [];
        let size = 0;
        for (let i = offset; i < ids.length && size < 300000; i++) {
            const item = Object.assign(schedule(dates[i]), {id: ids[i], title: titles[i],
                done: done[i], content: notes[i] || "", created: schedule(created[i]).due});
            items.push(item);
            size += JSON.stringify(item).length;
        }
        return JSON.stringify({name: list.name(), items, more: offset + items.length < ids.length});
    }
    const fields = {};
    if (args.title) fields.name = args.title;
    if (args.content !== undefined) fields.body = args.content;
    if (args.due) {
        const when = new Date(args.due + "T" + (args.time || "12:00") + ":00");
        fields[args.time ? "dueDate" : "alldayDueDate"] = when;
    }
    if (args.op === "create") {
        const reminder = app.Reminder(fields);
        list.reminders.push(reminder);
        return JSON.stringify({created: reminder.id()});
    }
    const reminder = list.reminders.byId(args.id);
    if (reminder.container().id() !== args.list || reminder.id() !== args.id)
        throw Error("Reminder moved");
    if (args.op === "inspect")
        return JSON.stringify(Object.assign(schedule(reminder.dueDate()),
            {done: reminder.completed()}));
    if (args.op === "delete") app.delete(reminder);
    else if (args.op === "complete" || args.op === "reopen")
        reminder.completed = args.op === "complete";
    else if (Object.keys(fields).length) reminder.properties = fields;
    return JSON.stringify({action: args.op, id: args.id});
}
"""


def _native(check=None, **data):
    result = command(
        ["/usr/bin/osascript", "-l", "JavaScript", "-", json.dumps(data)],
        stdin=_SCRIPT,
        timeout=30,
        check=check,
        limit=2 << 20,
    )
    if result["returncode"]:
        raise ValueError("Check Apple Reminders access and refresh before retrying.")
    return json.loads(result["output"])


def _request(check=None, **data):
    result = _native(check, **data)
    if data["op"] == "list":
        items = result["items"]
        while result.pop("more", False):
            page = _native(check, **data, offset=len(items), previous=items[-1]["id"])
            items.extend(page["items"])
            result["more"] = page["more"]
    return result


def selected():
    return read_config().get("reminders_list", DEFAULT)


def configure(list_id):
    if (
        list_id
        and list_id != DEFAULT
        and not any(row["id"] == list_id for row in _request(op="lists"))
    ):
        raise ValueError("Choose an available list.")
    with FileLock(str(home() / "reminders.lock")):
        default_id = read_config().get("reminders_default")
        missing = list_id == DEFAULT and default_id and not _request(op="exists", list=default_id)
        with FileLock(str(home() / "config.lock")):
            config = read_config()
            if missing:
                config.pop("reminders_default", None)
            config["reminders_list"] = list_id or None
            write_config(config)


def _target(list_id, create=False, check=None):
    # Called under reminders.lock. Keep the logical selection stable across a multi-step turn.
    if not list_id or list_id != selected():
        raise ValueError("The Reminders list changed. Start a new turn.")
    if list_id != DEFAULT:
        return list_id
    identity = read_config().get("reminders_default")
    if not identity and create:
        if check:
            # Allow Stop during the macOS permission prompt. Once the native write
            # starts, save its ID before honoring cancellation of the task itself.
            _request(op="authorize", check=check)
            check()
        identity = _request(op="initialize")
        with FileLock(str(home() / "config.lock")):
            config = read_config()
            config["reminders_default"] = identity
            write_config(config)
    return identity


WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def occurrence(repeat, start):
    days = {"daily": range(7), "weekdays": range(5), "weekends": (5, 6)}
    if repeat in WEEKDAYS:
        allowed = (WEEKDAYS.index(repeat),)
    elif repeat in days:
        allowed = days[repeat]
    else:
        raise ValueError("Invalid repeat schedule.")
    while start.weekday() not in allowed:
        if start == date.max:
            raise ValueError("No next occurrence.")
        start += timedelta(days=1)
    return start.isoformat()


def details(args):
    extra = {}
    if "tags" in args:
        tags = args["tags"]
        if (
            not isinstance(tags, list)
            or len(tags) > 50
            or not all(isinstance(tag, str) and tag.strip() and len(tag) <= 80 for tag in tags)
        ):
            raise ValueError("Invalid tags.")
        extra["tags"] = list(dict.fromkeys(tag.strip() for tag in tags))
    if "subtasks" in args:
        tasks = args["subtasks"]
        if (
            not isinstance(tasks, list)
            or len(tasks) > 100
            or not all(
                isinstance(t, dict)
                and isinstance(t.get("title"), str)
                and t["title"].strip()
                and len(t["title"]) <= 500
                and isinstance(t.get("done", False), bool)
                for t in tasks
            )
        ):
            raise ValueError("Invalid subtasks.")
        extra["subtasks"] = [
            {"title": t["title"].strip(), "done": t.get("done", False)} for t in tasks
        ]
    if "repeat" in args:
        extra["repeat"] = args["repeat"]
        if not isinstance(extra["repeat"], str):
            raise ValueError("Invalid repeat schedule.")
        if extra["repeat"]:
            occurrence(extra["repeat"], date.today())
    return extra


def execute(list_id, args, check=None, session=None):
    op = args["op"]
    if op not in {"list", "create", "edit", "rename", "schedule", "complete", "reopen", "delete"}:
        raise ValueError("Unknown task action.")
    data = {}
    extra = details(args) if op in {"create", "edit", "schedule"} else {}
    if op in {"create", "rename"} or (op == "edit" and "title" in args):
        title = args.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise ValueError("Provide a title of 1–500 characters.")
        data["title"] = title.strip()
    if op in {"create", "edit"} and "content" in args:
        content = args["content"]
        if not isinstance(content, str) or len(content) > 8000:
            raise ValueError("Invalid task description.")
        data["content"] = content
    if op in {"create", "edit", "schedule"}:
        if args.get("due"):
            data["due"] = date.fromisoformat(args["due"]).isoformat()
        if extra.get("repeat") and op != "edit":
            start = date.fromisoformat(data["due"]) if "due" in data else date.today()
            data["due"] = occurrence(extra["repeat"], start)
        if args.get("time"):
            clock = args["time"]
            if (
                not isinstance(clock, str)
                or len(clock) != 5
                or clock[2] != ":"
                or (op != "edit" and not data.get("due"))
            ):
                raise ValueError("Provide a date and HH:MM time.")
            data["time"] = time.fromisoformat(clock).strftime("%H:%M")
        elif "time" in args:
            data["time"] = ""
        if op == "schedule" and "due" not in data:
            raise ValueError("Provide a due date.")
    if op not in {"list", "create"}:
        identity = args.get("id")
        if not isinstance(identity, str) or not identity or len(identity) > 500:
            raise ValueError("Provide the reminder ID from list.")
        data["id"] = identity
    if op == "complete" and args.get("expected"):
        data["expected"] = args["expected"]
    if op == "create" and session:
        extra["session"] = session
    with FileLock(str(home() / "reminders.lock")):
        if check:
            check()
        target = _target(list_id, create=op == "create", check=check)
        if not target:
            if op != "list":
                raise ValueError("No reminders yet.")
            result = {"name": "Reflexio", "items": []}
        else:
            if check:
                check()
            result = _apply(target, op, data, extra, check)
    if op == "list" and check:
        items = sorted(result["items"], key=lambda item: item["done"])
        revision = hashlib.sha256(json.dumps(items).encode()).hexdigest()[:16]
        offset = 0
        if cursor := args.get("cursor"):
            version, _, position = str(cursor).partition(":")
            if version != revision or not position.isdecimal():
                raise ValueError("The list changed. Read it again from the first page.")
            offset = int(position)
        page = []
        length = 0
        for item in items[offset : offset + 25]:
            length += len(json.dumps(item, ensure_ascii=False))
            if length > 12000 and page:
                break
            page.append(item)
        end = offset + len(page)
        return {"items": page, "next_cursor": f"{revision}:{end}" if end < len(items) else None}
    return result


def _apply(target, op, data, extra, check):
    # The native scripting interface has no fields for recurrence, tags or session links.
    path = home() / "task-details.json"
    store = json.loads(path.read_text()) if path.exists() else {}
    records = store.setdefault(target, {})
    identity = data.get("id")
    saved = records.get(identity, {})
    advance = op == "complete" and saved.get("repeat")
    reschedule = op == "edit" and ("due" in data or "time" in data or extra.get("repeat"))
    if advance or reschedule:
        item = _request(op="inspect", list=target, id=identity, check=check)
        data.setdefault("time", item.get("time") or saved.get("time", ""))
        if reschedule:
            due = data.get("due") or item.get("due")
            if extra.get("repeat"):
                start = date.fromisoformat(due) if due else date.today()
                due = occurrence(extra["repeat"], start)
            if not due:
                raise ValueError("Provide a due date.")
            data["due"] = due
        else:
            if item["done"]:
                raise ValueError("Refresh Tasks.")
            due = date.fromisoformat(item["due"]) if item.get("due") else date.today()
            if data.get("expected") and data["expected"] != item.get("due"):
                raise ValueError("Refresh Tasks.")
            if due == date.max:
                raise ValueError("No next occurrence.")
            data["due"] = occurrence(saved["repeat"], max(date.today(), due) + timedelta(days=1))
            extra["subtasks"] = [dict(task, done=False) for task in saved.get("subtasks", [])]
            op = "schedule"
    data.pop("expected", None)
    if "due" in data:
        extra["time"] = "00:00" if data.get("time") == "00:00" else ""
    if check and op != "list":
        check()
    result = _request(check=check if op == "list" else None, op=op, list=target, **data)
    if op == "list":
        for item in result["items"]:
            meta = records.get(item.get("id"), {})
            item.update({key: value for key, value in meta.items() if key != "time"})
            if not item.get("time") and item.get("due") and meta.get("time"):
                item["time"] = meta["time"]
            if source := item.get("session"):
                folder = home() / "sessions" / source
                if check or not folder.is_dir() or (folder / "deleted").exists():
                    item.pop("session")
        return result
    if op == "delete":
        records.pop(identity, None)
    elif extra:
        identity = result["created"] if op == "create" else identity
        records[identity] = {**saved, **extra}
    else:
        return result
    with NamedTemporaryFile("w", dir=home(), delete=False) as temp:
        json.dump(store, temp)
    Path(temp.name).replace(path)
    return result


def sidebar(action, list_id="", title="", item_id="", fields=None):
    if action == "lists":
        return {"lists": _request(op="lists")}
    if action == "connect":
        configure(list_id)
    elif action == "show":
        with FileLock(str(home() / "reminders.lock")):
            return _request(op="show", list=_target(list_id, create=True))
    elif action in {"create", "edit", "complete", "reopen"}:
        args = {**(fields or {}), "op": action, "id": item_id}
        if title or action == "create":
            args["title"] = title
        return execute(list_id, args)
    elif action != "read":
        raise ValueError("Unknown list action.")
    current = selected()
    if not current:
        return {}
    return {
        **execute(current, {"op": "list"}),
        "today": date.today().isoformat(),
        "list_id": current,
    }
