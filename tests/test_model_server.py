"""Self-hosted setup, host controls and protocol boundaries."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from playwright.sync_api import expect

from reflexio_agent import memory
from reflexio_agent.configuration import model_server as server
from reflexio_agent.configuration import read_config, settings, setup
from reflexio_agent.context import Catalog, embeddings
from reflexio_agent.core import engine, jobs, session_notes, topic_notes
from reflexio_agent.core.capabilities import Capabilities, Steering
from reflexio_agent.interfaces import setup as wizard
from reflexio_agent.interfaces import speech
from reflexio_agent.models import Requests, choices

MODEL = "custom/unknown:42"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    store = {}

    def key(action, slot, value=""):
        if action == "set":
            store[slot] = value
        elif action == "delete":
            del store[slot]
        return store.get(slot, "")

    monkeypatch.setattr(setup, "credential", key)
    return store


@pytest.fixture
def api():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.path, self.headers.get("Authorization")))
            status = 404 if self.path.startswith("/manual") else 200
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps({"data": [{"id": MODEL}]}).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_port}/v1", calls
        finally:
            httpd.shutdown()
            thread.join()


@pytest.mark.integration
def test_server_lifecycle_and_restrictions(home, api, monkeypatch):
    endpoint, calls = api
    setup.configure("openai", "connect", "official")
    before = settings()
    server.manage("connect", endpoint=endpoint + "/", model=MODEL, value="private")
    first = settings()
    assert calls == [("/v1/models", "Bearer private")]
    assert "private" not in json.dumps(setup.overview()) + json.dumps(read_config())
    assert set(home.values()) == {"private", "official"}
    assert setup.usage_report(first)["status"] == "ready"
    assert choices.options().keys() == {"server"}
    base = choices.choices(first)
    assert base["custom"] and base["model"] == MODEL
    selected = {**base, "model": "other/alias"}
    assert choices.save_default(base, selected)["model"] == "other/alias"
    with pytest.raises(ValueError, match="Only your model server"):
        choices.connection("openai", first)
    with pytest.raises(ValueError, match="Only your model server"):
        setup.configure("chatgpt", "activate")
    with pytest.raises(ValueError, match="Only your model server"):
        server.discover(endpoint + "/other")
    blocked = Requests(
        {**first, "memory_embedding_url": "https://other.test/v1"},
        lambda *_: None,
        lambda: None,
    )
    budget = blocked.left
    assert not embeddings.semantic_matches({("memory", "test"): "private"}, "test", blocked)
    assert blocked.left == budget
    assert len(calls) == 1
    with pytest.raises(ValueError, match="Only your model server"):
        Requests(before, lambda *_: None, lambda: None, secret="official").ask([], "extract")
    with pytest.raises(ValueError, match="Only your model server"):
        speech.synthesize("elevenlabs", "hello")
    with pytest.raises(ValueError, match="Only your model server"):
        embeddings._embed(None, endpoint + "/other/embeddings", "embedding", ["private"])
    with pytest.raises(ValueError, match="changed"):
        server.manage("remove", previous="old")
    rev = first["model_server"]["id"]
    with pytest.raises(ValueError, match="Only your model server"):
        server.manage("connect", endpoint=endpoint, model=MODEL, restricted=False, previous=rev)
    with monkeypatch.context() as patch:
        patch.setenv("REFLEXIO_PROVIDER", "openai")
        with pytest.raises(ValueError, match="Only your model server"):
            settings()
    with monkeypatch.context() as patch:
        patch.setenv("REFLEXIO_BASE_URL", endpoint + "/wrong")
        with pytest.raises(ValueError, match="REFLEXIO_BASE_URL"):
            settings()
    server.manage("restrict", previous=rev, restricted=False)
    rev = settings()["model_server"]["id"]
    with pytest.raises(ValueError, match="changed"):
        Requests(first, lambda *_: None, lambda: None, secret="private").ask([], "chat")
    assert jobs.scope(first, "policy") != jobs.scope(settings(), "policy")
    assert topic_notes.review_scope(first, server.home()) == topic_notes.review_scope(
        settings(), server.home()
    )
    setup.configure("openai", "activate")
    assert settings()["model"] == before["model"]
    assert choices.connection("server", settings())["model"] == "other/alias"
    with pytest.raises(ValueError, match="Select"):
        server.manage("restrict", previous=rev)
    server.manage("activate", previous=rev)
    server.manage("connect", endpoint=endpoint, model=MODEL, previous=rev)
    assert topic_notes.review_scope(first, server.home()) != topic_notes.review_scope(
        settings(), server.home()
    )
    assert set(home.values()) == {"official"}
    assert session_notes.single_request("", settings(), lambda: None).secret == ""
    config = settings()
    server.manage("remove", previous=config["model_server"]["id"])
    assert setup.usage_report(settings())["status"] == "unconfigured"
    with pytest.raises(ValueError, match="Connect"):
        server.keyless(settings())
    with pytest.raises(ValueError, match="changed"):
        Requests(config, lambda *_: None, lambda: None).ask([], "chat")
    setup.configure("openai", "activate")
    with pytest.raises(ValueError, match="Connect"):
        choices.connection("server", settings())


@pytest.mark.integration
def test_wizard_server(home, api, monkeypatch):
    endpoint, calls = api
    choice = str(len(wizard.LABELS) + 1)

    def run(*answers):
        it = iter([choice, *answers])
        monkeypatch.setattr("builtins.input", lambda _: next(it))
        monkeypatch.setattr(wizard, "getpass", lambda _: "")
        return wizard.wizard()

    assert not run("?", endpoint, "")
    assert run(endpoint, MODEL, "")
    assert run("u")
    assert not run("q")
    assert run("p", "n")
    assert not settings()["model_server"]["restricted"]
    assert run("e", endpoint.replace("v1", "manual"), MODEL, "")
    assert all(key is None for _, key in calls)
    assert not run("d")
    assert not read_config().get("model_server")


@pytest.mark.unit
def test_server_validations(home, monkeypatch):
    for invalid in (
        "bad",
        "http://external.test/v1",
        "https://x@y/v1",
        "https://x/a?key=x",
        "https://x#fragment",
        "https://x:bad",
        "http://localhost.evil",
    ):
        with pytest.raises(ValueError):
            server.endpoint_url(invalid)
    assert server.endpoint_url("https://test.example/v1/") == "https://test.example/v1"
    assert server.endpoint_url("http://[::1]:999/v1") == "http://[::1]:999/v1"
    with pytest.raises(ValueError, match="model ID"):
        server.manage("connect", endpoint=server.OLLAMA, model="")
    with pytest.raises(ValueError, match="action"):
        server.manage("run")
    assert "ram" in server.manage("guide")
    for code, body, error in [
        (401, b"", "key"),
        (307, b"", "reach"),
        (500, b"", "reach"),
        (200, b"a" * 2000001, None),
        (200, b"{}", None),
        (405, b"", None),
    ]:

        @contextmanager
        def stream(method, url, code=code, body=body, **kwargs):
            assert not kwargs.get("trust_env", True)
            yield httpx.Response(code, content=body, request=httpx.Request(method, url))

        monkeypatch.setattr(httpx, "stream", stream)
        if error:
            with pytest.raises(ValueError, match=error):
                server.discover(server.OLLAMA)
        else:
            assert not server.discover(server.OLLAMA)
    monkeypatch.setenv("REFLEXIO_MODEL", "override")
    with pytest.raises(ValueError, match="MODEL"):
        server.manage("connect", endpoint=server.OLLAMA, model=MODEL)
    monkeypatch.delenv("REFLEXIO_MODEL")

    def fail(_):
        raise OSError

    monkeypatch.setattr(setup, "write_config", fail)
    with pytest.raises(OSError):
        server.manage("connect", endpoint=server.OLLAMA, model=MODEL, value="temp")
    assert not home


@pytest.mark.integration
def test_compatible_responses(home, api, monkeypatch):
    endpoint, _ = api
    server.manage("connect", endpoint=endpoint, model=MODEL)

    def run(*replies, calls=6, followup=False):
        attempts = []

        @contextmanager
        def fake(method, url, **kwargs):
            assert url == endpoint + "/chat/completions" and not kwargs["headers"]
            assert kwargs["trust_env"] is False
            attempts.append(dict(kwargs["json"]))
            reply = replies[len(attempts) - 1]
            request = httpx.Request(method, url)
            if isinstance(reply, str):
                yield httpx.Response(400, text=reply, request=request)
            else:
                yield httpx.Response(200, json=reply, request=request)

        monkeypatch.setattr(httpx, "stream", fake)
        client = Requests({**settings(), "calls": calls}, lambda *_: None, lambda: None)
        assert client.ask([{"role": "user", "content": "Test"}], "chat") == {"reply": "hello"}
        if followup:
            assert client.ask([], "extract") == {"reply": "hello"}
            assert not attempts[-1]["stream"] and "response_format" not in attempts[-1]
            assert client.ask([], "chat", model="another-model") == {"reply": "hello"}
            assert attempts[-1]["stream"] and "response_format" in attempts[-1]
        assert len(attempts) == len(replies) == calls - client.left
        return attempts

    answer = {"choices": [{"message": {"content": '{"reply":"hello"}'}, "finish_reason": "stop"}]}
    attempts = run(
        "unknown stream_options",
        "unsupported response_format",
        "stream not supported",
        answer,
        answer,
        answer,
        followup=True,
    )
    assert "stream_options" not in attempts[1] and "response_format" not in attempts[2]
    assert attempts[3]["stream"] is False
    assert run(answer)[0]["stream"]
    retried = run("stream not supported", answer, calls=2)
    assert "last model request" in retried[-1]["messages"][-1]["content"]
    del answer["choices"][0]["finish_reason"]
    assert run(answer)[0]["stream"]
    for error in ("invalid model", "unknown model", "unsupported stream"):
        with pytest.raises(httpx.HTTPStatusError):
            run(error, calls=1)
    with pytest.raises(ValueError, match="vision"):
        run("images not supported")
    with pytest.raises(ValueError, match="invalid chat"):
        run({"choices": []})
    with pytest.raises(ValueError, match="too long"):
        run({"padding": "x" * 1000000})
    answer["choices"][0]["finish_reason"] = "length"
    with pytest.raises(ValueError, match="generation limit"):
        run(answer)


@pytest.mark.evaluation
@pytest.mark.unit
@pytest.mark.parametrize("topic", ["display-name", "user-display-name"])
def test_reply_is_not_a_name(home, topic):
    for text in ["Reply with exactly Violet42", "回复：Violet42"]:
        assert not memory.save_change(
            topic, "Violet42", ["u"], {"u": {"kind": "user", "data": text}}, {}
        )


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["first_run"], indirect=True)
def test_first_model_server(chat_page, api):
    endpoint, _ = api
    page = chat_page
    page.set_default_timeout(6000)
    q = page.locator
    page.set_viewport_size({"width": 375, "height": 810})
    q("#setupProvider").select_option("server")
    q("#serverGuide summary").click()
    expect(q("#serverResources")).to_contain_text("GiB")
    q("#applyConnection").click()
    expect(q("#serverModel")).to_be_focused()
    q("#serverURL").fill("http://external.test")
    q("#findModels").click()
    expect(q("#modelDiscovery")).to_contain_text("HTTPS")
    q("#serverKey").fill("do-not-forward")
    q("#serverURL").fill(endpoint)
    expect(q("#serverKey")).to_have_value("")
    q("#findModels").click()
    expect(q("#serverModels option")).to_have_attribute("value", MODEL)
    q("#serverModel").fill(MODEL)
    expect(q("#serverRestrict")).to_be_checked()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    q("#applyConnection").click()
    expect(q("#starter")).to_be_visible()
    expect(q("#usageValues")).to_contain_text(MODEL)
    page.set_viewport_size({"width": 1080, "height": 810})
    q("#sidebarSettings").click()
    q("#connectionNav").click()
    expect(q("#serverOnly")).to_be_checked()
    q("#serverOnly").uncheck()
    expect(q("#newProvider")).to_be_visible()
    q("#accountCards .provider-card").filter(has_text=MODEL).get_by_role("button").first.click()
    q("#manageConnection summary").click()
    q("#updateConnection").click()
    expect(q("#serverURL")).to_have_value(endpoint)
    q("#cancelConnection").click()
    q("#manageConnection summary").click()
    q("#disconnect").click()
    page.get_by_role("dialog").get_by_role("button", name="Disconnect", exact=True).click()
    expect(q("#setupProvider")).to_be_attached()
    expect(q("#feedback")).to_have_text("Disconnected.")


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["linux"], indirect=True)
def test_server_without_a_credential_store(chat_page, api):
    endpoint, _ = api
    q = chat_page.locator
    q("#sidebarSettings").click()
    q("#connectionNav").click()
    q("#newProvider").select_option("server")
    expect(q("#keyringHint")).to_be_hidden()
    q("#serverURL").fill(endpoint)
    q("#serverModel").fill(MODEL)
    q("#applyConnection").click()
    expect(q("#serverOnly")).to_be_checked()
    expect(q("#keyringHint")).to_be_hidden()
    q("#serverOnly").uncheck()
    expect(q("#keyringHint")).to_contain_text("other providers")
    expect(q("#accountCards")).to_contain_text(MODEL)


@pytest.mark.unit
def test_server_failure_hints_are_safe():
    for code, hint in [(403, "API key"), (404, "model ID"), (503, "HTTP 503")]:
        request = httpx.Request("POST", "https://secret.test/")
        response = httpx.Response(code, request=request, text="secret")
        with pytest.raises(httpx.HTTPStatusError) as error:
            response.raise_for_status()
        message = server.request_error(error.value)
        assert hint in message and "secret" not in message
    assert "loading" in server.request_error(httpx.ReadTimeout("secret"))
    assert "running" in server.request_error(httpx.ConnectError("secret"))


@pytest.mark.integration
def test_ollama_chat_preserves_room_for_the_reply(home, monkeypatch):
    monkeypatch.setattr(server, "discover", lambda *args: [])
    server.manage("connect", endpoint=server.OLLAMA, model="qwen3.5:4b")
    attempts = []

    @contextmanager
    def fake(method, url, **kwargs):
        attempts.append(kwargs["json"])
        yield httpx.Response(
            200,
            request=httpx.Request(method, url),
            json={"choices": [{"message": {"content": '{"reply":"42"}'}, "finish_reason": "stop"}]},
        )

    monkeypatch.setattr(httpx, "stream", fake)
    client = Requests(settings(), lambda *_: None, lambda: None)
    assert client.ask([], "chat") == {"reply": "42"}
    assert attempts[-1]["reasoning_effort"] == "none"
    client.ask([], "chat", model=MODEL)
    assert "reasoning_effort" not in attempts[-1]


@pytest.mark.integration
def test_retry_keeps_user_correction_and_one_final_answer(home, api, monkeypatch):
    endpoint, _ = api
    server.manage("connect", endpoint=endpoint, model=MODEL)
    steering = Steering()
    steering.run = "now"
    attempts = []

    @contextmanager
    def fake(method, url, **kwargs):
        req = httpx.Request(method, url)
        attempts.append(kwargs["json"].copy())
        if len(attempts) == 1:
            yield httpx.Response(400, text="unsupported stream_options", request=req)
        elif len(attempts) == 2:
            assert steering.offer("now", "Use the blue option")
            yield httpx.Response(422, text="unsupported response_format", request=req)
        else:
            result = {"choices": [{"message": {"content": '{"reply":"Blue"}'}}]}
            yield httpx.Response(200, json=result, request=req)

    monkeypatch.setattr(httpx, "stream", fake)
    client = Requests({**settings(), "calls": 3}, lambda *_: None, lambda: None)
    env = SimpleNamespace(
        depth=0,
        instructions="",
        requests=client,
        browser=SimpleNamespace(origins=set()),
        catalog=Catalog({}, {}),
        capabilities=Capabilities(steering=steering),
        attachment=None,
        event=Mock(),
        session=Mock(),
        host_review=None,
    )
    assert engine.invoke(env, "Pick an option", "") == "Blue"
    assert len(attempts) == 3 and not client.left
    assert "last model request" in attempts[-1]["messages"][-1]["content"]
    assert "Use the blue option" in str(attempts[-1]["messages"])
    assert "response_format" not in attempts[-1] and "stream_options" not in attempts[-1]


@pytest.mark.integration
def test_discovery_deadline_account_and_credential_guard(home, api, monkeypatch):
    endpoint, _ = api
    with monkeypatch.context() as patch:
        patch.setattr(server, "monotonic", iter([0, 5]).__next__)
        with pytest.raises(ValueError, match="too long"):
            server.discover(endpoint)
    with monkeypatch.context() as patch:
        patch.setattr(
            server,
            "read_config",
            lambda: {"model_server": {"restricted": True, "endpoint": "https://model.test/v1"}},
        )
        server.check_destination("https://MODEL.test:443/v1")
        with pytest.raises(ValueError, match="Only"):
            server.check_destination("https://model.test/v2")

    server.manage("connect", endpoint=endpoint, model=MODEL, value="keep")
    monkeypatch.setattr("builtins.input", lambda _: "e")
    monkeypatch.setattr(wizard, "getpass", lambda _: "")
    with pytest.raises(ValueError, match="Re-enter"):
        wizard.server_setup(setup.overview())
    assert set(home.values()) == {"keep"}
