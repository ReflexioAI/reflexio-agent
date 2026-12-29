"""Local AI setup never executes model text or commits an untested connection."""

import hashlib
import io
import subprocess
import tarfile
import threading
import time
from contextlib import nullcontext
from unittest.mock import Mock

import httpx
import pytest
from playwright.sync_api import expect

from reflexio_agent import models as provider_models
from reflexio_agent.configuration import local_setup as local
from reflexio_agent.configuration import model_server, ollama, read_config, settings, setup
from reflexio_agent.configuration.permissions import PermissionRules

FAST = "qwen3.5:0.8b"
MODEL = "qwen3.5:4b"


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(model_server, "guidance", lambda: {"ram": 18, "free": 30})
    monkeypatch.setattr(ollama.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(ollama.platform, "machine", lambda: "arm64")
    return local.LocalSetup(PermissionRules(tmp_path))


def wait(host, token):
    for _ in range(200):
        state = host.request("status", token)
        if not state.get("running"):
            return state
        time.sleep(0.01)
    pytest.fail("Setup stuck")


def apply(host, **options):
    token = host.request("plan", **options)["token"]
    host.request("start", token)
    return wait(host, token)


def response(**kwargs):
    return httpx.Response(200, request=httpx.Request("GET", "https://example.org"), **kwargs)


@pytest.mark.unit
def test_local_sources(host, monkeypatch):
    def data(**kw):
        monkeypatch.setattr(httpx, "stream", lambda *a, **k: nullcontext(response(**kw)))

    data(
        json={
            "models": [
                None,
                {},
                {"name": "x-cloud"},
                {"name": "y", "remote_host": "offsite"},
                {"name": "bad\nname"},
                {"name": MODEL, "digest": "rev"},
            ]
        }
    )
    assert local.inventory(model_server.OLLAMA) == {MODEL: "rev"}
    data(json={"data": [{"id": "My model"}]})
    assert local.inventory(local.STUDIO) == {"My model": "My model"}
    data(content=b"x" * 2000001)
    assert local.inventory(local.STUDIO) is None
    data(content=b"x")
    assert local.inventory(local.STUDIO) is None
    data(text='{"completed":4,"total":8}\n{"status":"success"}')
    progress = Mock()
    plan = local.propose("fast", "", ("ask", 1))[0]
    local.pull(plan, progress)
    assert progress.call_args_list[0].args[1:] == (4, 8)
    data(json={"error": "sensitive local message"})
    with pytest.raises(ValueError, match="download stopped"):
        local.pull(plan, progress)
    for body in [
        {},
        {"choices": [{"message": {"content": "wrong"}}]},
        {"choices": [{"message": {"content": "{}"}}]},
    ]:
        monkeypatch.setattr(httpx, "post", lambda *a, body=body, **kw: response(json=body))
        with pytest.raises(ValueError, match="format"):
            local.probe(plan)

    def reply(url, **kwargs):
        payload = kwargs["json"]
        assert payload["model"] == FAST and payload["reasoning_effort"] == "none"
        assert kwargs["trust_env"] is False and len(payload["messages"]) == 1
        return response(json={"choices": [{"message": {"content": '{"reply":"42"}'}}]})

    monkeypatch.setattr(httpx, "post", reply)
    local.probe(plan)


@pytest.mark.unit
def test_preflight(host, monkeypatch):
    servers = {local.STUDIO: {"local-custom": "v"}}
    monkeypatch.setattr(local, "inventory", servers.get)
    plan = host.request("plan")
    assert plan["download"] == 0 and plan["endpoint"] == local.STUDIO
    assert host.request("plan", preference="fast")["model"] == FAST
    assert host.request("plan", preference="quality")["model"] == MODEL
    servers[model_server.OLLAMA] = {MODEL: "v"}
    assert host.request("plan", choice="LM Studio · local-custom")["model"] == "local-custom"
    with pytest.raises(ValueError, match="expired"):
        host.request("plan", choice="Ollama · https://example.org")
    with pytest.raises(ValueError, match="preference"):
        host.request("plan", preference="; echo")
    monkeypatch.setattr(model_server, "guidance", lambda: {"ram": 6, "free": 1})
    with pytest.raises(ValueError, match="space"):
        host.request("plan", preference="balanced")

    def saved(endpoint):
        setup.write_config(
            {"provider": "server", "model_server": {"endpoint": endpoint, "restricted": True}}
        )

    saved("https://example.org")
    with pytest.raises(ValueError, match="saved server"):
        host.request("plan")
    saved(local.STUDIO)
    servers[local.STUDIO] = {}
    with pytest.raises(ValueError, match="No chat models"):
        host.request("plan")
    del servers[local.STUDIO]
    with pytest.raises(ValueError, match="Start your saved"):
        host.request("plan")


@pytest.mark.unit
def test_cached_download_and_override(host, monkeypatch):
    monkeypatch.setattr(local, "inventory", lambda url: None)
    ollama.release().mkdir(parents=True)
    folder = ollama.root() / "models/manifests/registry.ollama.ai/library/qwen3.5"
    folder.mkdir(parents=True)
    (folder / "0.8b").write_text("downloaded")
    review = host.request("plan")
    assert review["download"] == 0 and review["model"] == FAST
    monkeypatch.setattr(ollama, "start", lambda: None)
    monkeypatch.setattr(local, "inventory", lambda url: {FAST: "server-digest"})
    monkeypatch.setattr(local, "probe", lambda plan: None)
    monkeypatch.setattr(model_server, "discover", lambda *a: [FAST])
    host.request("start", review["token"])
    assert wait(host, review["token"])["ready"]
    monkeypatch.setattr(local, "inventory", lambda url: None)
    review = host.request("plan")
    (folder / "0.8b").write_text("different")
    monkeypatch.setattr(local, "inventory", lambda url: {FAST: "server-digest"})
    host.request("start", review["token"])
    assert "expired" in wait(host, review["token"])["error"]
    monkeypatch.setenv("REFLEXIO_MODEL", "fixed")
    with pytest.raises(ValueError, match="override"):
        host.request("plan")


@pytest.mark.unit
def test_replay_revoke_cancel_and_switch(host, monkeypatch):
    models = {MODEL: "first"}
    monkeypatch.setattr(
        local, "inventory", lambda url: models if url == model_server.OLLAMA else None
    )
    monkeypatch.setattr(model_server, "discover", lambda *a: [MODEL])
    token = host.request("plan")["token"]
    host.expires = 0
    with pytest.raises(ValueError, match="expired"):
        host.request("start", token)
    token = host.request("plan")["token"]
    host.permissions.set_review_mode("read")
    with pytest.raises(ValueError, match="read-only"):
        host.request("start", token)
    host.permissions.set_review_mode("standard")
    with pytest.raises(ValueError, match="expired"):
        host.request("start", token)
    token = host.request("plan")["token"]
    models[MODEL] = "replaced"
    host.request("start", token)
    assert "expired" in wait(host, token)["error"]
    with pytest.raises(ValueError, match="expired"):
        host.request("start", token)
    entered = threading.Event()
    release = threading.Event()

    def pause(plan):
        entered.set()
        release.wait(3)

    monkeypatch.setattr(local, "probe", lambda plan: None)
    monkeypatch.setattr(model_server, "discover", lambda *args: pause(None))
    token = host.request("plan")["token"]
    host.request("start", token)
    assert entered.wait(2)
    with pytest.raises(ValueError, match="expired"):
        host.request("start", "wrong")
    # Cancellation must reach the worker while final /models is still stalled.
    host.request("cancel", token)
    release.set()
    monkeypatch.setattr(model_server, "discover", lambda *args: [MODEL])
    assert "canceled" in wait(host, token)["error"]
    assert not read_config()
    monkeypatch.setattr(local, "probe", lambda plan: host.permissions.set_review_mode("ask"))
    assert "expired" in apply(host)["error"]
    monkeypatch.setattr(local, "probe", lambda plan: setup.write_config({"provider": "anthropic"}))
    assert "expired" in apply(host)["error"]
    assert read_config() == {"provider": "anthropic"}
    monkeypatch.setattr(local, "probe", lambda plan: None)
    assert apply(host)["ready"]
    config = read_config()
    assert config["model"] == MODEL and config["model_server"]["restricted"]
    assert "managed" not in config["model_server"]


@pytest.mark.unit
def test_managed_model_commit(host, monkeypatch):
    models = {}
    monkeypatch.setattr(local, "inventory", lambda url: models if url == ollama.ENDPOINT else None)
    monkeypatch.setattr(model_server, "discover", lambda *a: list(models))
    install, stop = Mock(), Mock()
    start = Mock(return_value=stop)
    monkeypatch.setattr(ollama, "install", install)
    monkeypatch.setattr(ollama, "start", start)
    monkeypatch.setattr(local, "pull", lambda plan, progress: None)
    assert "not found" in apply(host)["error"]
    stop.assert_called_once()
    monkeypatch.setattr(local, "pull", lambda plan, progress: models.update({plan.model: "rev"}))
    monkeypatch.setattr(local, "probe", Mock(side_effect=httpx.ReadTimeout("hidden")))
    assert "hidden" not in apply(host)["error"] and not read_config()
    monkeypatch.setattr(local, "probe", lambda plan: None)
    assert apply(host)["ready"]
    saved = read_config()["model_server"]
    assert saved["managed"] and saved["endpoint"] == ollama.ENDPOINT
    start.reset_mock()
    model_server.check_destination(ollama.ENDPOINT, connection=saved["id"])
    start.assert_called_once()
    stop.reset_mock()
    start.side_effect = lambda: setup.write_config({}) or stop
    with pytest.raises(ValueError, match="server changed"):
        model_server.check_destination(ollama.ENDPOINT, connection=saved["id"])
    stop.assert_called_once()
    setup.write_config({"model_server": {**saved, "endpoint": local.STUDIO}})
    with pytest.raises(ValueError, match="address"):
        model_server.check_destination(local.STUDIO, connection=saved["id"])


@pytest.mark.unit
def test_verified_download(host, monkeypatch):
    body = io.BytesIO()
    with tarfile.open(fileobj=body, mode="w:gz") as package:
        package.addfile(tarfile.TarInfo("ollama"))
    data = body.getvalue()
    release = ollama.asset()
    assert release[0].endswith(".tgz")
    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(
            **kw, transport=httpx.MockTransport(lambda r: httpx.Response(200, content=data))
        ),
    )
    with pytest.raises(ValueError, match="verified"):
        ollama.install(Mock())
    assert not ollama.release().exists()
    monkeypatch.setitem(
        ollama.ASSETS,
        ("Darwin", "arm64"),
        (release[0], len(data), hashlib.sha256(data).hexdigest()),
    )
    ollama.install(Mock())
    assert (ollama.release() / "ollama").is_file()
    monkeypatch.setattr(ollama.platform, "machine", lambda: "unknown")
    with pytest.raises(ValueError, match="unavailable"):
        ollama.asset()
    monkeypatch.setattr(ollama.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(ollama.platform, "system", lambda: "Linux")
    monkeypatch.setattr(ollama.shutil, "which", lambda *a, **kw: None)
    with pytest.raises(ValueError, match="zstd"):
        ollama.asset()


@pytest.mark.unit
def test_runtime_ownership(host, monkeypatch):
    with pytest.raises(ValueError, match="missing"):
        ollama.start()
    ollama.release().mkdir(parents=True)
    (ollama.release() / "ollama").touch()
    monkeypatch.setattr(ollama, "listening", lambda: True)
    with pytest.raises(ValueError, match="port"):
        ollama.start()
    proc = Mock()
    proc.poll.return_value = 1
    launch = Mock(return_value=proc)
    monkeypatch.setattr(ollama.subprocess, "Popen", launch)
    monkeypatch.setattr(
        ollama, "listening", Mock(side_effect=[False, False, False, True, True, False])
    )
    with pytest.raises(ValueError, match="could not start"):
        ollama.start()
    proc.poll.return_value = None
    stop = ollama.start()
    assert stop
    try:
        env = launch.call_args.kwargs["env"]
        assert env["OLLAMA_NO_CLOUD"] == "1" and env["OLLAMA_HOST"].startswith("127.0.0.1:")
        assert ollama.start() is None
        with pytest.raises(ValueError, match="starting"):
            ollama.start()
        proc.wait.side_effect = [subprocess.TimeoutExpired("serve", 5), 0]
    finally:
        stop()
    proc.kill.assert_called_once()


@pytest.mark.unit
def test_restart_releases_child_and_dead_owner(host, monkeypatch):
    ollama.release().mkdir(parents=True)
    (ollama.release() / "ollama").touch()
    first, second = Mock(), Mock()
    first.poll.return_value = second.poll.return_value = None
    monkeypatch.setattr(ollama.subprocess, "Popen", Mock(side_effect=[first, second]))
    monkeypatch.setattr(ollama, "listening", Mock(side_effect=[False, True, False, True]))
    previous = ollama.start()
    assert previous
    first.poll.return_value = 1
    assert ollama.start()
    previous()
    second.terminate.assert_not_called()
    host.close()
    second.terminate.assert_called_once()
    assert not ollama._owned


@pytest.fixture
def web_setup(web_setup):
    return (
        web_setup
        + """
import time
from reflexio_agent import models as provider_models
from reflexio_agent.configuration import local_setup as local, model_server
model_server.guidance = lambda: {"ram":24, "free":40}
models = {"qwen3.5:4b":"rev", "local-custom":"rev"}
local.inventory = lambda url: models if url == model_server.OLLAMA else None
local.pull = lambda plan, progress: models.update({plan.model:"rev"})
model_server.discover = lambda *args: list(models)
def sample(plan):
    if plan.model=="local-custom":
        raise ValueError("The model failed the chat format test.")
    time.sleep(1.2)
local.probe = sample
"""
    )


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["first_run"], indirect=True)
def test_host_reviews_download_and_can_recover(chat_page, tmp_path):
    page = chat_page
    page.set_viewport_size({"width": 375, "height": 730})
    page.set_default_timeout(8000)
    q = page.locator
    q("#firstLocalAI").click()
    row = q(".local-setup")
    controls = row.locator("select")
    primary = row.locator(".primary")
    expect(primary).to_have_text("Test and use")
    expect(controls.last).to_have_value("Ollama · qwen3.5:4b")
    controls.first.select_option("fast")
    expect(primary).to_have_text("Install and use")
    expect(controls.last).to_have_value("Ollama · qwen3.5:0.8b")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    controls.last.select_option("Ollama · local-custom")
    expect(primary).to_have_text("Test and use")
    primary.click()
    expect(row).to_contain_text("failed the chat format test")
    assert "model_server:" not in (tmp_path / "config.yaml").read_text()
    primary.click()
    expect(primary).to_have_text("Install and use")
    row.get_by_text("Cancel", exact=True).click()
    q("#setupProvider").select_option("server")
    q("#automaticServer").click()
    expect(primary).to_have_text("Test and use")
    primary.click()
    expect(row).to_contain_text("Testing a sample reply")
    row.get_by_text("Cancel", exact=True).click()
    expect(row).to_have_count(0)
    page.wait_for_timeout(1400)
    assert "model_server:" not in (tmp_path / "config.yaml").read_text()
    q("#automaticServer").click()
    controls.first.select_option("quality")
    expect(primary).to_have_text("Install and use")
    primary.click()
    expect(q("#starter")).to_be_visible()
    assert "qwen3.5:9b" in (tmp_path / "config.yaml").read_text()
    q("#startSetup").click()
    q("#starterGuide").get_by_text("Set up local AI").click()
    expect(primary).to_have_text("Test and use")
    page.keyboard.press("Escape")
    draft = q("#chat form textarea")
    draft.fill("/settings setup local-fast")
    draft.press("Enter")
    q("#settingBody .setup-guide button").click()
    expect(controls.first).to_have_value("fast")
    expect(primary).to_have_text("Install and use")
    page.evaluate("localStorage.terminalMode='workspace'")
    primary.click()
    expect(row).to_contain_text("Host commands are disabled")
    page.keyboard.press("Escape")
    if q("#startSetup").is_visible():
        q("#startSetup").click()
    q("#starterGuide").get_by_text("Set up local AI").click()
    expect(row).to_contain_text("Host commands are disabled")


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["first_run"], indirect=True)
@pytest.mark.parametrize("lost", ["start", "status"])
def test_lost_setup_response_keeps_cancel(chat_page, lost):
    page = chat_page
    calls = []

    def route(request):
        action = request.request.post_data_json["action"]
        calls.append(action)
        if action == lost:
            request.fulfill(status=503, json={"error": "Unavailable"})
        elif action in ("start", "cancel"):
            request.fulfill(json={"running": True, "stage": "Testing a sample reply"})
        else:
            request.continue_()

    page.route("**/local-setup", route)
    page.locator("#firstLocalAI").click()
    row = page.locator(".local-setup")
    row.get_by_role("button", name="Test and use").click()
    expect(row).to_contain_text("may still be running")
    expect(row.locator("select").first).to_be_disabled()
    row.get_by_role("button", name="Cancel").click()
    expect(row).to_have_count(0)
    assert calls[-1] == "cancel" and calls.count("start") == 1


@pytest.mark.unit
def test_stop_during_cold_start_never_dispatches(host, monkeypatch):
    setup.write_config(
        {
            "provider": "server",
            "model": FAST,
            "model_server": {
                "id": "first",
                "managed": True,
                "endpoint": ollama.ENDPOINT,
                "restricted": True,
                "authenticated": False,
            },
        }
    )
    release = threading.Event()
    readers = []

    def start():
        readers.append(threading.current_thread())
        release.wait(5)

    def cancel():
        if readers:
            raise InterruptedError("Stopped by user")

    monkeypatch.setattr(ollama, "start", start)
    send = Mock()
    monkeypatch.setattr(httpx, "stream", send)
    client = provider_models.Requests(settings(), lambda *_: None, cancel)
    try:
        with pytest.raises(InterruptedError, match="Stopped by user"):
            client.ask([{"role": "user", "content": "Keep this private"}], "chat")
    finally:
        release.set()
    readers[0].join(timeout=3)
    assert not readers[0].is_alive()
    send.assert_not_called()
