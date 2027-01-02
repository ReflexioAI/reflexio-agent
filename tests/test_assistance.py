import json
from datetime import datetime, timedelta
from threading import Event

import httpx
import pytest
from playwright.sync_api import expect

from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.interfaces import apple_push
from reflexio_agent.interfaces.devices import DevicePresence
from reflexio_agent.tools import (
    assistance,
    calendar_accounts,
    calendar_api,
    gmail,
    notifications,
    tasks,
)

NOW = datetime(2026, 12, 23, 19)
ACCOUNT = "owner@example.org"
ORIGINAL_RUN = gmail._run


@pytest.fixture
def watch(monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    permissions = PermissionRules(tmp_path)

    def run(action="read", now=NOW, **kwargs):
        if action not in ("read", "poll"):
            kwargs.setdefault("revision", run()["revision"])
        if action == "preview":
            kwargs["changes"] = assistance.DEFAULTS | kwargs.pop("changes", {})
        result = assistance.handle(dict(action=action, **kwargs), permissions, lambda: now)
        if action == "poll" and result.get("id"):
            return run("confirm", now, id=result["id"])
        return result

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
    watch("correct", id=staging["id"], kind="ignore", similar=True, scope=staging["scope"])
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
    assert not watch("poll").get("alerts")


@pytest.mark.integration
def test_incomplete_sources_and_permissions(watch, monkeypatch, tmp_path):
    PermissionRules(tmp_path).approve_gmail("test", ACCOUNT, all_sessions=False)
    for changes in [
        dict(account=ACCOUNT),
        dict(brief="25:00"),
        dict(tasks=False, calendar=False),
    ]:
        with pytest.raises(ValueError):
            watch("preview", changes=changes)
    assert not watch()["accounts"]
    PermissionRules(tmp_path).approve_gmail("test", ACCOUNT, all_sessions=True)
    for extra in [dict(topics=42), dict(subject='x" OR in:anywhere')]:
        with pytest.raises(ValueError):
            watch("preview", changes=dict(account=ACCOUNT, **extra))
    assert watch("preview", changes={"subject": "ALARM:"})["config"]["subject"] == ""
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


@pytest.fixture
def assistance_page(chat_page, monkeypatch, tmp_path):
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
    return page


@pytest.mark.browser
@pytest.mark.e2e
def test_compact_assistance_preview(assistance_page):
    page = assistance_page
    page.set_viewport_size({"width": 320, "height": 600})
    panel = page.locator("#assistance")
    for n in range(4):
        tasks.sidebar("create", f"Follow up {n}", fields={"flagged": True})
    panel.locator("[name=brief]").fill("10:00")
    panel.get_by_role("button", name="Preview", exact=True).click()
    expect(panel.locator("[data-mode]")).to_have_text("Preview")
    expect(panel.get_by_text("Daily brief · 10:00", exact=True)).to_be_visible()
    expect(panel.get_by_text("File report", exact=True)).to_be_visible()
    expect(panel.locator(".watchItem")).to_have_count(4)  # All urgent plus three brief items.
    expect(panel.get_by_text("More in your brief · 2")).to_be_visible()
    expect(panel.get_by_role("button", name="Dismiss")).to_have_count(0)
    expect(panel.locator("[data-stop]")).to_be_hidden()
    rows = panel.locator(".watchItem > summary")
    rows.first.press("Enter")
    expect(panel.get_by_role("button", name="Dismiss")).to_have_count(1)
    rows.nth(1).click()
    expect(panel.locator(".watchItem[open]")).to_have_count(1)
    assert rows.nth(1).evaluate("el=>el.parentElement.open")
    panel.get_by_text("More in your brief · 2").click()
    expect(rows).to_have_count(6)
    rows.last.click()
    # Installed iPhone clients only defer notification taps for an open editor.
    editors = panel.locator("[data-review] section details[open]")
    expect(editors).to_have_count(0)
    panel.get_by_text("Change delivery", exact=True).last.click()
    choice = panel.get_by_role("combobox", name="Delivery")
    expect(choice).to_have_count(1)
    choice.select_option("ignore")
    expect(editors).to_have_count(1)
    expect(panel.locator("[data-enable]")).to_be_in_viewport()
    assert panel.locator(".watchBody").evaluate("n=>n.scrollWidth<=n.clientWidth")
    panel.get_by_text("More in your brief · 2").click()
    expect(editors).to_have_count(0)
    with notifications.store() as state:
        assert state["assistance"]["mode"] == "preview"
    panel.locator("[data-enable]").click()
    expect(panel.locator("[data-mode]")).to_have_text("Enabled")
    expect(rows).to_have_count(6)


@pytest.mark.browser
@pytest.mark.e2e
def test_assistance_controls(assistance_page):
    page = assistance_page
    draft = page.locator("#chat textarea")
    panel = page.locator("#assistance")

    def click(label):
        panel.get_by_role("button", name=label, exact=True).click()

    def card():
        return panel.locator(".watchItem").filter(has_text="Review the quote")

    def adjust():
        card().get_by_text("Review the quote", exact=True).click()

    expect(panel.locator('[name="tasks"]')).to_be_checked()
    panel.locator('[name="tasks"]').uncheck()
    expect(panel.locator('[name="calendar"]')).to_be_hidden()
    expect(panel.locator('[name="account"]')).to_be_hidden()
    expect(panel).to_contain_text("Gmail is unavailable in demo mode.")
    expect(panel.get_by_role("button", name="Preview")).to_be_disabled()
    expect(panel.get_by_text("Choose at least one source.")).to_be_in_viewport(ratio=1)
    panel.locator('[name="tasks"]').check()
    panel.locator('[name="brief"]').fill("00:00")
    click("Preview")
    expect(card()).to_be_visible()
    assert panel.evaluate("n=>n.scrollWidth<=n.clientWidth")
    click("Edit")
    click("Cancel")
    adjust()
    card().get_by_text("Change delivery").click()
    # Pin the automatic choice for just this item even if its urgency changes later.
    click("Apply")
    expect(card()).to_contain_text("Just this item")
    adjust()
    card().get_by_text("Change delivery").click()
    card().get_by_label("Delivery").select_option("quiet")
    click("Apply")
    panel.get_by_text("Review only · 1", exact=True).click()
    expect(card()).to_contain_text("Just this item")
    adjust()
    click("Undo")
    expect(card()).not_to_contain_text("Just this item")
    adjust()
    card().get_by_text("Change delivery").click()
    card().get_by_label("Delivery").select_option("ignore")
    card().get_by_role("checkbox", name="Set group default").check()
    expect(card().get_by_text("Other items keep their individual settings.")).to_be_visible()
    click("Save rule")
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


@pytest.mark.integration
def test_poll_is_recoverable_until_handoff(watch, inbox, tmp_path):
    watch("review")
    watch("enable")
    permissions = PermissionRules(tmp_path)

    def poll():
        return assistance.handle({"action": "poll"}, permissions, lambda: NOW)

    pending = poll()
    assert pending["id"]
    inbox.insert(0, message("ok", 'OK: "prod-api" in West'))
    confirmed = watch("confirm", id=pending["id"])
    assert [a["kind"] for a in confirmed["alerts"]] == ["briefing"]
    inbox.insert(0, message("new", 'ALARM: "prod-api" in West'))
    pending = poll()
    item = watch("review")["items"][1]
    watch("correct", id=item["id"], kind="dismiss")
    assert not watch("confirm", id=pending["id"])["accepted"]
    pending = poll()
    assert pending["id"]
    watch("stop")
    assert not watch("confirm", id=pending["id"])["accepted"]
    assert poll() == {}


@pytest.mark.integration
def test_delivery_confirmation_is_single_use_and_cancelable(watch, inbox, tmp_path):
    watch("review")
    watch("enable")

    def propose():
        return assistance.handle(
            dict(action="poll"),
            PermissionRules(tmp_path),
            lambda: NOW,
        )["id"]

    token = propose()
    assert not watch("confirm", NOW + timedelta(minutes=1), id=token)["accepted"]
    token = propose()
    with notifications.store() as state:
        state["prefs"]["sound"] = False
    assert not watch("confirm", id=token)["accepted"]
    token = propose()
    assert watch("confirm", id=token)["accepted"]
    assert not watch("confirm", id=token)["accepted"]
    watch("release", id=token)
    assert [a["kind"] for a in watch("poll")["alerts"]] == ["urgent", "briefing"]
    watch("release", id=token)
    assert watch("poll")["alerts"] == []
    inbox.insert(0, message("prod2", 'ALARM: "prod-cache" in West'))
    pending = propose()
    watch("stop")
    assert not watch("confirm", id=pending)["accepted"]


@pytest.mark.integration
def test_revoke_only_mail_and_prevent_duplicate_on_undo(watch, inbox, tmp_path):
    tasks.sidebar("create", "Triage requests", fields={"flagged": True})
    tasks.sidebar("create", "Fix outage", fields={"due": "2026-12-20", "priority": 1})
    result = watch("review")["items"]
    task = next(i for i in result if i["title"] == "Triage requests")
    alert = next(i for i in result if i["title"] == "Fix outage")
    watch("correct", id=task["id"], kind="quiet", similar=True, scope=task["scope"])
    watch("correct", id=task["id"], kind="dismiss")
    watch("enable")
    watch("poll")
    PermissionRules(tmp_path).revoke_gmail(ACCOUNT)
    assistance.revoke(ACCOUNT)
    after = watch("review")
    assert not after["config"]["account"]
    assert after["rules"] == {task["scope"]: "quiet"}
    assert after["items"][1]["hidden"] == "Dismissed"
    watch("correct", id=alert["id"], kind="snooze")
    watch("correct", id=alert["id"], kind="reset")
    assert watch("poll")["alerts"] == []
    watch("correct", id=alert["id"], kind="snooze")
    assert len(watch("poll", NOW + timedelta(hours=1))["alerts"]) == 1


@pytest.mark.integration
def test_similar_rule_cannot_cross_midnight(watch):
    tasks.sidebar("create", "Check order", fields={"due": "2026-12-23"})
    watch("preview")
    item = watch("review")["items"][0]
    with pytest.raises(ValueError, match="group changed"):
        watch(
            "correct",
            NOW + timedelta(days=1),
            id=item["id"],
            kind="ignore",
            similar=True,
            scope=item["scope"],
        )
    assert not watch()["rules"]


@pytest.mark.unit
def test_waiting_and_urgent_prerequisites():
    first = dict(id="one", title="First", priority=1, due="2026-12-22", done=False, revision="a")
    second = dict(first, id="two", title="Next", after="one", due="2026-12-24")
    original = list(assistance.task_items(NOW, [first, second]))[0]
    assert original["level"] == "alert"
    assert (
        list(assistance.task_items(NOW, [first, dict(second, revision="b")]))[0]["id"]
        != original["id"]
    )
    second["due"] = "2026-12-21"
    for unavailable in [
        [],
        [dict(first, paused=True)],
        [dict(first, until="2026-12-25")],
        [dict(first, archived=True)],
    ]:
        assert not list(assistance.task_items(NOW, [*unavailable, second]))
    assert list(assistance.task_items(NOW, [dict(first, done=True), second]))[0]["title"] == "Next"


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("stage, stop", [("poll", True), ("confirm", True), ("confirm", False)])
def test_desktop_handoff_during_setup(assistance_page, stage, stop):
    page = assistance_page
    panel = page.locator("#assistance")
    page.evaluate(
        """stage=>{
        const real=window.fetch;
        window.fetch=async (url,options)=>{
          const response=await real(url,options);
          if(url==="/assistance" && JSON.parse(options.body).action===stage){
            await new Promise(resolve=>window.resumeDelivery=resolve);
          }
          return response;
        };
    }""",
        stage,
    )
    # This handoff includes the daily brief regardless of the runner's local time.
    panel.locator('[name="brief"]').fill("00:00")
    panel.get_by_role("button", name="Preview", exact=True).click()
    panel.get_by_role("button", name="Enable assistance").click()
    page.wait_for_function("!!window.resumeDelivery")
    if not stop:
        panel.get_by_text("Edit", exact=True).click()
        panel.get_by_text("Cancel", exact=True).click()
        page.evaluate("resumeDelivery()")
        page.wait_for_function("notices.length===2")
        return
    panel.get_by_text("Stop", exact=True).click()
    expect(panel.locator("[data-mode]")).to_have_text("Off")
    if stage == "confirm":
        with page.expect_response(
            lambda r: (
                r.url.endswith("/assistance") and r.request.post_data_json["action"] == "release"
            )
        ):
            page.evaluate("resumeDelivery()")
    else:
        page.evaluate("resumeDelivery()")
    panel.get_by_role("button", name="Preview", exact=True).click()
    expect(panel.get_by_text("File report")).to_be_visible()
    expect(panel).not_to_contain_text("Notification attempted")
    assert page.evaluate("notices") == []


@pytest.mark.integration
def test_source_changes_while_poll_returns(watch, tmp_path, monkeypatch):
    tasks.sidebar("create", "Check service", fields=dict(priority=1, due="2026-12-20"))
    events = [dict(day="2026-12-23", start=20 * 60, begins=True, all_day=False, title="Flight")]
    monkeypatch.setattr(assistance.task_calendar, "mirror", lambda *a: (events, "v1"))
    watch("preview")
    watch("review")
    watch("enable")

    def poll():
        return assistance.handle({"action": "poll"}, PermissionRules(tmp_path), lambda: NOW)

    first = poll()
    assert first["id"] and not first["alerts"]
    tasks.sidebar("complete", item_id=tasks.sidebar("read")["items"][0]["id"])
    assert len(watch("confirm", id=first["id"])["alerts"]) == 1
    events[0]["title"] = "New flight"
    next_poll = poll()
    assert next_poll["id"]
    events.clear()
    assert not watch("confirm", id=next_poll["id"])["accepted"]
    assert not poll()["alerts"]


@pytest.mark.integration
def test_status_filter_does_not_block_other_sources(watch, tmp_path, monkeypatch):
    PermissionRules(tmp_path).approve_gmail("test", ACCOUNT, all_sessions=True)
    tasks.sidebar("create", "Review release", fields={"flagged": True})
    watch("preview", changes=dict(account=ACCOUNT, subject="ALARM"))
    review = watch("review")
    assert "recovery" in review["errors"][0]
    assert review["items"][0]["title"] == "Review release"
    monkeypatch.setattr(gmail, "inbox_headers", lambda *args: [])
    assert assistance.status_filter("ALARM prod-api", [message("a", 'ALARM: "prod-api"')])
    assert not assistance.status_filter("alarm-prod-api", [message("b", 'ALARM: "alarm-prod-api"')])
    assert not assistance.status_filter(
        "Alarm maintenance", [message("c", 'ALARM: "Alarm-Maintenance"')]
    )
    for name in ("alarm-prod-api", "Alarm maintenance"):
        watch("preview", changes=dict(account=ACCOUNT, subject=name))
        assert not watch("review")["errors"]


@pytest.mark.integration
def test_confirmation_refresh_and_brief_membership(watch, inbox, tmp_path):
    watch("review")
    watch("enable")
    permissions = PermissionRules(tmp_path)

    def poll():
        return assistance.handle({"action": "poll"}, permissions, lambda: NOW)

    with notifications.store() as state:
        state["prefs"]["previews"] = True
    token = poll()["id"]
    inbox.insert(0, message("new-paper", "Personal Agents"))
    # Confirmation reached the host promptly, then source reads took 25 seconds.
    times = iter([NOW, NOW + timedelta(seconds=25), NOW + timedelta(seconds=25)])
    result = assistance.handle(dict(action="confirm", id=token), permissions, lambda: next(times))
    assert [a["kind"] for a in result["alerts"]] == ["urgent", "briefing"]
    assert "4 to review" in result["alerts"][1]["body"]
    assert not poll()["alerts"]


@pytest.mark.integration
def test_partial_brief_and_urgent_work_survive_missing_source(watch, inbox, tmp_path, monkeypatch):
    tasks.sidebar("create", "Urgent task", fields=dict(priority=1, due="2026-12-20"))
    tasks.sidebar("create", "Important task", fields=dict(flagged=True))
    watch("review")
    watch("enable")
    pending = assistance.handle({"action": "poll"}, PermissionRules(tmp_path), lambda: NOW)
    with monkeypatch.context() as offline:
        offline.setattr(gmail, "account", lambda: "Disconnected")
        current = watch("confirm", id=pending["id"])
        assert current["incomplete"]
        assert [a["kind"] for a in current["alerts"]] == ["urgent", "briefing"]
        assert not watch("poll")["alerts"]
    recovered = watch("poll")
    assert [a["kind"] for a in recovered["alerts"]] == ["urgent", "briefing"]
    assert watch("poll")["alerts"] == []


@pytest.mark.unit
def test_earliest_deadline_reaches_the_actionable_prerequisite():
    first = dict(id="a", title="Research", revision="r1", done=False)
    second = dict(first, id="b", title="Draft", after="a")
    third = dict(first, id="c", title="Submit", after="b", due="2026-12-23")
    later = dict(first, id="d", title="Archive", after="a", due="2026-12-24")

    def check(*items):
        return list(assistance.task_items(NOW, items))

    for items in [(first, second, third, later), (later, third, second, first)]:
        (urgent,) = check(*items)
        assert urgent["title"] == "Research" and urgent["level"] == "alert"
        assert "Blocks Submit" in urgent["reason"]
    (tomorrow,) = check(first, second, dict(third, done=True), later)
    assert tomorrow["level"] == "brief" and tomorrow["id"] != urgent["id"]
    (unblocked,) = check(dict(first, done=True), second, third)
    assert unblocked["title"] == "Draft" and unblocked["level"] == "alert"
    assert not check(first, dict(second, paused=True), third)
    assert not check(first, third)
    assert not check(dict(first, after="b"), second, third)


@pytest.mark.integration
def test_owner_preview_is_bound_to_the_watch(tmp_path, monkeypatch, watch):
    rules = PermissionRules(tmp_path)
    rules.approve_gmail("only", ACCOUNT, all_sessions=False)
    config = assistance.DEFAULTS | dict(account=ACCOUNT, subject="quote")
    active, connected, calls = True, ACCOUNT, []

    def run(*args):
        calls.append(args)
        if args == ("auth", "list"):
            return dict(accounts=[dict(email=connected, services=["gmail"])])
        assert args[1] == ACCOUNT and args[-1].endswith('subject:"quote"')
        return dict(messages=[message("quote", "Insurance quote")])

    def authorize():
        if not active:
            raise PermissionError

    def owner(action, **kwargs):
        args = dict(action=action, **kwargs)
        if action != "read":
            args.setdefault("revision", owner("read")["revision"])
        return assistance.handle(args, rules, lambda: NOW, owner=True, authorize=authorize)

    monkeypatch.setattr(gmail, "_run", run)
    assert not watch("sources")["sources"]["mail"]
    with pytest.raises(PermissionError):
        watch("allow", changes=config)
    assert not calls
    assert owner("sources")["sources"]["mail"] == [ACCOUNT]
    assert calls == [("auth", "list")]
    with pytest.raises(ValueError, match="Gmail access changed"):
        owner("preview", changes=config)
    connected = "someone-else@example.org"
    with pytest.raises(ValueError, match="access changed"):
        owner("allow", changes=config)
    connected = ACCOUNT

    def disconnect():
        nonlocal active
        active = False
        return [dict(email=ACCOUNT, services=["gmail"])]

    with monkeypatch.context() as context:
        context.setattr(gmail, "logins", disconnect)
        with pytest.raises(PermissionError):
            owner("allow", changes=config)
    active = True
    assert owner("read")["mode"] == "off"
    owner("allow", changes=config)
    with pytest.raises(ValueError, match="Gmail access changed"):
        assistance.handle(
            dict(action="review", revision=owner("read")["revision"]), None, owner=True
        )
    assert all(args == ("auth", "list") for args in calls)
    with pytest.raises(PermissionError):
        watch("read")
    assert owner("review")["items"][0]["title"].startswith("Insurance")
    assert not rules.gmail_allowed("other", ACCOUNT)
    assert rules.gmail_allowed("only", ACCOUNT)
    owner("enable")
    assert "alerts" in owner("poll")
    before = owner("read")["revision"]
    owner("stop")
    with pytest.raises(ValueError, match="Refresh"):
        owner("allow", revision=before, changes=config)
    assert not watch()["config"]["account"]
    with pytest.raises(ValueError, match="access changed"):
        watch("preview", changes=config)
    owner("allow", changes=config)
    assistance.revoke(ACCOUNT)
    assert not watch()["config"]["account"]


@pytest.mark.integration
def test_source_discovery_does_not_read_or_expose_records(tmp_path, monkeypatch, watch):
    permissions = PermissionRules(tmp_path)

    def discover():
        return assistance.sources(permissions, True, NOW.date())

    for response in [None, [], {"accounts": [None]}, {"accounts": [{"services": "gmail"}]}]:
        monkeypatch.setattr(gmail, "_run", lambda *args, data=response: data)
        assert discover()["status"] == "unavailable"
    monkeypatch.setattr(gmail, "logins", lambda: [])
    assert discover()["status"] == "missing"
    monkeypatch.setattr(gmail, "logins", lambda: [dict(email=ACCOUNT, services=["gmail"])] * 2)
    assert discover()["status"] == "multiple" and not discover()["mail"]
    monkeypatch.setattr(gmail, "logins", lambda: [{}])
    assert discover()["status"] == "unavailable"
    account = dict(
        provider="gog",
        mode="busy",
        label="private",
        error=True,
        calendars={
            "secret": dict(selected=True, events={"private": {}}),
            "other": dict(selected=False),
        },
    )
    monkeypatch.setattr(assistance.calendar_accounts, "accounts", lambda: dict(a=account))
    folder = tmp_path / "calendars"
    folder.mkdir()
    (folder / "private.ics").write_text("not parsed on setup")
    result = discover()
    assert result["calendars"] == [dict(provider="google", selected=1, busy=True, stale=True)]
    assert result["files"] == 1 and "private" not in json.dumps(result)
    account.clear()
    assert discover()["files"] is None


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["assistance"], indirect=True)
def test_select_gmail_and_review_sources(chat_page):
    page = chat_page
    page.set_viewport_size({"width": 375, "height": 680})
    page.locator("#sidebarToggle").click()
    page.locator("#sidebarSettings").click()
    page.locator("#alertsNav").click()
    page.locator("#settingsAssistance").click()
    panel = page.locator("#assistance")
    expect(panel).to_contain_text(
        "Google Calendar · 1 selected · Availability only · Refresh needed"
    )
    expect(panel).to_contain_text("Outlook · Not connected")
    select = panel.locator("[name=account]")
    expect(select).not_to_be_checked()
    select.check()
    expect(panel.locator("[data-consent]")).to_be_visible()
    panel.locator("[name=calendar]").uncheck()
    panel.get_by_text("More options", exact=True).click()
    panel.locator("[name=subject]").fill("policy")
    assert panel.evaluate("n=>n.scrollWidth<=n.clientWidth")
    panel.get_by_text("Allow and preview", exact=True).click()
    expect(panel.get_by_text("Insurance policy", exact=True)).to_be_visible()
    panel.get_by_text("Enable assistance").click()
    panel.get_by_text("Edit", exact=True).click()
    expect(select).to_be_checked()
    select.uncheck()
    expect(panel.locator("[data-consent]")).to_be_hidden()
    panel.get_by_text("Pause and preview").click()
    expect(panel).to_contain_text("Nothing needs your attention")
    panel.get_by_text("Edit", exact=True).click()
    panel.get_by_text("Stop", exact=True).click()
    expect(select).not_to_be_checked()
    panel.get_by_text("More options", exact=True).click()
    panel.get_by_text("Manage calendars").click()
    expect(page.locator("#calendarCard")).to_be_visible()


