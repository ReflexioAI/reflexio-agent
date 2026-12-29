import base64
import os
import socket
import subprocess
import sys
import threading
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import yaml

from reflexio_agent.interfaces import web

pytestmark = pytest.mark.integration


@pytest.fixture
def host(tmp_path, request, web_setup, start_web):
    if getattr(request, "param", None) in {"workers", "prompts", "privacy"}:
        (tmp_path / f"test-{request.param}").touch()
    # Keep provider, speech and credential boundaries deterministic while exercising real HTTP.
    program = (
        web_setup
        + """
import time
from reflexio_agent.interfaces import dictation, speech as audio
from reflexio_agent.configuration import home
from reflexio_agent.secrets import NoKeychain
def prepare(*, live=False):
    if (home() / "offline-model").exists(): raise OSError()
dictation.prepare = prepare
def warm_voice():
    (home() / "voice-prepared").touch()
    raise RuntimeError("unavailable")
audio.prepare_local = warm_voice
def speech(pcm, *, live=False, preview=False, hints=()):
    if preview: return "live partial" if live else "partial"
    if hints: return ", ".join(hints)
    if live: return "live speech"
    if pcm == b"xx": raise BlockingIOError("busy")
    if pcm == b"yy": raise RuntimeError()
    return "hello"
dictation.transcribe = speech
def synthesize(engine, text, *, example=False):
    # Validate in the same order as speech.synthesize: text first, then engine.
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Choose a passage of up to 600 characters.")
    if engine != "local": raise ValueError("Unknown speech engine.")
    if text == "busy": raise BlockingIOError("busy")
    if text == "invalid": raise ValueError("invalid")
    if text == "offline": raise OSError("offline")
    return (b"example" if example else b"clip"), "audio/wav"
audio.synthesize = synthesize
keys = {}
def credential(action, key, value):
    if action == "set":
        if not value: raise NoKeychain("locked")
        keys[key] = value
    elif action == "delete": keys.pop(key, None)
    return keys.get(key, "")
web.credential = credential
web.STAR_INVITATION_ENABLED = True
web.star_prompt_after = lambda _: 1
if (home() / "test-workers").exists():
    start = web.threading.Thread.start
    def start_worker(thread):
        if (home() / "fail-start").exists() and "(work)" in thread.name:
            raise RuntimeError("no threads")
        return start(thread)
    web.threading.Thread.start = start_worker
    def delayed(*args, **kwargs):
        kwargs["capabilities"].steering.run = "fixture"
        if args[1] == "answer then clean up":
            args[0].add("fixture", "assistant", "Ready")
            time.sleep(0.4)
            return
        while not (home() / "release").exists():
            time.sleep(.01)
        raise OSError("worker failed")
    web.send = delayed
    web.waiting_for_credentials = lambda session_id: True
if (home() / "test-prompts").exists():
    # Simulate the available desktop targeted by these scripted approvals.
    from reflexio_agent.interfaces import desktop_wait
    desktop_wait.desktop_locked = lambda: False
    web.operating_system = lambda: "macOS"
    def scripted_turn(session, text, *args, capabilities, **kwargs):
        action, target = text.split(" ", 1)
        try:
            if action == "gmail":
                capabilities.browser_prompt(action, {"account": target, "thread": "abc123456789"},
                                            lambda: None, None)
            elif action == "computer":
                details = {"app": target, "operation": "click", "requires_grant": True}
                guard = capabilities.browser_prompt(action, details, lambda: None, None)
                guard()
                (home() / "ready-for-click").touch()
                for _ in range(500):
                    if (home() / "resume-click").exists():
                        break
                    time.sleep(.01)
                guard()
            else:
                capabilities.browser_prompt(action, target, lambda: None, None)
        except ValueError as exc:
            session.add("fixture", "assistant", str(exc))
        else:
            session.add("fixture", "assistant", "Approved " + target)
    web.send = scripted_turn
if (home() / "test-privacy").exists():
    from reflexio_agent.interfaces import desktop_wait
    web.desktop_state = desktop_wait.desktop_state = lambda: (
        "locked" if (home() / "test-lock").exists() else "unlocked"
    )
    from reflexio_agent.interfaces import mac_privacy
    web.operating_system = lambda: "macOS"
    from types import SimpleNamespace
    sessions = []
    def bind(session):
        sessions.append(session)
        if len(set(sessions)) > 1: raise ValueError("wrong session")
        return SimpleNamespace(share=SimpleNamespace(check=lambda:None))
    web.live_window.Windows.current = lambda self,key: SimpleNamespace(bind=bind)
    calls = []
    def privacy_status(reminders=True):
        return {"app": "Wave", "automation": "granted" if calls else "not-determined",
                "files": "denied", "local_network": "unknown", "calls": list(calls)}
    def privacy_request(kind, reminders=True):
        if kind == "local_network":
            raise mac_privacy.RequestFailed("Could not reach Reminders.")
        if kind not in {"automation", "local_network"}:
            raise ValueError("Choose a macOS permission.")
        calls.append(["request", kind])
        return False
    def privacy_settings(kind):
        if kind == "notifications":
            raise OSError("open failed")
        if kind not in mac_privacy.PANES:
            raise ValueError("Choose a macOS permission.")
        calls.append(["open", kind])
    mac_privacy.status = privacy_status
    mac_privacy.request = privacy_request
    mac_privacy.open_settings = privacy_settings
"""
    )
    with start_web(program) as link:
        origin, key = link.split("/#")
        with httpx.Client(base_url=origin, headers={"Origin": origin}, trust_env=False) as client:
            result = client.post("/local-start", json={"code": key})
            result.raise_for_status()
            client.headers["Authorization"] = "Bearer " + result.json()["access"]
            yield client


@pytest.mark.parametrize("host", ["privacy"], indirect=True)
def test_launcher_sources_respect_read_access_and_revocation(host, tmp_path):
    from reflexio_agent.configuration.permissions import PermissionRules

    rules = PermissionRules(tmp_path)
    session = host.post("/new", json={}).json()
    account = "reader@example.com"
    rules.set("personal", "update:health", "ask")
    rules.approve_gmail(session, account, all_sessions=False)
    assert host.get("/launcher-sources").json() == []

    rules.set("personal", "read:health", "ask")
    rules.approve_gmail(session, account, all_sessions=True)
    assert host.get("/launcher-sources").json() == [
        {"kind": "personal", "name": "health"},
        {"kind": "personal", "name": "gmail"},
    ]
    rules.set("personal", "read:health", "block")
    rules.revoke_gmail(account)
    assert host.get("/launcher-sources").json() == []


def test_linked_note_for_a_chat_result(host, tmp_path, monkeypatch):
    from reflexio_agent.core import session_notes
    from reflexio_agent.core.sessions import Session
    from reflexio_agent.tools import vault

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    session = Session(host.post("/new", json={}).json())
    url = "/session-note?id=" + session.id
    assert host.get(url).status_code == 404
    session_notes.save(session, root, "Weekend", "**Rail** tickets")
    note = host.get(url).json()
    assert note["path"] == session_notes.note_path(session)
    assert "<strong>Rail</strong>" in note["html"]
    assert "reflexio_session" not in note["html"]
    (root / note["path"]).unlink()
    assert host.get(url).status_code == 404
    assert host.get("/session-note?id=missing").status_code == 404


def test_local_launch_limits_incorrect_codes(host):
    for _ in range(5):
        assert host.post("/local-start", json={"code": "invalid"}).status_code == 403
    assert host.post("/local-start", json={"code": "invalid"}).status_code == 429
    assert host.get("/sessions").status_code == 200


