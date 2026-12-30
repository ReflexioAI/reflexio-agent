import json
import time
from contextlib import contextmanager
from uuid import uuid4

import httpx
import pytest

from reflexio_agent.configuration import settings
from reflexio_agent.context import Catalog
from reflexio_agent.context.search import search_catalog
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import run
from reflexio_agent.core.sessions import Session
from reflexio_agent.models import Requests
from reflexio_agent.secrets import chatgpt


@pytest.mark.integration
@pytest.mark.parametrize(
    ("provider", "reports_tokens"), [("chatgpt", True), ("chatgpt", False), ("anthropic", True)]
)
def test_provider_chat(tmp_path, monkeypatch, provider, reports_tokens):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_PROVIDER", provider)
    monkeypatch.setenv("REFLEXIO_CALLS", "1")
    from threading import Event

    from reflexio_agent import secrets

    release = Event()
    identities = []

    def grant(expected=None, account=None):
        identities.append((expected, account))
        if expected:
            # A one-time OS approval may leave the pre-dispatch refresh blocked.
            assert release.wait(3)
        return ("user", "client"), "plan-token"

    def assist(check, done):
        check()
        assert not secrets.waiting_for_credentials(session.id)
        release.set()
        for _ in range(100):
            if done():
                return
            time.sleep(0.01)
        pytest.fail("Provider lookup never completed")

    monkeypatch.setattr(secrets, "_WAIT_NOTICE", 0)
    monkeypatch.setattr(chatgpt, "grant", grant)
    answer = json.dumps({"reply": "Hello!"})
    calls = []

    @contextmanager
    def stream(method, url, headers, timeout, json):
        calls.append(url)
        if provider == "chatgpt":
            assert url == "https://api.openai.com/v1/responses"
            assert headers["Authorization"] == "Bearer plan-token"
            assert json["store"] is False and json["stream"] is True
            assert json["input"][-1]["role"] == "user"
            events = [
                {
                    "type": "codex.rate_limits",
                    "rate_limits": {"secondary": {"used_percent": 13, "reset_at": 2100000000}},
                },
                {"type": "response.output_text.delta", "delta": answer},
                {
                    "type": "response.completed",
                    "response": {"usage": {"output_tokens": 4}} if reports_tokens else {},
                },
            ]
        else:
            assert url == "https://api.anthropic.com/v1/messages"
            assert headers["x-api-key"] == "claude-key"
            assert json["system"] and json["messages"][-1]["role"] == "user"
            events = [
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": answer}},
                {"type": "message_delta", "delta": {}, "usage": {"output_tokens": 4}},
                {"type": "message_stop"},
            ]
        yield httpx.Response(200, request=httpx.Request(method, url), text=sse(events))

    monkeypatch.setattr(httpx, "stream", stream)
    session = Session(str(uuid4()))
    (session.path / "title.txt").write_text("Greeting")
    run(
        session,
        "Hi",
        secret="claude-key" if provider == "anthropic" else "",
        capabilities=Capabilities(provider_wait=secrets.ProviderRecovery(300, assist)),
    )
    if provider == "chatgpt":
        account = chatgpt.selected_account()
        assert identities == [(None, account), (("user", "client"), account)]
        assert release.is_set()
    assert len(calls) == 1
    assert [e["data"] for e in session.events() if e["kind"] == "assistant"] == ["Hello!"]
    assert [e["data"] for e in session.events() if e["kind"] == "usage"] == (
        [{"output_tokens": 4}] if reports_tokens else []
    )
    if provider == "chatgpt":
        from reflexio_agent.configuration import setup

        monkeypatch.setattr(
            setup, "credential", lambda *args: '{"sub":"user","client_id":"client"}'
        )
        report = setup.usage_report(settings())
        assert report["limits"] == [{"label": "Secondary", "used": 13, "reset": 2100000000}]
        assert report["requests"] == 1
        assert report["tokens"] == (4 if reports_tokens else None)


def sse(events):
    return "".join("data: " + json.dumps(event) + "\n\n" for event in events)


@pytest.mark.integration
@pytest.mark.parametrize("completed", [False, True])
@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_search_rewrite_requires_successful_provider_finish(
    tmp_path, monkeypatch, completed, provider
):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    @contextmanager
    def stream(method, url, **kwargs):
        content = '{"query":"home location"}'
        if provider == "anthropic":
            events = [
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": content}},
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn" if completed else "refusal"},
                },
                {"type": "message_stop"},
            ]
        else:
            finish = (
                {"choices": [{"delta": {}, "finish_reason": "stop"}]}
                if completed
                else {"error": {"message": "Stream interrupted"}}
            )
            events = [{"choices": [{"delta": {"content": content}}]}, finish]
        yield httpx.Response(200, request=httpx.Request(method, url), text=sse(events))

    monkeypatch.setattr(httpx, "stream", stream)
    config = settings({"provider": provider})
    requests = Requests(config, lambda *_: None, lambda: None)
    catalog = Catalog({("memory", "home-location"): "Home location is Bellingham."}, {})
    result = search_catalog(catalog, requests, "when will the sun raise")
    assert ("memory/home-location" in result) == completed


