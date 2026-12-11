import os
import subprocess
import sys
from uuid import uuid4

import httpx
import pytest

pytestmark = pytest.mark.integration


@pytest.fixture
def host(tmp_path, request):
    if getattr(request, "param", None) == "workers":
        (tmp_path / "test-workers").touch()
    # Keep provider, speech and credential boundaries deterministic while exercising real HTTP.
    program = """
from reflexio_agent.interfaces import web, dictation, speech as audio
from reflexio_agent.configuration import home
from reflexio_agent.secrets import NoKeychain
def speech(pcm):
    if pcm == b"xx": raise BlockingIOError("busy")
    if pcm == b"yy": raise RuntimeError()
    return "hello"
dictation.transcribe = speech
def synthesize(engine, text):
    assert engine == "local"
    if text == "busy": raise BlockingIOError("busy")
    if text == "invalid": raise ValueError("invalid")
    if text == "offline": raise OSError("offline")
    return b"clip", "audio/wav"
audio.synthesize = synthesize
keys = {}
def credential(action, key, value):
    if action == "set":
        if not value: raise NoKeychain("locked")
        keys[key] = value
    elif action == "delete": keys.pop(key, None)
    return keys.get(key, "")
web.credential = credential
web.REPOSITORY_PUBLIC = True
web.star_prompt_after = lambda _: 1
if (home() / "test-workers").exists():
    import time
    start = web.threading.Thread.start
    def start_worker(thread):
        if (home() / "fail-start").exists() and "(work)" in thread.name:
            raise RuntimeError("no threads")
        return start(thread)
    web.threading.Thread.start = start_worker
    def delayed(*args, **kwargs):
        while not (home() / "release").exists():
            time.sleep(.01)
        raise OSError("worker failed")
    web.send = delayed
web.serve(0, True, "")
"""
    with subprocess.Popen(
        [sys.executable, "-c", program],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "REFLEXIO_HOME": str(tmp_path)},
    ) as proc:
        try:
            assert proc.stdout
            origin, key = proc.stdout.readline().split()[-1].split("/#")
            with httpx.Client(
                base_url=origin,
                headers={"Origin": origin},
                trust_env=False,
            ) as client:
                result = client.post("/local-start", json={"code": key})
                result.raise_for_status()
                client.headers["Authorization"] = "Bearer " + result.json()["access"]
                yield client
        finally:
            proc.terminate()


def test_local_launch_limits_incorrect_codes(host):
    for _ in range(5):
        assert host.post("/local-start", json={"code": "invalid"}).status_code == 403
    assert host.post("/local-start", json={"code": "invalid"}).status_code == 429
    assert host.get("/sessions").status_code == 200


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


def test_dictation_http_outcomes(host):
    for pcm, status in [(b"x", 413), (b"xx", 409), (b"yy", 503), (b"ok", 200)]:
        response = host.post(
            "/dictation", content=pcm, headers={"Content-Type": "application/octet-stream"}
        )
        assert response.status_code == status
        assert response.json().get("text") == ("hello" if status == 200 else None)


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
    assert host.get("/" + session, headers=headers).headers["X-Reflexio-Working"] == "1"
    (tmp_path / "release").touch()
    deadline = monotonic() + 5
    while monotonic() < deadline:
        response = host.get("/" + session, headers=headers)
        if response.headers["X-Reflexio-Working"] == "0":
            assert response.json()[-1]["kind"] == "notice"
            return
        sleep(0.02)
    pytest.fail("Failed worker remained active")


def test_browser_permission_decisions_validate_scope_and_request(host):
    session = host.post("/new", json={}).json()
    for path, fields, status in [
        ("/host-decision", {"allow": "yes"}, 400),
        ("/host-decision", {"allow": True, "scope": "always"}, 400),
        ("/host-decision", {"allow": True}, 409),
        ("/browser-decision", {"allow": "yes"}, 400),
        ("/browser-decision", {"allow": False, "remember": True}, 400),
        ("/browser-decision", {"allow": False}, 409),
        ("/send", {"text": "hi", "terminal_mode": "invalid"}, 400),
    ]:
        assert host.post(path, json={"id": session, **fields}).status_code == status


def test_speech_http_outcomes(host):
    for message, status in [("busy", 409), ("invalid", 400), ("offline", 503), ("ok", 200)]:
        response = host.post("/speech", json={"engine": "local", "text": message})
        assert response.status_code == status
        if status == 200:
            assert response.headers["Content-Type"] == "audio/wav"
            assert response.content == b"clip"


def test_dashboard_omits_non_regular_entries(tmp_path, monkeypatch):
    from reflexio_agent.interfaces import dashboard

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    memory = tmp_path / "memory"
    memory.mkdir(exist_ok=True)
    (memory / "folder.md").mkdir()
    (memory / "valid.md").write_text("Notes")
    assert [item["name"] for item in dashboard.entries("memory")] == ["valid"]
    assert dashboard.entry("memory", "folder", "installed") is None