def test_context_diagnostics_preference(host, tmp_path):
    path = tmp_path / "config.yaml"
    url = "/context-diagnostics"
    assert host.post(url, json={}).json() == {"enabled": False}
    assert not path.exists()
    path.write_text("model: my-model\n")
    assert host.post(url, json={"enabled": "false"}).status_code == 400
    assert host.post(url, json={"enabled": True}).json() == {"enabled": True}
    assert yaml.safe_load(path.read_text()) == {"model": "my-model", "context_diagnostics": True}
    assert host.post(url, json={}).json() == {"enabled": True}
    assert host.post(url, json={"enabled": False}).json() == {"enabled": False}
    assert yaml.safe_load(path.read_text()) == {"model": "my-model"}
    path.write_text("invalid: [")
    assert host.post(url, json={"enabled": True}).status_code == 409
    assert path.read_text() == "invalid: ["


def test_service_preferences_credentials_and_usage(host, tmp_path):
    assert host.get("/local-start").status_code == 200
    assert host.get("/", headers={"User-Agent": "Electron/45"}).status_code == 200
    assert host.post("/star-prompt", json={}).json() is True
    assert host.post("/star-prompt", json={}).json() is False
    assert host.post("/visit-repository", json={}).json()
    assert host.post("/appearance", json={"theme": "invalid"}).status_code == 400
    assert host.post("/appearance", json={"theme": "dark"}).json() == "dark"
    assert 'data-theme="dark"' in host.get("/").text
    for action, value, status in [
        ("set", "test", "Updated"),
        ("status", "", "Configured"),
        ("delete", "", "Updated"),
        ("status", "", "Missing"),
    ]:
        assert (
            host.post("/credential", json={"action": action, "value": value}).json()["status"]
            == status
        )
    assert host.post("/credential", json={"action": "set"}).status_code == 409
    assert host.post("/credential", json={"action": "bad"}).status_code == 400
    assert host.post("/settings", json={"action": "bad", "provider": "bad"}).status_code == 400
    revision = host.get("/usage").json()["revision"]
    assert "providers" not in host.get("/usage", params={"since": revision}).json()
    assert host.get("/search", params={"q": "a" * 257}).status_code == 400
    assert host.get("/not-found").status_code == 404
    assert host.get("/sessions").json() == []
    session = host.post("/new", json={}).json()
    assert session in host.get("/sessions").json()
    assert host.post("/pin", json={"id": str(uuid4()), "pinned": True}).status_code == 404
    assert host.post("/send", json={"id": session, "text": ""}).status_code == 400
    assert (
        host.post("/send", json={"id": session, "text": "hi", "selection": {}}).status_code == 400
    )
    assert (
        host.post("/send", json={"id": session, "text": "hi", "image": "YQ=="}).status_code == 400
    )
    assert host.post("/unknown", json={"id": session}).status_code == 404
    (tmp_path / "sessions" / session / "partial.txt").write_text("typing")
    assert host.get("/" + session).json()[-1] == {"kind": "draft", "data": "typing"}
    assert host.post("/stop", json={"id": session}).status_code == 200


def test_transcript_preserves_review_event_offsets_without_private_data(
    host, tmp_path, monkeypatch
):
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(host.post("/new", json={}).json())
    stored = session.add(
        "test",
        "host_review_approval",
        {"connection": "private-fingerprint", "approval": {"commands": [["private-command"]]}},
    )
    checkpoint = session.add("test", "workflow_checkpoint", {"previous": "private result"})
    context = session.add("test", "context", {"checkpoint": ["private reference"]})
    expected = [{**e, "data": None} for e in (stored, checkpoint, context)]
    for headers in ({}, {"X-Reflexio-Render": "markdown"}):
        response = host.get("/" + session.id, headers=headers)
        assert response.status_code == 200
        assert response.json() == expected, headers


@pytest.mark.parametrize("host", ["privacy"], indirect=True)
def test_only_live_neural_voice_warms_playback_and_failure_is_optional(host, tmp_path):
    for options in ({"localVoice": True}, {"live": True, "localVoice": False}):
        assert host.post("/dictation-prepare", json=options).is_success
        assert not (tmp_path / "voice-prepared").exists()
    assert host.post("/dictation-prepare", json={"live": True, "localVoice": True}).is_success
    assert (tmp_path / "voice-prepared").exists()


def test_dictation_preferences_and_preview(host, tmp_path):
    settings = "/dictation-settings"
    assert host.get(settings).json()["language"] == "auto"
    assert host.post(settings, json={"model": "unknown"}).status_code == 400
    assert host.post(settings, json={"language": "zh"}).json()["language"] == "zh"
    assert host.post(settings, json={"learn": "Reflexio"}).json()["words"] == ["Reflexio"]
    assert host.get(settings).json()["language"] == "zh"
    assert host.post("/dictation-prepare", json={}).status_code == 200
    (tmp_path / "offline-model").touch()
    assert host.post("/dictation-prepare", json={}).status_code == 503
    headers = {"Content-Type": "application/octet-stream", "X-Reflexio-Terms": "A,B,C,D,E,F,G"}
    assert host.post("/dictation", content=b"ok", headers=headers).json()["text"] == (
        "A, B, C, D, E, F"
    )
    headers["X-Reflexio-Terms"] = "Zo%C3%AB Chen,%0A,Qwen"
    assert (
        host.post("/dictation", content=b"ok", headers=headers).json()["text"] == "Zoë Chen, Qwen"
    )
    headers["X-Reflexio-Voice"] = "preview"
    assert host.post("/dictation", content=b"ok", headers=headers).json()["text"] == "partial"


def test_dictation_http_outcomes(host):
    for pcm, status in [(b"x", 413), (b"xx", 409), (b"yy", 503), (b"ok", 200)]:
        response = host.post(
            "/dictation", content=pcm, headers={"Content-Type": "application/octet-stream"}
        )
        assert response.status_code == status
        assert response.json().get("text") == ("hello" if status == 200 else None)


@pytest.mark.parametrize("host", ["workers"], indirect=True)
def test_follow_up_after_visible_answer_waits_for_worker_release(host, tmp_path):
    from time import monotonic

    sid = host.post("/new", json={}).json()
    try:
        assert host.post("/send", json={"id": sid, "text": "answer then clean up"}).is_success
        deadline = monotonic() + 5
        while not host.get("/" + sid).json():
            assert monotonic() < deadline
        assert host.post("/send", json={"id": sid, "text": "Follow up"}).is_success
        assert host.post("/send", json={"id": sid, "text": "Overlapping"}).status_code == 409
    finally:
        (tmp_path / "release").touch()


