"""Assisted setup never treats conversation history as approval."""

import asyncio
import hashlib
import io
import json
import subprocess
import tarfile
import threading
import time
from unittest.mock import Mock

import httpx
import pytest
from playwright.sync_api import expect

from reflexio_agent.configuration import assisted_setup as setup
from reflexio_agent.configuration import google_cli as cli
from reflexio_agent.configuration import read_config
from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.interfaces import dictation
from reflexio_agent.tools import calendar_accounts as calendars
from reflexio_agent.tools import paired_chrome, vault

EMAIL = "user@example.org"
SCOPE = "https://www.googleapis.com/auth/calendar.readonly"


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "profile"))
    monkeypatch.setenv("HOME", str(tmp_path))
    for k in ("ID", "SECRET"):
        monkeypatch.delenv("REFLEXIO_GOOGLE_CLIENT_" + k, raising=False)
    root = setup.read_config()
    assert not root
    return setup.AssistedSetup(
        PermissionRules(tmp_path / "profile"), paired_chrome.Chrome(tmp_path / "profile")
    )


def submit(host, plan, **kwargs):
    token = plan["token"]
    host.request("start", token, **kwargs)
    end = time.monotonic() + 8
    while (state := host.request("status", token)).get("running"):
        assert time.monotonic() < end
        time.sleep(0.01)
    return state


@pytest.mark.unit
def test_verified_private_google_cli(host, monkeypatch):
    archive = io.BytesIO()
    with tarfile.open(mode="w:gz", fileobj=archive) as bundle:
        content = b"fixture"
        member = tarfile.TarInfo("./gog")
        member.size = len(content)
        bundle.addfile(member, io.BytesIO(content))
        bundle.addfile(tarfile.TarInfo("../excluded"))
    data = archive.getvalue()
    monkeypatch.setattr(cli, "host_search_path", lambda: "/nonexistent")
    monkeypatch.setattr(cli, "ASSETS", {})
    with pytest.raises(ValueError, match="Install gog"):
        cli.asset()
    pinned = ("test", len(data), hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(cli, "asset", lambda: pinned)
    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(
            **kw, transport=httpx.MockTransport(lambda r: httpx.Response(200, content=data))
        ),
    )
    plan = host.request("plan", preference="gmail")
    assert not cli.installed() and plan["download"] == len(data)
    monkeypatch.setattr(cli, "run", lambda *args: "old")
    assert "version" in submit(host, plan)["error"]
    monkeypatch.setattr(cli, "run", lambda *args: cli.VERSION)
    original = data
    data = b"wrong"
    assert "verified" in submit(host, host.request("plan", preference="google"))["error"]
    data = original
    assert submit(host, host.request("plan", preference="google"))["ready"]
    assert cli.command() == str(cli.target()) and cli.target().read_bytes() == content
    assert not list(cli.target().parent.rglob("excluded"))
    assert cli.target().stat().st_mode & 0o777 == 0o700
    with pytest.raises(ValueError, match="verified"):
        data = original + b"extra"
        cli.install(lambda *args: None)


@pytest.mark.unit
def test_cli_interrupt_and_no_output_leaks(monkeypatch):
    process = Mock()
    fake = Mock()
    fake.__enter__ = lambda _: process
    fake.__exit__ = lambda *a: False
    monkeypatch.setattr(cli.subprocess, "Popen", lambda *a, **kw: fake)
    process.poll.return_value = None
    process.communicate.side_effect = subprocess.TimeoutExpired("private", 1)
    with pytest.raises(ValueError, match="timed out"):
        cli.run("gog", [], lambda: None, timeout=0)
    process.kill.assert_called_once()
    process.communicate.side_effect = None
    process.communicate.return_value = ("private", None)
    process.returncode = 1
    with pytest.raises(ValueError, match="Google did not"):
        cli.run("gog", [], lambda: None)
    process.returncode = 0
    assert cli.run("gog", [], lambda: None) == "private"