@pytest.mark.integration
def test_primary_calendar_consent_and_revocation(tmp_path, monkeypatch, watch):
    rules = PermissionRules(tmp_path)
    config = assistance.DEFAULTS | dict(google=ACCOUNT, tasks=False, calendar=False)
    signed_in = [dict(email=ACCOUNT, services=["calendar"])]
    reads, linked = [], {}
    interrupt = False

    def gog(*args):
        if args == ("auth", "list"):
            return dict(accounts=signed_in)
        reads.append(args)
        if interrupt:
            owner("stop")
        tomorrow = (NOW.date() + timedelta(days=1)).isoformat()
        event = dict(
            id="a", summary="Flight", start=dict(date=tomorrow), end=dict(date="2026-12-25")
        )
        return dict(
            events=[
                event,
                dict(event, id="another"),
                dict(event, id="cancelled", status="cancelled"),
                dict(event, id="declined", attendees=[dict(self=True, responseStatus="declined")]),
            ]
        )

    def owner(action, **kwargs):
        args = dict(action=action, **kwargs)
        if action != "read":
            args.setdefault("revision", owner("read")["revision"])
        return assistance.handle(args, rules, lambda: NOW, owner=True)

    monkeypatch.setattr(calendar_accounts, "accounts", lambda: linked)
    monkeypatch.setattr(gmail, "_run", gog)
    monkeypatch.setattr(calendar_api, "gog", gog)
    old = config | dict(tasks=True)
    del old["google"]
    assert owner("preview", changes=old)["config"]["google"] == ""
    assert owner("sources")["sources"]["google"] == [ACCOUNT]
    assert not watch("sources")["sources"]["google"]
    with pytest.raises(ValueError, match="Allow Google Calendar"):
        owner("preview", changes=config)
    with pytest.raises(ValueError, match="Calendar access changed"):
        owner("allow", changes=dict(config, google="another@example.org"))
    owner("allow", changes=config)
    with pytest.raises(PermissionError):
        watch("read")
    assert not reads
    result = owner("review")
    assert not result["errors"]
    suggestions = result["items"]
    assert [(i["source"], i["title"]) for i in suggestions] == [("Google Calendar", "Flight")] * 2
    assert suggestions[0]["id"] != suggestions[1]["id"]
    assert "another" not in json.dumps(suggestions)
    assert reads[0][:5] == ("--account=" + ACCOUNT, "calendar", "events", "primary", "--all-pages")
    assert reads[0][5].startswith("--from=2026-12-23T00:00:00")
    assert reads[0][6].startswith("--to=2026-12-25T00:00:00")
    owner("enable")
    linked["busy"] = dict(
        provider="google",
        mode="busy",
        primary=ACCOUNT.upper(),
        label="work",
        calendars={},
        error=True,
    )
    assert not owner("sources")["sources"]["google"]
    assert owner("review")["errors"] and len(reads) == 1
    linked["busy"].update(primary="work", calendars={ACCOUNT: dict(selected=False)})
    assert not owner("sources")["sources"]["google"]
    assert owner("review")["errors"] and len(reads) == 1
    linked.clear()
    signed_in[0]["email"] = "another@example.org"
    assert owner("review")["errors"] and len(reads) == 1
    signed_in[0]["email"] = ACCOUNT
    interrupt = True
    with pytest.raises(ValueError, match="Refresh"):
        owner("review")
    assert not watch()["config"]["google"] and watch()["mode"] == "off"
    assert not calendar_accounts.path().exists()
    with notifications.store() as store:
        assert "Flight" not in json.dumps(store) and ACCOUNT not in json.dumps(store)

    signed_in[0]["services"] = ["calendar", "gmail"]
    rules.approve_gmail("test", ACCOUNT, all_sessions=True)
    owner("allow", changes=dict(config, account=ACCOUNT, topics="insurance"))
    owner("stop")
    assert watch()["config"]["account"] == ACCOUNT
    assert watch()["config"]["topics"] == "insurance"
    assert not watch()["config"]["google"]


