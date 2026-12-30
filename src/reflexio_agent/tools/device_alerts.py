"""One-time alerts. Only the target can acknowledge a local scheduling decision."""

import hashlib
import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from reflexio_agent.configuration import home
from reflexio_agent.configuration.permissions import DEFAULT_REVIEW_MODE, PermissionRules
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools.notifications import store

KINDS = ("iPhone", "Mac", "Linux", "Browser")
LIMIT = 64


def instant(at, zone):
    """Don't silently normalize a missing or repeated hour across a DST transition."""
    if not isinstance(at, str):
        raise ValueError("Choose a time.")
    local = datetime.strptime(at, "%Y-%m-%dT%H:%M").replace(tzinfo=ZoneInfo(zone))
    if (
        local.replace(tzinfo=None).isoformat(timespec="minutes") != at
        or local.utcoffset() != local.replace(fold=1).utcoffset()
    ):
        raise ValueError("Choose an unambiguous time in the destination time zone.")
    if local.timestamp() <= time.time():
        raise ValueError("Choose a future time on the destination device.")
    return int(local.timestamp())


def change(item, args, requested_at=None):
    # A handoff belongs to exactly one newly requested revision.
    item = dict(item)
    item.pop("handoff", None)
    # A timeout lets the destination retry. It cannot tell us whether the OS
    # accepted the previous request. Never withdraw or move that request locally.
    if item.get("busy", 0) > time.time():
        raise ValueError("The device is confirming this alert. Try again shortly.")
    if item.get("busy") or item.get("unresolved"):
        if args["op"] != "cancel":
            raise ValueError("Check the destination device before changing this alert.")
        if item["action"] == "cancel":
            return dict(item)
        return dict(
            item, busy=0, unresolved=item["revision"], action="cancel", revision=str(uuid4())
        )
    if args["op"] == "cancel":
        if not item.get("confirmed"):
            return dict(
                item, action="", status="Cancelled", closed=time.time(), revision=str(uuid4())
            )
        return dict(item, **item["confirmed"], action="cancel", revision=str(uuid4()))
    if "kind" in args:
        kind = args["kind"]
        if item.get("confirmed") or kind not in ("alarm", "reminder"):
            raise ValueError("Choose the type before confirming.")
        if kind == "alarm" and item["label"].startswith("Browser "):
            raise ValueError("Choose a phone or desktop for an alarm.")
        item = dict(item, kind=kind)
    text = args.get("message", item.get("title"))
    if not isinstance(text, str) or not 0 < len(text.strip()) <= 120:
        raise ValueError("Choose a label of up to 120 characters.")
    at = args.get("at", item.get("at"))
    if "after_seconds" in args:
        delay = args["after_seconds"]
        if "at" in args or type(delay) is not int or not 1 <= delay <= 31536000:
            raise ValueError("Choose a duration in whole seconds or a local date and time.")
        when = (requested_at if requested_at is not None else math.ceil(time.time())) + delay
        if when <= time.time():
            raise ValueError("The requested time has passed.")
        at = datetime.fromtimestamp(when, ZoneInfo(item["zone"])).strftime("%Y-%m-%dT%H:%M")
    elif "at" not in args and at and float(item.get("time", 0)) > time.time():
        when = item["time"]
    else:
        when = instant(at, item["zone"])
    return dict(item, title=text.strip(), at=at, time=when, action="set", revision=str(uuid4()))


def remove_installation(row, revision, key):
    # A device can install and remove an alert offline after begin, before the
    # confirmation reaches us. Its final receipt supersedes both operations.
    installing = (
        row["action"] == "set" and row.get("busy") and row["revision"] == revision
    ) or row.get("unresolved") == revision
    if (
        row["target"] != key
        or not revision
        or (not installing and row.get("installed") != revision)
    ):
        raise ValueError("Alert changed. Review the current schedule.")
    row.pop("confirmed", None)
    if row.get("unresolved") and not installing:
        # Removing the old schedule says nothing about the in-flight replacement.
        return
    if row["action"] == "set" and not installing:
        # The original was removed while a separate proposal awaited review.
        row["status"] = "Pending"
    else:
        row.pop("busy", None)
        row.pop("unresolved", None)
        row.update(installed=revision, action="", status="Cancelled")


def journal(value):
    # Another connection can open the same conversation. Render cards from the
    # caller's current access, never from a stale copy of a private schedule.
    if value.get("type") == "device.alert":
        return {"type": "device.alert", "alerts": [{"id": r["id"]} for r in value["alerts"]]}
    return {"count": len(value["alerts"])}