@pytest.mark.unit
def test_google_grants(host, monkeypatch):
    calls = []
    accounts = []

    def run(exe, args, progress, data=None, timeout=30):
        calls.append((args, data))
        if args == ["auth", "list"]:
            return json.dumps({"accounts": accounts})
        if args == ["auth", "credentials", "list"]:
            return '{"clients":[]}'
        return "{}"

    monkeypatch.setattr(cli, "installed", lambda: "gog")
    monkeypatch.setattr(cli, "run", run)

    def review(name=EMAIL, feature="google"):
        return host.request("plan", preference=feature, choice=name)

    with pytest.raises(ValueError, match="email"):
        review("--client=token")
    assert "account" in submit(host, review(""))["error"]
    plan = review()
    assert plan["client"] and "scopes" not in plan
    assert "desktop client" in submit(host, plan, value="{}")["error"]
    value = json.dumps(
        {"installed": {"client_id": "abc.apps.googleusercontent.com", "client_secret": "private"}}
    )
    assert "confirm" in submit(host, review(), value=value)["error"]
    assert any("private" in str(v) and args[-1] == "-" for args, v in calls)
    assert "private" not in str(host.state)
    accounts.append(dict(email=EMAIL, services=["calendar"], scopes=[SCOPE]))
    monkeypatch.setenv("REFLEXIO_GOOGLE_CLIENT_ID", "app.apps.googleusercontent.com")
    monkeypatch.setenv("REFLEXIO_GOOGLE_CLIENT_SECRET", "hidden")
    partial = review()
    assert partial["publisher"] and not partial["client"] and "hidden" not in str(partial)
    assert "confirm" in submit(host, partial)["error"]
    auth = [args for args, _ in calls if args[:2] == ["auth", "add"]][-1]
    assert "--readonly" in auth and "--extra-scopes=" + SCOPE in auth and "calendar,gmail" in auth
    assert submit(host, review(feature="google-calendar"))["ready"]
    for scopes in ([], ["unexpected"]):
        accounts[0]["scopes"] = scopes
        with pytest.raises(ValueError, match="preserve"):
            review()
    accounts[0]["services"].append("gmail")
    accounts[0]["scopes"] = [SCOPE]
    with pytest.raises(ValueError, match="existing"):
        review("other@example.org")
    calls.clear()
    assert submit(host, review(""))["ready"]
    assert any("labels" in args for args, _ in calls)
    assert all("add" not in args for args, _ in calls)
    plan = review()
    accounts[0]["scopes"] = []
    assert "expired" in submit(host, plan)["error"]
    accounts.append(dict(email="second@example.org", services=["gmail"]))
    with pytest.raises(ValueError, match="Multiple Gmail"):
        review()


@pytest.mark.unit
def test_notes_setup(host, tmp_path):
    notes = tmp_path / "notes"
    (notes / ".obsidian").mkdir(parents=True)
    for parent in (".config", "Library/Application Support"):
        dest = tmp_path / parent / "obsidian"
        dest.mkdir(parents=True)
        (dest / "obsidian.json").write_text(json.dumps({"vaults": {"1": {"path": str(notes)}}}))
    plan = host.request("plan", preference="notes")
    assert plan["selected"] == str(notes)
    notes.rename(tmp_path / "old")
    notes.mkdir()
    assert "expired" in submit(host, plan)["error"]
    with pytest.raises(ValueError, match="absolute"):
        setup.notes_folder("relative")
    assert submit(host, host.request("plan", preference="notes", choice=str(notes)))["ready"]
    assert vault.selected() == notes and "notes_files" not in read_config()
    assert setup.notes_folder("")["selected"] == str(notes)
    with pytest.raises(ValueError, match="changed"):
        vault.configure("connect", str(notes), expected_scope="old")
    with pytest.raises(ValueError, match="changed"):
        vault.configure("connect", str(notes), previous={})


