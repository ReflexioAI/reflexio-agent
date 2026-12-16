"""Merge provider and file availability in host wall time."""

import hashlib
from datetime import date, datetime, time, timedelta

import vobject

from reflexio_agent.configuration import home


def minute(t, ceil=False):
    return t.hour * 60 + t.minute + int(ceil and bool(t.second or t.microsecond))


def _local(value):
    if isinstance(value, datetime):
        return value.astimezone().replace(tzinfo=None)
    return datetime.combine(value, time.min)


def _bounds(start, duration):
    left, right = _local(start), _local(start + duration)
    if right - left < duration:
        # A repeated local hour has two possible instants. Reserve both.
        shift = duration - (right - left)
        left -= shift
        right += shift
    return left, right


def _instances(entry, first, last):
    start = entry.dtstart.value
    end = entry.getChildValue("dtend")
    duration = end - start if end else entry.getChildValue("duration")
    if duration is None:
        duration = timedelta(days=int(not isinstance(start, datetime)))
    if duration <= timedelta():
        return
    if not {"rrule", "rdate", "exdate"}.intersection(entry.contents):
        yield _bounds(start, duration)
        return
    # Bound expansion even for infinite recurrence feeds.
    for rule in entry.contents.get("rrule", []):
        parts = dict(pair.split("=", 1) for pair in rule.value.upper().split(";"))
        if (
            parts.get("FREQ") not in {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}
            or int(parts.get("INTERVAL", "1")) < 1
            or {"BYHOUR", "BYMINUTE", "BYSECOND"} & parts.keys()
        ):
            raise ValueError("Unsupported high-frequency recurrence")
    zone = getattr(start, "tzinfo", None)
    lower = first.astimezone(zone) if zone else first
    upper = last.astimezone(zone) if zone else last
    for stamp in entry.getrruleset(addRDate=True).between(lower - duration, upper, inc=True):
        yield _bounds(stamp, duration)


def events(text, start, days):
    if not text:
        return []
    first = datetime.combine(start, time.min)
    last = first + timedelta(days=days)
    result = []
    try:
        calendar = vobject.readOne(text)
        if calendar.name != "VCALENDAR":
            raise ValueError
        entries = calendar.contents.get("vevent", [])
        if any(
            "RANGE" in rid.params for e in entries for rid in e.contents.get("recurrence-id", [])
        ):
            raise ValueError("Unsupported recurrence range override")
        exceptions = {
            (e.getChildValue("uid"), _local(e.getChildValue("recurrence-id")))
            for e in entries
            if e.getChildValue("recurrence-id")
        }
        for entry in entries:
            if (
                entry.getChildValue("status") == "CANCELLED"
                or entry.getChildValue("transp") == "TRANSPARENT"
            ):
                continue
            for a, b in _instances(entry, first, last):
                if (
                    not entry.getChildValue("recurrence-id")
                    and (entry.getChildValue("uid"), a) in exceptions
                ):
                    continue
                result.extend(
                    segments(
                        a,
                        b,
                        start,
                        days,
                        not isinstance(entry.dtstart.value, datetime),
                        title=str(entry.getChildValue("summary", ""))[:200],
                    )
                )
    except Exception as exc:
        raise ValueError("Invalid calendar.") from exc
    return result


def segments(a, b, start, days, all_day, **details):
    day = max(a.date(), start)
    last = start + timedelta(days=days)
    while day < last and datetime.combine(day, time.min) < b:
        yield dict(
            day=day.isoformat(),
            begins=day == a.date(),
            finishes=day == b.date() or b == datetime.combine(day + timedelta(days=1), time.min),
            all_day=all_day,
            start=minute(a) if day == a.date() else 0,
            end=minute(b, True) if day == b.date() else 1440,
            **details,
        )
        day += timedelta(days=1)


def mirror(start: date, days: int, *, skip_invalid=False):
    folder = home() / "calendars"
    import json

    from reflexio_agent.tools.calendar_accounts import availability

    result = availability(start, days, skip_invalid)
    digest = hashlib.sha256(json.dumps(result, sort_keys=True).encode())
    if folder.is_symlink():
        raise ValueError("Use a local calendar directory.")
    for path in sorted(folder.glob("*.ics")):
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 5_000_000:
                raise ValueError("Invalid calendar file.")
            data = path.read_bytes()
            digest.update(hashlib.sha256(data).digest())
            result.extend(events(data.decode("utf-8-sig"), start, days))
        except (ValueError, OSError):
            if not skip_invalid:
                raise
    return sorted(result, key=lambda e: (e["day"], e["start"])), digest.hexdigest()