@pytest.mark.integration
def test_assistance_push_is_separate_and_rechecked(watch, inbox, tmp_path, monkeypatch):
    devices = DevicePresence()
    bearer, key = devices.owner_session()
    code = devices.grants["https", key][0]
    token = "ab" * 32
    with pytest.raises(PermissionError):
        devices.assistance_push(key, "wrong", token)
    with pytest.raises(ValueError):
        devices.assistance_push(key, bearer, "invalid")
    assert devices.assistance_push(key, bearer, token)
    assert not devices.phone_push(key)
    watch("review")
    watch("enable")
    with notifications.store() as store:
        store["prefs"].update(previews=True, tasks=False, sound=False)
    rules = PermissionRules(tmp_path)

    def confirm():
        result = assistance.handle(dict(action="poll"), rules, lambda: NOW)
        receipt = assistance.handle(
            dict(action="confirm", id=result["id"]),
            rules,
            lambda: NOW,
            phones=devices.destinations(),
        )
        assert token not in json.dumps(receipt) and receipt["phone"] == result["id"]
        return receipt["phone"]

    first = confirm()
    watch("release", id=first)
    assert not assistance.claim_phone(first)
    second = confirm()
    attempt = assistance.claim_phone(second)
    assert attempt and not assistance.claim_phone(second)
    assert assistance.phone_current(attempt, NOW)
    assert not assistance.phone_current(attempt, NOW + timedelta(seconds=21))
    assert token not in json.dumps(attempt)
    sent = []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    def capture(self, url, headers, json):
        assert url.endswith("/" + token)
        assert headers["apns-expiration"] == "0"
        assert json["aps"]["category"] == "REFLEXIO_ASSISTANCE"
        assert set(json["aps"]) == {"category", "alert"}
        sent.append(json["aps"]["alert"])
        return httpx.Response(200)

    monkeypatch.setattr(apple_push, "datetime", Clock)
    monkeypatch.setattr(apple_push, "configured", lambda: True)
    monkeypatch.setattr(apple_push, "_provider_token", lambda period: "synthetic")
    monkeypatch.setattr(httpx.Client, "post", capture)
    apple_push.deliver(devices, attempt)
    assert sent == ["An urgent item needs your attention.", "Your daily brief is ready."]
    assert not watch("poll")["alerts"]
    with notifications.store() as store:
        store["prefs"]["reminders"] = False
    apple_push.deliver(devices, attempt)
    with notifications.store() as store:
        store["prefs"]["reminders"] = True
    devices.set_alert_settings(code, False)
    assert not devices.destinations()
    devices.set_alert_settings(code, True)
    assert devices.assistance_push(key, bearer, token)
    apple_push.deliver(devices, attempt)
    assert len(sent) == 2
    watch("release", id=second)
    third = assistance.claim_phone(confirm())
    watch("stop")
    assert third and not assistance.phone_current(third, NOW)
    apple_push.deliver(devices, third)
    assert len(sent) == 2
    devices.forget_owner(bearer)
    assert not devices.destinations()


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["assistance"], indirect=True)
@pytest.mark.parametrize("committed", [False, True])
def test_calendar_choices_and_missing_account(chat_page, committed):
    page = chat_page
    page.set_viewport_size({"width": 320, "height": 600})
    page.locator("#sidebarToggle").click()
    page.locator("#sidebarSettings").click()
    page.locator("#alertsNav").click()
    page.locator("#settingsAssistance").click()
    panel = page.locator("#assistance")
    select = panel.locator("[name=google]")
    expect(select).to_have_value("")
    select.select_option(index=1)
    expect(panel.locator("[data-consent]")).to_be_in_viewport(ratio=1)
    page.set_viewport_size({"width": 667, "height": 375})
    assert panel.locator("[data-google] .watchRow > span").evaluate("n=>n.clientWidth>=150")
    expect(panel.locator("[data-consent]")).to_be_in_viewport(ratio=1)
    page.set_viewport_size({"width": 320, "height": 600})
    assert panel.evaluate("n=>n.scrollWidth<=n.clientWidth")
    panel.locator("[name=calendar]").uncheck()
    panel.get_by_text("Allow and preview", exact=True).click()
    expect(panel).to_contain_text("Google Calendar unavailable")
    expect(panel.locator("[data-consent]")).to_be_hidden()
    expect(panel.locator("[data-enable]")).to_be_hidden()
    panel.locator("[data-edit]").click()
    select.select_option("other@example.org")
    panel.get_by_text("Allow and preview", exact=True).click()
    panel.locator("[data-enable]").click()
    expect(panel.locator("[data-mode]")).to_have_text("Enabled")
    panel.locator("[data-edit]").click()
    expect(select).to_have_value("other@example.org")
    expect(panel.locator("[data-stop]")).to_be_visible()
    page.evaluate(
        """committed=>{
        const fetch = window.fetch;
        window.fetch = async (url, opts)=>{
            if (url !== "/assistance" || JSON.parse(opts.body).action !== "allow")
                return fetch(url,opts);
            const reply = committed && await fetch(url,opts);
            await new Promise(resolve=>window.resumeApproval=resolve);
            return reply || fetch(url, opts);
        };
    }""",
        committed,
    )
    panel.get_by_text("Pause, allow and preview", exact=True).click()
    page.wait_for_function("!!window.resumeApproval")
    with page.expect_response(
        lambda r: r.url.endswith("/assistance") and r.request.post_data_json["action"] == "stop"
    ) as first:
        panel.locator("[data-stop]").click()
    if committed:
        assert first.value.status == 400
        page.evaluate("resumeApproval()")
    else:
        assert first.value.status == 200
        with page.expect_response(
            lambda r: (
                r.url.endswith("/assistance") and r.request.post_data_json["action"] == "allow"
            )
        ) as late:
            page.evaluate("resumeApproval()")
        assert late.value.status >= 400
    expect(panel.locator("[data-mode]")).to_have_text("Off")
    expect(select).to_have_value("")


