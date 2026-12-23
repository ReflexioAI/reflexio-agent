"""Provider transports. Consume only calendar identifiers from account discovery."""

import json
import os
import subprocess
from datetime import UTC, date, datetime, timedelta
from time import monotonic, sleep
from urllib.parse import quote

import httpx
import tzlocal

from reflexio_agent.configuration import host_search_path

GRAPH = "https://graph.microsoft.com/v1.0/me/"
GOOGLE = "https://www.googleapis.com/calendar/v3/"
GOG_TIMEOUT = 40


def gog(*args, timeout=GOG_TIMEOUT):
    result = subprocess.run(
        ["gog", "--json", "--no-input", *args],
        cwd="/",
        env={**os.environ, "PATH": host_search_path()},
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    )
    return json.loads(result.stdout or "{}")


def local_accounts():
    try:
        return [
            a["email"]
            for a in gog("auth", "list").get("accounts") or []
            if "calendar" in a["services"]
        ]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


class Client:
    def __init__(self, provider, token):
        self.provider = provider
        self.token = token
        self.ms = provider == "outlook"
        self.root = GRAPH if self.ms else GOOGLE

    def cli(self, *args, **options):
        return gog("--account=" + self.token, "calendar", *args, **options)

    def call(self, url, method="GET", params=None, body=None, etag=None):
        if not url.startswith(GRAPH.removesuffix("me/") if self.ms else GOOGLE):
            raise ValueError("Invalid calendar page")
        headers = {"Authorization": "Bearer " + self.token}
        if self.ms:
            headers["Prefer"] = 'outlook.timezone="UTC"'
        if etag:
            headers["If-Match"] = etag
        response = httpx.request(method, url, params=params, json=body, headers=headers, timeout=25)
        response.raise_for_status()
        return response.json() if response.content else {}

    def pages(self, url, params):
        items = []
        for _ in range(100):
            page = self.call(url, params=params or None)
            items.extend(page["value" if self.ms else "items"])
            if self.ms and page.get("@odata.nextLink"):
                url, params = page["@odata.nextLink"], {}
            elif not self.ms and page.get("nextPageToken"):
                params["pageToken"] = page["nextPageToken"]
            else:
                return items, page.get("@odata.deltaLink" if self.ms else "nextSyncToken", "")
        raise ValueError("Too many calendar pages")

    def calendars(self):
        if self.provider == "gog":
            records = self.cli("calendars", "--all")["calendars"]
        else:
            records, _ = self.pages(
                self.root + ("calendars" if self.ms else "users/me/calendarList"), {}
            )
        result = {}
        for c in records:
            if c.get("accessRole") == "freeBusyReader":
                continue
            primary = bool(c.get("primary") or c.get("isDefaultCalendar"))
            result[c["id"]] = dict(
                owner=c.get("owner", {}).get("address"),
                name=c.get("name") or c.get("summary") or c["id"],
                writable=bool(c.get("canEdit") or c.get("accessRole") in ("owner", "writer")),
                primary=primary,
                selected=primary,
            )
        return result

    def base(self, cid):
        return self.root + "calendars/" + quote(cid, safe="") + "/"

    def changes(self, cid, first, last, cursor, busy=False):
        if busy and self.provider == "google":
            result = self.call(
                GOOGLE + "freeBusy",
                "POST",
                body=dict(timeMin=first, timeMax=last, items=[dict(id=cid)]),
            )["calendars"][cid]
            if result.get("errors"):
                raise ValueError("Availability unavailable")
            return [
                dict(id=b["start"], start=dict(dateTime=b["start"]), end=dict(dateTime=b["end"]))
                for b in result["busy"]
            ], ""
        if busy and self.ms:
            return self.pages(
                self.base(cid) + "calendarView",
                {
                    "startDateTime": first,
                    "endDateTime": last,
                    "$select": "id,start,end,isAllDay,isCancelled,showAs,responseStatus",
                },
            )
        if self.provider == "gog":
            args = ("events", cid, "--max=250", "--all-pages", "--from=" + first, "--to=" + last)
            deadline = monotonic() + GOG_TIMEOUT
            try:
                page = self.cli(*args)
            except subprocess.CalledProcessError as exc:
                # Only retry the event listing. The preceding write may already
                # have committed. `gog exit-codes` reserves 8 for retryable errors.
                if exc.returncode != 8 or deadline - monotonic() <= 1:
                    raise
                # Both reads hold the sync lock. Share the original timeout so
                # a disconnect can still acquire it during a slow refresh.
                sleep(1)
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise
                page = self.cli(*args, timeout=remaining)
            return page.get("events") or [], ""
        if self.ms:
            url = cursor or (
                GRAPH + "calendarView/delta" if not cid else self.base(cid) + "calendarView"
            )
            return self.pages(url, {} if cursor else dict(startDateTime=first, endDateTime=last))
        params = dict(singleEvents="true", maxResults="2500")
        params.update(dict(syncToken=cursor) if cursor else dict(timeMin=first, timeMax=last))
        return self.pages(self.base(cid) + "events", params)

    def write(self, cid, data, old, *, check=None, private=False):
        uid = old.get("id", "")
        method = "DELETE" if not data else "PATCH" if uid else "POST"
        url = self.base(cid) + "events"
        local = self.provider == "gog"
        if uid:
            url += "/" + quote(uid, safe="")
            current = self.cli("get", cid, uid)["event"] if local else self.call(url)
            if not editable(current) or not old["etag"] or version(current) != old["etag"]:
                raise ValueError("Refresh and review the event again.")
        if local:
            args = ["delete" if not data else "update" if uid else "create", cid]
            if uid:
                args.append(uid)
            if data:
                args.extend(
                    ["--summary=" + data["title"], "--from=" + data["start"], "--to=" + data["end"]]
                )
            if private:
                args.append("--visibility=private")
            if check:
                check()
            self.cli(*args, "--send-updates=none", "--force")
            return
        body = None
        if data:
            body = {"subject" if self.ms else "summary": data["title"]}
            for field in ("start", "end"):
                stamp = datetime.fromisoformat(data[field]).astimezone(UTC)
                body[field] = dict(
                    dateTime=(stamp.replace(tzinfo=None) if self.ms else stamp).isoformat(),
                    timeZone="UTC",
                )
            if private:
                body["sensitivity" if self.ms else "visibility"] = "private"
        if check:
            check()
        self.call(url, method, body=body, etag=old.get("etag"))