@pytest.mark.unit
def test_browser_and_voice(host, monkeypatch):
    prepare = Mock()
    monkeypatch.setattr(setup.chromium, "prepare_engine", prepare)
    driver = Mock()
    driver.chromium.executable_path = "fixture"
    from contextlib import nullcontext

    browser = Mock()
    browser.new_page.return_value.title.return_value = "Reflexio"
    driver.chromium.launch.return_value = nullcontext(browser)
    monkeypatch.setattr(setup.chromium, "sync_playwright", lambda: nullcontext(driver))
    for name in ("dictation", "browser", "command"):
        with pytest.raises(ValueError):
            host.request("plan", preference=name, choice="arbitrary")

    def plan():
        return host.request("plan", preference="browser")

    assert submit(host, plan())["ready"]
    browser.new_page.return_value.title.return_value = ""
    assert "tab" in submit(host, plan())["error"]
    browser.new_page.return_value.title.return_value = "Reflexio"
    old = plan()
    host.chrome.select("webkit")
    assert "expired" in submit(host, old)["error"]
    entry = threading.Event()
    release = threading.Event()
    prepare.side_effect = lambda name, check: (entry.set(), release.wait(4))
    token = plan()["token"]
    host.request("start", token)
    assert entry.wait(2)
    host.request("cancel", token)
    release.set()
    for _ in range(200):
        if not host.state.get("running"):
            break
        time.sleep(0.01)
    assert "canceled" in host.state["error"]
    monkeypatch.setattr(setup.chromium, "BROWSER_AVAILABLE", False)
    with pytest.raises(ValueError, match="installed"):
        plan()
    monkeypatch.setattr(dictation, "find_spec", lambda x: True)
    download = Mock(return_value={"returncode": 0})
    monkeypatch.setattr("reflexio_agent.tools.shell.command", download)
    cached = Mock()
    monkeypatch.setattr(dictation, "_model", cached)
    review = host.request("plan", preference="dictation", choice="base")
    assert submit(host, review)["ready"]
    cached.assert_called_once_with(False, "base")
    download.return_value = {"returncode": 1}
    assert "free space" in submit(host, host.request("plan", preference="dictation"))["error"]
    download.return_value = {"returncode": 0}
    with dictation._lock:
        token = host.request("plan", preference="dictation")["token"]
        host.request("start", token)
        end = time.monotonic() + 4
        while host.state.get("stage") != "Loading the speech model":
            assert time.monotonic() < end
            time.sleep(0.01)
        host.request("cancel", token)
        while host.state.get("running"):
            assert time.monotonic() < end
            time.sleep(0.01)
        assert "canceled" in host.state["error"]
    with pytest.raises(ValueError, match="changed"):
        dictation.configure({"model": "small"}, previous="old")
    mock = Mock(side_effect=RuntimeError("private"))
    monkeypatch.setattr(dictation, "_model", mock)
    assert "private" not in submit(host, host.request("plan", preference="dictation"))["error"]
    host.permissions.set_review_mode("read")
    with pytest.raises(ValueError, match="read-only"):
        host.request("plan", preference="dictation")


@pytest.mark.unit
def test_calendar_commit_after_sync_only(host, monkeypatch):
    monkeypatch.setattr(calendars.api, "local_accounts", lambda: [EMAIL])
    monkeypatch.setattr(calendars.auth, "configured", lambda p: False)
    monkeypatch.setattr(
        calendars.auth,
        "authorize",
        lambda *a, **kw: {"access_token": "token", "refresh_token": "refresh"},
    )
    monkeypatch.setattr(
        calendars.api.Client,
        "calendars",
        lambda self: {
            "primary": {
                "primary": True,
                "owner": EMAIL,
                "name": "Sample",
                "writable": False,
                "selected": True,
            }
        },
    )
    update = Mock(side_effect=OSError)
    monkeypatch.setattr(calendars.api, "update", update)
    creds = Mock()
    monkeypatch.setattr(calendars, "credential", creds)
    with pytest.raises(ValueError):
        host.request("plan", preference="calendar", choice="outlook")

    def plan():
        return host.request("plan", preference="availability")

    assert "sync" in submit(host, plan())["error"]
    update.side_effect = None
    assert submit(host, plan())["ready"]
    assert next(iter(calendars.accounts().values()))["mode"] == "busy"
    assert "expired" in submit(host, plan())["error"]
    monkeypatch.setattr(calendars.auth, "configured", lambda p: p == "google")
    assert "Already" in submit(host, plan())["error"]
    creds.assert_not_called()
    calendars.path().unlink()

    def revoke(action, *args):
        if action == "set":
            host.permissions.set_review_mode("read")

    creds.side_effect = revoke
    assert "read-only" in submit(host, plan())["error"]
    assert creds.call_args.args[0] == "delete" and not calendars.accounts()