@pytest.mark.parametrize("host", ["workers"], indirect=True)
def test_reply_updates_reuse_only_unchanged_history(host, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    sessions = [host.post("/new", json={}).json() for _ in range(2)]
    first, second = sessions
    headers = {"X-Reflexio-Render": "markdown"}
    try:
        for sid in sessions:
            assert host.post("/send", json={"id": sid, "text": "Test"}).is_success
        snapshot = host.get("/" + first, headers=headers)
        poll = {**headers, "X-Reply-Version": snapshot.headers["X-Reply-Version"]}
        # Even identical empty histories from two simultaneous turns are distinct.
        assert host.get("/" + second, headers=poll).json() == []
        chat = Session(first)
        chat.add("fixture", "assistant", "alpha")
        refresh = host.get("/" + first, headers=poll)
        assert refresh.json()[0]["data"] == "alpha"
        poll["X-Reply-Version"] = refresh.headers["X-Reply-Version"]
        chat.write_draft("beta")
        with ThreadPoolExecutor(max_workers=2) as readers:
            results = list(readers.map(lambda _: host.get("/" + first, headers=poll), range(2)))
        for result in results:
            assert [r["data"] for r in result.json()["updates"]] == ["beta"]
        chat.log.write_bytes(chat.log.read_bytes().replace(b"alpha", b"gamma"))
        replaced = host.get("/" + first, headers=poll)
        assert [r["data"] for r in replaced.json()] == ["gamma", "beta"]
        assert isinstance(host.get("/" + first).json(), list)
    finally:
        (tmp_path / "release").touch()


@pytest.mark.parametrize("host", ["workers"], indirect=True)
def test_activity_after_send_and_worker_failure(host, tmp_path):
    from time import monotonic, sleep

    session = host.post("/new", json={}).json()
    message = {"id": session, "text": "Hello"}
    failed_start = tmp_path / "fail-start"
    failed_start.touch()
    assert host.post("/send", json=message).status_code == 503
    failed_start.unlink()
    assert host.post("/send", json=message).status_code == 200
    headers = {"X-Reflexio-Render": "markdown"}
    response = host.get("/" + session, headers=headers)
    assert response.headers["X-Reflexio-Working"] == "1"
    assert response.headers["X-Reflexio-Waiting"] == "credentials"
    version = response.headers["X-Reply-Version"]
    poll = {**headers, "X-Reply-Version": version}
    assert host.get("/" + session, headers=poll).json() == {"updates": []}
    # An unpublished prompt has no row even though its worker is running.
    assert host.get("/sidebar").json() == []
    assert host.post("/stop", json={"id": session, "run": "old"}).status_code == 200
    correction = {"id": session, "text": "Consider this", "run": "fixture"}
    assert host.post("/steer", json={**correction, "run": "old"}).status_code == 409
    from reflexio_agent.core.sessions import DRAFT_FILE

    draft = tmp_path / "sessions" / session / DRAFT_FILE
    draft.write_text("Superseded reply")
    assert host.post("/steer", json=correction).status_code == 200
    assert not draft.exists()
    (tmp_path / "release").touch()
    deadline = monotonic() + 5
    while monotonic() < deadline:
        response = host.get("/" + session, headers=headers)
        if response.headers["X-Reflexio-Working"] == "0":
            assert response.json()[-1]["kind"] == "notice"
            return
        sleep(0.02)
    pytest.fail("Failed worker remained active")


def test_speech_http_outcomes(host):
    phrase = host.post("/speech", json={"engine": "local", "text": "carousel", "lang": "en-US"})
    assert phrase.content == b"example"
    for message, status in [("busy", 409), ("invalid", 400), ("offline", 503), ("ok", 200)]:
        response = host.post("/speech", json={"engine": "local", "text": message})
        assert response.status_code == status
        if status == 200:
            assert response.headers["Content-Type"] == "audio/wav"
            assert response.content == b"clip"
    # Malformed requests are the client's error, not a host network or disk problem.
    for body, error in [
        ({"text": "hi"}, "Unknown speech engine."),
        ({"engine": "local"}, "Choose a passage of up to 600 characters."),
        (["local", "hi"], "Expected a JSON object."),
    ]:
        response = host.post("/speech", json=body)
        assert response.status_code == 400
        assert response.json() == {"error": error}


FORECAST = {
    "tool": "use_tool",
    "result": {
        "source": "https://api.open-meteo.com/v1/forecast",
        "data": {
            "latitude": 47.6,
            "longitude": -122.3,
            "daily_units": {"temperature_2m_min": "°C", "temperature_2m_max": "°C"},
            "daily": {
                "time": ["2026-12-11"],
                "weather_code": [61],
                "temperature_2m_min": [3],
                "temperature_2m_max": [8],
            },
        },
    },
}


def wait_for(read, predicate, timeout=5):
    from time import monotonic, sleep

    deadline = monotonic() + timeout
    while monotonic() < deadline:
        value = read()
        if predicate(value):
            return value
        sleep(0.02)
    pytest.fail("Timed out waiting for the service")


def test_page_and_dashboard_requests_fall_back_or_fail_clearly(host, tmp_path):
    (tmp_path / ".internal/state/appearance").write_text("neon")
    assert 'data-theme="system"' in host.get("/").text
    unknown = host.get("/dashboard", params={"kind": "secrets"})
    assert unknown.status_code == 400
    assert unknown.json() == {"error": "Unknown dashboard page."}
    missing = host.get("/dashboard", params={"kind": "memory", "name": "absent"})
    assert missing.status_code == 404
    assert missing.json() == {"error": "This item is no longer available."}
    assert host.get("/dashboard", params={"kind": "sessions"}).json()["matched"] == 0
    assert host.get("/dashboard", params={"kind": "overview"}).json()["sessions"] == []
    assert host.post("/dashboard-delete", json={"kind": "secrets"}).status_code == 400
    assert host.post("/dashboard-delete", json={"kind": "memory", "ids": [1]}).status_code == 400
    removed = host.post("/dashboard-delete", json={"kind": "memory", "ids": ["installed/x"]})
    assert removed.json() == {"deleted": [], "skipped": ["installed/x"]}
    stale = host.post(
        "/dashboard-delete", json={"kind": "memory", "filters": {"q": "x"}, "expected": 3}
    )
    assert stale.status_code == 409
    assert stale.json() == {"error": "The list changed. Review it and try again."}
    session = host.post("/new", json={}).json()
    assert host.get(f"/{session}/notes.txt").status_code == 404
    for cursor in ("abc", "1" * 17, "-1"):
        response = host.get("/" + session, headers={"X-Reflexio-Task-After": cursor})
        assert response.status_code == 400


def test_task_watch_reports_notices_and_renders_forecasts(host, tmp_path, monkeypatch):
    from reflexio_agent.core.sessions import Session

    session = host.post("/new", json={}).json()
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    log = Session(session)
    log.add("run", "tool_result", FORECAST)
    watch = {"X-Reflexio-Task-After": "0"}
    assert host.get("/" + session, headers=watch).json() == {}
    log.add("run", "notice", "RuntimeError")
    assert host.get("/" + session, headers=watch).json() == {"kind": "notice"}
    rows = host.get("/" + session, headers={"X-Reflexio-Render": "markdown"}).json()
    card = rows[0]["forecast"]
    assert card["type"] == "weather.forecast.v1"
    assert card["days"][0]["condition"] == "Rain"


def test_requests_with_invalid_sizes_or_credentials_are_rejected(host):
    origin = str(host.base_url).rstrip("/")
    empty = {"Content-Type": "application/json"}
    assert host.post("/local-start", content=b"", headers=empty).status_code == 400
    assert host.post("/local-start", json={"code": "x" * 200}).status_code == 400
    assert host.post("/pair", content=b"", headers=empty).status_code == 400
    assert host.post("/pair", json={"code": "123456"}).status_code == 403
    unauthenticated = httpx.post(
        origin + "/new", json={}, headers={"Origin": origin}, trust_env=False
    )
    assert unauthenticated.status_code == 403
    huge = host.post("/new", content=b"x" * 1500000, headers={"Content-Type": "application/json"})
    assert huge.status_code == 413


def test_settings_endpoints_report_configuration_and_keychain_failures(host, tmp_path):
    (tmp_path / ".internal/state/chrome-paired").write_text("")
    chrome = host.post("/chrome", json={"action": "disconnect"})
    assert chrome.status_code == 503
    assert chrome.json() == {"error": "Unlock the host keychain and try again."}
    assert (tmp_path / ".internal/state/chrome-paired").exists()
    assert host.post("/chrome", json={"action": "unknown"}).json() == {
        "error": "Unknown Chrome setting."
    }
    apps = host.post("/access-rules", json={"group": "apps"})
    assert apps.status_code == (200 if sys.platform == "darwin" else 400)
    for rule in (
        {"group": "unknown"},
        {"group": "apps", "browser_default": "allow"},
        {"group": "sites", "browser_default": "allow", "decision": "allow"},
    ):
        assert host.post("/access-rules", json=rule).status_code == 400

    config = tmp_path / "config.yaml"
    config.write_text("provider: chatgpt\n")
    credential = host.post("/credential", json={"action": "status"})
    assert credential.status_code == 409
    assert credential.json() == {"status": "Use reflexio-agent chatgpt login."}
    config.write_text("provider: [\n")
    overview = host.get("/settings")
    assert overview.status_code == 409
    assert "local configuration" in overview.json()["error"]
    saved = host.post("/settings", json={"provider": "openai", "action": "activate"})
    assert saved.status_code == 409
    assert saved.json() == {"error": "Check your OS keychain and provider connection."}


@pytest.mark.skipif(os.geteuid() == 0, reason="Root ignores directory permissions")
def test_star_invitation_waits_for_desktop_and_survives_readonly_home(host, tmp_path):
    assert host.post("/star-prompt", json={}).json() is False
    assert host.get("/", headers={"User-Agent": "Electron/45"}).status_code == 200
    (tmp_path / ".internal/state").chmod(0o500)
    try:
        failed = host.post("/star-prompt", json={})
        visited = host.post("/visit-repository", json={})
    finally:
        (tmp_path / ".internal/state").chmod(0o700)
    assert failed.status_code == 503
    assert failed.json() == {"error": "Invitation preference unavailable."}
    assert visited.json() is True
    assert not (tmp_path / ".internal/state/github-star-seen").exists()


def test_session_actions_report_busy_missing_and_invalid_sessions(host, tmp_path):
    from filelock import FileLock

    session = host.post("/new", json={}).json()
    with FileLock(str(tmp_path / "sessions" / session / "run.lock")):
        busy = host.post("/session-action", json={"id": session, "action": "archive"})
    assert busy.status_code == 409
    assert busy.json() == {"error": "Wait for the current reply to finish."}
    invalid = host.post("/session-action", json={"id": "not-a-session", "action": "archive"})
    assert invalid.status_code == 400
    assert "UUID" in invalid.json()["error"]
    missing = host.post("/session-action", json={"id": str(uuid4()), "action": "archive"})
    assert missing.status_code == 404
    assert missing.json() == {"error": "Conversation not found."}
    renamed = host.post("/session-action", json={"id": session, "action": "rename", "title": " "})
    assert renamed.status_code == 400
    archived = tmp_path / "sessions" / session / "archived"
    assert host.post("/session-action", json={"id": session, "action": "archive"}).json() is True
    assert archived.exists()
    assert host.post("/session-action", json={"id": session, "action": "unarchive"}).json() is True
    assert not archived.exists()


def test_decisions_and_sends_validate_their_arguments(host):
    session = host.post("/new", json={}).json()
    for path, body, status in [
        ("/host-decision", {"allow": "yes"}, 400),
        ("/host-decision", {"allow": True, "scope": "always"}, 400),
        ("/host-decision", {"allow": True, "token": "stale"}, 409),
        ("/browser-decision", {"allow": "yes"}, 400),
        ("/browser-decision", {"allow": False, "remember": True}, 400),
        ("/browser-decision", {"allow": True, "scope": "forever"}, 400),
        ("/browser-decision", {"allow": True, "token": "stale"}, 409),
        ("/send", {"text": "hi", "terminal_mode": "auto"}, 400),
    ]:
        response = host.post(path, json={"id": session, **body})
        assert (path, body, response.status_code) == (path, body, status)
    image = base64.b64encode(b"\x89PNG" + b"0" * 1000000).decode()
    large = host.post("/send", json={"id": session, "text": "hi", "image": image})
    assert large.status_code == 413
    assert large.json() == {"error": "Choose an image up to 1 MB."}


JSON_POSTS = [
    "/device-presence",
    "/vault",
    "/notes",
    "/tasks",
    "/access-rules",
    "/mac-permissions",
    "/chrome",
    "/speech",
    "/star-prompt",
    "/visit-repository",
    "/settings",
    "/profile",
    "/session-action",
    "/pin",
    "/appearance",
    "/credential",
    "/host-decision",
    "/browser-decision",
    "/stop",
    "/send",
    "/retry",
    "/undo-skill",
    "/new",
]


JSON = {"Content-Type": "application/json"}


def test_malformed_post_bodies_are_client_errors(host):
    session = host.post("/new", json={}).json()
    # All routes share decode_body's object check before field validation.
    # Exercise every route and each scalar shape without their cross product.
    for path in JSON_POSTS:
        response = host.post(path, json=[])
        assert response.status_code == 400, path
        assert response.json() == {"error": "Expected a JSON object."}, path
    for body in (b'"text"', b"1", b"null", b"true"):
        response = host.post("/new", content=body, headers=JSON)
        assert response.status_code == 400, body
        assert response.json() == {"error": "Expected a JSON object."}, body
    # A missing or mistyped field is a 400 even where the route maps its own failures to 409.
    required = {
        "/vault": {"action": "create"},
        "/notes": {"op": "list"},
        "/tasks": {"action": "read"},
        "/chrome": {"action": "disconnect"},
        "/settings": {"provider": "openai", "action": "activate"},
        "/session-action": {"id": session, "action": "archive"},
        "/pin": {"id": session, "pinned": True},
        "/appearance": {"theme": "dark"},
        "/credential": {"action": "status"},
        "/browser-decision": {"allow": True},
        "/send": {"text": "hi"},
        "/retry": {"reply": "turn"},
        "/undo-skill": {"id": session, "event": "turn"},
    }
    for path, valid in required.items():
        known = {"id": session} if path in {"/browser-decision", "/send", "/retry"} else {}
        for field in valid:
            rest = {k: v for k, v in valid.items() if k != field}
            missing = host.post(path, json={**known, **rest})
            mistyped = host.post(path, json={**known, **valid, field: [field]})
            assert (path, field, missing.status_code, mistyped.status_code) == (
                path,
                field,
                400,
                400,
            )
            assert missing.json() == {"error": f"Missing {field}."}
            assert mistyped.json() == {"error": f"Invalid {field}."}
    for path, body in [
        ("/settings", {"provider": "openai", "action": "connect", "name": 1}),
        ("/settings", {"provider": "openai", "action": "connect", "value": None}),
        ("/credential", {"action": "set", "value": 1}),
        ("/new", {"id": 1}),
    ]:
        assert host.post(path, json=body).status_code == 400


@pytest.mark.parametrize("host", ["prompts"], indirect=True)
def test_visible_website_uses_existing_permissions_without_pairing(host):
    session = host.post("/new", json={}).json()
    site = "https://shop.example"

    def ask():
        wait_for(
            lambda: host.post("/send", json={"id": session, "text": "website " + site}),
            lambda response: response.is_success,
        )
        return wait_for(
            lambda: host.get("/" + session, headers={"X-Reflexio-Render": "markdown"}).json(),
            lambda rows: rows and rows[-1]["kind"] == "browser_request",
        )[-1]["data"]

    for turn, allowed in enumerate((True, False), start=1):
        request = ask()
        assert request["site"] == site and request["native_browser"]
        decision = {"id": session, "token": request["token"], "allow": True, "scope": "turn"}
        if not allowed:
            assert host.post(
                "/access-rules", json={"group": "sites", "target": site, "decision": "block"}
            ).is_success
            assert host.post("/browser-decision", json=decision).status_code == 409
            decision = {"id": session, "token": request["token"], "allow": False}
        assert host.post("/browser-decision", json=decision).is_success
        # The prompt can disappear before the worker appends this turn's reply.
        answer = wait_for(
            lambda: [row for row in host.get("/" + session).json() if row["kind"] == "assistant"],
            lambda replies, expected=turn: len(replies) == expected,
        )[-1]["data"]
        assert (answer == "Approved " + site) == allowed


@pytest.mark.parametrize("host", ["prompts"], indirect=True)
def test_browser_permission_prompts_round_trip_through_http(host):
    session = host.post("/new", json={}).json()
    markdown = {"X-Reflexio-Render": "markdown"}

    def pending():
        return wait_for(
            lambda: host.get("/" + session, headers=markdown).json(),
            lambda rows: rows and rows[-1]["kind"] == "browser_request",
        )[-1]

    assert host.post(
        "/send", json={"id": session, "text": "allow https://store.example"}
    ).is_success
    request = pending()
    assert request["data"]["site"] == "https://store.example" and request["local"] is True
    attention = host.get("/" + session, headers={"X-Reflexio-Task-After": "0"}).json()
    assert attention == {"kind": "attention", "token": request["data"]["token"]}
    decision = {"id": session, "token": request["data"]["token"], "allow": True}
    for scope in ["mac_session", "mac_all"]:
        assert host.post("/browser-decision", json={**decision, "scope": scope}).status_code == 409
    unsaved = host.post("/browser-decision", json={**decision, "scope": "conversation"})
    assert unsaved.status_code == 409
    assert unsaved.json() == {"error": "This permission cannot be saved."}
    assert host.post("/browser-decision", json=decision).json() == {}
    rows = wait_for(
        lambda: host.get("/" + session).json(),
        lambda rows: rows and rows[-1]["kind"] == "assistant",
    )
    assert rows[-1]["data"] == "Approved https://store.example"

    # The previous turn may still hold its run lock briefly after its reply appears.
    sent = wait_for(
        lambda: host.post("/send", json={"id": session, "text": "app Notes"}),
        lambda response: response.status_code != 409,
    )
    assert sent.is_success
    request = pending()
    decision = {"id": session, "token": request["data"]["token"], "allow": True}
    for extra in [{}, {"scope": "always"}, {"scope": "mac_all", "token": "expired"}]:
        assert host.post("/browser-decision", json={**decision, **extra}).status_code == 409

    blocked = host.post(
        "/access-rules", json={"group": "apps", "target": "Notes", "decision": "block"}
    )
    assert blocked.json()["rules"] == {"Notes": "block"}
    rejected = host.post("/browser-decision", json={**decision, "scope": "mac_all"})
    assert rejected.status_code == 409
    assert "blocked" in rejected.json()["error"]
    assert host.post("/browser-decision", json={**decision, "allow": False}).is_success
    rules = host.post("/access-rules", json={"group": "apps"}).json()
    assert not rules["mac_all"] and not rules["has_sessions"]


@pytest.mark.parametrize("host", ["prompts"], indirect=True)
def test_gmail_approval_bound_to_pending_account_and_scope(host, tmp_path):
    from reflexio_agent.configuration.permissions import PermissionRules

    session = host.post("/new", json={}).json()
    account = "owner@example.org"

    def post_when_idle(path, **data):
        # The previous assistant row can be visible before the worker drops the run lock.
        response = wait_for(
            lambda: host.post(path, json={"id": session, **data}),
            lambda result: result.status_code != 409,
        )
        assert response.is_success

    def request(text):
        post_when_idle("/send", text=text)
        prompt = wait_for(
            lambda: host.get("/" + session, headers={"X-Reflexio-Render": "markdown"}).json(),
            lambda rows: rows and rows[-1]["kind"] == "browser_request",
        )[-1]
        return {"id": session, "token": prompt["data"]["token"], "allow": True}

    def answer(**change):
        return host.post("/browser-decision", json={**pending, **change}).status_code

    pending = request("gmail " + account)
    assert answer(scope="gmail_session", allow=False) == 400
    assert answer(scope="gmail_all", token="expired") == 409
    assert answer(scope="gmail_session", remember=True) == 409
    for scope in ["turn", "always", "conversation", "mac_all"]:
        assert answer(scope=scope) == 409
    rules = PermissionRules(tmp_path)
    assert not rules.gmail_allowed(session, account)
    assert answer(scope="gmail_session", account="forged@example.org") == 200
    assert answer(scope="gmail_all") == 409
    assert rules.gmail_allowed(session, account)
    assert not rules.gmail_allowed(session, "forged@example.org")
    assert not rules.gmail_allowed("other", account)
    pending = request("allow https://store.example")
    assert answer(scope="gmail_all") == 409
    assert answer(allow=False) == 200
    for invalid in [{"revoke_gmail": 1}, {"revoke_gmail": account, "decision": "allow"}]:
        assert host.post("/access-rules", json={"group": "personal", **invalid}).status_code == 400
    post_when_idle("/session-action", action="delete")
    assert not rules.gmail_allowed(session, account)


@pytest.mark.parametrize("host", ["prompts"], indirect=True)
def test_visual_action_rechecks_grant_without_prompting_again(host, tmp_path):
    from reflexio_agent.configuration.permissions import PermissionRules

    first, second = (host.post("/new", json={}).json() for _ in range(2))
    PermissionRules(tmp_path).approve_mac(first, "TextEdit", all_sessions=False)
    for session in (first, second):
        assert host.post("/send", json={"id": session, "text": "computer TextEdit"}).is_success
        if session == first:
            # Revoke after the initial check but before delivery. The second
            # session starts without a grant and must never prompt for a click.
            wait_for(lambda: (tmp_path / "ready-for-click").exists(), bool)
            assert host.post(
                "/access-rules", json={"group": "apps", "clear_sessions": True}
            ).is_success
            (tmp_path / "resume-click").touch()
        wait_for(
            lambda session=session: host.get("/" + session).json(),
            lambda rows: rows and rows[-1]["data"] == "Mac app access was revoked.",
        )
    assert host.post("/window-share", json={"action": "poll", "key": "expired"}).status_code == 409


@pytest.mark.parametrize("host", ["prompts"], indirect=True)
def test_mac_settings_and_session_lifetime(host, tmp_path):
    from reflexio_agent.configuration.permissions import PermissionRules

    def settings(**change):
        return host.post("/access-rules", json={"group": "apps", **change})

    for invalid in [
        {"mac_all": 1},
        {"mac_preview": "false"},
        {"clear_sessions": False},
        {"group": "sites", "mac_all": True},
        {"mac_all": True, "decision": "ask"},
        {"mac_all": True, "mac_preview": False},
    ]:
        assert settings(**invalid).status_code == 400
    assert not settings().json()["mac_all"]
    session = host.post("/new", json={}).json()
    other = host.post("/new", json={}).json()
    saved = PermissionRules(tmp_path)
    saved.approve_mac(session, "Calculator", all_sessions=False)
    assert settings().json()["has_sessions"]
    assert saved.mac_allowed(session) and not saved.mac_allowed(other)
    assert host.post("/session-action", json={"id": session, "action": "delete"}).is_success
    assert not settings().json()["has_sessions"]
    assert settings(mac_all=True).json()["mac_all"]
    assert PermissionRules(tmp_path).mac_allowed(other)
    assert host.post("/send", json={"id": other, "text": "app Notes"}).is_success
    wait_for(
        lambda: host.get("/" + other).json(),
        lambda rows: rows and rows[-1]["data"] == "Approved Notes",
    )
    assert not settings(mac_all=False).json()["mac_all"]
    assert not saved.mac_allowed(other)


def write_certificate(folder, address="127.0.0.2"):
    from datetime import UTC, datetime, timedelta
    from ipaddress import IPv4Address

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LAN test")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(IPv4Address(address))]), False)
        .sign(key, hashes.SHA256())
    )
    cert, private = folder / "lan.pem", folder / "lan.key"
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert, private


