"""The account sign-in path must never become an arbitrary network channel."""

import base64
import io
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from reflexio_agent.interfaces import screen_sharing as sharing

pytestmark = pytest.mark.unit


def test_apple_service_required(monkeypatch):
    query = MagicMock()
    monkeypatch.setattr(sharing, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(sharing.subprocess, "run", query)
    assert not sharing.available()
    query.assert_not_called()
    monkeypatch.setattr(sharing, "sys", SimpleNamespace(platform="darwin"))
    query.side_effect = subprocess.TimeoutExpired("launchctl", 2)
    assert not sharing.available()
    query.side_effect = None
    query.return_value.stdout = "program = " + sharing.PROGRAM
    assert not sharing.available()
    query.return_value.stdout += "\n service name = vnc-server\n"
    assert sharing.available()


@pytest.fixture
def server(monkeypatch):
    connection = MagicMock()
    monkeypatch.setattr(sharing.socket, "create_connection", connection)
    monkeypatch.setattr(sharing, "available", lambda: True)
    return connection


@pytest.mark.parametrize(
    "reply",
    [b"", b"RFB 003.008\n", b"RFB 003.889\n\x02\x01\x02", b"RFB 003.889\n\x01\x1e" + bytes(4)],
)
def test_no_unverified_service(server, reply, monkeypatch):
    server.return_value.recv.side_effect = lambda n: source.read(n)
    source = io.BytesIO(reply)
    with pytest.raises(ConnectionError):
        sharing.SignIn()
    server.return_value.close.assert_called_once()
    monkeypatch.setattr(sharing, "available", lambda: False)
    with pytest.raises(ConnectionError):
        sharing.SignIn()
    assert server.call_count == 1


@pytest.mark.parametrize("accepted", [False, True])
def test_account_only(server, accepted, monkeypatch):
    monkeypatch.setattr(
        sharing.select,
        "select",
        MagicMock(side_effect=[([], [], []), ([1], [], []), ([1], [], [])]),
    )
    # Pre-recorded framing only. Opaque sample bytes never leave this test.
    header = b"RFB 003.889\n\x03\x01\x02\x1e" + bytes([0, 0, 0, 4])
    source = io.BytesIO(header + bytes(8) + bytes([0, 0, 0, int(not accepted)]))
    channel = server.return_value
    channel.recv.side_effect = lambda n: source.read(min(n, 2))
    client = sharing.SignIn()
    server.assert_called_once_with(("127.0.0.1", 5900), timeout=4)
    assert base64.b64decode(client.offer)[12:14] == b"\x01\x1e"
    with pytest.raises(ValueError):
        client.submit("AAAA")
    packet = base64.b64encode(bytes(132))
    client.submit(packet)
    assert client.poll() is None
    assert client.poll() is None
    assert client.poll() == accepted
    with pytest.raises(ValueError):
        client.submit(packet)
    assert [call.args[0] for call in channel.sendall.call_args_list] == [
        b"RFB 003.008\n",
        b"\x1e",
        bytes(132),
    ] + ([b"\x01"] if accepted else [])
    client.close()
    channel.close.assert_called_once()


def test_cold_service_has_one_bounded_startup_window(server, monkeypatch):
    now = 0
    monkeypatch.setattr(sharing, "time", SimpleNamespace(monotonic=lambda: now))
    channel = server.return_value

    def slow_read(n):
        nonlocal now
        if not now:
            assert channel.settimeout.call_args.args[0] > 9
            now = 9
            return b"RFB 003.889\n"
        assert channel.settimeout.call_args.args[0] <= 5
        now += 5
        return b"\x01"

    channel.recv.side_effect = slow_read
    with pytest.raises(TimeoutError):
        sharing.SignIn()
    channel.close.assert_called_once()


def test_lock_verifies_state(monkeypatch):
    mac = MagicMock()
    monkeypatch.setattr(sharing.mac_control, "Mac", lambda: mac)
    monkeypatch.setattr(sharing, "time", SimpleNamespace(sleep=lambda _: None))
    state = MagicMock(return_value="locked")
    monkeypatch.setattr(sharing.mac_control, "desktop_state", state)
    assert sharing.lock_console()
    mac.quartz.CGEventPost.assert_not_called()
    state.side_effect = ["unlocked", "locked", "locked"]
    assert sharing.lock_console()
    assert mac.quartz.CGEventPost.call_count == 2
    state.side_effect = None
    state.return_value = "unlocked"
    assert not sharing.lock_console()
    mac.quartz.CGEventPost.side_effect = RuntimeError
    assert not sharing.lock_console()