@pytest.fixture
def web_setup(web_setup):
    return (
        web_setup
        + """
import os, time
from reflexio_agent.configuration import assisted_setup as setup, google_cli as cli, home
from reflexio_agent.interfaces import dictation
from reflexio_agent.tools import calendar_accounts as calendars
os.environ["HOME"] = str(home())
for key in ("ID", "SECRET"):
    os.environ.pop("REFLEXIO_GOOGLE_CLIENT_" + key, None)
setup.chromium.BROWSER_AVAILABLE = True
def test_tab(name, progress):
    tested = home() / "tested"
    if tested.exists():
        while True:
            time.sleep(.1)
            progress()
    tested.touch()
setup.test_browser = test_tab
dictation.load_for_setup = lambda model, check: None
installed = home() / "installed"
linked = home() / "linked"
cli.installed = lambda: "gog" if installed.exists() else None
cli.asset = lambda: ("demo", 3000000, "test")
cli.clients = lambda exe, *args: False
def inventory(exe, *args):
    return {"user@example.org": (["calendar","gmail"],[])} if linked.exists() else {}
cli.inventory = inventory
def connect(info, value, progress):
    if info.get("download"):
        progress("Downloading", 1, 2)
        installed.touch()
    else:
        if info["client"] and "private" not in value:
            raise ValueError("Missing client")
        linked.touch()
cli.connect = connect
def calendars_list(args):
    if not linked.exists():
        return {"local":[], "providers":[], "accounts":[]}
    return {"local":["user@example.org"], "providers":["outlook"],
            "accounts":[{"label":"Other", "mode":"busy"}]}
calendars.handle = calendars_list
def sync(args, review):
    assert args == {"provider":"gog","login":"user@example.org","mode":"read"}
    with review.commit():
        pass
calendars.initial_sync = sync
"""
    )