def visible(item):
    private = {"origin", "shared", "busy", "handoff", "source_run"}
    result = {k: v for k, v in item.items() if k not in private}
    if item.get("unresolved") or (item.get("busy") and item["busy"] <= time.time()):
        result["awaitingSync"] = True
    previous = result.get("confirmed")
    if previous and previous["time"] <= time.time():
        result["status"] = "Scheduled time passed"
    if result["action"]:
        result["status"] = (
            "Awaiting confirmation" if item["action"] == "set" else "Cancellation pending"
        )
        if result["action"] == "set" and result["time"] <= time.time():
            result["status"] = "Request expired"
    return result


def redirect(session, run):
    """A correction accepted while the device is waiting voids the earlier decision."""
    with store() as state:
        for row in state.get("device_alerts", []):
            if row["session"] == session and row.get("source_run") == run:
                row.pop("handoff", None)


def current_handoff(row, now):
    """A poll or native begin can arrive after Stop, revocation or a service restart."""
    handoff = row.get("handoff")
    if not handoff or now >= handoff["expires"]:
        return False
    if tuple(handoff["policy"]) != PermissionRules(home()).review_policy():
        return False
    try:
        return not Session(row["session"]).cancelled(row["source_run"])
    except (OSError, ValueError):
        return False


@dataclass(frozen=True)
class Endpoint:
    kind: str
    zone: str
    key: str
    check: Callable[[], None]
    handoff: str = field(default="", repr=False)
    run_id: str = ""
    policy: tuple[str, int] = (DEFAULT_REVIEW_MODE, 0)
    requested_at: int = field(default_factory=lambda: math.ceil(time.time()))

    @staticmethod
    def routes(args, host, session):
        op = args.get("op")
        if not host:
            return True
        if op == "cancel":
            with store() as state:
                return not any(
                    j["id"] == args.get("id") and j["session"] == session for j in state["jobs"]
                )
        return op not in ("send", "watch") and (
            op != "schedule" or args.get("repeat", "once") == "once" or bool(args.get("target"))
        )

    @property
    def label(self):
        return f"{self.kind} · {self.key[:6]}"

    @classmethod
    def parse(cls, header, check=lambda: None, handoff=""):
        if not header:
            return None
        parts = header.split()
        if len(parts) != 3 or parts[0] not in KINDS or not re.fullmatch("[0-9a-f]{64}", parts[2]):
            raise ValueError("Invalid alert destination.")
        kind, zone, secret = parts
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown device time zone.") from None
        return cls(
            kind,
            zone,
            hashlib.sha256(secret.encode()).hexdigest(),
            check,
            handoff if re.fullmatch("[0-9a-f]{32}", handoff) else "",
        )

    def describe(self):
        return dict(label=self.label, kind=self.kind, zone=self.zone)

    def local_effect(self, item):
        """Explain the resolved effect to the reviewer without storage IDs or UI status."""
        zone = ZoneInfo(self.zone)
        return {
            "destination": f"This {self.kind}, the device that sent the request",
            "effect": f"One local {item['kind']} on this device only",
            "title": item["title"],
            "zone": self.zone,
            "requested_at": datetime.fromtimestamp(self.requested_at, zone).isoformat(),
            "delay_from_request_seconds": item["time"] - self.requested_at,
            "scheduled_for": datetime.fromtimestamp(item["time"], zone).isoformat(),
        }

    def can_read(self, row, shared):
        return shared if row["shared"] else row["target"] == self.key

    def destinations(self, state, shared):
        others = state.get("alert_devices", {}) if shared else {}
        return {**others, self.key: self.describe()}

    def context(self, shared):
        with store() as state:
            devices = self.destinations(state, shared)
        return ", ".join(f"{d['label']} ({d['zone']})" for d in devices.values())

    def prepare(self, state, session, shared, args) -> list[dict]:
        op = args["op"]
        rows = state.get("device_alerts", [])
        if op in ("edit", "cancel"):
            row = next(
                (r for r in rows if r["id"] == args.get("id") and self.can_read(r, shared)), None
            )
            if not row or row.get("status") in ("Cancelled", "Declined"):
                raise ValueError("No matching active device alert.")
            if args.get("target") and args["target"] != row["label"]:
                raise ValueError("Cancel the original alert before moving it.")
            return [change(row, args)]
        if op not in ("alarm", "reminder", "schedule") or args.get("repeat", "once") != "once":
            raise ValueError("Choose a one-time alarm or reminder.")
        devices = self.destinations(state, shared)
        target = args.get("target") or "here"
        if not isinstance(target, str):
            raise ValueError("Choose a device.")
        names = target.casefold().split(",")
        selected = {}
        for name in names:
            name = name.strip()
            if name == "phone":
                name = "iphone"
            matches = [
                key
                for key, d in devices.items()
                if name in (d["label"].casefold(), d["kind"].casefold(), key)
                or (name == "desktop" and d["kind"] in ("Mac", "Linux"))
            ]
            if name in ("here", "this device"):
                matches = [self.key]
            if len(matches) != 1:
                raise ValueError("Choose one exact destination per alert. Check the device names.")
            selected[matches[0]] = devices[matches[0]]
        if len(selected) > 8:
            raise ValueError("Choose up to eight devices.")
        result = []
        for key, d in selected.items():
            kind = "alarm" if op == "alarm" else "reminder"
            if kind == "alarm" and d["kind"] == "Browser":
                raise ValueError("A browser tab cannot ring an alarm. Choose a phone or desktop.")
            record = dict(
                id=str(uuid4()),
                session=session,
                shared=shared,
                origin=self.key,
                target=key,
                label=d["label"],
                zone=d["zone"],
                kind=kind,
                status="Pending",
            )
            result.append(change(record, args, self.requested_at))
        return result

    def run(self, session, shared, args, review, check) -> dict:
        """Resolve once before policy review. Never hold the file lock across approval."""
        with store() as state:
            if args["op"] == "list":
                review(None)
                return {
                    "alerts": [
                        visible(r)
                        for r in state.get("device_alerts", [])
                        if self.can_read(r, shared)
                    ]
                }
            planned = self.prepare(state, session, shared, args)
            originals = [
                r for r in state.get("device_alerts", []) if r["id"] in {p["id"] for p in planned}
            ]
        approved = review([visible(item) for item in planned])
        with store() as state:
            check()
            rows = state.setdefault("device_alerts", [])
            if any(r not in rows for r in originals):
                raise ValueError("Alert changed. Review the current schedule.")
            if not originals:
                current = self.destinations(state, shared)
                for p in planned:
                    if current.get(p["target"], {}).get("zone") != p["zone"]:
                        raise ValueError("Device changed. Try again.")
                # Retries and repeated tool calls must not offer a second native schedule.
                fields = ("session", "shared", "target", "time", "kind", "title")
                for i, item in enumerate(planned):
                    for row in rows:
                        if (
                            not row.get("closed")
                            and row["action"] != "cancel"
                            and all(item[k] == row[k] for k in fields)
                        ):
                            planned[i] = row
                            break
                if len(rows) + sum(p not in rows for p in planned) > LIMIT:
                    raise ValueError("Too many pending device alerts.")
                if (
                    approved
                    and self.handoff
                    and self.run_id
                    and not any(r.get("source_run") == self.run_id for r in rows)
                    and len(planned) == 1
                    and planned[0]["target"] == self.key
                    and planned[0] not in rows
                ):
                    planned[0]["source_run"] = self.run_id
                    planned[0]["handoff"] = dict(
                        token=self.handoff,
                        policy=self.policy,
                        expires=time.time() + 180,
                    )
            for old in originals:
                rows.remove(old)
            rows.extend(p for p in planned if p not in rows)
        result = dict(type="device.alert", alerts=[visible(item) for item in planned])
        pending = [item for item in planned if item["action"]]
        if len(pending) == 1:
            item = pending[0]
            where = f"on {item['label']}"
            if item["target"] == self.key:
                where = {"Browser": "in this tab", "Linux": "on your Linux desktop"}.get(
                    self.kind, f"on your {self.kind}"
                )
            what = "cancellation" if item["action"] == "cancel" else item["kind"]
            if self.handoff and item.get("handoff", {}).get("token") == self.handoff:
                result["next"] = f"I sent the {what} request to {where.partition(' ')[2]}."
            else:
                result["next"] = f"Review and confirm the {what} {where}."
        elif pending:
            result["next"] = "Review and confirm each pending alert on its destination device."
        return result

    def sync(self, args, shared):
        self.check()
        with store() as state:
            if shared and self.kind != "Browser":
                devices = state.setdefault("alert_devices", {})
                if self.key not in devices and len(devices) >= LIMIT:
                    devices.pop(next(iter(devices)))
                devices[self.key] = self.describe()
            rows = state.setdefault("device_alerts", [])
            now = time.time()
            # Bound history without evicting an outstanding local schedule.
            rows[:] = [
                r
                for r in rows
                if r.get("closed", max(r["time"], r.get("confirmed", {}).get("time", 0)))
                > now - 86400
            ]
            action = args["action"]
            for entry in rows:
                if "handoff" in entry and not current_handoff(entry, now):
                    entry.pop("handoff")
            if action != "sync":
                row = next(
                    (r for r in rows if r["id"] == args.get("id") and self.can_read(r, shared)),
                    None,
                )
                if not row:
                    raise ValueError("Alert changed. Review the current schedule.")
                # A declined change gets a new proposal revision, but iOS still
                # holds the last accepted version. Never remove a newer schedule.
                revision = args.get("revision")
                if action == "removed":
                    remove_installation(row, revision, self.key)
                elif (
                    action == "confirm"
                    and revision
                    and row.get("unresolved") == revision
                    and row["target"] == self.key
                ):
                    # A late scheduling receipt leaves the cancellation pending.
                    row.pop("unresolved")
                    row["confirmed"] = {k: row[k] for k in ("title", "at", "time")}
                    row.update(installed=revision, status="Scheduled")
                elif row["revision"] != revision:
                    raise ValueError("Alert changed. Review the current schedule.")
                elif (
                    action == "confirm"
                    and row["target"] == self.key
                    and row["status"] in ("Scheduled", "Cancelled")
                    and not row["action"]
                ):
                    pass  # Receipt already committed before a lost HTTP response.
                elif row.get("closed"):
                    raise ValueError("This alert is closed.")
                elif action in ("edit", "cancel"):
                    target = args.get("target") if action == "edit" else None
                    if target and target != row["target"]:
                        dest = self.destinations(state, shared).get(target)
                        if (
                            not dest
                            or row.get("confirmed")
                            or (
                                args.get("kind", row["kind"]) == "alarm"
                                and dest["kind"] == "Browser"
                            )
                        ):
                            raise ValueError("Choose a compatible destination before confirming.")
                        row.update(target=target, zone=dest["zone"], label=dest["label"])
                        args = {"at": row["at"], **args}
                    row.pop("handoff", None)
                    row.update(change(row, dict(args, op=action)))
                elif row["target"] != self.key:
                    raise ValueError("Confirm on the destination device.")
                elif action == "begin" and row["action"]:
                    if (
                        args.get("handoff")
                        and row.get("handoff", {}).get("token") != args["handoff"]
                    ):
                        raise ValueError("Alert changed. Review the current schedule.")
                    if row.get("busy", 0) > now:
                        raise ValueError("Already confirming this alert.")
                    if row["action"] == "set" and row["time"] <= now:
                        raise ValueError("This alert has expired.")
                    prefs = state["prefs"]
                    if (
                        row["action"] == "set"
                        and row["kind"] == "reminder"
                        and (not prefs["enabled"] or not prefs["reminders"])
                    ):
                        raise ValueError("Reminders are off in Notifications.")
                    row["sound"] = prefs["sound"]
                    row.pop("handoff", None)
                    if row.get("busy"):
                        row["retrying"] = True
                    row["busy"] = now + 90
                elif action == "confirm" and row["action"] and row.get("busy"):
                    if row["action"] == "set":
                        row["confirmed"] = {k: row[k] for k in ("title", "at", "time")}
                        row.update(action="", status="Scheduled", installed=revision)
                    else:
                        row.pop("confirmed", None)
                        row.update(action="", status="Cancelled")
                    row.pop("busy", None)
                    row.pop("unresolved", None)
                    row.pop("retrying", None)
                elif action == "release":
                    # Releasing a retry says nothing about the original installation.
                    if row.pop("retrying", False):
                        row["busy"] = 1
                    else:
                        row.pop("busy", None)
                elif (
                    action == "decline"
                    and row["action"]
                    and not row.get("busy")
                    and not row.get("unresolved")
                ):
                    previous = row.get("confirmed")
                    row.update(
                        previous or {},
                        action="",
                        status="Scheduled" if previous else "Declined",
                        revision=str(uuid4()),
                    )
                else:
                    raise ValueError("This alert is no longer pending.")
                if row["status"] in ("Cancelled", "Declined"):
                    row.setdefault("closed", now)
            return dict(
                me=self.key,
                devices=self.destinations(state, shared),
                alerts=[
                    dict(
                        visible(r),
                        ownRequest=r["origin"] == self.key,
                        **(
                            {"handoff": r["handoff"]["token"]}
                            if r.get("handoff") and r["target"] == self.key
                            else {}
                        ),
                    )
                    for r in rows
                    if self.can_read(r, shared)
                ],
            )


class Attention:
    """Short-lived preference for generic updates. Never transfers scheduled work."""

    def __init__(self):
        self.recent: tuple[Endpoint, bool, float, float] | None = None

    def observe(self, endpoint, host, active, age=0):
        recent = self.recent
        now = time.monotonic()
        last_input = now - max(0, min(age, 90000)) / 1000
        if not active:
            if recent and recent[0].key == endpoint.key:
                self.recent = None
        elif (
            not recent
            or now >= recent[3]
            or last_input >= recent[2]
            or recent[0].key == endpoint.key
        ):
            self.recent = (endpoint, host, last_input, now + 45)

    def current(self):
        recent = self.recent
        if recent and not recent[1] and time.monotonic() < recent[3]:
            endpoint = recent[0]
            try:
                endpoint.check()
            except ValueError:
                return None
            return endpoint.key
        return None
