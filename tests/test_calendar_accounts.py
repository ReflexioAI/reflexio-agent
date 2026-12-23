import subprocess
from datetime import date, timedelta
from threading import Thread
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from playwright.sync_api import expect

from reflexio_agent.tools import calendar_accounts as ca
from reflexio_agent.tools import calendar_api as api
from reflexio_agent.tools import calendar_auth as auth
from reflexio_agent.tools import day_plan


@pytest.fixture(autouse=True)
def profile(monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_MICROSOFT_CLIENT_ID", "desktop")
    monkeypatch.setenv("REFLEXIO_GOOGLE_CLIENT_ID", "desktop")
    monkeypatch.setenv("REFLEXIO_GOOGLE_CLIENT_SECRET", "test")
    monkeypatch.setattr(api, "gog", lambda *args: {})
    monkeypatch.setattr(auth, "credential", lambda *args: "stored")


@pytest.mark.integration
@pytest.mark.parametrize("provider", ["google", "outlook"])
def test_oauth(provider, monkeypatch):
    replies = []
    workers = []

    def browser(url):
        params = parse_qs(urlsplit(url).query)
        assert params["code_challenge_method"] == ["S256"]

        def reply():
            for state in ("incorrect", params["state"][0]):
                response = httpx.get(
                    params["redirect_uri"][0], params=dict(state=state, code="ok"), trust_env=False
                )
                replies.append(response.status_code)

        workers.append(Thread(target=reply))
        workers[-1].start()

    def post(url, data, timeout):
        assert data["client_id"] == "desktop"
        assert data.get("refresh_token") == "stored" or data["code_verifier"]
        return httpx.Response(
            200,
            json=dict(access_token="abc", refresh_token="xyz"),
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(auth.webbrowser, "open", browser)
    monkeypatch.setattr(httpx, "post", post)
    assert auth.authorize(provider, "read")["access_token"] == "abc"
    workers[0].join()
    assert replies == [400, 200]
    assert auth.refresh(dict(provider=provider, key="id")) == "abc"
    monkeypatch.delenv("REFLEXIO_GOOGLE_CLIENT_SECRET")
    with pytest.raises(ValueError):
        auth.authorize("google", "busy")


def sample() -> dict:
    day = date.today().isoformat()
    return dict(
        id="one",
        summary="Focus",
        etag="v",
        start=dict(dateTime=day + "T09:00:00Z"),
        end=dict(dateTime=day + "T09:30:00Z"),
    )


@pytest.mark.integration
@pytest.mark.parametrize("ms", [False, True])
def test_provider_pages_and_writes(ms, monkeypatch):
    client = api.Client("outlook" if ms else "google", "abc")
    with pytest.raises(ValueError):
        client.call("https://invalid.example")
    row = sample()
    source = (
        dict(id="x", isDefaultCalendar=True, canEdit=True)
        if ms
        else dict(id="x", primary=True, accessRole="owner")
    )
    pages = (
        [{"value": [source], "@odata.nextLink": api.GRAPH + "more"}, {"value": []}]
        if ms
        else [{"items": [source], "nextPageToken": "more"}, {"items": []}]
    )
    cursor = api.GRAPH + "delta" if ms else "cursor"
    first = (
        {"value": [row], "@odata.deltaLink": cursor}
        if ms
        else {"items": [row], "nextSyncToken": cursor}
    )
    pages.extend(
        [
            first,
            {"value": [{"@removed": {}, "id": "one"}], "@odata.deltaLink": cursor}
            if ms
            else {"items": [dict(id="one", status="cancelled")], "nextSyncToken": cursor},
            410,
            first,
        ]
    )
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        page = pages.pop(0) if pages else row
        return httpx.Response(
            410 if page == 410 else 200, request=httpx.Request(method, url), json=page
        )

    monkeypatch.setattr(httpx, "request", request)
    a: dict = dict(mode="manage", calendars=client.calendars())
    c = a["calendars"]["x"]
    api.update(client, a)
    assert c["cursor"] == cursor
    old = c["events"]["one"]
    api.update(client, a)
    assert not c["events"]
    api.update(client, a)
    assert c["events"]["one"] == old
    data = dict(old, title="Revised")
    client.write("x", data, {})
    assert calls[-1][0] == "POST"
    client.write("x", data, old)
    assert calls[-1][0] == "PATCH" and calls[-1][-1]["headers"]["If-Match"] == "v"
    client.write("x", {}, old)
    assert calls[-1][0] == "DELETE"
    with pytest.raises(ValueError):
        client.write("x", {}, dict(old, etag="stale"))
    a["mode"] = "busy"
    c.pop("cursor")
    pages.append(
        {"value": [row]}
        if ms
        else {
            "calendars": {
                "x": {"busy": [dict(start=row["start"]["dateTime"], end=row["end"]["dateTime"])]}
            }
        }
    )
    api.update(client, a)
    assert next(iter(c["events"].values()))["title"] == ""
    assert not api.editable(dict(row, attendees=[{}]))
    assert not api.normalize(dict(row, showAs="free"), "busy")
    all_day = api.normalize(
        dict(row, start={"date": "2026-01-01"}, end={"date": "2026-01-02"}), "read"
    )
    assert all_day and all_day["all_day"]


@pytest.mark.unit
def test_retry_only_transient_calendar_reads(monkeypatch):
    client = api.Client("gog", "test")
    retry = subprocess.CalledProcessError(8, "gog")
    events = [sample()]
    cli = Mock(side_effect=[retry, {"events": events}])
    monkeypatch.setattr(client, "cli", cli)
    monkeypatch.setattr(api, "sleep", Mock())
    monkeypatch.setattr(api, "monotonic", Mock(side_effect=[0, 31, 32]))
    rows, _ = client.changes("calendar", "start", "end", "")
    assert rows == events
    assert cli.call_args_list[0].args == cli.call_args_list[1].args
    assert cli.call_args.kwargs == {"timeout": 8}
    assert "--all-pages" in cli.call_args.args and "--max=250" in cli.call_args.args

    monkeypatch.setattr(api, "monotonic", lambda: 0)
    cli.reset_mock()
    cli.side_effect = subprocess.CalledProcessError(6, "gog")
    with pytest.raises(subprocess.CalledProcessError):
        client.changes("calendar", "start", "end", "")
    cli.assert_called_once()

    cli.reset_mock()
    cli.side_effect = retry
    with pytest.raises(subprocess.CalledProcessError):
        client.changes("calendar", "start", "end", "")
    assert cli.call_count == 2

    cli.reset_mock()
    with pytest.raises(subprocess.CalledProcessError):
        client.write("calendar", dict(title="Test", start="start", end="end"), {}, private=True)
    cli.assert_called_once()
    assert cli.call_args.args[0] == "create"


@pytest.mark.unit
@pytest.mark.parametrize("times", [[0, 39.5], [0, 38, 41]])
def test_calendar_retry_exhausted_budget(monkeypatch, times):
    client = api.Client("gog", "test")
    cli = Mock(side_effect=subprocess.CalledProcessError(8, "gog"))
    monkeypatch.setattr(client, "cli", cli)
    monkeypatch.setattr(api, "sleep", Mock())
    monkeypatch.setattr(api, "monotonic", Mock(side_effect=times))
    with pytest.raises(subprocess.CalledProcessError):
        client.changes("calendar", "start", "end", "")
    cli.assert_called_once()


@pytest.mark.integration
def test_connected_planner(monkeypatch, caplog):
    calls = []

    def cli(*args):
        calls.append(args)
        if args[0] == "auth":
            return dict(accounts=[dict(email="local", services=["calendar"])])
        if args[2] == "calendars":
            return dict(calendars=[dict(id="a", primary=True, accessRole="owner"), dict(id="b")])
        if args[2] == "get":
            return dict(event=sample())
        return dict(events=[sample()])

    monkeypatch.setattr(api, "gog", cli)

    def run(action, **kw):
        return ca.handle(dict(action=action, **kw))

    assert run("list")["local"] == ["local"]
    params = dict(provider="gog", login="local", mode="read")
    a = run("connect", **params)["accounts"][0]
    assert not ca.targets()
    key = a["key"]
    with pytest.raises(ValueError):
        run("select", key=key, selected=[])
    run("select", key=key, selected=["a", "b"])
    params.update(mode="manage")
    a = run("connect", **params)["accounts"][0]
    key = a["key"]
    assert len(run("list")["accounts"]) == 1
    run("select", key=key, selected=["a"])
    assert ca.targets()[0]["key"] == key
    entry = ca.availability(date.today() - timedelta(days=1), 3, False)[0]
    assert entry["title"] == "Focus"
    today = date.today().isoformat()
    payload = dict(
        key=key,
        calendar="a",
        title="New",
        start=today + "T11:00",
        end=today + "T11:30",
        reference=entry["reference"],
    )
    with pytest.raises(ValueError):
        run("write", operation="create", **payload)
    for op in ("create", "edit", "cancel"):
        run("write", operation=op, confirmed=True, **payload)
    assert {call[2] for call in calls if len(call) > 2} >= {"create", "update", "delete"}
    assert day_plan.plan([], dict(days=7))["snapshot"]
    run("poll")

    def fail(*args):
        raise subprocess.CalledProcessError(6, "private command", stderr="private provider output")

    monkeypatch.setattr(api, "gog", fail)
    assert run("sync", key=key)["accounts"][0]["error"]
    assert "Calendar sync failed (CalledProcessError, exit 6)" in caplog.text
    assert "private" not in caplog.text
    with pytest.raises(ValueError):
        day_plan.plan([], {})
    assert not ca.availability(date.today(), 1, True)
    run("disconnect", key=key)
    assert not ca.accounts()


@pytest.mark.integration
def test_native_connection(monkeypatch):
    monkeypatch.setattr(
        auth, "authorize", lambda *args: dict(access_token="access", refresh_token="r")
    )
    monkeypatch.setattr(
        api.Client,
        "calendars",
        lambda self: {
            "a": dict(name="Test", owner="Me", primary=True, selected=True, writable=False)
        },
    )
    monkeypatch.setattr(api.Client, "changes", lambda *args: ([], ""))
    monkeypatch.setattr(auth, "refresh", lambda a: "access")
    for provider in ("google", "outlook"):
        ca.handle(dict(action="connect", provider=provider, mode="read"))
    store = ca.accounts()
    assert len(store) == 2
    for a in store.values():
        a["updated"] = 0
    ca.tasks._save(ca.path(), store)

    class Stop:
        stopped = False

        def is_set(self):
            return self.stopped

        def wait(self, interval):
            self.stopped = True

    ca.watch(Stop())
    for a in ca.accounts().values():
        assert a["updated"]
        ca.handle(dict(action="disconnect", key=a["key"]))


@pytest.mark.browser
@pytest.mark.e2e
def test_calendar_settings_and_editor(chat_page):
    page = chat_page
    actions = []

    def respond(route):
        args = route.request.post_data_json
        actions.append(args)
        account = dict(
            key="one",
            label="Work",
            provider="outlook",
            mode="manage",
            updated=10,
            calendars=[
                dict(id="a", name="Team", selected=True),
                dict(id="b", name="Other", selected=False),
            ],
        )
        route.fulfill(
            json=dict(
                accounts=[] if args["action"] in ("list", "disconnect") else [account],
                providers=["outlook"],
                local=[],
            )
        )

    page.route("**/calendars", respond)
    page.on("dialog", lambda d: d.accept())
    q = page.locator
    q("#sidebarSettings").click()
    q("#tasksNav").click()
    q("#calendarMode").select_option("manage")
    expect(q("#calendarSource")).to_be_hidden()
    q("#calendarConnect").click()
    q("#calendarAccounts summary").click()
    expect(q("#calendarMode")).to_be_hidden()
    expect(q("#calendarAccounts select")).to_have_value("manage")
    save = q("#calendarAccounts button").filter(has_text="Save selection")
    expect(save).to_be_hidden()
    q("#calendarAccounts input").first.uncheck()
    expect(save).to_be_disabled()
    expect(q("#calendarAccounts")).to_contain_text("Select at least one calendar.")
    q("#calendarAccounts input").first.check()
    q("#calendarAccounts input").last.check()
    expect(q("#calendarAccounts button").filter(has_text="Disconnect")).to_be_hidden()
    q("#calendarAccounts input").last.uncheck()
    expect(save).to_be_hidden()
    q("#calendarAccounts input").last.check()
    q("#calendarAccounts button").filter(has_text="Save selection").click()
    q("#calendarAccounts button").filter(has_text="Sync now").click()
    q("#calendarAccounts summary").click()
    q("#calendarAccounts button").filter(has_text="Disconnect").click()
    q("#calendarAccounts summary").wait_for(state="detached")
    assert actions[-1]["action"] == "disconnect"
    assert actions[-3]["selected"] == ["a", "b"]
    page.reload()

    def plan(route):
        data = route.fetch().json()
        if "outlook" in data:
            data["outlook"]["targets"] = [dict(key="one", calendar="a", label="Work", target="x")]
            data["outlook"]["events"] = [
                dict(
                    day=data["today"],
                    title="Sync meeting",
                    start=600,
                    end=630,
                    reference="ref",
                    target="x",
                    eventStart=data["today"] + "T10:00",
                    eventEnd=data["today"] + "T10:30",
                )
            ]
        route.fulfill(json=data)

    page.route("**/tasks", plan)
    q("#openTasks").click()
    q("[data-view=today]").click()
    q("#newEvent").click()
    panel = q("#taskPanel")
    panel.get_by_label("Title", exact=True).fill("Test")
    panel.get_by_role("button", name="Create event").click()
    panel.wait_for(state="hidden")
    assert actions[-1]["operation"] == "create"
    q(".day-brief button").filter(has_text="Sync meeting").click()
    panel.get_by_role("button", name="Edit event").click()
    panel.get_by_role("button", name="Cancel event").click()
    panel.wait_for(state="hidden")
    assert actions[-1]["operation"] == "cancel"
    # Cancellation refreshes the plan. Drain route.fetch before disposing its response.
    page.unroute_all(behavior="wait")
