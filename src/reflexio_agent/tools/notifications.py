"""Local Mac alerts. The desktop polls while running, including when minimized."""

import hashlib
import json
import re
from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import httpx
from filelock import FileLock

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.tools import tasks as task_store

DEFAULTS = dict(
    enabled=True,
    brief=True,
    checks=True,
    tasks=True,
    reminders=True,
    quiet=True,
    start="22:00",
    end="08:00",
    sound=True,
    previews=False,
    active=False,
)


@contextmanager
def store():
    path = internal(home(), "notifications.json")
    with FileLock(internal(home(), "notifications.lock")):
        original = path.read_text() if path.exists() else "{}"
        state = json.loads(original)
        state["prefs"] = DEFAULTS | state.get("prefs", {})
        if state["prefs"].pop("limit", None) is not None:
            # The old daily quota stored only IDs and a three-hour cooldown.
            state["checked"] = dict.fromkeys(state.get("checked", []))
            state["retry"] = ""
        for key in ("jobs", "recent", "pending"):
            state.setdefault(key, [])
        yield state
        result = json.dumps(state, ensure_ascii=False)
        if original != result:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(result)
            tmp.replace(path)


def update(prefs, changes):
    for key, value in changes.items():
        if key not in DEFAULTS or type(value) is not type(DEFAULTS[key]):
            raise ValueError("Unknown preference")
        if key in ("start", "end") and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(value)):
            raise ValueError("Invalid time")
        prefs[key] = value
    if prefs["start"] == prefs["end"]:
        raise ValueError("Choose different times")


def quiet(prefs, now):
    start, end, current = prefs["start"], prefs["end"], now.strftime("%H:%M")
    inside = start <= current < end if start < end else current >= start or current < end
    return prefs["quiet"] and inside


def record(state, kind, body, now, session="", interrupt=False):
    item = dict(
        kind=kind,
        body=body[:400],
        session=session,
        time=now.isoformat(timespec="minutes"),
        interrupt=interrupt,
    )
    state["recent"] = [item, *state["recent"][:29]]
    state["pending"] = [*state["pending"][-29:], item]


def delegated(session, title, status, report):
    # Chat attention alerts need a pending permission token. Task decisions
    # live in task state instead, so use the desktop's ordinary update kind.
    with store() as state:
        prefs = state["prefs"]
        if prefs["enabled"] and prefs["tasks"]:
            kind = "finished" if status == "Completed" else "notice"
            body = f"{title} · {status}\n{report}" if prefs["previews"] else ""
            record(state, kind, body, datetime.now(), session)


def phone_proposal(args, now: str):
    """A display-only proposal. The server cannot schedule an iPhone alert."""
    kind, at, title = args.get("op"), args.get("at"), args.get("message")
    if (
        kind not in ("alarm", "reminder")
        or not isinstance(title, str)
        or not 0 < len(title.strip()) <= 120
    ):
        raise ValueError("Choose alarm or reminder and a label of up to 120 characters.")
    if (
        not isinstance(at, str)
        or datetime.strptime(at, "%Y-%m-%dT%H:%M").isoformat(timespec="minutes") != at
        or at <= now
    ):
        raise ValueError("Choose a future iPhone time using YYYY-MM-DDTHH:MM.")
    return dict(
        type="iphone.alert",
        id=str(uuid4()),
        kind=kind,
        at=at,
        title=title.strip(),
        status="needs confirmation on iPhone",
    )