def second_loopback():
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.2", 0))
        except OSError:
            pytest.skip("Requires the 127.0.0.2 loopback address")


@pytest.fixture
def shared_host(tmp_path):
    second_loopback()
    cert, key = write_certificate(tmp_path)
    # Share on a second loopback address with Wi-Fi HTTPS and a session-only provider key.
    program = f"""
from ipaddress import IPv4Network
from reflexio_agent.interfaces import web
web.lan_interfaces = lambda: {{"127.0.0.2": IPv4Network("127.0.0.0/8")}}
def unavailable(*args):
    raise OSError("multicast unavailable")
web.advertise = unavailable
def ask_terminal(session, text, *args, capabilities, **kwargs):
    session.add("test", "user", text)
    if text == "email":
        target = {{"account": "owner@example.org", "thread": "abc123456789"}}
        capabilities.browser_prompt("gmail", target, lambda: None, None)
        return
    capabilities.host_prompt({{"job":"test","input":"hello"}}, lambda:None)
web.send=ask_terminal
web.serve(
    0, True, ("https://api.openai.com/v1", "session-key"),
    lan=True, https=({str(cert)!r}, {str(key)!r}), https_port=0,
)
"""
    with subprocess.Popen(
        [sys.executable, "-c", program],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "REFLEXIO_HOME": str(tmp_path)},
    ) as proc:
        try:
            assert proc.stdout
            lines = [proc.stdout.readline() for _ in range(8)]
            assert lines[0].startswith("Discovery unavailable.")
            origin, launch = lines[1].split()[-1].split("/#")
            lan = lines[3].split()[-1]
            pair_code = lines[4].split()[-1].replace("-", "")
            secure = lines[5].split()[-1]
            secure_code = lines[6].split()[-1].replace("-", "")
            approval_key = lines[7].split()[-1]
            with (
                httpx.Client(base_url=origin, headers={"Origin": origin}, trust_env=False) as local,
                httpx.Client(base_url=lan, headers={"Origin": lan}, trust_env=False) as remote,
                httpx.Client(
                    base_url=secure, headers={"Origin": secure}, trust_env=False, verify=False
                ) as phone,
            ):
                for client, path, code in [
                    (local, "/local-start", launch),
                    (remote, "/pair", pair_code),
                    (phone, "/pair", secure_code),
                ]:
                    access = client.post(path, json={"code": code}).json()["access"]
                    client.headers["Authorization"] = "Bearer " + access
                yield SimpleNamespace(
                    local=local, remote=remote, phone=phone, lan=lan, approval_key=approval_key
                )
        finally:
            proc.terminate()


