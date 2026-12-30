"""The account sign-in path must never become an arbitrary network channel."""

import base64
import io
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from reflexio_agent.interfaces import screen_sharing as sharing
from reflexio_agent.interfaces import shared_display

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
    with pytest.raises(PermissionError):
        client.open_display()
    assert base64.b64decode(client.offer)[12:14] == b"\x01\x1e"
    with pytest.raises(ValueError):
        client.submit("AAAA")
    packet = base64.b64encode(bytes(132))
    client.submit(packet)
    assert client.poll() is None
    assert client.poll() is None
    assert client.poll() == accepted
    display = MagicMock()
    monkeypatch.setattr(sharing, "SharedDisplay", display)
    if accepted:
        assert client.open_display() == display.return_value
        display.assert_called_once_with(channel)
    else:
        with pytest.raises(PermissionError):
            client.open_display()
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


@pytest.fixture
def display(monkeypatch):
    import socket

    from reflexio_agent.interfaces.shared_display import SharedDisplay

    client, peer = socket.socketpair()
    peer.settimeout(3)
    client.settimeout(1)
    hold = MagicMock()
    monkeypatch.setattr(shared_display, "sys", SimpleNamespace(platform="test"))
    monkeypatch.setattr(shared_display, "_hold_display", hold)
    screen = SharedDisplay(client)
    try:
        yield screen, peer
    finally:
        screen.close()
        peer.close()
        screen._thread.join(2)
        assert not screen._thread.is_alive()
        if hold.called:
            assert hold.return_value.terminate.call_count == hold.call_count
            assert hold.return_value.wait.call_count == hold.call_count


def receive(peer, n):
    data = bytearray()
    while len(data) < n:
        chunk = peer.recv(n - len(data))
        assert chunk
        data.extend(chunk)
    return data


def initialize(peer):
    peer.sendall(bytes([0, 4, 0, 2]) + bytes(16) + bytes([0, 0, 0, 4]) + b"Demo")
    messages = receive(peer, 42)
    assert messages[:8] == bytes([0, 0, 0, 0, 32, 24, 0, 1])
    assert messages[20:24] == bytes([2, 0, 0, 2])
    assert messages[-10:] == bytes([3, 0, 0, 0, 0, 0, 0, 4, 0, 2])


def update_header(x=0, y=0, w=4, h=2, encoding=0):
    import struct

    return struct.pack(">BxHHHHHi", 0, 1, x, y, w, h, encoding)


def test_shared_picture_and_input(display):
    screen, peer = display
    assert screen.snapshot() is None
    with pytest.raises(InterruptedError):
        screen.perform({"kind": "return"})
    initialize(peer)
    # Fragmented picture with an unrelated bell and clipboard event.
    peer.sendall(b"\x02\x03" + bytes(6) + b"\x04omit" + update_header()[:5])
    peer.sendall(update_header()[5:] + bytes(range(32)))
    assert receive(peer, 10)[0:2] == b"\x03\x01"
    assert screen.snapshot()[1] == bytes(range(32))
    peer.sendall(update_header(2, 0, 1, 2) + b"ThisThat")
    receive(peer, 10)
    expected = bytearray(range(32))
    expected[8:12] = b"This"
    expected[24:28] = b"That"
    assert screen.snapshot()[1] == expected
    screen.perform(dict(kind="double", x=0.75, y=0.5))
    move = b"\x05\x00\x00\x03\x00\x01"
    assert receive(peer, 30) == move + (b"\x05\x01" + move[2:] + move) * 2
    screen.perform(dict(kind="scroll", x=0.75, y=0.5, delta=-50))
    assert receive(peer, 18) == move + b"\x05\x10" + move[2:] + move
    screen.perform(dict(kind="text", text="A界"))
    screen.perform(dict(kind="return"))
    from struct import pack

    assert receive(peer, 48) == b"".join(
        pack(">BB2xI", 4, d, k) for k in (65, 0x0100754C, 0xFF0D) for d in (1, 0)
    )
    # Static images must also be renewed while the phone is polling.
    assert receive(peer, 10)[0:2] == b"\x03\x00"
    screen._frame = (-4, bytes(32))
    peer.sendall(update_header(0, 0, 4, 1) + bytes(16))
    assert receive(peer, 10) == bytes([3, 0, 0, 0, 0, 1, 0, 4, 0, 1])
    assert screen.snapshot() is None
    with pytest.raises(InterruptedError):
        screen.perform({"kind": "return"})
    peer.sendall(update_header(0, 1, 4, 1) + b"B" * 16)
    assert receive(peer, 10)[:2] == bytes([3, 1])
    assert screen.snapshot()[1] == bytes(16) + b"B" * 16


