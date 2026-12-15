import json
from argparse import Namespace

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from reflexio_agent.interfaces import remote, watch

pytestmark = pytest.mark.unit


@pytest.fixture
def host(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    mac = watch.Watch(tmp_path, True)
    assert mac.handle("status") == {"state": "unavailable"}
    args = Namespace(device="watch", relay="https://relay.example", revoke=False, prepare=True)
    remote.remote(args)
    output = capsys.readouterr().out
    assert "fingerprint" in output and "#rx1" not in output
    return mac


def invite(host):
    peer = X25519PrivateKey.generate().public_key().public_bytes_raw()
    signer = Ed25519PrivateKey.generate()
    host.identity.write_bytes(signer.public_key().public_bytes_raw())
    return "001234" + peer.hex() + signer.sign(b"rx3:invite" + peer).hex()


def test_watch_approval(host, monkeypatch):
    assert "error" in host.handle("scan")
    invitation = invite(host)
    requests = []

    def respond(url, *, content, headers, **kwargs):
        action = url.rsplit("/", 1)[1]
        assert headers["Authorization"] == "Bearer " + host.credential()[1]
        requests.append(action)
        body = ""
        if action == "discover" and requests.count("discover") > 1:
            body = invitation
        if action == "check" and requests.count("check") > 1:
            body = host.peer.hex() + watch.proof(host.secret, b"watch")
        return httpx.Response(200, text=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", respond)
    assert host.handle("scan")["state"] == "waiting"
    verify = host.handle("scan")
    assert len(verify["match"]) == 6
    assert host.handle("scan") == verify
    assert host.handle("confirm") == verify
    assert not host.path.exists()
    monkeypatch.setattr(watch.threading.Thread, "start", lambda thread: thread.run())
    monkeypatch.setattr(
        remote, "listen", lambda path, device, demo, stop, status: status("Voice relay connected.")
    )
    assert host.handle("scan")["state"] == "paired"
    assert requests == ["discover", "discover", "offer", "check", "check", "finish"]
    assert host.path.stat().st_mode & 0o077 == 0
    assert json.loads(host.path.read_text())["key"] != json.loads(host.pilot.read_text())["key"]
    host.online = False
    host.start()
    assert host.handle("status") == {"state": "paired", "online": True, "failure": ""}
    assert host.handle("disconnect")["state"] == "idle"
    assert not host.path.exists()


def test_cancel_expiry_and_tampering(host, monkeypatch):
    signed = invite(host)
    replies = {"discover": "bad", "check": "f" * 128}
    monkeypatch.setattr(host, "relay", lambda action, data: replies.get(action))
    assert "error" in host.handle("scan")
    replies["discover"] = signed[:70] + "0" * 128
    assert "error" in host.handle("scan")
    replies["discover"] = signed
    assert host.handle("scan")["state"] == "verify"
    assert "error" in host.handle("scan")
    assert not host.path.exists()
    host.handle("scan")
    assert host.handle("cancel")["state"] == "idle"
    host.handle("scan")
    host.deadline = 0
    assert host.handle("status")["state"] == "idle"
    host.path.write_text("{}")
    host.start()
    host.path.write_text('{"admission":"stale"}')
    host.start()
    remote.remote(Namespace(device="watch", revoke=True))
    assert not host.path.exists()


@pytest.mark.parametrize("status", [403, 404, 429, 500])
def test_pilot_error(host, monkeypatch, status):
    monkeypatch.setattr(
        httpx, "post", lambda url, **kw: httpx.Response(status, request=httpx.Request("POST", url))
    )
    invite(host)
    assert host.handle("scan")["error"]


def test_popup_display_and_relay_failure(host, monkeypatch):
    assert host.handle("status") == {"state": "idle"}
    assert host.handle("present")["prompt"]
    assert 0 < host.handle("present")["retry"] <= 10
    host.prompt_until = 0
    assert host.handle("present")["prompt"]
    host.handle("shown")
    host.prompt_until = 0
    assert host.handle("present") == {"state": "idle"}
    with pytest.raises(ValueError, match="only with remote watch"):
        remote.remote(Namespace(device="iphone", prepare=True, revoke=False))
    host.path.write_text("{}")
    monkeypatch.setattr(
        remote, "listen", lambda path, device, demo, stop, status: status("Pairing not approved.")
    )
    host.bridge({})
    assert host.handle("status")["failure"] == "Pairing not approved."


def test_retry_offer_and_superseded_attempt(host, monkeypatch):
    signed = invite(host)
    offers = []

    def request(action, value):
        if action == "discover":
            return signed
        if action == "offer":
            offers.append(value)
            if len(offers) == 1:
                raise httpx.ReadTimeout("lost response")
            if len(offers) == 3:
                response = httpx.Response(
                    404, request=httpx.Request("POST", "https://relay.example")
                )
                response.raise_for_status()
            return ""
        assert action == "check"
        return "refresh"

    monkeypatch.setattr(host, "relay", request)
    assert "error" in host.handle("scan")
    assert host.handle("scan")["state"] == "verify"
    assert offers[0] == offers[1]
    original = host.handle("status")
    signed = ""
    assert host.handle("scan") == original
    signed = invite(host)
    valid = "002345" + signed[6:]
    signed = valid[:70] + "0" * 128
    assert host.handle("scan") == original
    signed = valid
    assert host.handle("scan") == original
    assert host.handle("scan")["state"] == "verify"
    assert host.code == "002345"
    assert len(offers) == 4
    assert not host.path.exists()


@pytest.mark.parametrize("next_action", ["retry", "expire", "cancel", "disconnect"])
def test_pending_replacement(host, monkeypatch, next_action):
    signed = invite(host)
    offers, aborted = [], []

    def request(action, value):
        if action == "discover":
            return signed
        if action == "check":
            return "refresh"
        if action == "abort":
            aborted.append(value)
            if value == "001234":
                httpx.Response(
                    404, request=httpx.Request("POST", "https://relay.example")
                ).raise_for_status()
        if action == "offer":
            offers.append(value)
            if len(offers) == 2:
                httpx.Response(
                    502, request=httpx.Request("POST", "https://relay.example")
                ).raise_for_status()
        return ""

    monkeypatch.setattr(host, "relay", request)
    assert host.handle("scan")["state"] == "verify"
    signed = "002345" + invite(host)[6:]
    assert "error" in host.handle("scan")
    if next_action in ("cancel", "disconnect"):
        assert host.handle(next_action) == {"state": "idle"}
        assert aborted == ["002345", "001234"]
        return
    signed = "003456" + invite(host)[6:]
    if next_action == "expire":
        host.pending_deadline = 0
    assert host.handle("scan")["state"] == "verify"
    if next_action == "expire":
        assert host.code == "003456"
    else:
        assert offers[1] == offers[2]


def test_late_invite_replaces_only_after_approval(host, monkeypatch):
    host.handle("shown")
    assert host.handle("probe") == {}
    signed = invite(host)
    host.path.write_text("old")
    replies = {"discover": "", "offer": "", "check": "", "abort": "", "finish": ""}
    monkeypatch.setattr(host, "relay", lambda action, data: replies[action])
    monkeypatch.setattr(host, "start", lambda: None)
    assert host.handle("probe")["state"] == "paired"
    replies["discover"] = signed
    assert host.handle("probe") == {}
    host.next_probe = 0
    assert host.handle("probe")["prompt"]
    assert host.handle("scan")["state"] == "verify"
    assert host.handle("cancel")["state"] == "paired"
    assert host.path.read_text() == "old"
    host.next_probe = 0
    replies["discover"] = invite(host)
    assert host.handle("probe")["prompt"]
    assert host.path.read_text() == "old"
    replies["check"] = host.peer.hex() + watch.proof(host.secret, b"watch")
    assert host.handle("scan")["state"] == "paired"
    assert json.loads(host.path.read_text())["key"] == watch.proof(host.secret, b"chat")
    host.handle("disconnect")
    host.next_probe = 0
    replies["discover"] = ""
    assert host.handle("probe") == {}