@pytest.mark.integration
@pytest.mark.parametrize("renew", [False, True])
def test_expired_apple_registration_cannot_clear_new_opt_in(watch, monkeypatch, renew):
    devices = DevicePresence()
    bearer, key = devices.owner_session()
    device = "ab" * 32
    devices.assistance_push(key, bearer, device)
    old = list(devices.destinations())
    calls = []

    def expired(self, url, **kwargs):
        calls.append(url)
        if renew:
            devices.assistance_push(key, bearer, device)
        return httpx.Response(410)

    monkeypatch.setattr(apple_push, "configured", lambda: True)
    monkeypatch.setattr(apple_push, "_provider_token", lambda period: "test")
    monkeypatch.setattr(assistance, "phone_current", lambda attempt, now: True)
    monkeypatch.setattr(httpx.Client, "post", expired)
    apple_push.deliver(devices, dict(destinations=old, kinds=["urgent", "briefing"]))
    assert len(calls) == 1
    assert old[0] not in devices.destinations()
    assert bool(devices.assistance_push(key, bearer)) is renew


@pytest.mark.integration
def test_slow_iphone_does_not_delay_other_phones(watch, monkeypatch):
    devices = DevicePresence()
    slow, fast = "aa" * 32, "bb" * 32
    bearer, key = devices.owner_session()
    devices.assistance_push(key, bearer, slow)
    other_bearer, other_key = devices.owner_session()
    devices.assistance_push(other_key, other_bearer, fast)
    started, completed = Event(), Event()
    sent = {slow: [], fast: []}

    def capture(self, url, headers, json):
        token = url.rsplit("/", 1)[1]
        sent[token].append(json["aps"]["alert"])
        if token == slow:
            started.set()
            assert completed.wait(5), "A slow request blocked the second phone"
        elif len(sent[fast]) == 2:
            assert started.wait(5)
            devices.assistance_push(key, bearer, "")
            completed.set()
        return httpx.Response(200)

    monkeypatch.setattr(apple_push, "configured", lambda: True)
    monkeypatch.setattr(apple_push, "_provider_token", lambda period: "test")
    monkeypatch.setattr(assistance, "phone_current", lambda attempt, now: True)
    monkeypatch.setattr(httpx.Client, "post", capture)
    apple_push.deliver(
        devices, dict(destinations=list(devices.destinations()), kinds=["urgent", "briefing"])
    )
    urgent = "An urgent item needs your attention."
    assert sent == {slow: [urgent], fast: [urgent, "Your daily brief is ready."]}


