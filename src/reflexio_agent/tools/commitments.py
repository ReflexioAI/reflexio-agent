"""One explicitly followed calendar occurrence. Never store source text or execute mail."""

import re
from datetime import datetime, timedelta
from email.utils import parseaddr
from functools import lru_cache
from uuid import uuid4

from reflexio_agent.tools import gmail, vault

EMPTY = dict(reference="", sender="", note="")
TIME = r"(?:[01]\d|2[0-3]):[0-5]\d"
PLACE = r"[A-Z0-9]{1,6}"
CLOCK_CHANGE = re.compile(
    rf"(revised arrival|delivery delayed until|appointment moved to|deadline moved to) ({TIME})",
    re.I,
)
LOCATION = re.compile(rf"(gate|room|platform) changed (?:from {PLACE} )?to ({PLACE})", re.I)
LIMIT = re.compile(
    rf"\b(pickup|tour|handoff|deadline|connection|meeting|appointment|check-in)"
    rf"(?: check-in)?(?: leaves| closes| starts| ends)? (?:at|by) ({TIME})\b(?!\s*[ap]\.?m)",
    re.I,
)


def travel(title):
    """Prefer a route, service number or explicit departure over an isolated keyword."""
    return bool(
        re.search(
            r"\b(?:flight|train|travel)\s+(?:to|from)\s+\w|(?:\b(?:flight|train)\s+|航班\s*)(?:[a-z]{1,3}\s*)?\d{1,5}\b",
            title,
            re.I,
        )
        or re.search(r"\b[A-Z0-9]{2,3}\s?\d{1,4}\s+[A-Z]{3}\s*(?:→|->|to|–|-)\s*[A-Z]{3}\b", title)
        or re.fullmatch(r"(?:new |return |outbound )?(?:flight|train)", title.strip(), re.I)
    )


NOTICE = re.compile(
    r"([A-Z0-9][A-Z0-9-]{2,31}) (?:booking|reservation|appointment|delivery|order) "
    r"(?:confirmed|confirmation)",
    re.ASCII | re.I,
)
ADDRESS = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def offers(events, messages):
    """Suggest a scope from headers alone. Ambiguous references require manual setup."""
    senders = {}
    for message in messages:
        labels = message.get("labels") or []
        match = NOTICE.fullmatch((message.get("subject") or "").strip())
        if not match or "INBOX" not in labels or "DRAFT" in labels:
            continue
        ref = match[1].upper()
        if not any(c.isdigit() for c in ref):
            continue
        sender = parseaddr(message.get("from") or "")[1].lower()
        senders.setdefault(ref, set()).add(sender)
    candidates = {}
    for index, event in enumerate(events):
        if not event["begins"] or event["all_day"]:
            continue
        refs = {
            token.upper()
            for token in re.findall(r"(?<![\w-])[A-Za-z0-9-]{3,32}(?![\w-])", event["title"] or "")
            if token.upper() in senders
        }
        for ref in refs:
            candidates[ref] = index if len(refs) == 1 and ref not in candidates else None
    for ref, index in candidates.items():
        if index is None or len(senders[ref]) != 1:
            continue
        sender = next(iter(senders[ref]))
        if ADDRESS.fullmatch(sender) and len(sender) <= 254:
            yield index, dict(reference=ref, sender=sender)


def validate(config):
    if not any(config.get(k) for k in EMPTY):
        return
    if not (
        config.get("google")
        and config["account"]
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{2,31}", config["reference"])
        and ADDRESS.fullmatch(config["sender"])
        and len(config["sender"]) <= 254
    ):
        raise ValueError("Choose Google Calendar and Gmail, a reference and one sender address.")
    if name := config["note"]:
        if (
            len(name) > 240
            or not name.isprintable()
            or not vault.markdown(vault.note_parts(name)[-1])
        ):
            raise ValueError("Choose one Markdown note in your notes folder.")


def grant(config, today):
    if not config.get("reference"):
        return {}
    scope = vault.folder_scope(vault.selected()) if config["note"] else ""
    if config["note"] and not scope:
        raise ValueError("Choose a notes folder first.")
    return dict(grant=uuid4().hex, folder=scope, through=(today + timedelta(days=1)).isoformat())


def note_text(name, scope, check):
    if not name:
        return ""
    check()
    root = vault.selected()
    if not root or not scope:
        raise ValueError("Notes folder changed.")
    *parts, filename = vault.note_parts(name)
    info = root.lstat()
    if vault.folder_identity(root, info) != scope:
        raise ValueError("Notes folder changed.")
    with vault.directory(root, tuple(parts), expected=info) as fd:
        check()
        content, _ = vault.read_note(fd, filename)
    return content.decode()