def version(row):
    return row.get("etag") or row.get("@odata.etag", "")


def editable(row):
    return (
        not any(
            row.get(k)
            for k in (
                "attendees",
                "attendeesOmitted",
                "recurrence",
                "recurringEventId",
                "seriesMasterId",
                "isCancelled",
                "isAllDay",
            )
        )
        and row.get("type", "singleInstance") == "singleInstance"
        and row.get("isOrganizer", True)
        and row.get("organizer", {}).get("self", True)
        and row.get("eventType", "default") == "default"
        and "date" not in row.get("start", {})
    )


def normalize(row, mode):
    free = row.get("transparency") == "transparent" or row.get("showAs") in (
        "free",
        "workingElsewhere",
    )
    if (
        "@removed" in row
        or row.get("isCancelled")
        or row.get("status") == "cancelled"
        or (free and mode == "busy")
        or row.get("responseStatus", {}).get("response") == "declined"
        or any(
            a.get("self") and a.get("responseStatus") == "declined"
            for a in row.get("attendees", [])
        )
    ):
        return None

    def stamp(value):
        if "date" in value:
            return date.fromisoformat(value["date"]).isoformat()
        dt = datetime.fromisoformat(value["dateTime"])
        if not dt.tzinfo:
            from zoneinfo import ZoneInfo

            dt = dt.replace(tzinfo=ZoneInfo(value.get("timeZone", "UTC")))
        return dt.astimezone(UTC).isoformat()

    return dict(
        id=row["id"],
        free=free,
        start=stamp(row["start"]),
        end=stamp(row["end"]),
        title="" if mode == "busy" else (row.get("summary") or row.get("subject") or "")[:200],
        all_day=bool(row.get("isAllDay") or "date" in row["start"]),
        etag=version(row) if mode == "manage" and editable(row) else "",
    )


def update(client, account):
    today = date.today()
    first = today - timedelta(days=today.weekday() + 14)
    end = first + timedelta(days=70)
    window = [
        datetime.combine(d, datetime.min.time()).astimezone().isoformat() for d in (first, end)
    ]
    for cid, c in account["calendars"].items():
        if not c["selected"]:
            c.pop("events", None)
            c.pop("cursor", None)
            continue
        source = "" if client.ms and c["primary"] and account["mode"] != "busy" else cid
        # Older schedule snapshots dropped free events. Rebuild them once so
        # calendar reads do not miss unchanged events on incremental providers.
        cursor = (
            c.get("cursor") if account.get("window") == window and c.get("includes_free") else ""
        )
        try:
            rows, next_page = client.changes(source, *window, cursor, account["mode"] == "busy")
        except httpx.HTTPStatusError as exc:
            if not cursor or exc.response.status_code != 410:
                raise
            cursor = ""
            rows, next_page = client.changes(source, *window, "")
        events = c["events"].copy() if cursor else {}
        for row in rows:
            event = normalize(row, account["mode"])
            if event:
                events[row["id"]] = event
            else:
                events.pop(row["id"], None)
        c.update(events=events, cursor=next_page, includes_free=True)
    account.update(window=window, zone=tzlocal.get_localzone_name())