@pytest.mark.integration
def test_apple_token_rotation_is_bound_to_existing_subscription():
    devices = DevicePresence()
    bearer, key = devices.owner_session()
    token, replacement, other = "aa" * 32, "bb" * 32, "cc" * 32
    original = devices.assistance_push(key, bearer, token)
    assert devices.assistance_push(key, bearer, token, original) == original
    rotated = devices.assistance_push(key, bearer, replacement, original)
    assert rotated and rotated != original
    devices.expire_assistance(original)
    assert devices.assistance_push(key, bearer, token, original) == rotated
    assert devices.destinations() == {rotated: replacement}

    other_bearer, other_key = devices.owner_session()
    active = devices.assistance_push(other_key, other_bearer, other)
    devices.assistance_push(key, bearer, other, rotated)
    assert devices.destinations() == {rotated: replacement, active: other}
    devices.assistance_push(key, bearer, "")
    assert not devices.assistance_push(key, bearer, token, rotated)
    assert devices.destinations() == {active: other}


@pytest.mark.integration
def test_health_recovery_and_no_private_errors(watch, inbox, monkeypatch):
    import subprocess

    from reflexio_agent.configuration import google_cli

    tasks.sidebar("create", "Plan trip", fields=dict(flagged=True))
    ready = watch("review")
    assert all(row["last"] == "2026-12-23T19:00" for row in ready["health"])
    assert next(row for row in ready["health"] if row["source"] == "Gmail")["count"] == 6
    watch("enable")
    now = NOW + timedelta(minutes=2)
    sentinel = "private-query@example.org"
    with monkeypatch.context() as offline:

        def failure(*args, **kwargs):
            raise subprocess.CalledProcessError(1, "gog", stderr="invalid_grant " + sentinel)

        offline.setattr(gmail, "_run", ORIGINAL_RUN)
        offline.setattr(subprocess, "run", failure)
        result = watch("review", now)
        assert "Sign in" in result["errors"][0] and sentinel not in json.dumps(result)
        mail = next(row for row in result["health"] if row["source"] == "Gmail")
        assert mail["last"] == "2026-12-23T19:00" and mail["issue"]
        with notifications.store() as state:
            assert sentinel not in json.dumps(state)
            state["prefs"]["previews"] = True
        assert watch("poll", now)["alerts"] == [
            dict(kind="briefing", body="Partial brief · 1 to review · Plan trip")
        ]
        assert not watch("poll", now)["alerts"]
    recovered = watch("poll", now)
    assert not recovered["incomplete"]
    assert [a["kind"] for a in recovered["alerts"]] == ["urgent", "briefing"]
    assert "Plan trip" not in recovered["alerts"][1]["body"]
    assert not watch("poll", now)["alerts"]
    assert all(row["last"].endswith("19:02") for row in watch("review", now)["health"])
    with notifications.store() as state:
        assert all(
            x not in json.dumps(state["assistance"]["last_success"]) for x in (ACCOUNT, "Plan trip")
        )
    watch("stop")
    with notifications.store() as state:
        assert "last_success" not in state["assistance"]
    for word, hint in [
        ("insufficientPermissions", "permissions"),
        ("keychain", "Unlock"),
        ("quota", "limit"),
        ("dial tcp", "network"),
    ]:
        assert hint in google_cli.read_hint(subprocess.CalledProcessError(1, "gog", stderr=word))
    assert "CLI" in google_cli.read_hint(FileNotFoundError())


