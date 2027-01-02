"""Opt-in host assistance. Sources own the work. Only decisions survive a check."""

import hashlib
import json
import re
import subprocess
import time
from datetime import datetime, timedelta
from email.utils import parseaddr
from uuid import uuid4

from reflexio_agent.configuration import google_cli, home
from reflexio_agent.tools import (
    assistance_match,
    calendar_accounts,
    commitments,
    gmail,
    notifications,
    task_calendar,
    tasks,
)

DEFAULTS = dict(
    tasks=True,
    calendar=True,
    google="",
    account="",
    subject="",
    topics="",
    local_match=False,
    brief="18:00",
    interrupt=False,
    **commitments.EMPTY,
)
LEVELS = ("alert", "brief", "quiet", "ignore")


def key(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def suggestion(source, occurrence, title, reason, step, important, urgent, scope):
    # A correction is limited to the displayed group, even when titles coincide.
    return dict(
        id=key(source, occurrence),
        source=source,
        title=title[:240],
        reason=reason,
        step=step,
        scope=f"{source} · {scope}",
        level=LEVELS[(0 if important else 2) + (0 if urgent else 1)],
    )


def task_items(now, items):
    today = now.date().isoformat()
    tomorrow = (now + timedelta(days=1)).date().isoformat()
    completed = {t["id"] for t in items if t["done"]}
    active = {
        t["id"]: t
        for t in items
        if not (t["done"] or t.get("archived") or t.get("paused") or t.get("until", "") > today)
    }
    # Visit each prerequisite once, carrying the earliest downstream deadline.
    # Inactive or missing links cannot establish an actionable chain.
    blocked = {}
    for target in sorted(active.values(), key=lambda t: (t.get("due", ""), t["id"])):
        if not target.get("due") or target["due"] > tomorrow:
            continue
        current = target
        while prerequisite := current.get("after"):
            if prerequisite in blocked or prerequisite not in active:
                break
            blocked[prerequisite] = target
            current = active[prerequisite]
    for identity, task in active.items():
        if task.get("owner") == "reflexio" or (
            task.get("after") and task["after"] not in completed
        ):
            continue
        due = task.get("due")
        review = task.get("review_on")
        high = task.get("flagged") or 0 < task.get("priority", 0) < 5
        urgent = bool(
            due
            and (
                due < today
                or (
                    task.get("time")
                    and datetime.fromisoformat(due + "T" + task["time"]) <= now + timedelta(hours=1)
                )
            )
        )
        important = True
        if identity in blocked:
            other = blocked[identity]
            urgent = bool(high and urgent) or other["due"] <= today
            scope = "Blocking work due " + (
                "today or earlier" if other["due"] <= today else "tomorrow"
            )
            reason = f"Blocks {other['title'][:100]} · due {other['due']}"
            if high and due and due <= today:
                scope = "High priority · " + scope
                reason += f" · high priority prerequisite due {due}"
            step = "Finish the prerequisite or flag the delay to the person waiting."
        elif due and due <= today:
            important = high or (task.get("priority") or 0) < 6
            priority = (
                "High priority" if high else ("Normal priority" if important else "Low priority")
            )
            scope = priority + (" overdue" if due < today else " due today")
            reason = f"{priority} · due {due} {task.get('time', '')}".strip()
            step = "Check what remains and choose a time to finish."
            # Lateness alone is weak evidence for an interruption.
            if not high and important:
                urgent = False
        elif review and review <= today:
            scope = "Scheduled reviews"
            reason = f"Review requested for {review}"
            step = "Review the next step and decide whether it still matters."
        elif high and not due:
            scope = "Flagged or high priority without a deadline"
            reason = scope
            step = "Pick a first step or set a review date."
        else:
            continue
        yield suggestion(
            "Tasks",
            [
                identity,
                task["revision"],
                [blocked[identity]["id"], blocked[identity]["revision"]]
                if identity in blocked
                else None,
            ],
            task["title"],
            reason,
            step,
            important,
            urgent,
            scope,
        )


def calendar_items(now, events, source="Calendar", offers=None, waiting=None):
    for index, event in enumerate(events):
        if not event["begins"]:
            continue
        when = datetime.fromisoformat(event["day"]) + timedelta(minutes=event["start"])
        if when <= now:
            continue
        title = event["title"] or "Busy"
        travel = commitments.travel(title)
        time = when.strftime("%a %d %b") if event["all_day"] else when.strftime("%a %d %b · %H:%M")
        if travel:
            scope = "Travel"
            step = "Check departure details, check-in and time to get there."
        elif event["title"]:
            scope = "Other events"
            step = "Review the agenda, gather notes and check the location."
        else:
            scope = "Availability only"
            step = "Leave this time free. No event details are available."
        item: dict = suggestion(
            source,
            event,
            title,
            time,
            step,
            bool(event["title"]),
            bool(travel and when - now <= timedelta(hours=3)),
            scope,
        )
        # A slow second source or local match can cross the event start.
        item["starts"] = when.isoformat()
        if (
            waiting
            and waiting[0] == key(event["occurrence"], event["day"])
            and _matches_event(event, waiting[1])
        ):
            # Keep the event visible, but reserve its brief for the verified update.
            item["pending_update"] = True
            item["reason"] += " · Waiting for event updates"
        if offers and index in offers:
            item["offer"] = dict(
                **offers[index],
                id=key(item["id"], offers[index]),
                occurrence=key(event["occurrence"], event["day"]),
                start=when.isoformat(),
                end=(
                    datetime.fromisoformat(event["day"]) + timedelta(minutes=event["end"])
                ).isoformat(),
            )
        yield item


_ALARM = re.compile(r'^(ALARM|OK|INSUFFICIENT_DATA):\s*"([^"]+)"(.*)$', re.I)


def mail_items(config, messages):
    topics = [s.strip().casefold() for s in config["topics"].split(",") if s.strip()]
    incidents = {}
    # Gmail search is newest first. Keep the first transition into each still-open alarm.
    for message in reversed(messages):
        if "DRAFT" in (message.get("labels") or []):
            continue
        title = (message.get("subject") or "").strip()
        sender = message.get("from") or ""
        address = parseaddr(sender)[1].lower() or sender[:100]
        reference = [config["account"], message["id"]]
        alarm = _ALARM.match(title)
        if alarm:
            status, name, region = alarm.groups()
            identity = (address, name, region)
            if status.upper() == "OK":
                incidents.pop(identity, None)
            elif status.upper() == "ALARM":
                production = bool(re.search(r"\bprod(?:uction)?\b", name.replace("_", " "), re.I))
                incidents.setdefault(
                    identity,
                    suggestion(
                        "Gmail",
                        reference,
                        title,
                        f"{address} · reported alarm",
                        "Verify the current state in CloudWatch and check the runbook.",
                        production,
                        True,
                        f'{address} · alarm "{name}"{region}',
                    ),
                )
            continue
        topic = next((term for term in topics if term in (sender + " " + title).casefold()), "")
        urgent = bool(re.search(r"\b(urgent|today|expires? soon|last chance)\b", title, re.I))
        important = True
        if topic:
            category = f"Topic “{topic}”"
            step = "Review the match and decide whether to save or follow up."
        elif "CATEGORY_PROMOTIONS" in (message.get("labels") or []) or re.search(
            r"\b(sale|discount|promo|deal|off|offer)\b", title, re.I
        ):
            category, step, important, urgent = "Promotions", "", False, False
        elif re.search(r"\b(insurance|policy renewal|policy update)\b", title, re.I):
            category = "Insurance"
            step = "Check what changed, the effective date and any action required."
        elif re.search(r"\b(conference|invitation|workshop|call for papers)\b", title, re.I):
            category = "Invitations"
            step = "Check the agenda and RSVP deadline against your calendar."
        else:
            category, step, important = "Other mail", "", False
        yield suggestion(
            "Gmail",
            reference,
            title or "(No subject)",
            f"{address} · {category}",
            step,
            important,
            urgent,
            f"{address} · {category}",
        )
    yield from incidents.values()


def accounts(permissions):
    if not permissions:
        return []
    return [
        name for name, grant in permissions.read().get("gmail_read", {}).items() if grant == "all"
    ]


def sources(permissions, owner, today):
    """List choices for setup without fetching any events or mail."""
    mail = accounts(permissions)
    status = "delegated" if permissions else "demo"
    google = []
    if owner and permissions:
        try:
            logins = gmail.logins()
            google = [a["email"] for a in logins if "calendar" in a["services"]]
            mail = [a["email"] for a in logins if "gmail" in a["services"]]
            status = "multiple" if len(mail) > 1 else "connected" if mail else "missing"
            if status == "multiple":
                mail = []
        except (ValueError, TypeError, KeyError):
            mail, status = [], "unavailable"
    calendars = []
    try:
        store = calendar_accounts.accounts()
        google = calendar_accounts.google_choices(google, store)
        for a in store.values():
            calendars.append(
                dict(
                    provider="outlook" if a["provider"] == "outlook" else "google",
                    selected=sum(c["selected"] for c in a["calendars"].values()),
                    busy=a["mode"] == "busy",
                    stale=calendar_accounts.needs_refresh(a, today, 2),
                )
            )
        folder = home() / "calendars"
        files = 0 if folder.is_symlink() else sum(1 for _ in folder.glob("*.ics"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        google, files = [], None
    return dict(mail=mail, status=status, calendars=calendars, files=files, google=google)


def validate(config, permissions, mail_access=""):
    config = commitments.EMPTY | {"google": "", "local_match": False} | config
    if config.keys() != DEFAULTS.keys() or any(
        type(config[k]) is not type(v) for k, v in DEFAULTS.items()
    ):
        raise ValueError("Check the assistance settings.")
    commitments.validate(config)
    if not (config["tasks"] or config["calendar"] or config["account"] or config["google"]):
        raise ValueError("Choose at least one source.")
    account = config["account"]
    if account and (
        not permissions or (account != mail_access and account not in accounts(permissions))
    ):
        raise ValueError("Gmail access changed. Select an authorized account.")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", config["brief"]):
        raise ValueError("Choose a local brief time.")
    if not re.fullmatch(r"[\w -]{0,80}", config["subject"]) or len(config["topics"]) > 300:
        raise ValueError("Use a short subject filter with letters, numbers, spaces or hyphens.")


def change(watch, **updates):
    watch.pop("proposal", None)
    watch.pop("phone", None)
    watch.update(revision=uuid4().hex, **updates)


def forget_source(watch, source):
    watch.get("last_success", {}).pop(source, None)
    watch["rules"] = {
        s: v for s, v in watch.get("rules", {}).items() if not s.startswith(source + " · ")
    }
    watch["records"] = {
        i: r for i, r in watch.get("records", {}).items() if r.get("source") != source
    }


def revoke(account):
    with notifications.store() as state:
        watch = state.get("assistance", {})
        if account and watch.get("config", {}).get("account") == account:
            forget_source(watch, "Gmail")
            watch.get("last_success", {}).pop("Event updates", None)
            watch.pop("mail_access", None)
            config = watch["config"]
            config.update(account="", subject="", topics="", local_match=False, **commitments.EMPTY)
            watch.pop("follow", None)
            change(watch)
            if not (config["tasks"] or config["calendar"] or config.get("google")):
                watch["mode"] = "off"


def brief_time(config, prefs):
    requested = config["brief"]
    if notifications.quiet(prefs, datetime.strptime(requested, "%H:%M")):
        return prefs["end"]
    return requested


def settings(watch, prefs, permissions):
    config = (
        commitments.EMPTY | {"google": "", "local_match": False} | watch.get("config", DEFAULTS)
    )
    return dict(
        brief_time=brief_time(config, prefs),
        revision=watch.get("revision", ""),
        mode=watch.get("mode", "off"),
        config=config,
        accounts=accounts(permissions),
        rules=watch.get("rules", {}),
        enabled=prefs["enabled"] and prefs["reminders"],
        followEnd=watch.get("follow", {}).get("end", "")[:16].replace("T", " "),
        quiet=f"{prefs['start']}–{prefs['end']}" if prefs["quiet"] else "",
    )


def status_filter(subject, messages):
    # Gmail phrase matching can span punctuation, including the ALARM prefix.
    # Do not broaden the authorized search to find missing recovery messages.
    phrase = filter_words(subject)
    return phrase == "alarm" or (
        re.match(r"alarm\b", phrase)
        and any(
            (alarm := _ALARM.match((m.get("subject") or "").strip()))
            and f" {phrase} " not in f" {filter_words(alarm[2] + alarm[3])} "
            for m in messages
        )
    )


def _matches_event(event, ref):
    return (
        event["begins"]
        and not event["all_day"]
        and re.search(rf"(?<![\w-]){re.escape(ref)}(?![\w-])", event["title"], re.I)
    )


def followed(config, follow, events, messages, clock, check):
    """Bind the first preview to one occurrence. A later reuse of its reference needs consent."""
    ref = config["reference"]
    matches = [event for event in events if _matches_event(event, ref)]
    now = clock()
    today = now.date().isoformat()
    if today > follow["through"] or ("end" in follow and now.isoformat() >= follow["end"]):
        return None
    if len(matches) != 1:
        raise ValueError("Match one timed event today or tomorrow.")
    event = matches[0]
    identity = key(event["occurrence"], event["day"])
    if follow.setdefault("id", identity) != identity:
        raise ValueError("Event changed.")
    end = datetime.fromisoformat(event["day"]) + timedelta(minutes=event["end"])
    cutoff = min(end, datetime.fromisoformat(follow.setdefault("end", end.isoformat())))
    if cutoff <= now:
        raise ValueError("Event ended.")
    if event["day"] != today:
        return None

    def within_grant():
        check()
        current = clock()
        if current >= cutoff or current.date() != now.date():
            raise ValueError("Event ended.")

    changes = commitments.updates(config, messages, now, within_grant, follow["grant"])
    if not changes:
        return None
    note = (
        commitments.note_text(config["note"], follow["folder"], within_grant)
        if "time" in changes and "cancel" not in changes
        else ""
    )
    within_grant()
    info, alert = commitments.describe(changes, note)
    stamp = max(t for t, _ in changes.values())
    item = next(calendar_items(now, [event], "Google Calendar"), None)
    if item is None:
        if not alert:
            return None
        item = suggestion("Google Calendar", event, ref, "", "", True, True, "Event updates")
    # Followed notices have their own authorized window and can arrive mid-event.
    item.pop("starts", None)
    item.update(
        title=f"{ref} · {info}"[:240],
        reason=f"{config['sender']} · {stamp:%H:%M}",
        step="Check the sender’s update before changing your plans.",
        cutoff=cutoff.isoformat(),
    )
    if alert:
        item.update(id=key(identity, config["sender"], alert), level="alert")
    elif "time" in changes:
        item.update(level="brief")
    return event, item


def _read_source(read, check):
    """One retry for a fast connection failure. Slow reads wait for the next poll."""
    started = time.monotonic()
    try:
        return read()
    except (gmail.GmailReadError, subprocess.SubprocessError) as exc:
        hint = exc.hint if isinstance(exc, gmail.GmailReadError) else google_cli.read_hint(exc)
        if hint != google_cli.NETWORK or time.monotonic() - started >= 3:
            raise
    check()
    return read()


def collect(config, check, clock, follow):
    items, errors = [], {}
    checked = set()

    messages = []
    if config["account"]:
        try:
            subject = config["subject"]
            messages = (
                []
                if status_filter(subject, [])
                else _read_source(
                    lambda: gmail.inbox_headers(config["account"], subject, check), check
                )
            )
            if status_filter(subject, messages):
                errors["Gmail"] = (
                    "Use the alarm name in the Gmail filter to include recovery messages."
                )
            else:
                items.extend(list(mail_items(config, messages)))
                checked.add("Gmail")
        except gmail.GmailReadError as exc:
            errors["Gmail"] = exc.hint
        except (ValueError, KeyError, TypeError):
            errors["Gmail"] = "Check the selected account on the host."
    check()
    primary = []
    if login := config.get("google"):
        try:
            start = clock().date()
            primary = _read_source(
                lambda: calendar_accounts.primary_events(login, start, check), check
            )
            if start != clock().date():
                primary = []
                raise ValueError("Date changed.")
            checked.add("Google Calendar")
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            subprocess.SubprocessError,
        ) as exc:
            errors["Google Calendar"] = google_cli.read_hint(exc)
        check()
    # A provider query can cross a deadline or midnight.
    now = clock()
    if config.get("reference") and not errors:
        try:
            matched = followed(config, follow, primary, messages, clock, check)
            checked.add("Event updates")
            if matched:
                event, item = matched
                primary.remove(event)
                item["health_source"] = "Event updates"
                items.append(item)
        except (ValueError, OSError, TypeError, KeyError, AttributeError):
            errors["Event updates"] = (
                "Check for one matching event today or tomorrow, the sender and the selected note."
            )
    offers = {}
    if not errors and not config.get("reference") and messages and primary:
        offers = dict(commitments.offers(primary, messages))
    waiting = (
        (follow["id"], config["reference"])
        if follow.get("id") and config.get("reference") and errors
        else None
    )
    items.extend(calendar_items(now, primary, "Google Calendar", offers, waiting))
    if config["calendar"]:
        try:
            events, _ = task_calendar.mirror(now.date(), 2)
            items.extend(calendar_items(now, events))
            checked.add("Calendar")
        except (OSError, ValueError):
            errors["Calendar"] = "Refresh connected calendars and check local files."
    if config["tasks"]:
        try:
            result = tasks.sidebar("read")
            items.extend(task_items(now, result["items"]))
            if result.get("skipped"):
                errors["Tasks"] = "Some task files could not be read."
            else:
                checked.add("Tasks")
        except (OSError, ValueError):
            errors["Tasks"] = "Check your task files."
    return list({item["id"]: item for item in items}.values()), errors, checked


def correct(watch, items, args, now):
    identity = args["id"]
    rules = watch.setdefault("rules", {})
    if args["action"] == "forget":
        del rules[identity]
    else:
        item = next((i for i in items if i["id"] == identity), None)
        if not item:
            raise ValueError("This item changed. Refresh the review.")
        record = watch.setdefault("records", {}).setdefault(identity, {})
        record["source"] = item["source"]
        choice = args["kind"]
        if choice == "reset":
            if record.get("dismissed"):
                del record["dismissed"]
            elif "until" in record:
                del record["until"]
            else:
                record.pop("level", None)
        elif choice == "snooze":
            record["until"] = (now + timedelta(hours=1)).isoformat()
        elif choice == "dismiss":
            record["dismissed"] = True
        elif choice in LEVELS:
            if args.get("similar"):
                if args.get("scope") != item["scope"]:
                    raise ValueError("The group changed. Refresh before saving a rule.")
                rules[item["scope"]] = choice
                record.pop("level", None)
            else:
                record["level"] = choice
        else:
            raise ValueError("Choose how to handle this item.")
    change(watch)


def prepare(watch, items, now):
    records = watch.setdefault("records", {})
    rules = watch.get("rules", {})
    for item in items:
        record = records.get(item["id"], {})
        if record:
            record["seen"] = now.date().isoformat()
        if "level" in record:
            item.update(level=record["level"], correction="Just this item")
        elif item["scope"] in rules:
            item.update(level=rules[item["scope"]], correction="Saved rule")
        if record.get("dismissed"):
            item["hidden"] = "Dismissed"
        elif record.get("until", "") > now.isoformat():
            item["hidden"] = "Snoozed until " + record["until"][11:16]
        elif record.pop("until", None):
            record.pop("sent", None)
        if record.get("sent") == item["level"]:
            item["attempted"] = True
    cutoff = (now.date() - timedelta(days=3)).isoformat()
    watch["records"] = {i: r for i, r in records.items() if r.get("seen", "") >= cutoff}
    return sorted(items, key=lambda i: LEVELS.index(i["level"]))


def handoff(watch, prefs, items, errors, now, token=None, phones=()):
    config = watch["config"]
    quiet = notifications.quiet(prefs, now)
    today = now.date().isoformat()
    brief = (
        not quiet
        and (not errors or watch.get("partial") != today)
        and now.strftime("%H:%M") >= brief_time(config, prefs)
        and watch.get("briefed") != today
    )
    alerts, batch, selected = [], [], {}
    for item in items:
        if item.get("hidden") or item.get("attempted"):
            continue
        if item["level"] == "alert" and (not quiet or config["interrupt"]):
            alerts.append(dict(kind="urgent", body=item["title"] if prefs["previews"] else ""))
        elif item["level"] == "brief" and brief and not item.get("pending_update"):
            batch.append(item["title"])
        else:
            continue
        selected[item["id"]] = [item["level"], item["source"]]
    policy = key(prefs, quiet, today)
    result = dict(
        incomplete=bool(errors),
        count=sum(1 for i in items if not i.get("hidden") and i["level"] != "ignore"),
    )
    if token is None:
        # A poll signals that the desktop should request a fresh handoff.
        # No preview text, source data or delivery attempt is stored here.
        if selected:
            token = uuid4().hex
            watch["proposal"] = dict(
                id=token, expires=(now + timedelta(seconds=20)).isoformat(), policy=policy
            )
        return dict(**result, id=token, alerts=[])

    proposal = watch.get("proposal")
    if not proposal or proposal["id"] != token:
        return dict(accepted=False)
    del watch["proposal"]
    if proposal["policy"] != policy:
        return dict(accepted=False)

    # Use only the fresh scan. A resolved alert drops out individually and the
    # brief can include late arrivals without postponing independent alarms.
    if batch:
        body = f"{len(batch)} to review · " + " · ".join(batch[:4])
        # Reserve one partial batch and one complete batch. Previously attempted
        # items drop out in prepare(), even when the missing source recovers.
        if errors:
            body = "Partial brief · " + body
            watch.update(partial=today, partial_attempt=token)
        else:
            watch.update(briefed=today, brief_attempt=token)
        alerts.append(dict(kind="briefing", body=body[:300] if prefs["previews"] else ""))
    for identity, (level, source) in selected.items():
        watch["records"].setdefault(identity, {}).update(
            sent=level, source=source, seen=today, attempt=token
        )
    if alerts and phones:
        # The renderer can still release this attempt before calling the native
        # bridge. Store only one-use registration IDs, never Apple device tokens.
        watch["phone"] = dict(
            id=token,
            policy=policy,
            revision=watch["revision"],
            expires=(now + timedelta(seconds=20)).isoformat(),
            destinations=list(phones),
            kinds=list(dict.fromkeys(a["kind"] for a in alerts)),
        )
        result["phone"] = token
    return dict(**result, accepted=bool(alerts), alerts=alerts, sound=prefs["sound"])


def claim_phone(token):
    with notifications.store() as state:
        watch = state.get("assistance", {})
        if token and watch.get("phone", {}).get("id") == token:
            return watch.pop("phone")
    return None


def phone_current(attempt, now):
    with notifications.store() as state:
        watch = state.get("assistance", {})
        prefs = state["prefs"]
        return (
            watch.get("mode") == "live"
            and watch.get("revision") == attempt["revision"]
            and now.isoformat() < attempt["expires"]
            and key(prefs, notifications.quiet(prefs, now), now.date().isoformat())
            == attempt["policy"]
            and any(r.get("attempt") == attempt["id"] for r in watch["records"].values())
        )


def release(watch, token):
    # The renderer confirmed it stopped before calling the native bridge.
    if watch.get("phone", {}).get("id") == token:
        watch.pop("phone")
    for record in watch.get("records", {}).values():
        if record.get("attempt") == token:
            record.pop("sent", None)
            del record["attempt"]
    if watch.get("partial_attempt") == token:
        watch.pop("partial")
        watch.pop("partial_attempt")
    if watch.get("brief_attempt") == token:
        watch.pop("briefed")
        watch.pop("brief_attempt")


def follow_offer(watch, items, now, token):
    # Derive all fields from this fresh read. The caller may only select the
    # exact scope it saw, never supply an account, sender, note or deadline.
    for item in items:
        offer = item.get("offer")
        if (
            offer
            and token == offer["id"]
            and not item.get("hidden")
            and item["level"] != "ignore"
            and now.isoformat() < offer["start"] < offer["end"]
        ):
            config = dict(watch["config"], sender=offer["sender"], reference=offer["reference"])
            commitments.validate(config)
            follow = commitments.grant(config, now.date())
            follow.update(id=offer["occurrence"], end=offer["end"])
            change(watch, config=config, follow=follow, reviewed=False)
            return
    raise ValueError("Match changed. Refresh to review the latest event and sender.")


def unfollow(watch):
    watch.pop("follow", None)
    watch.get("last_success", {}).pop("Event updates", None)
    change(watch, config=watch["config"] | commitments.EMPTY, reviewed=False)


def handle(
    args, permissions, clock=datetime.now, *, authorize=lambda: None, owner=False, phones=()
) -> dict:
    action = args["action"]
    # Account discovery may wait for the host keychain. Recheck authority and
    # the watch revision under the lock before returning or applying a choice.
    choices = None
    mail_access = ""
    if action in ("sources", "allow"):
        authorize()
        choices = sources(permissions, owner, clock().date())
        if action == "allow":
            if not owner or not permissions:
                raise PermissionError
            config = args["changes"]
            google = config.get("google")
            if google and google not in choices["google"]:
                raise ValueError("Google Calendar access changed. Refresh the available sources.")
            mail_access = config.get("account", "")
            if (not google or mail_access) and mail_access not in choices["mail"]:
                raise ValueError("Gmail access changed. Refresh the available sources.")
    polling = action in ("poll", "confirm")
    stale = "Assistance changed. Refresh to see the latest settings."
    with notifications.store() as state:
        authorize()
        watch = state.get("assistance", {})
        if watch.get("config", {}).get("google") and (not owner or not permissions):
            raise PermissionError
        if (watch.get("mail_access") or watch.get("config", {}).get("local_match")) and not owner:
            raise PermissionError
        prefs = state["prefs"]
        mode = watch.get("mode", "off")
        if action == "release":
            release(watch, args["id"])
            return {}
        if action == "read":
            return settings(watch, prefs, permissions)
        if polling:
            if action == "confirm":
                # Bound the client's response time. The subsequent source check
                # can take longer and must still match the same proposal.
                proposal = watch.get("proposal", {})
                if proposal.get("id") != args["id"] or proposal["expires"] <= clock().isoformat():
                    return dict(accepted=False)
            if mode != "live" or not (prefs["enabled"] and prefs["reminders"]):
                return {}
        elif args.get("revision") != watch.get("revision", ""):
            raise ValueError(stale)
        elif action == "sources":
            return dict(**settings(watch, prefs, permissions), sources=choices)
        elif action == "stop":
            if watch.pop("mail_access", None):
                forget_source(watch, "Gmail")
                watch["config"].update(account="", subject="", topics="", local_match=False)
            if watch.get("config", {}).get("google"):
                forget_source(watch, "Google Calendar")
                watch["config"]["google"] = ""
            watch.pop("follow", None)
            if "config" in watch:
                watch["config"].update(commitments.EMPTY, local_match=False)
            watch.pop("last_success", None)
            change(watch, mode="off")
            return settings(watch, prefs, permissions)
        elif action in ("preview", "allow"):
            config = commitments.EMPTY | args["changes"]
            if config.get("account") == "":
                config = dict(config, subject="", topics="", local_match=False)
            if config.get("local_match") and not owner:
                raise PermissionError
            if config.get("google") and action != "allow":
                raise ValueError("Allow Google Calendar access first.")
            if mail_access and mail_access in accounts(permissions):
                # Adding a calendar must not turn an existing mail grant into a
                # watch-only grant whose settings would be discarded on Stop.
                mail_access = ""
            validate(config, permissions, mail_access)
            state["assistance"] = watch
            if watch.get("config", {}).get("account", "") != config["account"]:
                forget_source(watch, "Gmail")
            if watch.get("config", {}).get("google") != config.get("google"):
                forget_source(watch, "Google Calendar")
            if config != watch.get("config"):
                watch.pop("last_success", None)
            watch["follow"] = commitments.grant(config, clock().date())
            change(watch, mode="preview", config=config, reviewed=False, mail_access=mail_access)
            return settings(watch, prefs, permissions)
        elif mode == "off" or action not in (
            "enable",
            "review",
            "correct",
            "forget",
            "follow",
            "unfollow",
        ):
            raise ValueError("Preview the sources first.")
        elif action == "unfollow":
            if not watch["config"].get("reference"):
                raise ValueError(stale)
            unfollow(watch)
            return settings(watch, prefs, permissions)
        elif action == "enable":
            if mode != "preview" or not watch.get("reviewed"):
                raise ValueError(stale)
            bound = watch.get("follow", {})
            if watch["config"].get("reference") and (
                not bound.get("id") or clock().isoformat() >= bound.get("end", "")
            ):
                raise ValueError("Event ended. Edit the watch and preview again.")
            validate(watch["config"], permissions, watch.get("mail_access", ""))
            change(watch, mode="live")
            return settings(watch, prefs, permissions)
        if (
            mode == "live"
            and action in ("poll", "review")
            and (end := watch.get("follow", {}).get("end"))
            and clock().isoformat() >= end
        ):
            unfollow(watch)
        revision = watch["revision"]
        config = watch["config"]
        follow = dict(watch.get("follow", {}))

    # Never block Stop or revocation on a network operation.
    def verify(state):
        authorize()
        current = state.get("assistance", {})
        if current.get("revision") != revision:
            raise ValueError(stale)
        if polling and not (state["prefs"]["enabled"] and state["prefs"]["reminders"]):
            raise ValueError(stale)
        validate(config, permissions, current.get("mail_access", ""))
        return current

    def check():
        with notifications.store() as state:
            verify(state)

    items, errors, checked = collect(config, check, clock, follow)
    matching = ""
    if config.get("local_match") and "Gmail" in checked:
        matching = assistance_match.personalize(items, config["topics"], revision, check)
    with notifications.store() as state:
        watch = verify(state)
        prefs = state["prefs"]
        now = clock()
        history = watch.setdefault("last_success", {})
        timestamp = now.isoformat(timespec="minutes")
        for source in checked:
            history[source] = max(history.get(source, ""), timestamp)
        # Another source may have blocked after the last protected read.
        items = [
            item
            for item in items
            if ("starts" not in item or now.isoformat() < item.pop("starts"))
            and ("cutoff" not in item or now.isoformat() < item.pop("cutoff"))
        ]
        if action in ("correct", "forget"):
            correct(watch, items, args, now)
        if watch.get("follow", {}).get("id") and watch["follow"] != follow:
            raise ValueError(stale)
        if mode == "preview" and not errors and follow:
            watch["follow"] = follow
        items = prepare(watch, items, now)
        if action == "follow":
            if errors or config.get("reference") or not owner:
                raise ValueError(stale)
            follow_offer(watch, items, now, args["id"])
            return settings(watch, prefs, permissions)
        if polling:
            return handoff(
                watch,
                prefs,
                items,
                errors,
                now,
                args["id"] if action == "confirm" else None,
                phones,
            )
        watch["reviewed"] = not errors
        health = [
            dict(
                source=source,
                last=history.get(source, ""),
                issue=errors.get(source, ""),
                count=sum(
                    1
                    for item in items
                    if item.get("health_source", item["source"]) == source
                    and not item.get("hidden")
                    and item["level"] != "ignore"
                ),
            )
            for source in sorted(checked | errors.keys())
        ]
        return dict(
            **settings(watch, prefs, permissions),
            items=items,
            health=health,
            matching=matching,
            errors=[f"{name} unavailable. {hint}" for name, hint in errors.items()],
        )


def filter_words(subject):
    return re.sub(r"[\W_]+", " ", subject.casefold()).strip()
