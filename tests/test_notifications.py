from datetime import datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import expect

from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import notifications as alerts


@pytest.fixture
def clock(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    class Clock(datetime):
        current = datetime(2027, 1, 5, 22)

        @classmethod
        def now(cls, tz=None):
            return cls.current

    monkeypatch.setattr(alerts, "datetime", Clock)
    return Clock


def call(action="poll", **kwargs) -> dict:
    return alerts.handle(dict(action=action, **kwargs), True)


@pytest.mark.unit
def test_alert_policy(clock):
    sid = str(uuid4())
    task = dict(id=sid, kind="finished", body="Private")
    assert not call("task", active=True, **task)["alerts"]
    assert not call("read")["recent"]
    assert not call("task", **task)["alerts"]
    assert call("read")["recent"][0]["body"] == ""
    for change in ({"limit": 1}, {"start": "25:00"}, {"enabled": 1}, {"start": "08:00"}):
        with pytest.raises(ValueError):
            call("save", changes=change)
    clock.current += timedelta(hours=10)
    assert call()["alerts"][0]["session"] == sid
    assert not call()["alerts"]
    call("save", changes={"previews": True, "active": True})
    assert call("task", active=True, **task)["alerts"][0]["body"] == "Private"
    call("save", changes={"enabled": False})
    assert not call()["alerts"]
    with pytest.raises(ValueError):
        alerts.execute(sid, dict(op="send", message="test"))
    for action in ("bad", "remove", "task"):
        with pytest.raises(ValueError):
            call(action, kind="bad", id=sid)
    cap = Capabilities(notifications=True)
    assert 'tool":"notify' in build_system_prompt([], cap)
    assert "/notifications" in build_system_prompt([], cap)
    assert 'tool":"notify' not in build_system_prompt([], cap.delegated())


@pytest.mark.unit
def test_schedules(clock):
    sid = str(uuid4())

    def send(op, **kwargs) -> dict:
        return alerts.execute(sid, dict(op=op, message="Reminder", **kwargs))

    for op, args in (
        ("bad", {}),
        ("schedule", {"at": "2027-01-05T21:30"}),
        ("watch", {"repo": "../bad/path"}),
        ("cancel", {"id": "invalid"}),
    ):
        with pytest.raises(ValueError):
            send(op, **args)
    with pytest.raises(ValueError):
        alerts.execute(sid, dict(op="send", message=" "))
    send("send")
    send("schedule", at="2027-01-05T22:01")
    job = send("schedule", at="2027-01-05T22:05", repeat="hourly")
    assert len(send("list")["jobs"]) == 2
    assert not alerts.execute("elsewhere", dict(op="list"))["jobs"]
    clock.current += timedelta(minutes=1)
    assert call()["alerts"][0]["kind"] == "reminder"
    assert not call()["alerts"]
    clock.current += timedelta(hours=12)
    assert call()["alerts"][0]["kind"] == "digest"
    assert send("list")["jobs"][0]["next"] == "2027-01-06T10:05"
    send("cancel", id=job["id"])
    assert not send("list")["jobs"]


@pytest.mark.unit
def test_brief_covers_current_deadlines_but_not_future_times(clock, monkeypatch):
    items = [dict(id=str(i), title=f"Task {i}", done=False, due="2027-01-06") for i in range(4)]
    items.append(dict(items[0], id="delegated", owner="reflexio"))
    items[1]["time"] = "08:05"
    items[2]["time"] = "08:05"
    items[3]["time"] = "08:10"
    monkeypatch.setattr(alerts.task_store, "sidebar", lambda _: {"items": items})
    assert not call()["alerts"]
    clock.current += timedelta(hours=10)
    assert "4 due" in call()["alerts"][0]["body"]
    clock.current += timedelta(minutes=5)
    result = call()["alerts"]
    assert len(result) == 1 and result[0]["kind"] == "check"
    assert result[0]["body"] == "2 due or overdue · Task 1 · Task 2"
    items[3]["done"] = True
    clock.current += timedelta(minutes=5)
    assert not call()["alerts"]
    clock.current += timedelta(days=1)

    def offline(_):
        raise ValueError

    monkeypatch.setattr(alerts.task_store, "sidebar", offline)
    assert not call()["alerts"]


@pytest.mark.unit
def test_check_ins_follow_deadlines_without_quota(clock, monkeypatch):
    with alerts.store() as state:
        state["prefs"].update(brief=False, limit=1)
        state.update(date="2027-01-06", checked=["old"], retry="2027-01-06T11:00")
    items = [dict(id="old", title="Already sent", done=False, due="2027-01-05")]
    monkeypatch.setattr(alerts.task_store, "sidebar", lambda _: {"items": items})
    assert "limit" not in call("read")["prefs"]
    assert not call()["alerts"]
    clock.current += timedelta(hours=10)
    for i in range(5):
        items.append(dict(id=str(i), title=f"New {i}", done=False, due="2027-01-06"))
        notices = call()["alerts"]
        assert len(notices) == 1 and notices[0]["body"] == f"1 due or overdue · New {i}"
        clock.current += timedelta(minutes=30)
    assert not call()["alerts"]
    items[-1]["time"] = "10:50"
    clock.current += timedelta(minutes=30)
    assert call()["alerts"][0]["body"].endswith("New 4")
    call("save", changes={"checks": False})
    items.append(dict(id="later", title="Later", done=False, due="2027-01-06"))
    clock.current += timedelta(hours=1)
    assert not call()["alerts"]
    call("save", changes={"checks": True})
    assert call()["alerts"][0]["body"].endswith("Later")
    clock.current += timedelta(days=1)
    assert not call()["alerts"]


@pytest.mark.unit
def test_large_group_shows_total_and_rechecks_after_quiet_hours(clock, monkeypatch):
    items = [dict(id=str(i), title=f"Job {i}", done=False, due="2027-01-05") for i in range(8)]
    monkeypatch.setattr(alerts.task_store, "sidebar", lambda _: {"items": items})
    call("save", changes={"brief": False})
    assert not call()["alerts"]
    items[0]["done"] = True
    clock.current += timedelta(hours=10)
    group = call()["alerts"]
    assert len(group) == 1 and group[0]["body"].startswith("7 due")
    assert group[0]["body"].endswith("+2") and "Job 0" not in group[0]["body"]
    clock.current += timedelta(minutes=30)
    assert not call()["alerts"]


@pytest.mark.unit
def test_watch_changes_only_after_activation(clock, monkeypatch):
    responses = iter(["a", "a", "b", None])

    def read(url, **kwargs):
        assert url == "https://api.github.com/repos/org/project/pulls"
        value = next(responses)
        return httpx.Response(
            200 if value else 503,
            request=httpx.Request("GET", url),
            json=[{"number": 1, "updated_at": value}],
        )

    monkeypatch.setattr(alerts.httpx, "get", read)
    call("save", changes={"quiet": False})
    job = alerts.execute(str(uuid4()), dict(op="watch", repo="org/project"))
    assert not call()["alerts"]
    call("toggle", id=job["id"])
    for changed in [False, False, True, False]:
        assert bool(call()["alerts"]) == changed
        clock.current += timedelta(hours=1)
    assert call("read")["jobs"][0]["failed"]
    assert not call("remove", id=job["id"])["jobs"]


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_notification_controls_without_settings(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    session = Session(str(uuid4()))
    job = alerts.execute(session.id, dict(op="watch", repo="org/test"))
    draft = page.locator("#chat textarea")
    draft.fill("/interface remove settings")
    draft.press("Enter")
    with page.expect_navigation():
        page.get_by_role("button", name="Apply", exact=True).click()
    expect(page.locator("#alertsNav")).to_have_count(0)
    page.locator("#agentHost").click()
    page.locator("#showDeviceAlerts").click()
    expect(page.locator("#deviceAlerts")).to_be_visible()
    page.locator("#deviceAlerts").get_by_text("Done").click()
    # A real watch receipt should offer the controls even if the reply omits the command.
    run = str(uuid4())
    session.add(run, "user", "Watch org/test")
    session.add(run, "tool_result", {"tool": "notify", "result": job})
    session.add(run, "assistant", "Review your paused watch.\n\n/interface quiet 19:00-06:00")
    session.add(run, "finished", "complete")
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    expect(page.locator("article").get_by_role("button", name="quiet 19:00-06:00")).to_be_visible()
    page.locator("article").get_by_role("button", name="Notifications").click()
    expect(page.locator("#chatAlerts")).to_contain_text("org/test")
    page.keyboard.press("Escape")
    expect(page.locator("#chatAlerts")).to_be_hidden()
    page.set_viewport_size({"width": 375, "height": 680})
    draft.fill("/noti")
    page.get_by_role("option", name="/notifications").click()
    panel = page.locator("#chatAlerts")
    master = panel.get_by_role("switch", name="Allow notifications")
    reminders = panel.get_by_role("switch", name="Reminders and watches")
    expect(master).to_be_checked()
    master.uncheck()
    expect(reminders).to_be_hidden()
    expect(panel).to_contain_text("org/test")
    expect(panel).to_contain_text("Allow notifications · Off")
    expect(panel.get_by_role("button", name="Enable")).to_be_disabled()
    master.check()
    reminders.uncheck()
    expect(master).to_be_enabled()
    assert not call("read")["prefs"]["reminders"]
    reminders.check()
    expect(master).to_be_enabled()
    # Another tab activated the watch while the dialog was open.
    call("toggle", id=job["id"])
    panel.get_by_role("button", name="Enable", exact=True).click()
    pause = panel.get_by_role("button", name="Pause", exact=True)
    expect(pause).to_be_visible()
    assert call("read")["jobs"][0]["enabled"]
    reminders.uncheck()
    expect(panel).to_contain_text("Reminders and watches · Off")
    pause.click()
    expect(panel.get_by_role("button", name="Enable")).to_be_visible()
    assert not call("read")["jobs"][0]["enabled"]
    panel.locator("summary").click()
    remove = panel.get_by_role("button", name="Remove")
    remove.click()
    page.keyboard.press("Escape")
    expect(remove).to_be_visible()
    remove.click()
    page.locator(".message-popup [value=accept]").click()
    expect(panel).to_contain_text("Nothing here yet")
    assert call("read")["jobs"] == []
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    page.route("**/notifications", lambda r: r.abort(), times=1)
    draft.fill("/notifications")
    page.locator("#chat button[type=submit]").click()
    expect(panel.get_by_role("status")).to_contain_text("Could not load")
    panel.get_by_role("button", name="Refresh").click()
    expect(master).to_be_checked()
    panel.get_by_role("button", name="Close").click()
    expect(draft).to_have_value("")
    page.route("**/notifications", lambda r: r.fulfill(status=403, json={}), times=1)
    draft.fill("/notifications")
    draft.press("Enter")
    expect(panel.get_by_role("status")).to_contain_text("latest local link")


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["linux"], indirect=True)
def test_reopen_notifications_during_save(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    for hour in ("09", "17"):
        alerts.execute(
            str(uuid4()), dict(op="schedule", message="Review", at=f"2099-01-01T{hour}:00")
        )
    draft = page.locator("#chat textarea")
    panel = page.locator("#chatAlerts")
    draft.fill("/notifications")
    draft.press("Enter")
    master = panel.get_by_role("switch", name="Allow notifications")
    expect(master).to_be_checked()
    pending = []
    page.route("**/notifications", lambda r: pending.append(r), times=1)
    with page.expect_request("**/notifications"):
        master.uncheck()
    panel.get_by_role("button", name="Close").click()
    draft.fill("/notifications")
    draft.press("Enter")
    expect(panel.get_by_role("status")).to_contain_text("Loading")
    pending.pop().continue_()
    expect(master).not_to_be_checked()
    rows = panel.locator(".settings-row")
    times = page.evaluate(
        "['09','17'].map(h => new Date('2099-01-01T' + h + ':00').toLocaleString())"
    )
    for i, timestamp in enumerate(times):
        expect(rows.nth(i)).to_contain_text(timestamp)
    rows.last.locator("summary").click()
    rows.last.get_by_role("button", name="Remove").click()
    expect(page.locator(".message-popup")).to_contain_text(times[1])
    page.keyboard.press("Escape")
    assert len(call("read")["jobs"]) == 2


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_alert_preferences(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    p = chat_page
    sid = str(uuid4())
    alerts.execute(sid, dict(op="watch", repo="org/test"))
    call("task", id=sid, kind="finished", body="Completed work")
    recent = call("read")["recent"]
    assert recent and recent[0]["session"] == sid
    p.add_init_script("""window.reflexioNotifications = {
      onOpen: f => window.openAlerts=f, onMinimized:()=>{},
      show: (...args) => window.notice=args
    }""")
    p.evaluate("history.replaceState(null,'','/?client=desktop')")
    p.reload()
    p.get_by_role("button", name="Open settings").click()
    p.locator("#alertsNav").click()
    expect(p.locator("#alertJobs")).to_contain_text("org/test")
    expect(p.get_by_role("heading", name="Recent notifications")).to_have_count(0)
    expect(p.locator("#alertsPage").get_by_role("button", name="Refresh")).to_have_count(0)
    expect(p.locator("#alertPanel")).not_to_contain_text("Task finished")
    fields = p.locator("input:is([type=time], [type=date], [type=datetime-local])")
    for theme, system in (("dark", "light"), ("light", "dark")):
        p.emulate_media(color_scheme=system)
        p.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
        for field in fields.all():
            expect(field).to_have_css("color-scheme", theme)
    p.locator("#alert-enabled").uncheck()
    expect(p.locator("#alert-sound")).to_be_hidden()
    expect(p.locator("#alertJobs")).to_be_visible()
    p.locator("#alert-enabled").check()
    p.locator("#alert-sound").uncheck()
    expect(p.locator("#alert-sound")).to_be_enabled()
    p.locator("#alertTest").click()
    assert p.evaluate("window.notice") == ["", "test", {"sound": False}]
    expect(p.get_by_text("Maximum per day")).to_have_count(0)
    expect(p.locator("#alert-checks")).to_be_hidden()
    p.locator("#alertTypes summary").click()
    p.locator("#alert-checks").uncheck()
    expect(p.locator("#alert-checks")).to_be_enabled()
    p.locator("#alert-start").fill("21:00")
    p.locator("#alert-start").blur()
    expect(p.locator("#alert-start")).to_be_enabled()
    p.locator("#alertJobs > .settings-row > button").first.click()
    expect(p.locator("#alertJobs")).to_contain_text("Pause")
    p.locator("#alertJobs summary").click()
    p.locator("#alertJobs details button").click()
    p.get_by_role("dialog").get_by_text("Remove", exact=True).click()
    expect(p.locator("#alertJobs")).to_contain_text("Nothing here")
    p.evaluate("window.openAlerts('')")
    expect(p.locator("#alert-sound")).not_to_be_checked()
    assert call("read")["recent"] == recent
    assert not call("read")["prefs"]["checks"]
    assert call("read")["prefs"]["start"] == "21:00"


@pytest.mark.unit
def test_quiet_attention_is_superseded_and_empty_brief_is_skipped(clock):
    sid = str(uuid4())
    decision = {"token": "pending"}

    def notify(action, **kwargs):
        return alerts.handle(dict(action=action, **kwargs), True, lambda session: decision)

    notify("task", kind="attention", id=sid, token="pending")
    with alerts.store() as state:
        assert len(state["pending"]) == 1
    decision.clear()
    clock.current += timedelta(hours=10)
    assert not notify("poll")["alerts"]
    decision.update(token="new")
    assert not notify("task", kind="attention", id=sid, token="pending")["alerts"]
    assert notify("task", kind="attention", id=sid, token="new")["alerts"][0]["kind"] == "attention"
    assert not call()["alerts"]
    with alerts.store() as state:
        assert state["briefed"]
    call("save", changes={"start": "09:00", "end": "10:00"})
    clock.current += timedelta(hours=1)
    alerts.execute(sid, {"op": "send", "message": "Only after ten"})
    assert not call()["alerts"]
    clock.current += timedelta(hours=1)
    assert call()["alerts"][0]["body"] == "Only after ten"


@pytest.mark.browser
@pytest.mark.e2e
def test_notification_settings_recover_after_disconnect(chat_page):
    page = chat_page
    page.add_init_script("""window.reflexioNotifications = {
      onOpen: () => {}, onMinimized: () => {}, show: () => {}
    }""")
    page.evaluate("history.replaceState(null, '', '/?client=desktop&picker=12345')")
    page.reload()
    page.get_by_role("button", name="Open settings").click()
    page.route("**/notifications", lambda r: r.fulfill(status=403, json={}))
    page.locator("#alertsNav").click()
    master = page.locator("#alert-enabled")
    expect(page.locator("#alertStatus")).to_contain_text("Reconnect")
    expect(master).to_be_hidden()
    page.evaluate(
        "document.querySelector('#switchAgent').onclick = () => window.openedPicker = true"
    )
    page.get_by_role("button", name="Reconnect", exact=True).click()
    assert page.evaluate("window.openedPicker")
    page.unroute("**/notifications")
    page.route("**/notifications", lambda r: r.abort(), times=1)
    page.locator("#alertsNav").click()
    expect(page.locator("#alertRecover")).to_have_accessible_name("Refresh")
    expect(master).to_be_hidden()
    page.locator("#alertRecover").click()
    expect(master).to_be_checked()
    sound = page.locator("#alert-sound")
    master.uncheck()
    expect(master).to_be_enabled()
    expect(sound).to_be_disabled()
    expect(sound).to_be_hidden()
    expect(page.locator("#alertTest")).to_be_hidden()
    expect(page.locator("#alertJobs")).to_be_hidden()
    master.check()
    expect(sound).to_be_visible()
    page.locator("#alert-quiet").uncheck()
    expect(page.locator("#alert-start")).to_be_hidden()
    expect(page.get_by_label("Morning brief time")).to_be_visible()
    page.locator("#alertTypes summary").click()
    page.locator("#alert-brief").uncheck()
    expect(page.locator("#alert-end")).to_be_hidden()
    page.locator("#alert-quiet").check()
    expect(page.locator("#alert-start")).to_be_visible()
    expect(page.locator("#alert-end")).to_be_visible()
    expect(sound).to_be_enabled()
    # Hold the failed save until Playwright has observed the attempted change.
    pending = []

    def hold_save(route):
        if route.request.post_data_json["action"] == "save":
            pending.append(route)
        else:
            route.continue_()

    page.route("**/notifications", hold_save)
    with page.expect_request(
        lambda r: r.url.endswith("/notifications") and r.post_data_json["action"] == "save"
    ):
        sound.uncheck()
    expect(sound).to_be_disabled()
    pending.pop().fulfill(status=400, json={})
    expect(page.locator("#alertStatus")).to_contain_text("Check your settings")
    expect(sound).to_be_checked()
    expect(sound).to_be_enabled()
    page.locator("#alertsNav").click()
    expect(page.locator("#alertRecover")).to_be_hidden()
    expect(master).to_be_enabled()
    expect(master).to_be_checked()
    # Reopening while a save is pending must keep the panel hidden until
    # the new read completes. The old save cannot re-enable stale controls.
    page.unroute("**/notifications")
    page.route("**/notifications", lambda r: pending.append(r))
    with page.expect_request("**/notifications"):
        master.uncheck()
    page.locator("#alertsNav").click()
    with page.expect_request("**/notifications"):
        pending.pop().continue_()
    expect(master).to_be_hidden()
    pending.pop().continue_()
    expect(master).to_be_visible()
    expect(master).not_to_be_checked()


@pytest.mark.unit
def test_phone_proposal(clock):
    cap = Capabilities(phone_time="2027-01-05T22:00")
    assert "iPhone local time" in build_system_prompt([], cap)
    assert not cap.delegated().phone_time
    args = dict(op="alarm", message="Wake up", at="2027-01-06T08:00")
    assert alerts.phone_proposal(args, cap.phone_time)["status"] == "needs confirmation on iPhone"
    for bad in ({"at": cap.phone_time}, {"at": "invalid"}, {"message": ""}, {"op": "task"}):
        with pytest.raises(ValueError):
            alerts.phone_proposal(args | bad, cap.phone_time)


@pytest.mark.unit
def test_phone_push(clock, monkeypatch, tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    from reflexio_agent.interfaces import apple_push, devices

    registry = devices.DevicePresence()
    state = registry.observe("a" * 32, "", False, scheme="https")
    key = state["connection"]
    token = "ab" * 32
    assert not registry.phone_push(key, token)
    registry.approve(state["code"], True)
    with pytest.raises(ValueError):
        registry.phone_push(key, "bad")
    assert registry.phone_push(key, token) == registry.phone_push(key) == token
    assert not registry.phone_push(key, "")
    registry.phone_push(key, token)
    registry.approve(state["code"], False)
    assert not registry.phone_push(key)
    apple_push.send("invalid")
    path = tmp_path / "test.p8"
    path.write_bytes(
        ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    for field, value in (("KEY_FILE", str(path)), ("TEAM_ID", "TEST"), ("KEY_ID", "TEST")):
        monkeypatch.setenv("REFLEXIO_APNS_" + field, value)
    calls = []

    def post(self, url, *, headers, json):
        calls.append(json)
        assert headers["authorization"].startswith("bearer ")
        return httpx.Response(400)

    monkeypatch.setattr(httpx.Client, "post", post)
    monkeypatch.setattr(apple_push, "datetime", clock)
    apple_push._provider_token.cache_clear()
    apple_push.send(token)
    assert not calls
    clock.current += timedelta(hours=12)
    apple_push.send(token)
    assert calls == [{"aps": {"alert": "Reflexio has a chat update.", "sound": "default"}}]
    apple_push.send(token, attention=True)
    assert calls.pop()["aps"]["alert"] == "Reflexio needs your attention."
    apple_push.send(token, unlock=True)
    assert calls.pop()["aps"]["alert"] == "Unlock your Mac to continue Computer Use."
    apple_push._provider_token.cache_clear()
    path.unlink()
    apple_push.send(token)
    assert len(calls) == 1


@pytest.mark.unit
def test_delegated_desktop_alerts(clock):
    sid = str(uuid4())
    alerts.delegated(sid, "Private", "Ready for review", "Draft")
    assert not call()["alerts"]
    clock.current += timedelta(hours=10)
    (item,) = call()["alerts"]
    assert (item["kind"], item["session"], item["body"]) == ("notice", sid, "")
    assert not call()["alerts"]
    call("save", changes={"previews": True})
    for status in ("Needs approval", "Needs input", "Completed"):
        alerts.delegated(sid, "Check", status, "Result")
        (item,) = call()["alerts"]
        assert item["kind"] == ("finished" if status == "Completed" else "notice")
        assert status in item["body"] and "Result" in item["body"]
    call("save", changes={"tasks": False})
    alerts.delegated(sid, "Check", "Completed", "Result")
    assert call("read")["recent"][0]["body"] == "Check · Completed\nResult"
    assert not call()["alerts"]


@pytest.mark.unit
def test_review_does_not_replace_deadline(clock, monkeypatch):
    day = "2027-01-06"
    items = [dict(id="a", done=False, due=day, time="17:00", review_on=day, title="Draft")]
    monkeypatch.setattr(alerts.task_store, "sidebar", lambda _: {"items": items})
    call("save", changes={"brief": False})
    clock.current += timedelta(hours=10)
    assert call()["alerts"][0]["body"].endswith("Review · Draft")
    clock.current += timedelta(hours=9)
    assert call()["alerts"][0]["body"].endswith("overdue · Draft")


@pytest.mark.unit
def test_calendar_brief_and_checkins(clock, tmp_path):
    cal = tmp_path / "calendars" / "day.ics"
    cal.parent.mkdir()
    cal.write_text(
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:20270106T090000\n"
        "SUMMARY:Demo\nDURATION:PT30M\nEND:VEVENT\nEND:VCALENDAR"
    )
    assert not call()["alerts"]
    clock.current += timedelta(hours=10)
    assert "calendar blocks" in call()["alerts"][0]["body"]
    clock.current += timedelta(minutes=30)
    assert "Prepare" in call()["alerts"][0]["body"]
    assert not call()["alerts"]
    clock.current += timedelta(hours=1)
    assert "Follow up" in call()["alerts"][0]["body"]
    cal.write_text("bad")
    clock.current += timedelta(hours=1)
    assert not call()["alerts"]


@pytest.mark.unit
def test_overnight_alerts_and_partial_calendar(clock, tmp_path):
    folder = tmp_path / "calendars"
    folder.mkdir()
    (folder / "broken.ics").write_text("invalid")
    events = "".join(
        f"BEGIN:VEVENT\nDTSTART:20270106T001500\nSUMMARY:{i}{'x' * 190}"
        "\nDURATION:PT15M\nEND:VEVENT\n"
        for i in range(3)
    )
    (folder / "day.ics").write_text(
        "BEGIN:VCALENDAR\n" + events + "BEGIN:VEVENT\n"
        "DTSTART:20270105T234500\nDURATION:PT35M\nSUMMARY:Overnight\nEND:VEVENT\nEND:VCALENDAR"
    )
    call("save", changes={"quiet": False, "brief": False})
    clock.current = datetime(2027, 1, 5, 23, 45)
    alerts = call()["alerts"]
    assert alerts[0]["kind"] == "digest"
    assert sum(a["body"].count("Prepare") for a in call("read")["recent"]) == 3
    clock.current = datetime(2027, 1, 6, 0, 20)
    assert call()["alerts"][0]["body"] == "Follow up · Overnight"


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_native_settings_cards(chat_page, tmp_path, monkeypatch):
    from reflexio_agent.configuration.permissions import PermissionRules

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    rules = PermissionRules(tmp_path)
    page = chat_page
    page.set_viewport_size({"width": 375, "height": 680})
    session = Session(str(uuid4()))
    run = str(uuid4())
    session.add(run, "user", "Turn off notification sound.")
    session.add(
        run,
        "assistant",
        "Review these choices.\n\n/settings sound off\n\n/settings read.contacts ask\n\n"
        "/settings assistance\n\n/settings voice\n\n/settings notifications\n\n"
        "/settings quiet 23:00-06:00\n\n/settings read.health allow\n\n"
        "/settings update.tasks allow\n\n/settings quiet 22:00-22:00\n\n"
        "/settings credential off\n\n```\n/settings enabled off\n```",
    )
    session.add(run, "finished", "complete")
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    cards = page.locator("article .setting-card")
    expect(cards).to_have_count(7)
    assert call("read")["prefs"]["sound"]
    assert not rules.read()["personal"]
    card = cards.first
    card.get_by_text("Review change").click()
    expect(card).to_contain_text("On → Off")
    card.get_by_text("Cancel").click()
    expect(card).to_contain_text("Cancelled")
    assert call("read")["prefs"]["sound"]
    contact = cards.nth(1)
    contact.get_by_text("Review change").click()
    expect(contact).to_contain_text("Local files")
    assert not rules.read()["personal"]
    rules.set("personal", "read:contacts", "allow")
    contact.get_by_text("Apply").click()
    expect(contact).to_contain_text("changed")
    assert rules.read()["personal"]["read:contacts"] == "allow"
    contact.get_by_text("Review again").click()
    expect(contact).to_contain_text("Allow reading → Ask every time")
    contact.get_by_text("Apply").click()
    expect(contact).to_contain_text("Saved")
    assert rules.read()["personal"]["read:contacts"] == "ask"
    quiet = cards.nth(5)
    quiet.get_by_text("Review change").click()
    expect(quiet).to_contain_text("22:00–08:00 → 23:00–06:00")
    call("save", changes={"sound": False})
    quiet.get_by_text("Apply").click()
    expect(quiet).to_contain_text("changed")
    quiet.get_by_text("Review again").click()
    quiet.get_by_text("Apply").click()
    expect(quiet).to_contain_text("Saved")
    assert call("read")["prefs"]["start"] == "23:00"
    cards.last.get_by_text("Review change").click()
    expect(cards.last).to_contain_text("Choose an available")
    expect(cards.last.get_by_text("Apply")).to_have_count(0)
    cards.last.get_by_text("Review again").click()
    expect(cards.last.locator("option")).to_have_text(["Off", "Ask every time"])
    expect(cards.last.get_by_role("button", name="Apply")).to_be_disabled()
    cards.nth(2).get_by_text("Review assistance").click()
    expect(page.locator("#assistance [name=tasks]")).to_be_checked()
    page.keyboard.press("Escape")
    cards.nth(3).get_by_text("Voice").click()
    expect(page.locator("#voicePage")).to_be_visible()
    page.locator("#back").click()
    cards.nth(4).get_by_text("Notifications").click()
    expect(page.locator("#alert-sound")).not_to_be_checked()
    page.locator("#back").click()
    modal = page.locator("#settingReview")
    draft = page.locator("#chat textarea")
    for command in [
        "sound off",
        "quiet on",
        "read.region allow",
        "previews on",
        "enabled off",
        "tasks off",
    ]:
        draft.fill("/settings " + command)
        draft.press("Enter")
        if command in {"sound off", "quiet on"}:
            if command == "quiet on":
                expect(modal).to_contain_text("23:00–06:00")
            expect(modal.get_by_text("Apply")).to_have_count(0)
        else:
            if command == "read.region allow":
                expect(modal).to_contain_text("Use in every chat")
            if command == "previews on":
                expect(modal).to_contain_text("lock screen")
            if command == "tasks off":
                expect(modal).to_contain_text("Notifications are off.")
            modal.get_by_text("Apply").click()
            expect(modal).to_contain_text("Saved")
        modal.get_by_text("Done").click()
    assert not call("read")["prefs"]["enabled"]
    draft.fill("/settings")
    draft.press("Enter")
    expect(page.locator("#settingsSidebar")).to_be_visible()