def test_pause_suspends_shared_display(display):
    import threading

    screen, peer = display
    stopped = threading.Event()
    hold = shared_display._hold_display
    assert isinstance(hold, MagicMock)
    hold.return_value.wait.side_effect = stopped.set
    initialize(peer)
    peer.sendall(update_header() + bytes(32))
    receive(peer, 10)
    screen.set_paused(True)
    peer.sendall(update_header() + bytes(32))
    assert stopped.wait(2)
    assert screen.snapshot() is None
    peer.sendall(update_header() + bytes([7] * 32))
    screen.set_paused(False)
    assert receive(peer, 10)[:2] == bytes([3, 0])
    peer.sendall(update_header(0, 0, 4, 1) + bytes(range(16)))
    assert receive(peer, 10) == bytes([3, 0, 0, 0, 0, 1, 0, 4, 0, 1])
    assert screen.snapshot() is None
    peer.sendall(update_header(0, 1, 4, 1) + bytes(range(16, 32)))
    receive(peer, 10)
    assert screen.snapshot()[1] == bytes(range(32))


def test_apple_split_initial_picture(display):
    screen, peer = display
    initialize(peer)
    top = update_header(0, 0, 4, 1) + bytes(range(16))
    peer.sendall(top + top)
    assert receive(peer, 10) == bytes([3, 0, 0, 0, 0, 1, 0, 4, 0, 1])
    assert screen.snapshot() is None
    assert screen.partial
    with pytest.raises(InterruptedError):
        screen.perform({"kind": "return"})
    peer.sendall(update_header(0, 1, 4, 1) + bytes(range(16, 32)))
    assert receive(peer, 10)[:2] == bytes([3, 1])
    assert screen.snapshot()[1] == bytes(range(32))
    assert not screen.partial