def test_shared_service_keeps_host_settings_on_the_host(shared_host):
    local, remote, phone = shared_host.local, shared_host.remote, shared_host.phone
    settings = local.get("/settings").json()
    assert settings["session_key"] is True and settings["temporary_key"] is True
    saved = local.post("/settings", json={"provider": "openai", "action": "activate"})
    assert saved.status_code == 409
    assert saved.json() == {"error": "Restart without --session-key to manage saved connections."}
    assert local.post("/visit-repository", json={}).json() is True
    for client in (remote, phone):
        assert (
            client.post("/terminal", json={"action": "send", "job": "test", "id": "id"}).status_code
            == 403
        )
        assert client.post("/tasks", json={"action": "read"}).status_code == 403
        assert (
            client.post("/undo-skill", json={"id": str(uuid4()), "event": "unknown"}).status_code
            == 403
        )
        assert client.post("/context-diagnostics", json={}).status_code == 403
        assert client.post("/context-diagnostics", json={"enabled": True}).status_code == 403
        assert client.post("/packages", json={"action": "list"}).status_code == 403
        assert (
            client.post("/packages", json={"action": "catalog", "catalog": {}}).status_code == 403
        )
        assert client.post("/assistance", json={"action": "read"}).status_code == 403
        assert client.post("/notifications", json={"action": "read"}).status_code == 403
        assert (
            client.post(
                "/notifications", json={"action": "save", "changes": {"enabled": False}}
            ).status_code
            == 403
        )
        assert client.get("/keep-awake").status_code == 403
        assert client.post("/keep-awake", json={"mode": "always"}).status_code == 403
        response = client.post("/settings", json={"provider": "openai", "action": "activate"})
        assert response.status_code == 403
        assert response.json() == {"error": "Manage these settings on the host laptop."}
    # Managing assistance is a separate, connection-bound decision even for HTTPS.
    device = phone.post("/device-presence", json={"id": "a" * 32}).json()
    phone.headers["X-Reflexio-Connection"] = device["connection"]
    access = {"code": device["code"], "enabled": True}
    local.post("/device-access", json=access).raise_for_status()
    assert phone.post("/notifications", json={"action": "read"}).status_code == 403
    access["alerts"] = True
    assert phone.post("/device-access", json=access).status_code == 403
    local.post("/device-access", json=access).raise_for_status()
    result = phone.post("/notifications", json={"action": "read"}).json()
    assert "recent" not in result and result["grant"]
    assert phone.post("/personal-settings", json={}).status_code == 403
    save = {"action": "save", "changes": {"sound": False}, "grant": result["grant"]}
    phone.post("/notifications", json=save).raise_for_status()
    assert not local.post("/notifications", json={"action": "read"}).json()["prefs"]["sound"]
    local.post("/device-access", json=dict(access, enabled=False)).raise_for_status()
    local.post("/device-access", json=access).raise_for_status()
    assert phone.post("/notifications", json=save).status_code == 403
    local.post("/device-access", json={"code": device["code"], "enabled": False}).raise_for_status()
    assert phone.post("/notifications", json={"action": "read"}).status_code == 403
    session = remote.post("/new", json={}).json()
    plain = remote.post("/host-decision", json={"id": session, "allow": True})
    assert plain.status_code == 403
    assert plain.json() == {"error": "Use local chat or the paired HTTPS link."}
    wrong_key = phone.post("/host-decision", json={"id": session, "allow": True, "key": "guess"})
    assert wrong_key.status_code == 403
    assert wrong_key.json() == {"error": "Enter the host command key from the service terminal."}
    ended = phone.post(
        "/host-decision",
        json={"id": session, "allow": True, "key": shared_host.approval_key, "token": "old"},
    )
    assert ended.status_code == 409
    assert ended.json() == {"error": "This command request has ended."}
    trust = phone.post(
        "/host-decision",
        json={"id": session, "allow": True, "key": shared_host.approval_key, "scope": "trusted"},
    )
    assert trust.status_code == 400

    import time

    assert local.post("/send", json={"id": session, "text": "job"}).is_success
    headers = {"X-Reflexio-Render": "markdown"}
    rows = []
    for _ in range(100):
        rows = local.get("/" + session, headers=headers).json()
        if rows and rows[-1]["kind"] == "host_request":
            break
        time.sleep(0.02)
    token = rows[-1]["data"]["token"]
    assert not any(
        row["kind"] == "host_request" for row in phone.get("/" + session, headers=headers).json()
    )
    body = {"id": session, "token": token, "allow": True, "key": shared_host.approval_key}
    assert phone.post("/host-decision", json=body).status_code == 409
    assert local.post("/host-decision", json=body).is_success

    # A host-only decision must not direct the phone to a prompt it cannot see.
    mail = local.post("/new", json={}).json()
    assert local.post("/send", json={"id": mail, "text": "email"}).is_success
    for _ in range(100):
        rows = local.get("/" + mail, headers=headers).json()
        if rows and rows[-1]["kind"] == "browser_request":
            break
        time.sleep(0.02)
    assert rows[-1]["kind"] == "browser_request"
    for client, state in [(local, "attention"), (phone, "working"), (remote, "working")]:
        row = next(s for s in client.get("/sidebar").json() if s["id"] == mail)
        assert row["activity"] == state
    decline = {"id": mail, "token": rows[-1]["data"]["token"], "allow": False}
    assert local.post("/browser-decision", json=decline).is_success


