"""Host-only account management and a bounded, read-only cache for the planner."""

import hashlib
import json
import logging
import time
from datetime import datetime, timedelta
from uuid import uuid4

from filelock import FileLock

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.secrets import credential
from reflexio_agent.tools import calendar_api as api
from reflexio_agent.tools import calendar_auth as auth
from reflexio_agent.tools import task_calendar, tasks


def path():
    return internal(home(), "calendar-accounts.json")


def accounts():
    file = path()
    return json.loads(file.read_text()) if file.exists() else {}


def connect(args, *, pending=None, check=None):
    provider = args["provider"]
    mode = args["mode"]
    if mode not in auth.MODES or provider not in ("google", "gog", "outlook"):
        raise ValueError
    key = uuid4().hex
    result = {}
    if provider == "gog":
        login = args["login"]
        if login not in api.local_accounts():
            raise ValueError
        client = api.Client(provider, login)
    else:
        result = (
            auth.authorize(provider, mode, check=check) if check else auth.authorize(provider, mode)
        )
        client = api.Client(provider, result["access_token"])
        login = ""
    calendars = client.calendars()
    primary = next(name for name, c in calendars.items() if c["primary"])
    label = login or calendars[primary]["owner"] or calendars[primary]["name"]
    account: dict = dict(
        key=key, provider=provider, label=label, primary=primary, mode=mode, calendars=calendars
    )
    if pending is not None:
        pending.update(result)
    elif not login:
        credential("set", "calendar-" + key, result["refresh_token"])
    return account, client


def transport(a):
    return api.Client(a["provider"], a["label"] if a["provider"] == "gog" else auth.refresh(a))


def sync(a, client=None):
    try:
        api.update(client or transport(a), a)
        a.update(updated=int(time.time()), error=False)
    except Exception as exc:
        logging.getLogger(__name__).warning("Calendar sync failed (%s)", type(exc).__name__)
        a.update(error=True)


def handle(args):
    action = args["action"]
    if action == "list":
        return describe(accounts())
    previous = None
    connection = connect(args) if action == "connect" else None
    with FileLock(internal(home(), "calendar-sync.lock"), timeout=60):
        store = accounts()
        key = args.get("key")
        if connection:
            new, client = connection
            previous = next(
                (
                    a
                    for a in store.values()
                    if a["primary"] == new["primary"]
                    and (a["provider"] == "outlook") == (new["provider"] == "outlook")
                ),
                None,
            )
            if previous:
                for cid, c in new["calendars"].items():
                    c["selected"] = previous["calendars"].get(cid, {}).get("selected", False)
            sync(new, client)
            if previous:
                del store[previous["key"]]
            store[new["key"]] = new
        elif action == "poll":
            due = [a for a in store.values() if time.time() - a.get("updated", 0) >= 240]
            if not due:
                return {}
            for a in due:
                sync(a)
        else:
            account = store[key]
            if action == "disconnect":
                previous = store.pop(key)
            else:
                if action == "select":
                    selected = args["selected"]
                    if (
                        not isinstance(selected, list)
                        or not selected
                        or not set(selected) <= account["calendars"].keys()
                    ):
                        raise ValueError
                    for cid, c in account["calendars"].items():
                        c["selected"] = cid in selected
                        if not c["selected"]:
                            c.pop("events", None)
                            c.pop("cursor", None)
                elif action == "write":
                    write(account, args)
                elif action != "sync":
                    raise ValueError
                sync(account)
        tasks._save(path(), store)
        if action in ("disconnect", "connect") and previous and previous["provider"] != "gog":
            credential("delete", "calendar-" + previous["key"])
    if action in ("poll", "write"):
        return {}
    return describe(store)


def describe(store):
    rows = []
    for a in store.values():
        row = {k: a.get(k) for k in ("key", "label", "provider", "mode", "updated", "error")}
        row["calendars"] = [
            dict(id=cid, name=c["name"], selected=c["selected"], writable=c["writable"])
            for cid, c in a["calendars"].items()
        ]
        rows.append(row)
    return dict(
        accounts=rows,
        local=api.local_accounts(),
        providers=[p for p in ("google", "outlook") if auth.configured(p)],
    )


def watch(stop):
    while not stop.is_set():
        try:
            if path().exists():
                handle({"action": "poll"})
        except Exception as exc:
            logging.getLogger(__name__).warning("Calendar refresh failed (%s)", type(exc).__name__)
        stop.wait(60)


def needs_refresh(a, start, days):
    return (
        a.get("error")
        or time.time() - a.get("updated", 0) > 900
        or start < datetime.fromisoformat(a["window"][0]).date()
        or start + timedelta(days=days) > datetime.fromisoformat(a["window"][1]).date()
    )