def test_offset_retina_displays(display, monkeypatch):
    screen, peer = display
    q = MagicMock()
    q.CGGetActiveDisplayList.return_value = 0, [1, 2], 2
    q.CGDisplayBounds.side_effect = lambda d: SimpleNamespace(
        origin=SimpleNamespace(x=0 if d == 1 else -2, y=0 if d == 1 else -1)
    )
    q.CGDisplayCopyDisplayMode.side_effect = lambda d: d
    q.CGDisplayModeGetPixelWidth.return_value = 2
    q.CGDisplayModeGetPixelHeight.return_value = 1
    monkeypatch.setattr(shared_display, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(shared_display, "importlib", SimpleNamespace(import_module=lambda _: q))
    assert shared_display._layout(5, 2) == [(0, 0, 5, 2)]
    initialize(peer)
    peer.sendall(update_header(0, 0, 2, 1) + b"A" * 8)
    receive(peer, 10)
    assert screen.snapshot() is None
    peer.sendall(update_header(2, 1, 2, 1) + b"B" * 8)
    assert receive(peer, 10)[:2] == bytes([3, 1])
    assert screen.snapshot()[1] == b"A" * 8 + bytes(16) + b"B" * 8
    with pytest.raises(ValueError):
        screen.perform(dict(kind="tap", x=0.9, y=0.1))
    screen.perform(dict(kind="tap", x=0.9, y=0.9))
    assert receive(peer, 18)[:6] == bytes([5, 0, 0, 3, 0, 1])


def test_only_hold_display_during_apple_session(monkeypatch):
    popen = MagicMock()
    monkeypatch.setattr(shared_display, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(shared_display, "subprocess", SimpleNamespace(Popen=popen, DEVNULL=-1))
    assert shared_display._hold_display() is popen.return_value
    assert popen.call_args.args[0][:-1] == ["/usr/bin/caffeinate", "-d", "-t", "300", "-w"]


@pytest.mark.parametrize(
    "bad",
    [
        update_header(3, 1, 2, 2),
        update_header(encoding=-223),
        b"\x00\x00\xff\xff",
        b"\x03" + bytes(3) + b"\xff" * 4,
        b"\x01",
        b"",
    ],
)
def test_unusable_stream_closes(display, bad):
    screen, peer = display
    initialize(peer)
    if bad:
        peer.sendall(bad)
    else:
        peer.close()
    assert screen._closed.wait(2)
    with pytest.raises(ConnectionError):
        screen.snapshot()


def test_bell_before_first_picture_does_not_start_its_deadline(display):
    screen, peer = display
    initialize(peer)
    peer.sendall(b"\x02")
    assert not screen._closed.wait(3.2)
    peer.sendall(update_header() + bytes(32))
    receive(peer, 10)
    assert screen.snapshot()[1] == bytes(32)


def test_delayed_pixels_after_resume(display):
    screen, peer = display
    initialize(peer)
    peer.sendall(update_header() + bytes(32))
    receive(peer, 10)
    screen.set_paused(True)
    peer.sendall(update_header() + bytes(32))
    screen.set_paused(False)
    assert receive(peer, 10)[:2] == bytes([3, 0])
    peer.sendall(update_header() + b"A" * 16)
    assert not screen._closed.wait(1.25)
    assert screen.snapshot() is None
    with pytest.raises(InterruptedError):
        screen.perform({"kind": "return"})
    peer.sendall(b"B" * 16)
    assert receive(peer, 10)[:2] == bytes([3, 1])
    assert screen.snapshot()[1] == b"A" * 16 + b"B" * 16
    # Assembly already consumed the idle interval. Request fresh pixels now.
    peer.settimeout(0.8)
    assert receive(peer, 10)[:2] == bytes([3, 0])
    peer.sendall(update_header() + bytes(32))
    receive(peer, 10)
    assert screen.snapshot()[1] == bytes(32)


def test_incomplete_picture_still_times_out(display):
    screen, peer = display
    initialize(peer)
    peer.sendall(b"\0\0\0\x02" + update_header(0, 0, 4, 1)[4:] + bytes(16))
    peer.sendall(update_header(0, 1, 4, 1)[4:] + bytes(4))
    assert not screen._closed.wait(1.6)
    peer.sendall(bytes(8))
    # More progress cannot restart the deadline for the same picture.
    assert screen._closed.wait(2)
    assert screen.partial
    with pytest.raises(ConnectionError):
        screen.snapshot()


def test_oversize_display(display):
    screen, peer = display
    peer.sendall(b"\xff" * 4 + bytes(20))
    assert screen._closed.wait(2)


def test_bounded_input(display):
    screen, peer = display
    initialize(peer)
    peer.sendall(update_header() + bytes(32))
    receive(peer, 10)
    for invalid in [
        dict(kind="scroll", x=0.5, y=0.5, delta=601),
        dict(kind="tap", x=-1, y=0.5),
        dict(kind="text", text="x" * 1001),
        dict(kind="text", text="\n"),
        dict(kind="shell"),
    ]:
        with pytest.raises(ValueError):
            screen.perform(invalid)
    text = "123456789👍中文测试 Additional text!"
    screen.perform({"kind": "text", "text": text})
    for letter in text:
        code = ord(letter)
        key = (code if code <= 255 else 0x01000000 | code).to_bytes(4)
        assert receive(peer, 16) == b"\x04\x01\0\0" + key + b"\x04\0\0\0" + key
    screen.perform({"kind": "tap", "x": 0, "y": 0})
    assert receive(peer, 18) == (b"\x05" + bytes(5) + b"\x05\x01" + bytes(4) + b"\x05" + bytes(5))


def test_idle_refresh_can_wait_for_first_byte(display):
    screen, peer = display
    initialize(peer)
    peer.sendall(update_header() + bytes(32))
    assert receive(peer, 10)[:2] == bytes([3, 1])
    assert receive(peer, 10)[:2] == bytes([3, 0])
    # Silence before the next picture is not a partially received picture.
    assert not screen._closed.wait(3.2)
    assert screen.snapshot() is None
    with pytest.raises(InterruptedError):
        screen.perform({"kind": "return"})
    peer.sendall(update_header() + b"C" * 32)
    assert receive(peer, 10)[:2] == bytes([3, 1])
    assert screen.snapshot()[1] == b"C" * 32
