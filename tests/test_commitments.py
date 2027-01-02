import base64
from datetime import datetime, timedelta

import pytest

from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.tools import assistance, calendar_api, commitments, gmail, vault

NOW = datetime(2027, 1, 14, 10, 30)
ADDRESS = "local@example.org"
SENDER = "updates@example.org"
CONFIG = dict(
    assistance.DEFAULTS,
    tasks=False,
    calendar=False,
    google=ADDRESS,
    account=ADDRESS,
    sender=SENDER,
    reference="EV123",
)
EVENT = dict(
    day=NOW.date().isoformat(),
    begins=True,
    all_day=False,
    start=690,
    end=770,
    title="Flight EV123",
    occurrence="original",
)


@pytest.mark.unit
def test_follow_scope(monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    for k, v in [
        ("sender", "bad"),
        ("google", ""),
        ("account", ""),
        ("note", "../file.md"),
        ("reference", "*"),
        ("note", "file.txt"),
    ]:
        with pytest.raises(ValueError):
            commitments.validate({**CONFIG, k: v})
    config = dict(CONFIG, note="Info.md")
    with pytest.raises(ValueError):
        commitments.grant(config, NOW.date())
    root = vault.configure("create")
    assert root
    (root / "Info.md").write_text("One")
    scope = commitments.grant(config, NOW.date())["folder"]

    def read():
        return commitments.note_text(config["note"], scope, lambda: None)

    assert read() == "One"
    assert commitments.note_text("", scope, lambda: None) == ""
    (root / "Info.md").unlink()
    (root / "Info.md").symlink_to(tmp_path / "file")
    with pytest.raises((ValueError, OSError)):
        read()
    root.rename(tmp_path / "moved")
    root.mkdir()
    with pytest.raises(ValueError, match="folder changed"):
        read()
    monkeypatch.setattr(vault, "selected", lambda: None)
    with pytest.raises(ValueError, match="folder changed"):
        read()


@pytest.mark.unit
def test_related_deadlines():
    for note in (
        "Pickup at 18:00. Pickup at 18:30.",
        "Allow 5 min or 20 min.",
        "Allow 9999 min.",
        "Allow 450 min.",
        "It takes 5 min.",
        "Pickup at 01:00.",
        "Pickup at 05:00 PM.",
        "Parking 20 min. Pickup at 18:00.",
    ):
        assert commitments.consequences("17:55", note)[1] == []
    assert commitments.consequences("23:50", "Allow 20 min. Pickup at 23:55.") == ("", [])
    note = "Handoff at 16:20. Allow 20 min. Meeting at 16:30."
    assert commitments.consequences("16:00", note) == ("Ready 16:20", [])
    assert commitments.consequences("16:01", note)[1] == ["handoff 16:20"]
    assert commitments.consequences("16:31", note)[1] == ["handoff 16:20", "meeting 16:30"]
    assert commitments.update_text("boarding pass available", "wrong") is None
    for title in ["Train new staff", "Annual travel budget", "Flight simulator meetup"]:
        assert not commitments.travel(title)
    for title in ["Train to London", "Flight AB 987", "航班AB123", "AB789 LHR → CDG"]:
        assert commitments.travel(title)


def message(n, subject, body="", time=NOW):
    return {
        "from": SENDER,
        "id": f"{n:016x}",
        "labels": ["INBOX"],
        "subject": "EV123 " + subject,
        "body": body,
        "date": time.isoformat(),
    }


@pytest.mark.unit
def test_order_scope_conflicts_and_cache(monkeypatch):
    rows = [
        message(1, "Gate changed to A4", "Confirmed at 09:00"),
        message(2, "Gate changed to B1", "Published 10:20"),
        message(3, "Gate changed to B1", "Issued at 10:22"),
        message(4, "Gate changed to C2", "Published 10:01"),
        message(5, "Gate changed to C2", "Published 11:45"),
        message(6, "cancelled", time=NOW - timedelta(days=1)),
        message(7, "boarding pass available", "Boarding starts at 11:00, Terminal 1, Gate A4."),
        message(8, "cancelled") | {"labels": ["DRAFT"]},
        message(9, "cancelled") | {"from": "spam@wrong.org"},
        message(10, "cancellation policy"),
        message(11, "cancelled") | {"subject": "EV1234 cancelled"},
    ]
    reads = []

    def fetch(account, identity):
        assert account == ADDRESS
        reads.append(identity)
        return next(r for r in rows if r["id"] == identity)

    monkeypatch.setattr(gmail, "watch_message", fetch)

    def scan(data):
        return commitments.describe(
            commitments.updates(CONFIG, data, NOW, lambda: None, "grant1"), ""
        )

    title, alert = scan(rows)
    assert title == "Gate B1 · Boarding 11:00 · Terminal 1"
    assert scan(rows[::-1]) == (title, alert) and len(reads) == 7
    assert scan(rows[:2])[1] == alert
    assert "Gate A4" in scan(rows[6:])[0]
    rows.append(message(12, "gate changed to A4", "Issued at 10:25"))
    assert scan(rows)[1] != scan(rows[:1])[1]
    rows.append(message(13, "gate changed to B3", "Issued at 10:25"))
    with pytest.raises(ValueError, match="Conflicting"):
        scan(rows)
    with pytest.raises(ValueError, match="Too many"):
        scan([rows[0]] * 13)
    with pytest.raises(ValueError, match="Message changed"):
        scan([dict(rows[0], subject="EV123 cancelled")])


@pytest.mark.integration
def test_watch_lifetime_and_revocation(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    rules = PermissionRules(tmp_path)
    root = vault.configure("create")
    assert root
    (root / "Plan.md").write_text("Pickup at 13:00.")
    rows = [message(1, "revised arrival 13:30")]
    events = [EVENT]
    reads = []
    current = NOW

    def run(action, **fields):
        if action not in ("read", "poll", "confirm"):
            fields["revision"] = run("read")["revision"]
        return assistance.handle(dict(action=action, **fields), rules, lambda: current, owner=True)

    def gog(*args):
        if args == ("auth", "list"):
            return {"accounts": [dict(email=ADDRESS, services=["gmail", "calendar"])]}
        if "search" in args:
            return {"messages": rows}
        assert args[3] == "get"
        reads.append(args[4])
        row = next(m for m in rows if m["id"] == args[4])
        return {
            "message": dict(
                id=row["id"],
                internalDate=str(int(NOW.timestamp() * 1000)),
                labelIds=row["labels"],
                payload={
                    "headers": [dict(name=k, value=row[k]) for k in ("from", "subject")],
                    "mimeType": "text/plain",
                    "body": {"data": base64.urlsafe_b64encode(row["body"].encode()).decode()},
                },
            )
        }

    monkeypatch.setattr(gmail, "_run", gog)
    monkeypatch.setattr(calendar_api, "gog", gog)
    monkeypatch.setattr(assistance.calendar_accounts, "primary_events", lambda *_: events.copy())
    with pytest.raises(ValueError):
        gmail.watch_message(ADDRESS, "--bad")
    rows[0]["labels"] = []
    with pytest.raises(ValueError):
        gmail.watch_message(ADDRESS, rows[0]["id"])
    rows[0]["labels"] = ["INBOX"]
    reads.clear()
    run("allow", changes=dict(CONFIG, note="Plan.md"))
    with pytest.raises(PermissionError):
        assistance.handle({"action": "read"}, rules)
    events.append(dict(EVENT, occurrence="different"))
    assert run("review")["errors"] and not reads
    with pytest.raises(ValueError):
        run("enable")
    events.pop()
    received = run("review")
    assert next(r for r in received["health"] if r["source"] == "Event updates")["count"] == 1
    item = received["items"][0]
    assert "pickup" in item["title"]
    current = NOW + timedelta(hours=3)
    with pytest.raises(ValueError, match="ended"):
        run("enable")
    current = NOW
    # A correction can be the first successful collection for this grant.
    run("allow", changes=dict(CONFIG, note="Plan.md", tasks=True))
    reads.clear()
    monkeypatch.setattr(assistance.tasks, "sidebar", lambda *_: dict(items=[]))
    run("correct", id=item["id"], kind="alert")
    run("enable")
    events[0] = dict(EVENT, occurrence="different")
    failed = run("review")
    assert failed["errors"]
    health = next(row for row in failed["health"] if row["source"] == "Event updates")
    assert health["issue"] and health["last"] == NOW.isoformat(timespec="minutes")
    events[0] = EVENT
    proposed = run("poll")
    assert proposed["id"] and len(reads) == 1

    def slow_tasks(*_):
        nonlocal current
        current = NOW + timedelta(hours=3)
        return dict(items=[])

    with monkeypatch.context() as late:
        late.setattr(assistance.tasks, "sidebar", slow_tasks)
        assert not run("confirm", id=proposed["id"])["alerts"]
    current = NOW
    proposed = run("poll")
    assert proposed["id"]
    run("stop")
    assert not run("confirm", id=proposed["id"])["accepted"]
    assert not run("read")["config"]["note"]
    run("allow", changes=CONFIG)
    rows.append(message(2, "cancelled"))

    def interrupt(account, identity):
        run("stop")
        reads.append(identity)
        return rows[0]

    monkeypatch.setattr(gmail, "watch_message", interrupt)
    with pytest.raises(ValueError, match="changed"):
        run("review")
    assert len(reads) == 2


@pytest.mark.unit
def test_window(monkeypatch):
    scope = commitments.grant(CONFIG, NOW.date())

    def scan(now):
        return assistance.followed(CONFIG, scope, [EVENT], [], lambda: now, lambda: None)

    assert scan(NOW - timedelta(days=1)) is None
    assert scan(NOW) is None
    changes: dict = {"place": (NOW, "Platform 15")}
    monkeypatch.setattr(commitments, "updates", lambda *_: changes)
    result = scan(NOW + timedelta(hours=1))
    assert result and result[1]["level"] == "alert"
    changes.clear()
    changes["time"] = (NOW, ("revised arrival", "17:45"))
    assert scan(NOW + timedelta(hours=1)) is None
    result = scan(NOW)
    assert result and result[1]["level"] == "brief"
    assert scan(NOW + timedelta(hours=3)) is None
    assert scan(NOW + timedelta(days=2)) is None
    with pytest.raises(ValueError, match="ended"):
        assistance.followed(
            CONFIG,
            commitments.grant(CONFIG, NOW.date()),
            [EVENT],
            [],
            lambda: NOW + timedelta(hours=3),
            lambda: None,
        )


@pytest.mark.unit
@pytest.mark.parametrize("before", ["second message", "note"])
def test_expire_between_protected_reads(monkeypatch, before):
    scope = commitments.grant(CONFIG, NOW.date())
    rows = [message(71, "revised arrival 14:00")]
    if before == "second message":
        rows.append(message(72, "cancelled"))
    reads = []
    current = NOW

    def fetch(account, identity):
        nonlocal current
        reads.append(identity)
        current = NOW.replace(hour=12, minute=50)
        return rows[0]

    monkeypatch.setattr(gmail, "watch_message", fetch)
    monkeypatch.setattr(vault, "selected", lambda: pytest.fail("Expired note read"))
    with pytest.raises(ValueError, match="ended"):
        assistance.followed(
            dict(CONFIG, note="Plan.md"), scope, [EVENT], rows, lambda: current, lambda: None
        )
    assert reads == [rows[0]["id"]]


@pytest.mark.unit
def test_ambiguous_offers():
    notice = message(1, "booking confirmed")
    other = dict(notice, subject="CX123 booking confirmation")
    assert dict(commitments.offers([EVENT], [notice, notice])) == {
        0: dict(reference="EV123", sender=SENDER)
    }
    for events, messages in (
        ([EVENT, dict(EVENT, occurrence="second")], [notice]),
        ([dict(EVENT, title="EV123 to CX123")], [notice, other]),
        ([dict(EVENT, all_day=True)], [notice]),
        ([dict(EVENT, begins=False)], [notice]),
        ([dict(EVENT, title="EV123-2")], [notice]),
        ([EVENT], [notice, {**notice, "from": "different@example.org"}]),
        ([EVENT], [{**notice, "from": "not-an-address"}]),
        ([EVENT], [{**notice, "labels": ["INBOX", "DRAFT"]}]),
        ([EVENT], [message(1, "booking confirmed click now")]),
        ([dict(EVENT, title="Intro")], [dict(notice, subject="Intro booking confirmed")]),
    ):
        assert not list(commitments.offers(events, messages))


@pytest.mark.integration
def test_consent_is_bound_to_current_match(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    rules = PermissionRules(tmp_path)
    when = NOW
    events = [EVENT]
    rows = [message(1, "appointment confirmed"), message(2, "room changed to 303")]
    reads = []

    def run(action, **fields):
        if action != "read":
            fields["revision"] = run("read")["revision"]
        return assistance.handle(dict(action=action, **fields), rules, lambda: when, owner=True)

    def read(account, identity):
        reads.append(identity)
        return rows[1]

    monkeypatch.setattr(assistance, "sources", lambda *_: dict(mail=[ADDRESS], google=[ADDRESS]))
    monkeypatch.setattr(assistance.calendar_accounts, "primary_events", lambda *_: events.copy())
    monkeypatch.setattr(gmail, "inbox_headers", lambda *_: rows)
    monkeypatch.setattr(gmail, "watch_message", read)
    run("allow", changes=CONFIG | commitments.EMPTY)
    offer = next(i["offer"] for i in run("review")["items"] if i.get("offer"))
    token = offer["id"]
    run("enable")
    run("poll")
    with pytest.raises(PermissionError):
        assistance.handle(dict(action="follow", id=token), rules)
    events[0] = dict(EVENT, end=805)
    with pytest.raises(ValueError, match="Match changed"):
        run("follow", id=token)
    events[0] = EVENT
    rows[0]["from"] = "different@example.org"
    with pytest.raises(ValueError, match="Match changed"):
        run("follow", id=token)
    rows[0]["from"] = SENDER
    with pytest.raises(ValueError, match="Match changed"):
        run("follow", id="stale")
    assert not reads
    grant = run("follow", id=token, changes=dict(sender="other@example.org", note="Private.md"))
    assert grant["config"] == CONFIG
    with pytest.raises(ValueError, match="changed"):
        run("follow", id=token)
    proposal = run("poll")
    assert reads == [rows[1]["id"]]
    assert run("unfollow")["mode"] == "live"
    assert not run("confirm", id=proposal["id"])["accepted"]
    with pytest.raises(ValueError, match="changed"):
        run("unfollow")
    run("review")
    assert len(reads) == 1
    run("follow", id=token)
    assert "Room 303" in run("review")["items"][0]["title"]
    assert len(reads) == 2
    when = NOW.replace(hour=12, minute=50)
    assert run("review")["config"] == CONFIG | commitments.EMPTY
    assert len(reads) == 2

    when = NOW

    def cancel(*_):
        run("stop")
        return rows

    monkeypatch.setattr(gmail, "inbox_headers", cancel)
    with pytest.raises(ValueError, match="changed"):
        run("follow", id=token)
    assert run("read")["mode"] == "off" and len(reads) == 2