@pytest.mark.unit
def test_transient_read_rechecks_before_retry():
    from reflexio_agent.configuration import google_cli

    calls = []

    def read():
        calls.append("read")
        if len(calls) == 1:
            raise gmail.GmailReadError(google_cli.NETWORK)
        return "ok"

    assert assistance._read_source(read, lambda: calls.append("check")) == "ok"
    assert calls == ["read", "check", "read"]
    calls.clear()

    def revoke():
        raise PermissionError

    with pytest.raises(PermissionError):
        assistance._read_source(read, revoke)
    assert calls == ["read"]


@pytest.mark.integration
@pytest.mark.evaluation
def test_personal_matching_is_opt_in_bounded_and_correctable(watch, inbox, tmp_path, monkeypatch):
    from reflexio_agent.tools import assistance_match

    permissions = PermissionRules(tmp_path)

    def owner(action, **kwargs):
        if action != "read":
            kwargs["revision"] = owner("read")["revision"]
        return assistance.handle(
            dict(action=action, **kwargs), permissions, lambda: NOW, owner=True
        )

    inbox.insert(0, message("new", "Predicting when to intervene"))
    config = assistance.DEFAULTS | dict(
        account=ACCOUNT, topics="Personal Agents", local_match=True, subject="reflexio"
    )
    with pytest.raises(PermissionError):
        watch("preview", changes=config)
    owner("preview", changes=config)
    with pytest.raises(PermissionError):
        watch("read")
    calls = []
    result = '{"A":"Personal Agents"}'

    def post(self, url, **kwargs):
        assert str(self.base_url).rstrip("/") == "http://127.0.0.1:11434"
        payload = kwargs["json"]["messages"][-1]["content"]
        assert "prod-api" not in payload and "sale" not in payload and ACCOUNT not in payload
        calls.append(payload)
        return httpx.Response(
            200,
            json={"message": {"content": result}},
            request=httpx.Request("POST", "http://localhost/"),
        )

    monkeypatch.setattr(httpx.Client, "post", post)

    def paper():
        return next(i for i in owner("review")["items"] if i["title"].startswith("Predicting"))

    local = {}
    server = {"endpoint": "https://example.org/v1", "restricted": True}
    catalog = []

    def inventory(endpoint):
        catalog.append(endpoint)
        server["restricted"] = True
        return local

    monkeypatch.setattr(
        assistance_match.model_server, "read_config", lambda: {"model_server": server}
    )
    monkeypatch.setattr(assistance_match.local_setup, "inventory", inventory)
    assert paper()["level"] == "ignore" and not catalog
    server["restricted"] = False
    assert paper()["level"] == "ignore" and not calls
    local[assistance_match.MODEL] = "installed"
    server["restricted"] = False
    assert paper()["level"] == "ignore" and len(catalog) == 2 and not calls
    server["endpoint"] = assistance_match.model_server.OLLAMA
    item = paper()
    assert item["level"] == "brief" and "Personal Agents" in item["reason"]
    assert paper() == item and len(calls) == 1
    owner("correct", id=item["id"], kind="ignore")
    assert paper()["level"] == "ignore"
    assert not any("Predicting" in str(entry) for entry in assistance_match._cache.values())
    inbox.insert(0, message("later", "Unrelated note"))
    for invalid in ("{}", '{"A":"UNKNOWN","B":"NONE"}', "not-json"):
        result = invalid
        assert "Using rules" in owner("review")["matching"]
    assert assistance_match.personalize([], "", "", lambda: None) == "No new candidates"
    owner("stop")
    assert not watch()["config"]["local_match"]


