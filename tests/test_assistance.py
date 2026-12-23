import json
from datetime import datetime, timedelta

import pytest
from playwright.sync_api import expect

from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.tools import assistance, gmail, notifications, tasks

NOW = datetime(2026, 12, 23, 19)
ACCOUNT = "owner@example.org"


@pytest.fixture
def watch(monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    permissions = PermissionRules(tmp_path)

    def run(action="read", now=NOW, **kwargs):
        if action not in ("read", "poll"):
            kwargs.setdefault("revision", run()["revision"])
        if action == "preview":
            kwargs["changes"] = assistance.DEFAULTS | kwargs.pop("changes", {})
        return assistance.handle(dict(action=action, **kwargs), permissions, lambda: now)

    return run


def message(identity, subject) -> dict:
    return {"id": identity, "subject": subject, "from": "Updates <alerts@example.org>"}


@pytest.fixture
def inbox(watch, tmp_path, monkeypatch):
    PermissionRules(tmp_path).approve_gmail("test", ACCOUNT, all_sessions=True)
    messages = [message(str(i), "Product sale today") for i in range(10)]
    messages.extend(
        [
            message("invitation", "Conference invitation"),
            message("paper", "Paper on Personal Agents"),
            message("renewal", "Car insurance update"),
            message("task", "Review today"),
            message("staging", 'ALARM: "staging-api" in West'),
            message("again", 'ALARM: "prod-api" in West'),
            message("prod", 'ALARM: "prod-api" in West'),
            dict(message("draft", "Insurance draft"), labels=["DRAFT"]),
        ]
    )

    def page(*args):
        if args == ("auth", "list"):
            return dict(accounts=[dict(email=ACCOUNT, services=["gmail"])])
        assert args[:5] == ("--account", ACCOUNT, "gmail", "messages", "search")
        assert "--include-body" not in args
        assert args[-1] == 'in:inbox newer_than:2d subject:"reflexio"'
        if "--page=second" in args:
            return dict(messages=messages[8:])
        return dict(messages=messages[:8], nextPageToken="second")

    monkeypatch.setattr(gmail, "_run", page)
    watch("preview", changes=dict(account=ACCOUNT, topics="Personal Agents", subject="reflexio"))
    return messages


@pytest.mark.integration
def test_review_then_deliver_and_recover(watch, inbox):
    assert watch("poll") == {}
    with pytest.raises(ValueError):
        watch("enable")
    result = watch("review")
    assert not result["errors"]
    assert [i["level"] for i in result["items"]] == ["alert"] + ["brief"] * 3 + ["quiet"] * 2 + [
        "ignore"
    ] * 10
    assert watch("poll") == {}
    watch("enable")
    assert notifications.handle({"action": "poll"}, True)["watching"]
    assert watch("poll", NOW.replace(hour=23))["alerts"] == []
    notices = watch("poll")["alerts"]
    assert notices == [dict(kind=k, body="") for k in ["urgent", "briefing"]]
    assert not watch("poll")["alerts"]
    with notifications.store() as state:
        assert "Car insurance" not in json.dumps(state["assistance"])
        state["prefs"].update(previews=True, sound=False)
    inbox.insert(0, message("fixed", 'OK: "prod-api" in West'))
    assert all(i["level"] != "alert" for i in watch("review")["items"])
    inbox.insert(0, message("new", 'ALARM: "prod-api" in West'))
    assert watch("poll")["alerts"] == [dict(kind="urgent", body=inbox[0]["subject"])]
    watch("stop")
    assert watch("poll") == {}
    with pytest.raises(ValueError):
        watch("review")


@pytest.mark.integration
def test_corrections_are_scoped_and_reversible(watch, inbox):
    staging = next(i for i in watch("review")["items"] if "staging" in i["title"])
    old = watch()["revision"]
    corrected = watch("correct", id=staging["id"], kind="ignore")
    assert corrected["rules"] == {}
    with pytest.raises(ValueError, match="Refresh"):
        watch("correct", id=staging["id"], kind="alert", revision=old)
    watch("correct", id=staging["id"], kind="ignore", similar=True)
    inbox[:0] = [message("test2", staging["title"]), message("ok", 'OK: "staging-api" in West')]
    result = watch("review")
    replay = next(i for i in result["items"] if "staging" in i["title"])
    assert replay["id"] != staging["id"] and replay["level"] == "ignore"
    assert result["items"][0]["level"] == "alert"
    watch("forget", id=staging["scope"])
    with pytest.raises(ValueError):
        watch("correct", id=staging["id"], kind="alert")
    with pytest.raises(ValueError):
        watch("correct", id=replay["id"], kind="bogus")
    result = watch("correct", id=replay["id"], kind="snooze")
    assert any(i.get("hidden") == "Snoozed until 20:00" for i in result["items"])
    assert not any(i.get("hidden") for i in watch("review", NOW + timedelta(hours=1))["items"])
    result = watch("correct", id=replay["id"], kind="dismiss")
    assert any(i.get("hidden") for i in result["items"])
    result = watch("correct", id=replay["id"], kind="reset")
    assert not any(i.get("hidden") for i in result["items"])


@pytest.mark.integration
@pytest.mark.parametrize("interrupt", ["stop", "revoke", "disable"])
def test_interrupt_on_page_boundary(watch, inbox, tmp_path, monkeypatch, interrupt):
    watch("review")
    watch("enable")
    called = []

    def read(*args):
        called.append(1)
        if interrupt == "revoke":
            PermissionRules(tmp_path).revoke_gmail(ACCOUNT)
            assistance.revoke(ACCOUNT)
        elif interrupt == "stop":
            watch("stop")
        else:
            notifications.handle({"action": "save", "changes": {"enabled": False}}, True)
        return dict(messages=inbox, nextPageToken="more")

    monkeypatch.setattr(gmail, "account", lambda: ACCOUNT)
    monkeypatch.setattr(gmail, "_run", read)
    with pytest.raises(ValueError, match="Refresh"):
        watch("poll")
    assert called == [1]
    assert watch("poll") == {}


@pytest.mark.integration
def test_incomplete_sources_and_permissions(watch, monkeypatch, tmp_path):
    PermissionRules(tmp_path).approve_gmail("test", ACCOUNT, all_sessions=False)
    for changes in [
        dict(account=ACCOUNT),
        dict(brief="25:00"),
        dict(topics=42),
        dict(subject='x" OR in:anywhere'),
        dict(tasks=False, calendar=False),
    ]:
        with pytest.raises(ValueError):
            watch("preview", changes=changes)
    assert not watch()["accounts"]
    PermissionRules(tmp_path).approve_gmail("test", ACCOUNT, all_sessions=True)
    watch("preview", changes=dict(account=ACCOUNT))
    monkeypatch.setattr(gmail, "account", lambda: "different")
    (tmp_path / "calendars").mkdir()
    (tmp_path / "calendars" / "bad.ics").write_text("broken calendar")
    assert len(watch("review")["errors"]) == 2
    monkeypatch.setattr(gmail, "account", lambda: ACCOUNT)
    monkeypatch.setattr(gmail, "_run", lambda *args: dict(messages=[], nextPageToken="again"))
    assert len(watch("review")["errors"]) == 2
    monkeypatch.setattr(gmail, "_run", lambda *args: {})
    assert len(watch("review")["errors"]) == 2
    (tmp_path / "calendars" / "bad.ics").unlink()
    monkeypatch.setattr(gmail, "_run", lambda *args: dict(messages=None))
    assert not watch("review")["errors"]
    watch("enable")
    PermissionRules(tmp_path).revoke_gmail(ACCOUNT)
    with pytest.raises(ValueError, match="access changed"):
        watch("poll")


@pytest.mark.unit
def test_tasks_and_calendar():
    def item(i, **fields):
        return dict(id=i, title=str(i), revision="v1", done=False, **fields)

    tasks_now = [
        item(1),
        item(2, after=1, due="2026-12-24"),
        item(3, after=1, due="2026-12-23"),
        item(4, flagged=True),
        item(5, due="2026-12-22", priority=9),
        item(6, review_on="2026-12-21"),
        item(7, priority=1, due="2026-12-23", time="19:30"),
        item(8, owner="reflexio"),
        item(9),
    ]
    suggestions = list(assistance.task_items(NOW, tasks_now))
    assert [i["level"] for i in suggestions] == ["alert", "brief", "quiet", "brief", "alert"]
    assert "Blocks 3" in suggestions[0]["reason"]
    tasks_now[2]["done"] = True
    assert list(assistance.task_items(NOW, tasks_now))[0]["level"] == "brief"
    event = dict(
        begins=True, day="2026-12-23", start=20 * 60, all_day=False, title="Flight to Seattle"
    )
    events = [
        event,
        dict(event, begins=False),
        dict(event, start=0),
        dict(event, title=""),
        dict(event, title="Meeting", day="2026-12-24"),
    ]
    items = list(assistance.calendar_items(NOW, events))
    assert [i["level"] for i in items] == ["alert", "ignore", "brief"]
    assert "check-in" in items[0]["step"] and "agenda" in items[2]["step"]


@pytest.mark.browser
@pytest.mark.e2e
def test_assistance_controls(chat_page, monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    tasks.sidebar("create", "Review the quote", fields={"flagged": True})
    tasks.sidebar("create", "File report", fields={"priority": 1, "due": "2020-05-01"})
    with notifications.store() as store:
        store["prefs"].update(quiet=False, brief=False, checks=False, sound=False)
    page = chat_page
    page.add_init_script("""window.notices=[];
    window.reflexioNotifications={
      onOpen(){},onMinimized(){}, onAssistance(fn){ window.reviewNotice=fn; },
      show(session,kind,options){window.notices.push([kind,options.sound,options.preview]);}
    };""")
    page.goto(page.url.split("?")[0].split("#")[0] + "?client=desktop")
    page.set_viewport_size({"width": 375, "height": 680})
    draft = page.locator("#chat textarea")
    draft.fill("/noti")
    page.get_by_role("option", name="/notifications").click()
    page.locator("#chatAssistance").click()
    panel = page.locator("#assistance")

    def click(label):
        panel.get_by_role("button", name=label, exact=True).click()

    def card():
        return panel.locator("section").filter(has_text="Review the quote")

    def adjust():
        card().get_by_text("Adjust").click()

    expect(panel.locator('[name="tasks"]')).to_be_checked()
    panel.locator('[name="tasks"]').uncheck()
    panel.locator('[name="calendar"]').uncheck()
    click("Preview")
    expect(panel).to_contain_text("Choose at least one source")
    click("Refresh")
    panel.locator('[name="brief"]').fill("00:00")
    click("Preview")
    expect(card()).to_be_visible()
    assert panel.evaluate("n=>n.scrollWidth<=n.clientWidth")
    click("Edit")
    click("Cancel")
    adjust()
    card().get_by_label("Delivery").select_option("quiet")
    click("Apply")
    expect(card()).to_contain_text("Just this item")
    adjust()
    click("Undo")
    expect(card()).not_to_contain_text("Just this item")
    adjust()
    card().get_by_label("Delivery").select_option("ignore")
    card().get_by_role("checkbox").check()
    click("Apply")
    panel.get_by_text("Ignored, snoozed or dismissed", exact=False).click()
    expect(card()).to_contain_text("Saved rule")
    panel.get_by_text("Saved rules", exact=True).click()
    click("Remove")
    expect(card()).to_be_visible()
    adjust()
    click("Snooze 1 hour")
    panel.get_by_text("Ignored, snoozed or dismissed", exact=False).click()
    expect(card()).to_contain_text("Snoozed until")
    adjust()
    click("Undo")
    expect(card()).to_be_visible()
    click("Enable assistance")
    expect(panel.locator("[data-mode]")).to_have_text("Enabled")
    page.wait_for_function("notices.length===2")
    assert page.evaluate("notices") == [["urgent", False, ""], ["briefing", False, ""]]
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    draft.fill("Keep this draft")
    page.evaluate("reviewNotice()")
    expect(panel).to_contain_text("Notification attempted")
    adjust()
    click("Dismiss")
    expect(panel).to_contain_text("Ignored, snoozed or dismissed")
    for item in tasks.sidebar("read")["items"]:
        assert not item["done"]
        tasks.sidebar("complete", item_id=item["id"])
    click("Check now")
    expect(panel).to_contain_text("Nothing needs your attention")
    click("Stop")
    expect(panel.locator("[data-mode]")).to_have_text("Off")
    page.keyboard.press("Escape")
    expect(draft).to_have_value("Keep this draft")


@pytest.mark.integration
def test_overnight_quiet_hours_and_undo(watch):
    tasks.sidebar("create", "Flight arrangements", fields={"flagged": True})
    tasks.sidebar("create", "Check the outage", fields={"priority": 1, "due": "2026-12-20"})
    assert watch("preview", changes=dict(brief="23:00", interrupt=True))["brief_time"] == "08:00"
    items = watch("review")["items"]
    watch("enable")
    assert [a["kind"] for a in watch("poll", NOW.replace(hour=23))["alerts"]] == ["urgent"]
    wake = (NOW + timedelta(days=1)).replace(hour=8)
    assert [a["kind"] for a in watch("poll", wake)["alerts"]] == ["briefing"]
    watch("correct", wake, id=items[0]["id"], kind="dismiss")
    watch("correct", wake, id=items[0]["id"], kind="reset")
    assert not watch("poll", wake)["alerts"]