def guide(page, topic):
    page.set_default_timeout(10000)
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("/settings setup " + topic)
    draft.press("Enter")
    page.locator("#settingReview .setup-guide button").click()
    row = page.locator(".assisted-setup")
    expect(row.locator(".primary")).to_be_enabled()
    return row, row.locator(".primary")


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["first_run"], indirect=True)
def test_google_review_from_empty_calendar_and_reuse(chat_page, tmp_path):
    page = chat_page
    page.set_viewport_size({"width": 375, "height": 730})
    row, action = guide(page, "calendar")
    expect(action).to_have_text("Set up Google")
    action.click()
    expect(action).to_have_text("Install and continue")
    action.click()
    expect(row.locator("[type=email]")).to_be_visible()
    page.keyboard.press("Escape")
    row, action = guide(page, "google")
    row.locator("[type=email]").fill(EMAIL)
    action.click()
    expect(action).to_have_text("Sign in with Google")
    assert row.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
    action.click()
    client = row.locator("[type=file]")
    client.set_input_files(
        {"name": "client.json", "mimeType": "application/json", "buffer": b'{"private":1}'}
    )
    action.click()
    expect(action).to_have_text("Connect calendar")
    action.click()
    options = row.locator("select")
    expect(options.first).to_have_value("gog:" + EMAIL)
    expect(options.last).to_have_value("availability")
    options.last.select_option("calendar")
    expect(options.last).to_have_value("calendar")
    action.click()
    expect(row).to_contain_text("Calendar synced.")
    action.click()
    row, action = guide(page, "gmail")
    expect(row).to_contain_text("Existing services")
    expect(action).to_have_text("Test connection")
    action.click()
    expect(row).to_contain_text("Google access verified.")
    action.click()
    row, action = guide(page, "calendar")
    row.get_by_text("Cancel", exact=True).click()
    row, action = guide(page, "google")
    expect(row).not_to_contain_text("Sign in with Google")
    page.keyboard.press("Escape")
    page.evaluate("localStorage.terminalMode='workspace'")
    row, action = guide(page, "google")
    expect(row).to_contain_text("Host commands are disabled")
    assert not list((tmp_path / "sessions").glob("*/events.jsonl"))


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["first_run"], indirect=True)
def test_notes_dictation_and_browser_preparation(chat_page, tmp_path):
    page = chat_page
    row, action = guide(page, "notes")
    check = row.get_by_text("Check folder", exact=True)
    path = row.locator("input")
    path.fill("relative")
    check.click()
    expect(row).to_contain_text("absolute path")
    action.click()
    folder = tmp_path.parent / (tmp_path.name + "-vault")
    folder.mkdir()
    page.evaluate("path => window.reflexioNotes = {chooseFolder: async () => path}", str(folder))
    page.keyboard.press("Escape")
    row, action = guide(page, "notes")
    row.get_by_text("Choose folder", exact=True).click()
    expect(action).to_have_text("Use this folder")
    action.click()
    expect(row).to_contain_text("Notes folder connected.")
    action.click()
    row, action = guide(page, "notes")
    expect(row).to_contain_text("Already connected")
    action.click()
    row, action = guide(page, "dictation")
    row.locator("select").select_option("small")
    expect(row.locator("select")).to_have_value("small")
    action.click()
    expect(row).to_contain_text("Speech model loaded.")
    action.click()
    row, action = guide(page, "browser")
    row.locator("select").select_option("firefox")
    expect(row.locator("select")).to_have_value("firefox")
    lost = []

    def interrupt(route):
        if route.request.post_data_json["action"] == "start" and not lost:
            lost.append(route.fetch().status)
            route.abort()
        else:
            route.continue_()

    page.route("**/assisted-setup", interrupt)
    action.click()
    expect(action).to_have_text("Check progress")
    action.click()
    expect(row).to_contain_text("Browser tested and selected.")
    assert lost == [200]
    action.click()
    row, action = guide(page, "browser")
    expect(row.locator("select")).to_have_value("firefox")
    action.click()
    expect(row).to_contain_text("Preparing")
    row.get_by_text("Cancel", exact=True).click()
    expect(row).to_have_count(0)
    row, action = guide(page, "browser")
    row.get_by_text("Set up signed-in Chrome", exact=True).click()
    mode = page.locator("#browserMode")
    expect(mode).to_be_focused()
    expect(mode).to_have_value("firefox")
    mode.select_option("auto")
    expect(page.locator("#chromeSetup ol")).to_be_visible()


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["first_run"], indirect=True)
def test_setup_hint_after_generation_limit_is_inert(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    for prompt, reply in [
        ("Set up a private browser", None),
        ("Connect Gmail and Calendar", "Sign in using Google."),
        ("Explain how my browser works", "Try a new tab."),
    ]:
        run = str(uuid4())
        session.add(run, "user", prompt)
        if reply:
            session.add(run, "assistant", reply)
        session.add(
            run,
            "finished",
            "complete" if reply else "ValueError: The model hit its generation limit.",
        )
    page = chat_page
    calls = []
    page.on("request", lambda r: calls.append(1) if r.url.endswith("/assisted-setup") else None)
    page.evaluate("id => localStorage.session=id", session.id)
    page.reload()
    cards = page.locator("article .setup-guide")
    expect(cards).to_have_count(2)
    expect(cards.first).to_contain_text("Browser")
    expect(cards.last).to_contain_text("Gmail and Google Calendar")
    assert not calls


@pytest.mark.unit
@pytest.mark.parametrize("action", ["cancel", "revoke"])
def test_cancel_stalled_installer(host, monkeypatch, action):
    entered, closed = threading.Event(), threading.Event()

    async def stalled(request):
        entered.set()
        try:
            await asyncio.sleep(45)
        finally:
            closed.set()
        raise AssertionError

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: client(**kw, transport=httpx.MockTransport(stalled))
    )
    monkeypatch.setattr(cli, "installed", lambda: None)
    token = host.request("plan", preference="google")["token"]
    host.request("start", token)
    assert entered.wait(3)
    if action == "cancel":
        host.request("cancel", token)
    else:
        host.permissions.set_review_mode("read")
    assert closed.wait(3)
    assert not cli.target().exists()