def test_shared_listener_sheds_connections_beyond_its_worker_limit(shared_host):
    address, port = shared_host.lan.removeprefix("http://").split(":")
    idle = [socket.create_connection((address, int(port)), timeout=5) for _ in range(32)]
    try:
        with socket.create_connection((address, int(port)), timeout=5) as extra:
            extra.sendall(b"GET / HTTP/1.0\r\n\r\n")
            try:
                assert extra.recv(1024) == b""
            except ConnectionResetError:
                pass
    finally:
        for connection in idle:
            connection.close()

    def status():
        # Until the closed sockets free their worker slots, new connections are dropped.
        try:
            return shared_host.remote.get("/sessions").status_code
        except httpx.TransportError:
            return None

    wait_for(status, lambda status: status == 200)


def refused_start(*args, **kwargs):
    """Run serve and re-raise how it stopped, failing instead of hanging if it starts serving."""
    outcome = {}

    def run():
        try:
            web.serve(*args, **kwargs)
        except BaseException as exc:  # Re-raised in the test thread
            outcome["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(15)
    if thread.is_alive():
        pytest.fail("serve kept running instead of refusing to start")
    if "error" not in outcome:
        pytest.fail("serve returned instead of refusing to start")
    raise outcome["error"]


def test_unreadable_https_certificate_stops_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    with pytest.raises(SystemExit, match="Could not load the Wi-Fi HTTPS certificate and key"):
        refused_start(0, True, "", lan=True, https=(tmp_path / "missing.pem", tmp_path / "x.key"))


def test_required_sharing_stops_when_interfaces_cannot_be_read(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    def unreadable():
        raise OSError("netlink unavailable")

    monkeypatch.setattr(web, "lan_interfaces", unreadable)
    with pytest.raises(SystemExit, match="Could not inspect network interfaces for --lan"):
        refused_start(0, True, "", lan=True)


def test_second_service_refuses_to_start(tmp_path, monkeypatch):
    from filelock import FileLock

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    with FileLock(str(tmp_path / ".internal/locks/service.lock")):
        with pytest.raises(SystemExit, match="An agent is already running"):
            refused_start(0, True, "", lan=False)
    assert not (tmp_path / ".internal/state/service.url").exists()


def test_required_sharing_stops_when_no_listener_opens(tmp_path, monkeypatch, capsys):
    from ipaddress import IPv4Network

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    # A documentation address is never assigned to a local interface.
    monkeypatch.setattr(web, "lan_interfaces", lambda: {"192.0.2.1": IPv4Network("192.0.2.0/24")})
    with pytest.raises(SystemExit, match="Could not open a Wi-Fi link"):
        refused_start(0, True, "", lan=True)
    assert "Could not share on 192.0.2.1" in capsys.readouterr().out


def test_busy_https_port_stops_startup(tmp_path, monkeypatch):
    from ipaddress import IPv4Network

    second_loopback()
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(web, "lan_interfaces", lambda: {"127.0.0.2": IPv4Network("127.0.0.0/8")})
    with socket.socket() as busy:
        busy.bind(("127.0.0.2", 0))
        busy.listen()
        port = busy.getsockname()[1]
        with pytest.raises(SystemExit, match=f"Could not open Wi-Fi HTTPS on 127.0.0.2:{port}"):
            refused_start(0, True, "", lan=True, https=write_certificate(tmp_path), https_port=port)
    assert not (tmp_path / ".internal/state/service.url").exists()


def test_device_presence_requires_authentication_and_returns_brief_details(host):
    device_id = "a" * 32
    assert host.get("/devices", headers={"Authorization": ""}).status_code == 403
    assert (
        host.post(
            "/device-presence", json={"id": device_id}, headers={"Authorization": ""}
        ).status_code
        == 403
    )
    assert host.post("/device-presence", json={"id": "invalid"}).status_code == 400
    assert host.post("/device-presence", json=[]).status_code == 400
    assert host.post("/device-presence", json={"id": "x" * 128}).status_code == 413
    assert host.get("/devices").json() == []
    agent = "Macintosh Electron/45.0.0"
    assert (
        host.post(
            "/device-presence", json={"id": device_id}, headers={"User-Agent": agent}
        ).status_code
        == 200
    )
    (device,) = host.get("/devices", headers={"X-Reflexio-Device": device_id}).json()
    assert device.pop("last_seen") > 0
    assert device == {
        "client": "Reflexio desktop app",
        "platform": "macOS",
        "local": True,
        "active": True,
        "current": True,
    }


def test_rejected_documents_do_not_create_chats_or_save_originals(host, tmp_path):
    before = host.get("/sessions").json()
    for name, message in [
        ("../report.pdf", "valid filename"),
        ("report.exe", "PDF or Word"),
    ]:
        response = host.post(
            "/send", json={"text": "Save", "document": name, "document_data": "YQ=="}
        )
        assert response.status_code == 400
        assert message in response.json()["error"]
    response = host.post(
        "/send",
        json={
            "text": "x" * 1_500_000,
            "document": "report.pdf",
            "document_data": "YQ==",
        },
    )
    assert response.status_code == 413
    assert "Shorten the message" in response.json()["error"]
    assert host.get("/sessions").json() == before
    assert not list(tmp_path.rglob("*.pdf"))
    assert not list(tmp_path.rglob("*.exe"))


def test_file_import_limits_only_exempt_the_attachment(host):
    scope = host.post("/vault", json={"action": "create"}).json()["scope"]
    assert host.post("/vault", json={"action": "files", "enabled": True, "scope": scope}).is_success
    upload = dict(op="import", scope=scope, path="Report.txt", content="YWFh" * 400_000)
    assert host.post("/notes", json=upload).is_success
    listing = dict(op="files", scope=scope)
    (item,) = host.post("/notes", json=listing).json()["items"]
    assert item["size"] == 1_200_000
    for request in [listing, {**upload, "content": "YQ=="}]:
        assert host.post("/notes", json={**request, "query": "x" * 1_500_000}).status_code == 413


@pytest.mark.parametrize("host", ["privacy"], indirect=True)
def test_mac_permissions_report_request_and_open_settings_on_the_host(host):
    page = host.get("/").text
    assert 'const hostOS = "macOS"' in page
    assert host.get("/keep-awake").json()["mode"] == "off"
    assert host.post("/keep-awake", json={"mode": "invalid"}).status_code == 400
    assert host.post("/keep-awake", json={"mode": "working"}).json()["mode"] == "working"
    state = host.get("/mac-permissions").json()
    assert state["app"] == "Wave" and state["automation"] == "not-determined"
    requested = host.post("/mac-permissions", json={"action": "request", "kind": "automation"})
    assert requested.json()["opened"] is False
    assert requested.json()["automation"] == "granted"
    opened = host.post("/mac-permissions", json={"action": "open", "kind": "files"}).json()
    assert opened["opened"] is True
    assert opened["calls"] == [["request", "automation"], ["open", "files"]]
    for body in (
        {"action": "erase", "kind": "files"},
        {"action": "request", "kind": "files"},
        {"action": "open", "kind": "camera"},
        {"action": "open"},
    ):
        assert host.post("/mac-permissions", json=body).status_code == 400
    unreachable = host.post("/mac-permissions", json={"action": "request", "kind": "local_network"})
    assert unreachable.status_code == 503
    assert unreachable.json() == {"error": "Could not reach Reminders."}
    failed = host.post("/mac-permissions", json={"action": "open", "kind": "notifications"})
    assert failed.status_code == 503
    assert failed.json() == {"error": "Could not reach macOS settings."}
    anonymous = httpx.get(str(host.base_url) + "/mac-permissions", trust_env=False)
    assert anonymous.status_code == 403


@pytest.mark.parametrize("host", ["privacy"], indirect=True)
def test_live_companion_rejects_attachment_before_binding(host):
    headers = {"Content-Type": "application/octet-stream", "X-Reflexio-Voice": "live"}
    assert host.post("/dictation", content=b"ok", headers=headers).json()["text"] == "live speech"
    preview = dict(headers, **{"X-Reflexio-Voice": "live-preview"})
    assert host.post("/dictation", content=b"ok", headers=preview).json()["text"] == "live partial"
    headers["X-Reflexio-Terms"] = "Central Station,Transit"
    assert host.post("/dictation", content=b"ok", headers=headers).json()["text"] == (
        "Central Station, Transit"
    )
    message = {"share": "selected", "text": "Hello"}
    image = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()
    response = host.post("/send", json=dict(message, image=image))
    assert response.status_code == 400 and "Stop sharing" in response.json()["error"]
    assert host.post("/send", json=message).status_code == 200
    assert host.post("/send", json=message).status_code == 409


@pytest.mark.parametrize("host", ["privacy"], indirect=True)
def test_companion_continues_only_an_existing_call_when_locked(host, tmp_path):
    def voice(action, key=""):
        return host.post("/window-share", json={"action": "voice-" + action, "key": key})

    def setting(enabled):
        return host.post("/access-rules", json={"group": "apps", "mac_voice_locked": enabled})

    assert setting("yes").status_code == 400
    assert setting(True).json()["mac_voice_locked"]
    key = voice("start").json()["key"]
    (tmp_path / "test-lock").touch()
    assert setting(True).status_code == 409
    assert voice("start").status_code == 409
    assert voice("check", key).json()["locked"]
    msg = {"text": "Continue the story", "companion": True}
    assert host.post("/send", json=msg).status_code == 403
    assert host.post("/send", json=msg | {"locked_voice": True}).status_code == 409
    msg.update(voice_call=key, locked_voice=True)
    assert host.post("/send", json=msg | {"companion": False}).status_code == 403
    sent = host.post("/send", json=msg)
    assert sent.status_code == 200
    turns = wait_for(
        lambda: host.get("/" + sent.json()).json(),
        lambda events: any(e["kind"] == "finished" for e in events),
    )
    assert any(e["kind"] == "assistant" for e in turns), turns
    assert not any(e["kind"] == "tool_started" or key in str(e) for e in turns)
    assert not setting(False).json()["mac_voice_locked"]
    assert voice("check", key).status_code == 409


@pytest.mark.parametrize("host", ["privacy"], indirect=True)
def test_local_voice_task_requires_separate_valid_session(host):
    message = {"voice_task": f"gmail:{uuid4()}", "text": "Open Gmail"}
    for invalid in (
        {"voice_task": "unknown:" + str(uuid4())},
        {"voice_task": "gmail:short"},
        {"companion": True},
        {"text": "/tune"},
        {"share": "selected"},
        {"image": base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()},
    ):
        assert host.post("/send", json=message | invalid).status_code == 403
    for invalid in ({"text": "/tune"}, {"share": "selected"}):
        data = {"text": "Hello", "companion": True} | invalid
        assert host.post("/send", json=data).status_code == 403
    direct = host.post("/send", json={"text": "Open Calculator", "companion": True})
    assert direct.status_code == 200
    turns = wait_for(
        lambda: host.get("/" + direct.json()).json(),
        lambda events: any(e["kind"] == "finished" for e in events),
    )
    assert any(e["kind"] == "started" and e["data"]["companion"] for e in turns)
    answer = next(e["id"] for e in turns if e["kind"] == "assistant")
    assert host.post("/retry", json={"id": direct.json(), "reply": answer}).status_code == 400
    response = host.post("/send", json=message)
    assert response.status_code == 200
    rows = wait_for(
        lambda: host.get("/" + response.json()).json(),
        lambda events: any(e["kind"] == "finished" for e in events),
    )
    assert any(e["kind"] == "assistant" and "Connect Chrome" in e["data"] for e in rows)
    reply = next(e["id"] for e in rows if e["kind"] == "assistant")
    assert host.post("/retry", json={"id": response.json(), "reply": reply}).status_code == 400


@pytest.mark.parametrize("host", ["privacy"], indirect=True)
def test_page_context_is_local_unlocked_companion_only(host):
    message = {"text": "Discuss this", "working_context": {"page": "tasks"}}
    assert host.post("/send", json=message).status_code == 400
    message["companion"] = True
    for fields in (
        {"locked_voice": True},
        {"voice_focus": "foreign"},
        {"working_context": {"page": "tasks", "nested": {}}},
        {"working_context": {"page": "settings", "summary": "x" * 3100}},
        {"working_context": {"page": "other"}},
    ):
        assert host.post("/send", json=message | fields).status_code == 400
    assert (
        host.post(
            "/send", json={"text": "Discuss", "companion": True, "voice_focus": "expired"}
        ).status_code
        == 409
    )
    assert host.post("/send", json=message).is_success


def test_discovery_respects_component_modes_without_erasing_records(host, tmp_path):
    skill = tmp_path / "skills" / "report" / "SKILL.md"
    tool = tmp_path / "tools" / "count" / "tool.sh"
    skill.parent.mkdir(parents=True)
    tool.parent.mkdir(parents=True)
    skill.write_text("---\nname: report\ndescription: Weekly report\n---\nInclude the date.")
    tool.write_text("wc -l report.txt")
    config = tmp_path / "config.yaml"
    saved = yaml.safe_load(config.read_text()) if config.exists() else {}

    def choose(**modes):
        config.write_text(yaml.safe_dump({**saved, "component_modes": modes}))

    choose(skills="use", tools="off")
    assert host.get("/skills").json() == [{"name": "report", "description": "Weekly report"}]
    assert host.get("/launcher-sources").json() == []
    choose(skills="off", tools="use")
    assert host.get("/skills").json() == []
    assert host.get("/launcher-sources").json() == [{"kind": "tools", "name": "count"}]
    assert skill.exists() and tool.exists()
