import hashlib
import json
from argparse import Namespace

import httpx
import pytest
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


def test_watch_approval(host, monkeypatch):
    peer = X25519PrivateKey.generate().public_key().public_bytes_raw()
    requests = []

    def respond(url, *, content, headers, **kwargs):
        action = url.rsplit("/", 1)[1]
        assert headers["Authorization"] == "Bearer " + host.credential()[1]
        requests.append(action)
        body = ""
        if action == "claim":
            body = hashlib.sha256(peer).hexdigest()
        if action == "check" and requests.count("check") > 1:
            secret = watch.derive(host.private, peer, host.code)
            body = peer.hex() + watch.proof(secret, b"watch")
        return httpx.Response(200, text=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", respond)
    assert "error" in host.handle("claim", "123")
    assert host.handle("claim", "001234")["state"] == "waiting"
    assert host.handle("status")["state"] == "waiting"
    verify = host.handle("status")
    assert len(verify["match"]) == 6
    assert host.handle("confirm", "mismatch") == verify
    assert not host.path.exists()
    monkeypatch.setattr(watch.threading.Thread, "start", lambda thread: thread.run())
    monkeypatch.setattr(
        remote, "listen", lambda path, device, demo, stop, status: status("Voice relay connected.")
    )
    assert host.handle("confirm", verify["match"])["state"] == "paired"
    assert requests == ["claim", "offer", "check", "check", "finish"]
    assert host.path.stat().st_mode & 0o077 == 0
    assert json.loads(host.path.read_text())["key"] != json.loads(host.pilot.read_text())["key"]
    host.online = False
    host.start()
    assert host.handle("status") == {"state": "paired", "online": True, "failure": ""}
    assert host.handle("disconnect")["state"] == "idle"
    assert not host.path.exists()


def test_cancel_expiry_and_tampering(host, monkeypatch):
    replies = {"claim": "a" * 64, "check": "f" * 128}
    monkeypatch.setattr(host, "relay", lambda action, data: replies.get(action))
    host.handle("claim", "123456")
    assert "error" in host.handle("status")
    peer = bytes.fromhex("f" * 64)
    host.commitment = hashlib.sha256(peer).hexdigest()
    assert "error" in host.handle("status")
    assert not host.path.exists()
    assert host.handle("cancel")["state"] == "idle"
    host.handle("claim", "321654")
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
    assert host.handle("claim", "012345")["error"]


def test_popup_display_and_relay_failure(host, monkeypatch):
    assert host.handle("status") == {"state": "idle"}
    assert host.handle("present")["prompt"]
    assert host.handle("present") == {"state": "idle"}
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