@pytest.mark.integration
def test_remember_phone_is_explicit_revocable_and_not_a_session(tmp_path, monkeypatch):
    from reflexio_agent.interfaces.owner import Owner

    saved = tmp_path / "owner.json"

    def boot():
        return Owner(saved, "https://reflexio.example", DevicePresence())

    owner = boot()
    owner.save(devices={"phone": {"name": "iPhone", "seen": 1}})
    bearer, key = owner.devices.owner_session()
    owner.viewers["phone"] = (bearer, key)

    def register(**args):
        return owner.assistance_push(key, bearer, args)

    token = "cd" * 32
    first, remembered = register(token=token)
    assert not remembered and not boot().destinations()
    with pytest.raises(PermissionError):
        register(remember=True, registration="obsolete")
    with pytest.raises(PermissionError):
        register(token="", remember=True)
    with pytest.raises(PermissionError):
        owner.assistance_push(key, "wrong", {})
    assert register(remember=True, registration=first) == (first, True)
    assert token not in json.dumps(owner.status())
    restarted = boot()
    assert not restarted.sessions and not restarted.viewers
    assert (
        list(restarted.destinations().values()) == [token] and first not in restarted.destinations()
    )
    second, persisted = register(token="ab" * 32, refresh=first)
    assert persisted and list(boot().destinations().values()) == ["ab" * 32]
    owner.expire_assistance(first)
    assert register() == (second, True)
    assert register(remember=False, registration=second) == (second, False)
    assert owner.destinations() and not boot().destinations()
    with monkeypatch.context() as m:

        def failed(**kwargs):
            raise OSError

        m.setattr(owner, "save", failed)
        with pytest.raises(OSError):
            register(remember=True, registration=second)
    register(remember=True, registration=second)
    register(token="")
    assert not boot().destinations()
    third, _ = register(token=token)
    register(remember=True, registration=third)
    owner.expire_assistance(third)
    assert not boot().destinations()
    fourth, _ = register(token=token)
    register(remember=True, registration=fourth)
    new = boot()
    new.remove("phone")
    assert not new.destinations() and not boot().destinations()