def google_choices(logins, store):
    # Tasks owns calendar selection and busy-only restrictions for linked accounts.
    if not logins:
        return []
    linked = {
        value.casefold()
        for a in store.values()
        if a["provider"] in ("google", "gog")
        for value in (a["primary"], a["label"], *a["calendars"])
    }
    return [name for name in logins if name.casefold() not in linked]


def primary_events(login, start, check):
    """Read only the selected primary calendar, without enrolling it in Tasks sync."""
    if login not in google_choices(api.local_accounts(strict=True), accounts()):
        raise ValueError("Google Calendar access changed.")
    window = [
        datetime.combine(start + timedelta(days=day), datetime.min.time()).astimezone().isoformat()
        for day in (0, 2)
    ]
    check()
    rows, _ = api.Client("gog", login).changes("primary", window[0], window[1], "")
    check()
    if not google_choices([login], accounts()):
        raise ValueError("Google Calendar selection changed.")
    return [
        dict(segment, occurrence=event["id"])
        for row in rows
        if (event := api.normalize(row, "read"))
        for segment in event_segments(event, start, 2)
    ]


def event_segments(event, start, days, **details):
    left, right = (datetime.fromisoformat(event[k]) for k in ("start", "end"))
    if left.tzinfo:
        left, right = task_calendar._bounds(left, right - left)
    if details:
        details.update(
            eventStart=left.isoformat(timespec="minutes"),
            eventEnd=right.isoformat(timespec="minutes"),
        )
    return task_calendar.segments(
        left, right, start, days, event["all_day"], title=event["title"], **details
    )


def availability(start, days, tolerant):
    result = []
    for a in accounts().values():
        if needs_refresh(a, start, days):
            if tolerant:
                continue
            raise ValueError("Refresh connected calendars.")
        for cid, c in a["calendars"].items():
            if not c["selected"]:
                continue
            for event in c.get("events", {}).values():
                details = {}
                if c["writable"] and event["etag"]:
                    details.update(
                        reference=reference(a, cid, event),
                        target=target_id(a, cid),
                    )
                result.extend(event_segments(event, start, days, **details))
    return sorted(result, key=lambda e: (e["day"], e["start"], e["end"], e["title"]))


def target_id(a, cid):
    return hashlib.sha256(json.dumps([a["key"], cid]).encode()).hexdigest()


def targets():
    return [
        dict(
            key=a["key"],
            calendar=cid,
            target=target_id(a, cid),
            label=a["label"] if a["label"] == c["name"] else a["label"] + " · " + c["name"],
        )
        for a in accounts().values()
        if a["mode"] == "manage" and not a.get("error") and time.time() - a["updated"] <= 900
        for cid, c in a["calendars"].items()
        if c["selected"] and c["writable"]
    ]


def reference(a, cid, event):
    return hashlib.sha256(
        json.dumps([a["key"], cid, event["id"], event["etag"]]).encode()
    ).hexdigest()


def write(a, args):
    c = a["calendars"][args["calendar"]]
    if (
        a["mode"] != "manage"
        or not c["selected"]
        or not c["writable"]
        or args.get("confirmed") is not True
        or a.get("error")
        or time.time() - a["updated"] > 900
    ):
        raise ValueError
    operation = args["operation"]
    old = {}
    if operation != "create":
        old = next(
            e
            for e in c["events"].values()
            if e["etag"] and reference(a, args["calendar"], e) == args["reference"]
        )
    data = {}
    if operation != "cancel":
        title = args["title"].strip()
        left, right = [datetime.strptime(args[k], "%Y-%m-%dT%H:%M") for k in ("start", "end")]
        if (
            operation not in ("create", "edit")
            or not 1 <= len(title) <= 200
            or right <= left
            or left.astimezone() < datetime.fromisoformat(a["window"][0])
            or right.astimezone() > datetime.fromisoformat(a["window"][1])
        ):
            raise ValueError
        data = dict(
            title=title, start=left.astimezone().isoformat(), end=right.astimezone().isoformat()
        )
    transport(a).write(args["calendar"], data, old)


def initial_sync(args, review):
    """Set up an additional account. Never replace a connected calendar from a chat card."""
    pending = {}
    new, client = connect(args, pending=pending, check=review.check)
    review.check()
    sync(new, client)
    if new["error"]:
        raise ValueError("Could not sync this calendar. Check sign-in and try again.")
    slot = "calendar-" + new["key"]
    with FileLock(internal(home(), "calendar-sync.lock"), timeout=60):
        store = accounts()
        if any(
            a["primary"] == new["primary"]
            and (a["provider"] == "outlook") == (new["provider"] == "outlook")
            for a in store.values()
        ):
            raise ValueError("Already connected. Manage this calendar in Tasks.")
        review.check()
        if pending:
            credential("set", slot, pending["refresh_token"])
        try:
            with review.commit():
                store[new["key"]] = new
                tasks._save(path(), store)
        except Exception:
            if pending:
                credential("delete", slot)
            raise