def execute(session, args):
    now = datetime.now()
    op = args["op"]
    with store() as state:
        jobs = state["jobs"]
        if op == "list":
            return {"jobs": [job for job in jobs if job["session"] == session]}
        if op == "cancel":
            job = next((j for j in jobs if j["session"] == session and j["id"] == args["id"]), None)
            if not job:
                raise ValueError("Unknown schedule in this conversation")
            jobs.remove(job)
            return {"cancelled": job["id"]}
        prefs = state["prefs"]
        if not prefs["enabled"] or not prefs["tasks" if op == "send" else "reminders"]:
            raise ValueError("Notifications disabled. Open /notifications in host chat.")
        if op == "watch":
            repo = args.get("repo", "")
            if not re.fullmatch(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}", repo) or repo.split(
                "/"
            )[1] in (".", ".."):
                raise ValueError("Provide a public GitHub owner/repository")
            fields = dict(repo=repo, enabled=False, next=now.isoformat(timespec="minutes"))
        else:
            text = args["message"]
            if not isinstance(text, str) or not text.strip() or len(text) > 300:
                raise ValueError("Provide a short message")
            if op == "send":
                record(state, "update", text, now, session)
                return {"queued": True}
            repeat = args.get("repeat", "once")
            if op != "schedule" or repeat not in ("once", "hourly", "daily", "weekly"):
                raise ValueError("Unknown notification operation or frequency")
            when = datetime.strptime(args["at"], "%Y-%m-%dT%H:%M")
            if when <= now:
                raise ValueError("Choose a future local time")
            fields = dict(
                message=text, repeat=repeat, next=when.isoformat(timespec="minutes"), enabled=True
            )
        if len(jobs) >= 50:
            raise ValueError("Remove an existing schedule first")
        job = dict(id=str(uuid4()), session=session, **fields)
        jobs.append(job)
        return job


def pulls(repo):
    response = httpx.get(
        f"https://api.github.com/repos/{repo}/pulls",
        params={"state": "open", "sort": "updated", "per_page": 30},
        timeout=6,
    )
    response.raise_for_status()
    return {str(p["number"]): p["updated_at"] for p in response.json()}