@pytest.mark.unit
def test_host_push_file_isolated_from_environment(tmp_path, monkeypatch):
    import os

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    for key in list(os.environ):
        if key.startswith("REFLEXIO_APNS_"):
            monkeypatch.delenv(key)
    (tmp_path / ".env").write_text(
        f"REFLEXIO_APNS_KEY_FILE={tmp_path}/test.p8\nREFLEXIO_APNS_KEY_ID=TEST\nREFLEXIO_APNS_TEAM_ID=TEAM\nREFLEXIO_APNS_ENV=production\n"
    )
    assert not apple_push.configured()
    (tmp_path / "test.p8").touch()
    assert apple_push.configured() and apple_push._settings()["ENV"] == "production"
    monkeypatch.setenv("REFLEXIO_APNS_KEY_ID", "DIFFERENT")
    assert not apple_push.configured()


@pytest.mark.integration
def test_event_starts_while_matching(tmp_path, monkeypatch, watch, inbox):
    now = NOW
    rules = PermissionRules(tmp_path)

    def request(action, **kwargs):
        return assistance.handle({"action": action, **kwargs}, rules, lambda: now, owner=True)

    flight = dict(
        day=now.date().isoformat(),
        begins=True,
        all_day=False,
        start=19 * 60 + 1,
        end=20 * 60,
        title="Flight EV123",
    )
    monkeypatch.setattr(assistance.task_calendar, "mirror", lambda *_: ([flight], []))

    def model(*args):
        nonlocal now
        if slow:
            now += timedelta(minutes=1)
        return {}

    slow = False
    monkeypatch.setattr(assistance.assistance_match, "_matches", model)
    inbox[:] = [message("one", "Random message")]
    config = watch()["config"] | dict(local_match=True)
    rev = request("preview", revision=watch()["revision"], changes=config)["revision"]
    assert request("review", revision=rev)["items"][0]["level"] == "alert"
    request("enable", revision=rev)
    proposal = request("poll")
    slow = True
    assert not request("confirm", id=proposal["id"])["alerts"]


@pytest.mark.unit
def test_matching_uses_only_titles_and_recent_subjects(monkeypatch):
    from reflexio_agent.tools import assistance_match as matcher

    items = list(
        assistance.mail_items(
            assistance.DEFAULTS, [message(str(i), f"Study {i}") for i in range(20)]
        )
    )
    items.append(
        dict(source="Google Calendar", level="alert", title="From private note", cutoff="later")
    )
    assert matcher.personalize(items, "", "rev", lambda: None) == "No new candidates"
    items.append(dict(source="Tasks", level="brief", title="Prepare for exam"))

    def match(interests, mail, revision, check):
        assert interests == ["Prepare for exam"]
        assert [row["title"] for row in mail] == [f"Study {i}" for i in range(16)]
        return {0: 0}

    monkeypatch.setattr(matcher, "_matches", match)
    assert matcher.personalize(items, "", "rev", lambda: None) == "Local matching active"
    assert items[19]["reason"] == "Possible match · Prepare for exam"


@pytest.mark.integration
def test_calendar_discovery_preserves_read_error(watch, monkeypatch):
    import subprocess

    def unavailable(*args):
        raise subprocess.CalledProcessError(1, "gog", stderr="Keychain private@example.org")

    monkeypatch.setattr(calendar_api, "gog", unavailable)
    assert not calendar_api.local_accounts()
    cfg = dict(assistance.DEFAULTS, google=ACCOUNT, calendar=False, tasks=False)
    _, errors, checked = assistance.collect(cfg, lambda: None, lambda: NOW, {})
    assert not checked and errors == {"Google Calendar": "Unlock the host credential store."}


@pytest.mark.integration
def test_partial_brief_reserves_followed_event(watch, monkeypatch):
    event = dict(
        title="Ticket TR98",
        day="2026-12-24",
        begins=True,
        all_day=False,
        start=650,
        end=720,
        occurrence="saved",
    )
    other = event | dict(title="Discussion", occurrence="another")
    config = assistance.DEFAULTS | dict(
        calendar=False, tasks=False, google=ACCOUNT, account=ACCOUNT, reference="TR98"
    )
    watch_state = dict(config=config, records={})
    monkeypatch.setattr(calendar_accounts, "primary_events", lambda *_: [event, other])
    monkeypatch.setattr(gmail, "account", lambda: "disconnected")
    items, errors, _ = assistance.collect(
        config, lambda: None, lambda: NOW, dict(id=assistance.key("saved", event["day"]))
    )
    assert errors and items[0]["pending_update"]
    prefs = notifications.DEFAULTS | dict(previews=True)

    def brief(rows, issues):
        rows = assistance.prepare(watch_state, rows, NOW)
        handoff = assistance.handoff(watch_state, prefs, rows, issues, NOW)
        confirmation: dict = assistance.handoff(
            watch_state, prefs, rows, issues, NOW, handoff["id"]
        )
        return confirmation["alerts"][0]["body"]

    assert brief(items, errors) == "Partial brief · 1 to review · Discussion"
    recovered = list(assistance.calendar_items(NOW, [event, other], "Google Calendar"))
    recovered[0]["title"] = "Boarding pass ready"
    assert brief(recovered, {}) == "1 to review · Boarding pass ready"
    event["title"] = "Other appointment AP456"
    changed, _, _ = assistance.collect(
        config, lambda: None, lambda: NOW, dict(id=assistance.key("saved", event["day"]))
    )
    assert not changed[0].get("pending_update")