@pytest.mark.integration
def test_slow_search_rewrite_falls_back_even_while_streaming(tmp_path, monkeypatch):
    from threading import Event

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr("reflexio_agent.models._REWRITE_SECONDS", 0.15)
    release, closed = Event(), Event()

    def chunks():
        for _ in range(200):
            if release.wait(0.01):
                break
            yield b": still connected\n\n"
        else:
            pytest.fail("The optional lookup never yielded to the main request")

    @contextmanager
    def stream(method, url, **kwargs):
        try:
            yield httpx.Response(200, request=httpx.Request(method, url), content=chunks())
        finally:
            closed.set()

    monkeypatch.setattr(httpx, "stream", stream)
    requests = Requests(settings(), lambda *_: None, lambda: None)
    catalog = Catalog({("memory", "example"): "Use metric units."}, {})
    try:
        assert "Use metric units." in search_catalog(catalog, requests, "metric")
    finally:
        release.set()
    assert closed.wait(2)


@pytest.mark.integration
@pytest.mark.parametrize("purpose", ["chat", "host_review"])
def test_reconnect_before_sending_a_model_request(tmp_path, monkeypatch, purpose):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    attempts = []
    answer = {"decision": "allow"} if purpose == "host_review" else {"reply": "Hello!"}

    @contextmanager
    def stream(method, url, **kwargs):
        attempts.append(kwargs["json"])
        if len(attempts) == 1:
            raise httpx.ConnectTimeout("not connected")
        chunks = [
            {"choices": [{"delta": {"content": json.dumps(answer)}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        ]
        yield httpx.Response(200, request=httpx.Request(method, url), text=sse(chunks))

    monkeypatch.setattr(httpx, "stream", stream)
    requests = Requests({**settings(), "calls": 3}, lambda *_: None, lambda: None)
    assert requests.ask([{"role": "user", "content": "Hello"}], purpose) == answer
    assert len(attempts) == 2 and attempts[0] == attempts[1] and requests.left == 1


@pytest.mark.unit
@pytest.mark.parametrize("before_headers", [True, False])
def test_stop_releases_chat_during_silent_provider(tmp_path, monkeypatch, before_headers):
    from threading import Event

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    waiting, release, closed = Event(), Event(), Event()

    def delayed():
        waiting.set()
        assert release.wait(4)
        yield b'data: {"choices":[{"delta":{"content":"late"}}]}\n'

    @contextmanager
    def stream(*args, **kwargs):
        try:
            if before_headers:
                waiting.set()
                assert release.wait(4)
            yield httpx.Response(
                200, request=httpx.Request("POST", "https://example.org"), content=delayed()
            )
        finally:
            closed.set()

    def check():
        if waiting.is_set():
            raise InterruptedError("Stopped")

    monkeypatch.setattr(httpx, "stream", stream)
    drafts = []
    calls = Requests({**settings(), "calls": 3}, lambda *_: None, check, preview=drafts.append)
    try:
        with pytest.raises(InterruptedError, match="Stopped"):
            calls.ask([{"role": "user", "content": "Press once"}], "chat")
        assert not closed.is_set()
    finally:
        release.set()
    assert closed.wait(2)
    assert not drafts and calls.left == 2


@pytest.mark.unit
def test_stop_during_connection_prevents_reconnect(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    stopped = False

    def disconnect(*args, **kwargs):
        nonlocal stopped
        stopped = True
        raise httpx.ConnectTimeout("not connected")

    def check():
        if stopped:
            raise InterruptedError("Stopped")

    monkeypatch.setattr(httpx, "stream", disconnect)
    requests = Requests({**settings(), "calls": 3}, lambda *_: None, check)
    with pytest.raises(InterruptedError, match="Stopped"):
        requests.ask([{"role": "user", "content": "Hello"}], "chat")
    assert requests.left == 2


@pytest.mark.unit
@pytest.mark.parametrize(
    "purpose,calls,error,attempts",
    [
        ("chat", 4, httpx.ConnectTimeout, 2),
        ("host_review", 2, httpx.ConnectTimeout, 1),
        ("chat", 4, httpx.ReadTimeout, 1),
        ("title", 4, httpx.ConnectTimeout, 1),
    ],
)
def test_connection_retry_limits(tmp_path, monkeypatch, purpose, calls, error, attempts):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    def fail(*args, **kwargs):
        raise error("timed out")

    monkeypatch.setattr(httpx, "stream", fail)
    requests = Requests({**settings(), "calls": calls}, lambda *_: None, lambda: None)
    with pytest.raises(error):
        requests.ask([{"role": "user", "content": "Hello"}], purpose)
    assert requests.left == calls - attempts


@pytest.mark.integration
@pytest.mark.parametrize(
    "last_chunk, expected",
    [
        ({"delta": {}, "finish_reason": "stop"}, "allow"),
        ({"delta": {}, "finish_reason": "length"}, "unavailable"),
        ({"finish_reason": "stop"}, "unavailable"),
        (None, "unavailable"),
    ],
)
def test_host_review_requires_a_successful_provider_finish(
    tmp_path, monkeypatch, last_chunk, expected
):
    from reflexio_agent.models import Requests
    from reflexio_agent.tools import host

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    @contextmanager
    def stream(method, url, **kwargs):
        events = [{"choices": [{"delta": {"content": '{"decision":"allow"}'}}]}]
        if last_chunk is not None:
            events.append({"choices": [last_chunk]})
        yield httpx.Response(200, request=httpx.Request(method, url), text=sse(events))

    monkeypatch.setattr(httpx, "stream", stream)
    config = {
        **settings(),
        "provider": "openai",
        "base_url": "http://localhost:8000/v1",
        "calls": 3,
    }
    requests = Requests(config, lambda *_: None, lambda: None)
    assert host.review({"commands": [["/bin/pwd"]]}, "Show the directory", requests) == expected


@pytest.mark.integration
@pytest.mark.parametrize(
    "malformed", [{"tool": "forecast"}, {"args": {}}, {"tool": "forecast", "args": []}]
)
def test_chat_retry_with_attachment_recovers_from_incomplete_model_action(
    tmp_path, monkeypatch, malformed
):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(
        chatgpt, "grant", lambda expected=None, account=None: (("user", "client"), "plan-token")
    )
    config = settings({"provider": "chatgpt", "calls": 2})
    source = Session(str(uuid4()))
    image = b"\x89PNG\r\n\x1a\nreference card"
    source.add("original", "user", "Use this image for the weather card")
    source.add("original", "attachment", {"artifact": source.artifact(image, ".png").name})
    reply = source.add("original", "assistant", "The original card")
    branch, prompt, attachment = source.retry_branch(reply["id"])
    (branch.path / "title.txt").write_text("Weather card retry")
    requests = []
    answers = [json.dumps(malformed), json.dumps({"reply": "Matched the reference image."})]

    @contextmanager
    def stream(method, url, headers, timeout, json):
        requests.append(json["input"])
        events = [
            {"type": "response.output_text.delta", "delta": answers[len(requests) - 1]},
            {"type": "response.completed", "response": {"usage": {"output_tokens": 4}}},
        ]
        yield httpx.Response(200, request=httpx.Request(method, url), text=sse(events))

    monkeypatch.setattr(httpx, "stream", stream)
    run(branch, prompt, image=attachment, config=config)

    events = branch.events()
    assert events[-1]["data"] == "complete"
    assert [e["kind"] for e in events].count("usage") == 2
    assert not any(e["kind"] == "tool_started" for e in events)
    assert events[-2]["data"] == "Matched the reference image."
    assert requests[0][1] == requests[1][1]
    assert any(part["type"] == "input_image" for part in requests[1][1]["content"])


@pytest.mark.integration
def test_chatgpt_rejects_custom_endpoint_and_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_PROVIDER", "chatgpt")
    monkeypatch.setenv("REFLEXIO_BASE_URL", "https://other.example")
    with pytest.raises(ValueError, match="official"):
        settings()
    monkeypatch.delenv("REFLEXIO_BASE_URL")
    session = Session(str(uuid4()))
    run(session, "Hi", secret="api-key")
    assert all(e["kind"] != "request" for e in session.events())
    assert "reflexio-agent chatgpt login" in session.log.read_text()


@pytest.mark.integration
def test_chatgpt_refresh_rotates_and_retains_scope(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    store = {}

    def credential(action, account, value=""):
        if action == "set":
            store[account] = value
        return store.get(account, "")

    monkeypatch.setattr(chatgpt, "credential", credential)
    account = "chatgpt:" + chatgpt.host()
    store[account] = json.dumps(
        {
            "sub": "user",
            "client_id": "registered",
            "scope": chatgpt.SCOPE,
            "expires": 0,
            "refresh_token": "old",
        }
    )

    def refresh(**params):
        assert params == dict(
            client_id="registered", grant_type="refresh_token", refresh_token="old"
        )
        return {"access_token": "new", "refresh_token": "rotated", "expires_in": 3600}

    monkeypatch.setattr(chatgpt, "exchange", refresh)
    with pytest.raises(ValueError, match="account changed"):
        chatgpt.grant(("other-user", "registered"))
    assert chatgpt.access_token() == chatgpt.access_token() == "new"
    record = json.loads(store[account])
    assert record["refresh_token"] == "rotated" and record["expires"] > time.time()


@pytest.mark.integration
@pytest.mark.parametrize("grant", [True, False])
def test_login_callback_and_consent(monkeypatch, tmp_path, grant):
    import base64
    import hashlib
    import socket
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlencode, urlsplit

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    keys = {}
    params = {}
    sockets = []
    signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def open_browser(url):
        params.update({k: v[0] for k, v in parse_qs(urlsplit(url).query).items()})
        target = urlsplit(params["redirect_uri"])
        sock = socket.create_connection(("127.0.0.1", int(str(target.port))))
        sockets.append(sock)
        query = urlencode(dict(state=params["state"], code="abc", client_id="registered"))
        sock.sendall(f"GET {target.path}?{query} HTTP/1.0\r\n\r\n".encode())

    def exchange(**args):
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(args["code_verifier"].encode()).digest()
        )
        assert challenge.decode().rstrip("=") == params["code_challenge"]
        assert args["code"] == "abc" and args["client_id"] == "registered"
        identity = jwt.encode(
            dict(
                iss=chatgpt.ISSUER,
                exp=time.time() + 60,
                sub="user",
                nonce=params["nonce"],
                aud="registered",
            ),
            signer,
            algorithm="RS256",
        )
        return dict(
            access_token="fixture-token",
            refresh_token="refresh",
            id_token=identity,
            expires_in=1000,
            scope=chatgpt.SCOPE if grant else "openid",
        )

    def credential(action, account, value=""):
        if action == "set":
            keys[account] = value
        elif action == "delete":
            del keys[account]
        return keys.get(account, "")

    monkeypatch.setattr(chatgpt, "credential", credential)
    monkeypatch.setattr(chatgpt.webbrowser, "open", open_browser)
    monkeypatch.setattr(chatgpt, "exchange", exchange)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda *args: SimpleNamespace(key=signer.public_key()),
    )
    try:
        if grant:
            chatgpt.login()
            assert chatgpt.access_token() == "fixture-token"
            monkeypatch.setattr(
                chatgpt.httpx,
                "post",
                lambda *a, **k: httpx.Response(
                    200, request=httpx.Request("POST", "https://unused.example")
                ),
            )
            chatgpt.logout()
            assert list(map(json.loads, keys.values())) == [
                {"sub": "user", "client_id": "registered"}
            ]
            chatgpt.login()
            assert params["client_id"] == "registered"
        else:
            with pytest.raises(ValueError, match="permission"):
                chatgpt.login()
            assert not keys
    finally:
        for sock in sockets:
            sock.close()


@pytest.mark.integration
@pytest.mark.parametrize("outcome", ["cancelled", "unregistered", "impostor"])
def test_login_rejects_incomplete_or_mismatched_sign_in(monkeypatch, tmp_path, outcome):
    import socket
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlencode, urlsplit

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    keys = {}
    sockets = []
    signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def send(target, query):
        sock = socket.create_connection(("127.0.0.1", int(str(target.port))))
        sockets.append(sock)
        sock.sendall(f"GET {target.path}?{urlencode(query)} HTTP/1.0\r\n\r\n".encode())

    def open_browser(url):
        params = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        target = urlsplit(params["redirect_uri"])
        # A forged callback without the sign-in state must not complete the login.
        send(target, dict(state="forged", code="stolen", client_id="attacker"))
        if outcome == "cancelled":
            send(target, dict(state=params["state"], error="access_denied"))
        elif outcome == "unregistered":
            send(target, dict(state=params["state"], code="abc"))
        else:
            send(target, dict(state=params["state"], code="abc", client_id="registered"))

    def exchange(**args):
        identity = jwt.encode(
            dict(
                iss=chatgpt.ISSUER,
                exp=time.time() + 60,
                sub="user",
                nonce="replayed",
                aud=args["client_id"],
            ),
            signer,
            algorithm="RS256",
        )
        return dict(access_token="token", refresh_token="refresh", id_token=identity)

    def credential(action, account, value=""):
        if action == "set":
            keys[account] = value
        return keys.get(account, "")

    monkeypatch.setattr(chatgpt, "credential", credential)
    monkeypatch.setattr(chatgpt.webbrowser, "open", open_browser)
    monkeypatch.setattr(chatgpt, "exchange", exchange)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda *args: SimpleNamespace(key=signer.public_key()),
    )
    message = {
        "cancelled": "cancelled or timed out",
        "unregistered": "Missing issued ChatGPT client ID",
        "impostor": "identity did not match",
    }[outcome]
    try:
        with pytest.raises(ValueError, match=message):
            chatgpt.login()
        assert sockets[0].recv(64).startswith(b"HTTP/1.0 400")
        assert not keys
    finally:
        for sock in sockets:
            sock.close()


@pytest.mark.unit
def test_token_exchange_posts_to_issuer_and_surfaces_http_errors(monkeypatch):
    calls = []

    def post(url, data):
        calls.append((url, data))
        status = 200 if data["code"] == "good" else 400
        return httpx.Response(
            status, json={"access_token": "issued"}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(chatgpt.httpx, "post", post)
    assert chatgpt.exchange(code="good", client_id="client") == {"access_token": "issued"}
    assert calls == [
        (
            chatgpt.ISSUER + "/api/accounts/oauth/token",
            {"resource": chatgpt.API, "code": "good", "client_id": "client"},
        )
    ]
    with pytest.raises(httpx.HTTPStatusError):
        chatgpt.exchange(code="expired", client_id="client")


@pytest.mark.unit
@pytest.mark.parametrize("missing", ["refresh_token", "access_token"])
def test_credentials_without_renewal_are_not_saved(monkeypatch, missing):
    saved = []
    monkeypatch.setattr(chatgpt, "credential", lambda *args: saved.append(args))
    tokens = {"access_token": "a", "refresh_token": "r", "expires_in": 60, "scope": chatgpt.SCOPE}
    del tokens[missing]
    with pytest.raises(ValueError, match="renewable credentials"):
        chatgpt.save("chatgpt:host", tokens, {})
    assert not saved


@pytest.mark.integration
def test_grant_requires_login(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(chatgpt, "credential", lambda *args: "")
    with pytest.raises(ValueError, match="chatgpt login first"):
        chatgpt.access_token()


@pytest.mark.integration
@pytest.mark.parametrize("forget", [False, True])
@pytest.mark.parametrize("revocation", ["confirmed", "rejected", "unrevocable"])
def test_logout_revokes_and_optionally_forgets_registration(
    tmp_path, monkeypatch, forget, revocation
):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    account = "chatgpt:test"
    record = {"sub": "user", "client_id": "client", "refresh_token": "refresh"}
    if revocation == "unrevocable":
        del record["refresh_token"]
    keys = {account: json.dumps(record), account + ":registration": "{}"}

    def credential(action, name, value=""):
        if action == "set":
            keys[name] = value
        elif action == "delete":
            del keys[name]
        return keys.get(name, "")

    posts = []

    def post(url, data):
        posts.append((url, data))
        status = 200 if revocation == "confirmed" else 503
        return httpx.Response(status, request=httpx.Request("POST", url))

    monkeypatch.setattr(chatgpt, "credential", credential)
    monkeypatch.setattr(chatgpt.httpx, "post", post)
    warning = chatgpt.logout(account, forget=forget)
    assert (warning is None) == (revocation == "confirmed")
    if warning:
        assert "Disconnect reflexio agent in ChatGPT settings" in warning
    if revocation != "unrevocable":
        assert posts == [
            (
                chatgpt.ISSUER + "/api/accounts/oauth/revoke",
                {"token": "refresh", "token_type_hint": "refresh_token", "client_id": "client"},
            )
        ]
    registration = (
        {}
        if forget
        else {account + ":registration": json.dumps({"sub": "user", "client_id": "client"})}
    )
    assert keys == registration
    # Signing out again is a no-op once the stored credential is gone.
    assert chatgpt.logout(account, forget=forget) is None
    assert keys == registration


@pytest.mark.unit
@pytest.mark.parametrize(
    "provider,headers,used,reset",
    [
        (
            "chatgpt",
            {"x-codex-primary-used-percent": "25", "x-codex-primary-reset-at": "120"},
            25,
            120,
        ),
        (
            "openai",
            {
                "x-ratelimit-limit-tokens": "100",
                "x-ratelimit-remaining-tokens": "40",
                "x-ratelimit-reset-tokens": "1m2s",
            },
            60,
            162,
        ),
        (
            "anthropic",
            {
                "anthropic-ratelimit-requests-limit": "100",
                "anthropic-ratelimit-requests-remaining": "12",
                "anthropic-ratelimit-requests-reset": "1970-01-01T00:03:00Z",
            },
            88,
            180,
        ),
    ],
)
def test_provider_limit_windows(provider, headers, used, reset):
    from reflexio_agent.models.usage import response_limits

    (window,) = response_limits(provider, headers, 100)
    assert window["used"] == used
    assert window["reset"] == reset


@pytest.mark.integration
def test_multi_provider_usage(tmp_path, monkeypatch):
    from reflexio_agent.configuration import setup
    from reflexio_agent.models import usage

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    keys = {
        setup.account("chatgpt"): json.dumps({"sub": "user", "client_id": "client"}),
        setup.account("openai"): "first-key",
    }
    monkeypatch.setattr(setup, "credential", lambda action, account: keys.get(account, ""))
    monkeypatch.setattr(setup, "host_reading", lambda refresh: ({}, {}))
    config = {"provider": "openai", "base_url": setup.account("openai")}
    connection = usage.connection_id("openai", config["base_url"], "first-key")
    (tmp_path / ".internal/state/usage.sqlite3").touch()
    assert setup.usage_report(config)["observed"] is None
    limits = [{"label": "Requests", "used": 40, "reset": None}]
    usage.record(connection, 1, limits)
    usage.record(connection, 2, [], 42)
    usage.record(connection, 3, [])
    usage.record(connection, 1, [], 10)
    report = setup.usage_report(config)
    assert [p["provider"] for p in report["providers"]] == ["openai", "chatgpt"]
    assert report["providers"][0]["tokens"] == 42
    assert report["limits"] == limits and report["observed"] == 1
    assert report["tokens_observed"] == 2
    monkeypatch.setattr(chatgpt, "grant", lambda expected, account: (expected, "fixture-token"))

    @contextmanager
    def refresh(method, url, headers, timeout):
        assert method == "GET" and url == chatgpt.API + "/models"
        assert headers["Authorization"] == "Bearer fixture-token"
        yield httpx.Response(200, headers={"x-codex-secondary-used-percent": "17"})

    monkeypatch.setattr(httpx, "stream", refresh)
    plan = setup.usage_report(config, refresh=True)["providers"][1]
    assert plan["refresh_status"] == "updated"
    assert plan["limits"] == [{"label": "Secondary", "used": 17, "reset": None}]
    assert "requests" not in plan
    keys[config["base_url"]] = "replacement"
    usage.record(connection, 4, [], 99)
    assert setup.usage_report(config)["tokens"] is None


@pytest.mark.integration
@pytest.mark.evaluation
def test_chatgpt_food_preference_becomes_reviewable_memory(tmp_path, monkeypatch):
    from reflexio_agent.components import target

    # Naming uses its own budget so both reply and learning still fit in two calls.
    monkeypatch.setenv("REFLEXIO_CALLS", "2")
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_PROVIDER", "chatgpt")
    monkeypatch.setattr(chatgpt, "grant", lambda *a, **kw: (("user", "client"), "test-token"))
    session = Session(str(uuid4()))
    preference = "I like sushi and Korean tofu soup."
    reply = "Do you prefer spicy tofu soup?"

    @contextmanager
    def stream(method, url, **kwargs):
        payload = kwargs["json"]
        if "Extract durable" in payload["instructions"]:
            user = next(e for e in session.events() if e["kind"] == "user")
            rows = json.loads(payload["input"][-1]["content"].split("\nCurrent catalog:")[0])
            assert rows[0] == dict(id="e1", kind="user", data=user["data"])
            valid = {
                "kind": "memory",
                "name": "Food Preferences",
                "body": preference,
                "sources": [rows[0]["id"]],
            }
            changes = [None, {**valid, "name": "../invalid"}, {**valid, "sources": ["bad"]}, valid]
            content = "```json\n" + json.dumps({"changes": changes}) + "\n```"
        elif payload["model"] == "gpt-6-luna":
            content = json.dumps({"title": "Favorite Japanese and Korean Foods"})
        else:
            content = json.dumps({"reply": reply})
        events = [
            {"type": "response.output_text.delta", "delta": content},
            {"type": "response.completed", "response": {}},
        ]
        yield httpx.Response(
            200,
            request=httpx.Request(method, url),
            text="".join("data: " + json.dumps(event) + "\n\n" for event in events),
        )

    monkeypatch.setattr(httpx, "stream", stream)
    run(session, preference)
    events = session.events()
    assert [e["data"] for e in events if e["kind"] == "request"] == [
        {"purpose": "chat", "remaining": 1},
        {"purpose": "extract", "remaining": 0},
        {"purpose": "title", "remaining": 0},
    ]
    assert next(e["data"] for e in events if e["kind"] == "assistant") == reply
    assert next(e["data"] for e in events if e["kind"] == "memory_updated")["memory"] == (
        "food-preferences"
    )
    assert events[-1]["data"] == "complete"
    assert (session.path / "title.txt").read_text() == "Favorite Japanese and Korean Foods"
    path = target("memory", "food-preferences")
    assert not (tmp_path / ".internal/learning" / "candidates").exists()
    assert path.read_text() == preference


@pytest.mark.integration
@pytest.mark.parametrize("provider", ["anthropic", "chatgpt"])
def test_title_request_uses_lightweight_model(tmp_path, monkeypatch, provider):
    from reflexio_agent.models import Requests

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    config = settings({"provider": provider, "model": "premium-chat-model", "effort": "high"})
    client = Requests(config, lambda *args: None, lambda: None)

    @contextmanager
    def stream(method, url, headers, timeout, json):
        answer = '{"title":"CSV setup"}'
        if provider == "anthropic":
            assert json["model"] == "claude-haiku-5-5" and json["max_tokens"] == 64
            assert json["thinking"] == {"type": "disabled"}
            events = [
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": answer}},
                {"type": "message_stop"},
            ]
        else:
            assert json["model"] == "gpt-6-luna" and json["reasoning"] == {"effort": "low"}
            events = [
                {"type": "response.output_text.delta", "delta": answer},
                {"type": "response.completed", "response": {}},
            ]
        yield httpx.Response(200, request=httpx.Request(method, url), text=sse(events))

    monkeypatch.setattr(httpx, "stream", stream)
    turns = [("user", "Help with CSV"), ("assistant", "Here's a workflow")]
    assert client.conversation_title(turns) == "CSV setup"
    assert config["model"] == "premium-chat-model"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("message", "reply", "title", "valid"),
    [
        ("Plan a bike repair class 🚲", "Here is a plan.", "План ремонта велосипедов", False),
        (
            "Add spring water to my Amazon cart",
            "The cart is blocked.",
            "Amazon购物车验证拦截",
            False,
        ),
        (
            "Add spring water to my Amazon Fresh cart",
            "The cart is blocked.",
            "Amazon Fresh 购物车验证",
            False,
        ),
        ("Plan a trip to Montreal", "Here is a plan.", "Weekend in Montréal", True),
        (
            "How do you write Tokyo in Japanese?",
            "It's written 東京.",
            "Writing Tokyo as 東京",
            True,
        ),
        (
            "Translate Tokyo sights and transport.",
            "Tokyo の観光名所と交通手段 is a direct translation.",
            "Tokyo の観光名所と交通手段",
            False,
        ),
        ("How do I make borscht?", "The soup is called борщ.", "How to Make Борщ", True),
        ("组织一个自行车维修班", "可从修轮胎开始。", "社区自行车维修班", True),
    ],
)
def test_title_matches_user_writing_system(tmp_path, monkeypatch, message, reply, title, valid):
    from reflexio_agent.models import InvalidProviderReply, Requests

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    client = Requests(settings(), lambda *args: None, lambda: None)
    monkeypatch.setattr(client, "ask", lambda *args, **kwargs: {"title": title})
    conversation = [("user", message), ("assistant", reply)]
    if valid:
        assert client.conversation_title(conversation) == title
    else:
        with pytest.raises(InvalidProviderReply, match="different writing system"):
            client.conversation_title(conversation)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("budget", "followup", "recovers", "remaining"),
    [
        (3, '{"reply":"Finished"}', True, [2, 1, 0]),
        (2, '{"reply":"Finished"}', False, [1, 0]),
        (4, "still invalid", False, [3, 2, 1]),
        (2, '```json\n{"reply":"Finished"}\n```', True, [1, 0]),
        (3, "repeat tool", False, [2, 1, 0]),
    ],
)
def test_chat_recovers_after_host_command(
    tmp_path, monkeypatch, budget, followup, recovers, remaining
):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    from reflexio_agent.configuration.permissions import PermissionRules

    # Isolate retry budgeting after manual terminal approval.
    PermissionRules(tmp_path).set_review_mode("standard")
    config = settings({"provider": "openai", "calls": budget})
    command = {"tool": "host_command", "args": {"commands": [["printf", "command output"]]}}
    responses = [
        json.dumps(command),
        followup if recovers and budget == 2 else '{"reply":"incomplete',
        json.dumps(command) if followup == "repeat tool" else followup,
    ]
    requests = []

    @contextmanager
    def stream(method, url, headers, timeout, json):
        requests.append(json["messages"])
        delta = {"choices": [{"delta": {"content": responses[len(requests) - 1]}}]}
        yield httpx.Response(200, request=httpx.Request(method, url), text=sse([delta]))

    monkeypatch.setattr(httpx, "stream", stream)
    session = Session(str(uuid4()))
    (session.path / "title.txt").write_text("Command output")
    run(
        session,
        "Print a message",
        secret="test-key",
        config=config,
        capabilities=Capabilities(host_prompt=lambda *_: None),
    )

    events = session.events()
    assert len([e for e in events if e["kind"] == "host_command"]) == 1
    assert [e["data"]["remaining"] for e in events if e["kind"] == "request"] == remaining
    for messages, left in zip(requests, remaining, strict=True):
        assert ("last model request" in messages[-1]["content"]) == (left == 0)
    assert any("command output" in message["content"] for message in requests[1])
    if len(requests) == 3:
        retry = requests[2][:-1] if remaining[-1] == 0 else requests[2]
        assert retry[:-1] == requests[1]
        assert "Do not repeat completed actions." in retry[-1]["content"]
    if recovers:
        assert [e["data"] for e in events if e["kind"] == "assistant"] == ["Finished"]
    elif followup == "repeat tool":
        assert events[-1]["data"] == "RuntimeError: Request budget exhausted"
    else:
        assert "invalid JSON during chat" in events[-1]["data"]


@pytest.mark.unit
def test_chatgpt_token_exchange_and_renewable_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    request = httpx.Request("POST", "https://auth.openai.com")
    responses = iter(
        [
            httpx.Response(200, request=request, json={"access_token": "short-lived"}),
            httpx.Response(401, request=request),
        ]
    )
    monkeypatch.setattr(chatgpt.httpx, "post", lambda *args, **kwargs: next(responses))
    assert chatgpt.exchange(grant_type="refresh_token")["access_token"] == "short-lived"
    with pytest.raises(httpx.HTTPStatusError):
        chatgpt.exchange(grant_type="refresh_token")
    with pytest.raises(ValueError, match="renewable credentials"):
        chatgpt.save("fixture", {"expires_in": 60, "scope": chatgpt.SCOPE}, {})
    monkeypatch.setattr(chatgpt, "credential", lambda *_: "")
    with pytest.raises(ValueError, match="login first"):
        chatgpt.grant(account="fixture")


@pytest.mark.unit
def test_chatgpt_forgets_local_credentials_if_revocation_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    account = "fixture"
    credentials = {
        account + ":registration": "{}",
        account: json.dumps({"sub": "test", "client_id": "test", "refresh_token": "test"}),
    }

    def credential(action, key):
        if action == "delete":
            return credentials.pop(key)
        return credentials.get(key, "")

    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("unavailable")

    monkeypatch.setattr(chatgpt, "credential", credential)
    monkeypatch.setattr(chatgpt.httpx, "post", unavailable)
    assert "revocation unconfirmed" in (chatgpt.logout(account, forget=True) or "")
    assert not credentials
    assert chatgpt.logout(account, forget=True) is None


@pytest.mark.integration
@pytest.mark.parametrize(
    ("provider", "endpoint", "model"),
    [
        ("minimax", "https://api.minimax.io/v1", "MiniMax-M3"),
        ("minimax-plan", "https://api.minimax.io/v1", "MiniMax-M3"),
        ("glm", "https://api.z.ai/api/paas/v4", "glm-5.3-flash"),
        ("deepseek", "https://api.deepseek.com", "deepseek-flash"),
        ("kimi", "https://api.moonshot.ai/v1", "kimi-k3"),
        ("kimi-code", "https://api.kimi.ai/coding/v1", "kimi-for-coding"),
    ],
)
def test_provider_routes(tmp_path, monkeypatch, provider, endpoint, model):
    from reflexio_agent.models.choices import choices, for_turn

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    config = settings({"provider": provider})
    assert config["model"] == model
    menu = choices(config)
    key = "sk-cp-fixture" if provider == "minimax-plan" else "fixture"
    with pytest.raises(ValueError, match="base_url"):
        settings({"provider": provider, "base_url": "https://example.invalid"})
    sent = []
    action = '{"tool": "example", "args": {}}'

    @contextmanager
    def stream(method, url, headers, timeout, json):
        assert url == endpoint + "/chat/completions" and method == "POST"
        assert headers == {"Authorization": "Bearer " + key, "User-Agent": "Reflexio-Agent"}
        sent.append(json)
        events = [
            {"choices": [{"delta": {"reasoning_content": "internal"}}]},
            {
                "choices": [
                    {
                        "delta": {"content": '{"reply":"OK","title":"Hello world"}'},
                        "finish_reason": "stop",
                    }
                ]
            },
            {"choices": [], "usage": {"total_tokens": 12}},
        ]
        if json["messages"][-1]["content"] == "Tool":
            events[1] = {
                "choices": [
                    {"delta": {"content": "```json\n" + action + "\n```"}, "finish_reason": "stop"}
                ]
            }
        yield httpx.Response(200, request=httpx.Request(method, url), text=sse(events))

    monkeypatch.setattr(httpx, "stream", stream)
    for name, levels in menu["models"].items():
        turn = for_turn(config, {**menu, "model": name, "effort": "low" if levels else "default"})
        req = Requests(turn, lambda *_: None, lambda: None, secret=key)
        assert req.ask([{"role": "user", "content": "Tool"}], "chat") == {
            "tool": "example",
            "args": {},
        }
        if provider.startswith("kimi"):
            assert req.tool_message == {
                "role": "assistant",
                "content": action,
                "reasoning_content": "internal",
            }
        else:
            assert req.tool_message is None
        assert req.ask([{"role": "user", "content": "Hello"}], "chat")["reply"] == "OK"
        assert sent[-1]["model"] == name
        reasoning = provider in {"glm", "kimi", "kimi-code"} or name == "MiniMax-M3.1-Flash"
        assert sent[-1]["max_tokens"] == (8192 if reasoning else 2500)
        assert sent[-1].get("reasoning_effort") == ("low" if levels else None)
        assert sent[-1]["stream"] and "response_format" not in sent[-1]
        if name == "MiniMax-M3.1-Flash":
            base = {**config, "model": name}
            for selected in (base, for_turn(base, choices(base))):
                direct = Requests(selected, lambda *_: None, lambda: None, secret=key)
                direct.ask([{"role": "user", "content": "Hello"}], "chat")
                assert sent[-1]["reasoning_effort"] == "medium"
        title = req.conversation_title([("user", "Hello world")])
        if provider.startswith("kimi"):
            assert title is None
        else:
            assert title == "Hello world" and sent[-1]["model"] == model


@pytest.mark.integration
def test_minimax_account_isolation(tmp_path, monkeypatch):
    from reflexio_agent.configuration import setup
    from reflexio_agent.models.choices import options

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    keys = {}

    def credential(action, account, value=""):
        if action == "set":
            keys[account] = value
        if action == "delete":
            del keys[account]
        return keys.get(account, "")

    monkeypatch.setattr(setup, "credential", credential)
    monkeypatch.setattr(setup, "host_reading", lambda _: ({}, {}))
    with pytest.raises(ValueError, match="Token Plan"):
        setup.configure("minimax-plan", "connect", "regular")
    with pytest.raises(ValueError, match="Token Plan"):
        setup.configure("minimax", "connect", "sk-cp-plan")
    assert not keys
    setup.configure("minimax", "connect", "regular")
    assert set(options()) == {"minimax"}
    setup.configure("minimax-plan", "connect", "sk-cp-plan")
    assert set(options()) == {"minimax", "minimax-plan"}
    assert keys[setup.account("minimax")] == "regular"
    assert keys[setup.account("minimax-plan")] == "sk-cp-plan"
    setup.configure("minimax-plan", "add", "sk-cp-second", name="Work")
    assert setup.usage_report(settings())["account_name"] == "Work"
    setup.configure("minimax-plan", "remove")
    setup.configure("minimax-plan", "remove")
    assert list(keys.values()) == ["regular"]
    assert "sk-cp-" not in (tmp_path / "config.yaml").read_text()


@pytest.mark.integration
@pytest.mark.parametrize("provider", ["chatgpt", "openai"])
def test_stop_releases_run_while_keychain_is_blocked(tmp_path, monkeypatch, provider):
    from threading import Event, Thread

    from reflexio_agent.core import engine

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_PROVIDER", provider)
    entered, release, returned = Event(), Event(), Event()

    def blocked(*args, **kwargs):
        entered.set()
        release.wait(5)
        returned.set()
        return (("user", "client"), "test-token") if provider == "chatgpt" else "test-token"

    monkeypatch.setattr(engine, "credential", blocked)
    monkeypatch.setattr(chatgpt, "grant", blocked)
    session = Session(str(uuid4()))
    worker = Thread(target=run, args=(session, "Review screenshot"), kwargs={"image": b"image"})
    worker.start()
    try:
        assert entered.wait(3)
        session.cancel_latest_run(session.events()[0]["run"])
        worker.join(timeout=2)
        assert not worker.is_alive()
        with session.run_lock():
            assert session.events()[-1]["data"] == "InterruptedError: Run cancelled"
    finally:
        release.set()
    assert returned.wait(2)
    assert [e["kind"] for e in session.events()] == ["started", "finished"]


@pytest.mark.integration
def test_credential_wait_is_bounded_and_reports_denial(tmp_path, monkeypatch):
    from threading import BoundedSemaphore

    from keyring.errors import KeyringLocked

    from reflexio_agent import secrets
    from reflexio_agent.core import engine

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_PROVIDER", "openai")

    def denied(*args):
        raise KeyringLocked("private OS error")

    monkeypatch.setattr(engine, "credential", denied)
    session = Session(str(uuid4()))
    run(session, "Review this")
    reason = session.events()[-1]["data"]
    assert "Keychain access was denied" in reason and "private" not in reason
    monkeypatch.setattr(secrets, "_access_slots", BoundedSemaphore(0))
    monkeypatch.setattr(secrets, "_ACCESS_TIMEOUT", 0.05)
    run(session, "Retry")
    assert "Check the keychain prompt" in session.events()[-1]["data"]


@pytest.mark.integration
def test_credential_wait_does_not_refresh_after_cancellation(tmp_path, monkeypatch):
    from threading import BoundedSemaphore, Event, Thread

    from keyring.errors import KeyringError

    from reflexio_agent import secrets
    from reflexio_agent.secrets import chatgpt

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    entered, released, cancelled, refreshed = Event(), Event(), Event(), Event()

    def read(*args):
        entered.set()
        assert released.wait(5)
        return '{"sub":"user","client_id":"id","expires":0,"refresh_token":"test"}'

    def check():
        if cancelled.is_set():
            raise InterruptedError

    def lookup():
        with pytest.raises(InterruptedError):
            secrets.wait_for_credentials("test", check, chatgpt.grant, account="test")

    monkeypatch.setattr(chatgpt, "credential", read)
    monkeypatch.setattr(chatgpt, "exchange", lambda **kwargs: refreshed.set())
    slots = BoundedSemaphore(1)
    monkeypatch.setattr(secrets, "_access_slots", slots)
    caller = Thread(target=lookup)
    caller.start()
    try:
        assert entered.wait(3)
        assert not secrets.waiting_for_credentials("test")
        monkeypatch.setattr(secrets, "_WAIT_NOTICE", 0)
        assert secrets.waiting_for_credentials("test")
        # Finishing a second lookup in the same session must preserve the first.
        monkeypatch.setattr(secrets, "_access_slots", BoundedSemaphore(1))
        assert secrets.wait_for_credentials("test", check, lambda: "other") == "other"
        assert secrets.waiting_for_credentials("test")
        monkeypatch.setattr(secrets, "_access_slots", slots)
        cancelled.set()
        caller.join(2)
        assert not caller.is_alive()
        assert not secrets.waiting_for_credentials("test")
    finally:
        released.set()
    assert slots.acquire(timeout=2)
    assert not refreshed.is_set()
    slots.release()

    def fail():
        raise KeyringError("secret")

    with pytest.raises(secrets.NoKeychain, match="Check the keychain prompt"):
        secrets.wait_for_credentials(None, lambda: None, fail)