def consequences(at, note):
    """Compare only unambiguous clock times on the same local day."""
    limits = LIMIT.findall(note)
    durations = re.findall(r"\b(\d+)\s*(?:minutes?|mins?)\b", note, re.I)
    if len(durations) > 1 or len(set(k.lower() for k, _ in limits)) != len(limits):
        return "", []
    if durations and (
        len(durations[0]) > 3
        or not re.search(
            r"\b(?:allow|takes|need|requires)(?: at least)? \d+\s*(?:minutes?|mins?)\b", note, re.I
        )
    ):
        return "", []
    minutes = int(durations[0]) if durations else 0
    clock = datetime.strptime(at, "%H:%M")
    ready = clock + timedelta(minutes=minutes)
    if ready.day != clock.day or minutes > 360:
        return "", []
    risk = []
    for label, limit in limits:
        due = datetime.strptime(limit, "%H:%M")
        if abs(clock - due) > timedelta(hours=12):
            continue
        if (ready if label.lower() in {"pickup", "handoff", "connection"} else clock) > due:
            risk.append(f"{label.lower()} {limit}")
    return (f"Ready {ready:%H:%M}" if minutes else ""), risk


def update_text(subject, body):
    if location := LOCATION.fullmatch(subject):
        return "place", f"{location[1].capitalize()} {location[2].upper()}"
    if change := CLOCK_CHANGE.fullmatch(subject):
        return "time", (change[1].lower(), change[2])
    if re.fullmatch(r"(?:cancelled|canceled)", subject, re.I):
        return "cancel", "Cancelled"
    if re.fullmatch("boarding pass available", subject, re.I):
        boarding = re.search(
            rf"\bBoarding (?:starts )?at ({TIME}),? Terminal ({PLACE}),? (?:Gate )?({PLACE})\b",
            body,
            re.I,
        )
        if boarding:
            return "boarding", boarding.groups()
    return None


@lru_cache(maxsize=48)
def _fact(grant, account, sender, identity, title, subject):
    """Cache only parsed facts from immutable IDs within one grant, never the message body."""
    row = gmail.watch_message(account, identity)
    if parseaddr(row["from"])[1].casefold() != sender or row["subject"].strip() != title:
        raise ValueError("Message changed.")
    stamp = datetime.fromisoformat(row["date"]).astimezone().replace(tzinfo=None)
    body = row["body"]
    if published := re.search(rf"\b(?:issued|published|confirmed)(?: at)? ({TIME})\b", body, re.I):
        stamp = datetime.combine(stamp.date(), datetime.strptime(published[1], "%H:%M").time())
    return stamp, update_text(subject, body)


def updates(config, messages, now, check, grant):
    """Require fresh inbox membership on every pass, including delivery confirmation."""
    reports = {}
    candidates = []
    sender = config["sender"].casefold()
    ref = config["reference"]
    for item in messages:
        if (
            "INBOX" not in (item.get("labels") or [])
            or "DRAFT" in item["labels"]
            or parseaddr(item.get("from") or "")[1].casefold() != sender
        ):
            continue
        title = (item.get("subject") or "").strip()
        if not title.lower().startswith(ref.lower() + " "):
            continue
        subject = title[len(ref) :].strip()
        if not (update_text(subject, "") or subject.lower() == "boarding pass available"):
            continue
        candidates.append((item["id"], title, subject))
    if len(candidates) > 12:
        raise ValueError("Too many matching notices.")
    for identity, title, subject in candidates:
        check()
        stamp, change = _fact(grant, config["account"], sender, identity, title, subject)
        check()
        if stamp.date() != now.date() or stamp > now or not change:
            continue
        key, value = change
        reports.setdefault(key, {}).setdefault(stamp, set()).add(value)
    changes = {}
    for key, timeline in reports.items():
        for stamp in sorted(timeline, reverse=True):
            values = timeline[stamp]
            if len(values) != 1:
                if key in changes:
                    break
                raise ValueError("Conflicting notices.")
            value = next(iter(values))
            if key in changes and value != changes[key][1]:
                break
            # A repeat keeps the original change time. A real A → B → A gets a new identity.
            changes[key] = stamp, value
    return changes


def describe(changes, note):
    """A delivery identity changes on a new consequence, not every new estimate."""
    info = []
    alert = []
    if "cancel" in changes:
        return "Cancelled", ["cancel"]
    if "boarding" in changes:
        time, terminal, gate = changes["boarding"][1]
        info.extend([f"Boarding {time}", f"Terminal {terminal}"])
        if "place" not in changes:
            info.append(f"Gate {gate}")
    if "place" in changes:
        place = changes["place"][1]
        info.insert(0, place)
        alert.append((place, changes["place"][0].isoformat()))
    if "time" in changes:
        kind, at = changes["time"][1]
        ready, risk = consequences(at, note)
        info.insert(0, f"{kind.capitalize()} {at}")
        if ready:
            info.append(ready)
        if risk:
            info.insert(0, "At risk: " + ", ".join(risk))
            alert.extend(risk)
        if kind.endswith("moved to"):
            alert.append((at, changes["time"][0].isoformat()))
    return " · ".join(info), alert
