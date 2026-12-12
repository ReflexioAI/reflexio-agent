"""A single user-selected Apple Reminders list, shared with the Mac app."""

import hashlib
import json
from datetime import date

from filelock import FileLock

from reflexio_agent.configuration import home, read_config
from reflexio_agent.configuration.setup import write_config
from reflexio_agent.tools.shell import command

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
    const list = app.lists.byId(args.list);
    if (list.id() !== args.list) throw Error("Missing list");
    if (args.op === "list") {
        const rows = list.reminders;
        const ids = rows.id(), titles = rows.name();
        const dates = rows.dueDate(), done = rows.completed();
        if ([titles, dates, done].some(values => values.length !== ids.length) ||
            JSON.stringify(ids) !== JSON.stringify(rows.id())) throw Error("List changed");
        const items = ids.map((id, i) => {
            const due = dates[i];
            return {id, title: titles[i], done: done[i],
                due: due ? new Date(due - due.getTimezoneOffset() * 60000)
                    .toISOString().slice(0, 10) : null};
        });
        return JSON.stringify({name: list.name(), items});
    }
    if (args.op === "create") {
        const fields = {name: args.title};
        if (args.due) fields.alldayDueDate = new Date(args.due + "T12:00:00");
        const reminder = app.Reminder(fields);
        list.reminders.push(reminder);
        return JSON.stringify({created: reminder.id()});
    }
    const reminder = list.reminders.byId(args.id);
    if (reminder.container().id() !== args.list || reminder.id() !== args.id)
        throw Error("Reminder moved");
    if (args.op === "delete") app.delete(reminder);
    else if (args.op === "rename") reminder.name = args.title;
    else if (args.op === "schedule") reminder.alldayDueDate = new Date(args.due + "T12:00:00");
    else reminder.completed = args.op === "complete";
    return JSON.stringify({action: args.op, id: args.id});
}
"""


def _request(check=None, **data):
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


def selected():
    return read_config().get("reminders_list")


def configure(list_id):
    if list_id and not any(row["id"] == list_id for row in _request(op="lists")):
        raise ValueError("Choose an available list.")
    with FileLock(str(home() / "reminders.lock")), FileLock(str(home() / "config.lock")):
        config = read_config()
        if list_id:
            config["reminders_list"] = list_id
        else:
            config.pop("reminders_list", None)
        write_config(config)


def execute(list_id, args, check=None):
    op = args["op"]
    if op not in {"list", "create", "rename", "schedule", "complete", "reopen", "delete"}:
        raise ValueError("Unknown to-do action.")
    data = {}
    if op in {"create", "rename"}:
        title = args.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise ValueError("Provide a title of 1–500 characters.")
        data["title"] = title.strip()
    if op == "schedule" or (op == "create" and "due" in args):
        data["due"] = date.fromisoformat(args["due"]).isoformat()
    if op not in {"list", "create"}:
        identity = args.get("id")
        if not isinstance(identity, str) or not identity or len(identity) > 500:
            raise ValueError("Provide the reminder ID from list.")
        data["id"] = identity
    with FileLock(str(home() / "reminders.lock")):
        if not list_id or list_id != selected():
            raise ValueError("The Reminders list changed. Start a new turn.")
        if check:
            check()
        result = _request(check=check, op=op, list=list_id, **data)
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
            length += len(item["title"])
            if length > 12000 and page:
                break
            page.append(item)
        end = offset + len(page)
        return {"items": page, "next_cursor": f"{revision}:{end}" if end < len(items) else None}
    return result


def sidebar(action, list_id=""):
    if action == "lists":
        return {"lists": _request(op="lists")}
    if action == "connect":
        configure(list_id)
    elif action != "read":
        raise ValueError("Unknown list action.")
    current = selected()
    if not current:
        return {}
    return {**execute(current, {"op": "list"}), "today": date.today().isoformat()}
