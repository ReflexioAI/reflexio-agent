"""A single user-selected Apple Reminders list, shared with the Mac app."""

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
        const items = list.reminders().map(item => {
            const due = item.dueDate();
            return {id: item.id(), title: item.name(), done: item.completed(),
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


def _request(**data):
    result = command(
        ["/usr/bin/osascript", "-l", "JavaScript", "-", json.dumps(data)],
        stdin=_SCRIPT,
        timeout=30,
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


def execute(list_id, args):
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
        return _request(op=op, list=list_id, **data)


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