def refresh_watch(job, now):
    try:
        current = pulls(job["repo"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        current = None
    with store() as state:
        if (
            job not in state["jobs"]
            or not state["prefs"]["enabled"]
            or not state["prefs"]["reminders"]
        ):
            return
        live = state["jobs"][state["jobs"].index(job)]
        live["failed"] = current is None
        if current is not None:
            previous = job.get("seen", current)
            changed = [f"#{n}" for n, t in current.items() if previous.get(n) != t]
            if changed:
                record(
                    state, "watch", job["repo"] + " · " + ", ".join(changed), now, job["session"]
                )
            live["seen"] = current


def deadline(item):
    return item["due"] + "T" + (item.get("time") or "00:00")


def task_reminders(state, now, items):
    """Recheck live occurrences before delivery. Never queue a stale future copy."""
    today = now.date().isoformat()
    due = {
        item["id"]: (item["due"] + "T" + item["reminder"], item["title"])
        for item in items
        if item.get("reminder")
        and item.get("due") == today
        and not item.get("done")
        and not item.get("archived")
        and not item.get("paused")
        and item.get("until", "") <= today
    }
    delivered = state.get("task_reminders", {})
    titles = []
    for uid, (when, title) in due.items():
        if when <= now.isoformat() and delivered.get(uid) != when:
            titles.append(title)
            delivered[uid] = when
    if titles:
        # A quiet-hours backlog must fit the bounded notification queue.
        body = (
            titles[0]
            if len(titles) == 1
            else f"{len(titles)} reminders · " + " · ".join(titles[:5])
        )
        record(state, "reminder", body, now)
    state["task_reminders"] = {k: v for k, v in delivered.items() if v.startswith(today)}


def daily(state, now, task_access):
    prefs = state["prefs"]
    today = now.date().isoformat()
    if state.get("date") != today:
        state.update(date=today, briefed=False, retry="")
        state["meetings"] = state.get("meetings", [])[-100:]
    if quiet(prefs, now) or not task_access:
        return
    minute = now.isoformat(timespec="minutes")
    reminders = prefs["reminders"] and state.get("reminder_scan") != minute
    brief = prefs["brief"] and not state["briefed"] and now.strftime("%H:%M") >= prefs["end"]
    scan = now.isoformat() >= state["retry"] and (brief or prefs["checks"])
    if not (reminders or scan):
        return
    try:
        items = task_store.sidebar("read").get("items", [])
    except (ValueError, OSError):
        return
    if reminders:
        task_reminders(state, now, items)
        state["reminder_scan"] = minute
    if not scan:
        return
    # Batch new items on the regular scan, but wake sooner for known deadlines.
    state["retry"] = (now + timedelta(minutes=30)).isoformat()
    if prefs["brief"] and not state["briefed"] and not brief:
        state["retry"] = min(state["retry"], today + "T" + prefs["end"])
    reviews = [
        dict(
            item,
            id="review:" + item["id"],
            due=item["review_on"],
            time="",
            reminder="",
            title="Review · " + item["title"],
        )
        for item in items
        if item.get("review_on")
    ]
    tasks = sorted(
        (
            item
            for item in items + reviews
            if item.get("owner") != "reflexio"
            and not item.get("archived")
            and not item.get("paused")
            and item.get("until", "") <= today
            and not item["done"]
            and item["due"]
            and item["due"] <= today
        ),
        key=deadline,
    )
    current = now.isoformat()
    due = [item for item in tasks if deadline(item) <= current]
    if len(due) < len(tasks) and prefs["checks"]:
        state["retry"] = min(state["retry"], deadline(tasks[len(due)]))

    # A brief covers deadlines already reached. Upcoming timed tasks still
    # deserve an alert when they become due. Forget completed or moved deadlines.
    previous = state.get("checked", {})
    state["checked"] = {item["id"]: deadline(item) for item in due}
    if brief:
        state["briefed"] = True
        group = tasks
    else:
        # An assigned time is not delivery evidence. After a missed day the
        # ordinary overdue check still needs to reach the user.
        delivered = state.get("task_reminders", {})
        group = [
            item
            for item in due
            if delivered.get(item["id"]) != deadline(item)
            and previous.get(item["id"], "") not in (None, deadline(item))
        ]
    from reflexio_agent.tools.task_calendar import mirror

    try:
        events, _ = mirror(now.date() - timedelta(days=1), 3, skip_invalid=True)
    except (ValueError, OSError):
        events = []
    notices = []
    if group:
        titles = " · ".join(item["title"] for item in group[:5])
        if len(group) > 5:
            titles += f" · +{len(group) - 5}"
        notices.append(f"{len(group)} due or overdue · {titles}")
    minute = now.hour * 60 + now.minute
    count = sum(event["day"] == today for event in events)
    if brief and count:
        notices.append(f"{count} calendar blocks today")
    if prefs["checks"]:
        for event in events:
            if event["all_day"]:
                continue
            offset = (datetime.fromisoformat(event["day"]).date() - now.date()).days * 1440
            for label, at, boundary in (
                ("Prepare", offset + event["start"] - 30, event["begins"]),
                ("Follow up", offset + event["end"], event["finishes"]),
            ):
                if not boundary or at >= 1440:
                    continue
                if minute < at:
                    state["retry"] = min(state["retry"], f"{today}T{at // 60:02}:{at % 60:02}")
                elif minute < at + 30:
                    key = hashlib.sha256(str((label, event)).encode()).hexdigest()
                    seen = state.setdefault("meetings", [])
                    if key not in seen:
                        notices.append(label + " · " + (event["title"] or "Meeting"))
                        seen.append(key)
    # Keep each title visible even when the deadline summary fills one alert.
    body = ""
    for notice in notices:
        if body and len(body) + 3 + len(notice) > 400:
            record(state, "brief" if brief else "check", body, now)
            body = ""
        body = (body + " · " if body else "") + notice[:400]
    if body:
        record(state, "brief" if brief else "check", body, now)


def tick(now, task_access):
    watch = None
    with store() as state:
        prefs = state["prefs"]
        if not prefs["enabled"]:
            return
        daily(state, now, task_access)
        for job in list(state["jobs"]):
            at = datetime.fromisoformat(job["next"])
            if not prefs["reminders"] or not job["enabled"] or at > now:
                continue
            if "repo" in job:
                if watch:
                    continue
                job["next"] = (now + timedelta(hours=1)).isoformat(timespec="minutes")
                watch = job
                continue
            record(state, "reminder", job["message"], now, job["session"], interrupt=True)
            if job["repeat"] == "once":
                state["jobs"].remove(job)
            else:
                step = timedelta(hours={"hourly": 1, "daily": 24, "weekly": 168}[job["repeat"]])
                job["next"] = (at + step * ((now - at) // step + 1)).isoformat(timespec="minutes")
    if watch:
        refresh_watch(watch, now)


def decision_id(token):
    return hashlib.sha256(token.encode()).hexdigest()


def handle(args, task_access, pending_decision=None, *, audience="all", authorize=lambda: None):
    action = args["action"]
    now = datetime.now()
    if action == "poll" and audience != "active":
        tick(now, task_access)
    with store() as state:
        authorize()
        prefs = state["prefs"]
        if audience == "active" and prefs["enabled"]:
            daily(state, now, task_access)
        if action == "save":
            if "base" in args and args["base"] != prefs:
                raise ValueError("Notifications changed. Review the current settings.")
            update(prefs, args["changes"])
            if args["changes"].keys() & {"enabled", "checks", "brief", "quiet", "start", "end"}:
                state["retry"] = ""
        elif action in ("toggle", "remove"):
            job = next((j for j in state["jobs"] if j["id"] == args["id"]), None)
            if not job:
                raise ValueError("Unknown schedule")
            if action == "remove":
                state["jobs"].remove(job)
            else:
                # Older clients send only the ID. New clients specify their intended state
                # so an outdated tab or repeated click cannot undo another owner's action.
                job["enabled"] = args.get("active", not job["enabled"])
        elif action == "task":
            kind = args["kind"]
            if kind not in ("finished", "attention", "stopped", "notice"):
                raise ValueError("Unknown task status")
            if prefs["enabled"] and prefs["tasks"] and (prefs["active"] or not args.get("active")):
                record(
                    state,
                    kind,
                    args.get("body", "") if prefs["previews"] else "",
                    now,
                    str(UUID(args["id"])),
                )
                if kind == "attention":
                    state["pending"][-1] = dict(
                        state["pending"][-1], decision=decision_id(args["token"])
                    )
        elif action not in ("poll", "read"):
            raise ValueError("Unknown action")
        category = {
            "brief": "brief",
            "check": "checks",
            "reminder": "reminders",
            "watch": "reminders",
        }
        pending = [
            item
            for item in state["pending"]
            if prefs["enabled"] and prefs[category.get(item["kind"], "tasks")]
        ]
        state["pending"] = pending
        if action in ("poll", "task"):
            # An approval can be answered while the task is still running, or replaced
            # by a new request in the same chat. Never deliver the old one on wake.
            pending = [
                item
                for item in pending
                if item["kind"] != "attention"
                or (
                    pending_decision
                    and (current := pending_decision(item["session"]))
                    and decision_id(current["token"]) == item.get("decision")
                )
            ]
            # Explicit schedules and watches stay on the host. Only general updates
            # can follow attention. Drain under the same lock as the host poll.
            ready = [
                item
                for item in pending
                if (item["interrupt"] or not quiet(prefs, now))
                and (
                    audience == "all"
                    or (audience == "host") == (item["interrupt"] or item["kind"] == "watch")
                )
            ]
            state["pending"] = [item for item in pending if item not in ready]
            if len(ready) > 1:
                ready = [dict(kind="digest", body=f"{len(ready)} updates", session="")]
            result = dict(alerts=ready, prefs=prefs)
            if (
                audience != "active"
                and action == "poll"
                and state.get("assistance", {}).get("mode") == "live"
            ):
                result["watching"] = prefs["enabled"] and prefs["reminders"]
            return result
        return dict(prefs=prefs, jobs=state["jobs"], recent=state["recent"])
