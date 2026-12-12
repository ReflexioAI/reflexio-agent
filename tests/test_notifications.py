from datetime import datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import expect

from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.core.capabilities import Capabilities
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
    for change in ({"limit": 3}, {"start": "25:00"}, {"enabled": 1}, {"start": "08:00"}):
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
def test_brief_and_check_in_limit(clock, monkeypatch):
    items = [dict(id=str(i), title=f"Task {i}", done=False, due="2027-01-06") for i in range(4)]
    items.append(dict(items[0], id="delegated", owner="reflexio"))
    monkeypatch.setattr(alerts.reminders, "sidebar", lambda _: {"items": items})
    assert not call()["alerts"]
    clock.current += timedelta(hours=10)
    assert "4 due" in call()["alerts"][0]["body"]
    items[0]["done"] = True
    for i in (1, 2, 3):
        clock.current += timedelta(hours=3)
        result = call()["alerts"]
        if i < 3:
            assert result[0]["body"].endswith(f"Task {i}")
        else:
            assert not result
    clock.current += timedelta(days=1)

    def offline(_):
        raise ValueError

    monkeypatch.setattr(alerts.reminders, "sidebar", offline)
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
def test_alert_preferences(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    p = chat_page
    sid = p.evaluate("localStorage.session")
    alerts.execute(sid, dict(op="watch", repo="org/test"))
    p.add_init_script("""window.reflexioNotifications = {
      onOpen: f => window.openAlerts=f, onMinimized:()=>{},
      show: (...args) => window.notice=args
    }""")
    p.evaluate("history.replaceState(null,'','/?client=desktop')")
    p.reload()
    p.get_by_role("button", name="Account menu").click()
    p.get_by_role("button", name="Settings", exact=True).click()
    p.locator("#alertsNav").click()
    expect(p.locator("#alertJobs")).to_contain_text("org/test")
    p.locator("#alert-sound").uncheck()
    expect(p.locator("#alert-sound")).to_be_enabled()
    p.locator("#alertTest").click()
    assert p.evaluate("window.notice") == ["", "test", {"sound": False}]
    p.locator("#alert-limit").select_option("1")
    expect(p.locator("#alert-limit")).to_be_enabled()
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
    assert call("read")["prefs"]["limit"] == 1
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
    expect(page.locator("#alertRecover")).to_have_text("Refresh")
    expect(master).to_be_hidden()
    page.locator("#alertRecover").click()
    expect(master).to_be_checked()
    sound = page.locator("#alert-sound")
    master.uncheck()
    expect(master).to_be_enabled()
    expect(sound).to_be_disabled()
    master.check()
    expect(sound).to_be_enabled()
    page.route("**/notifications", lambda r: r.fulfill(status=400, json={}), times=1)
    sound.uncheck()
    expect(sound).to_be_checked()
    expect(sound).to_be_enabled()
    page.locator("#alertRefresh").click()
    expect(master).to_be_enabled()
    expect(master).to_be_checked()
