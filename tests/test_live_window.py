from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexio_agent.tools import live_window as live

pytestmark = pytest.mark.unit


@pytest.fixture
def windows(monkeypatch):
    mac = Mock()
    front = mac.kit.NSWorkspace.sharedWorkspace().frontmostApplication()
    front.processIdentifier.return_value = 1234
    mac.running.return_value = {"TextEdit": 1, "Notes": 2}
    mac.windows.return_value = ["editor"]
    mac.get.return_value = "Example"
    bounds = dict(X=-300, Y=20, Width=200, Height=200)
    mac.identify.return_value = (42, bounds)
    mac.pixels.return_value = b"blue"
    q = mac.quartz
    q.CGSessionCopyCurrentDictionary.return_value = {"kCGSSessionOnConsoleKey": True}
    q.CGEventSourceCounterForEventType.return_value = 0
    q.CGWindowListCopyWindowInfo.return_value = [
        dict(kCGWindowLayer=0, kCGWindowNumber=42, kCGWindowBounds=bounds)
    ]
    monkeypatch.setattr(live.mac_control, "access", lambda: dict(capture=True, accessibility=True))
    monkeypatch.setattr(live.mac_control, "Mac", lambda: mac)
    rules = Mock()
    rules.read.return_value = {"apps": {"Notes": "block"}}
    return live.Windows(rules)


def start(windows):
    (choice,) = windows.request("list")
    assert choice["title"] == "TextEdit — Example"
    return windows.request("start", choice["id"])["key"]


def test_frame_delta_and_stale_point(windows):
    key = start(windows)
    data = windows.request("poll", key)
    turn = windows.current(key).bind("one")
    with pytest.raises(ValueError):
        windows.current(key).bind("two")
    assert turn.observe() == b"blue"
    turn.mark([25, 50])
    frame = windows.request("poll", key, revision=data["revision"])
    assert frame["point"] == [25, 50] and "image" not in frame
    mac = turn.share.mac
    mac.quartz.CGWindowListCopyWindowInfo.return_value[0]["kCGWindowNumber"] = 99
    assert not windows.request("poll", key)["point"]
    mac.pixels.return_value = b"green"
    with pytest.raises(InterruptedError, match="changed"):
        turn.mark([25, 50])
    assert windows.request("poll", key)["image"] != data["image"]
    windows.request("stop", key)
    with pytest.raises(InterruptedError):
        turn.observe()
    with pytest.raises(ValueError):
        windows.current(key)


@pytest.mark.parametrize(
    "change", ["title", "pid", "bounds", "input", "lock", "heartbeat", "rules", "size"]
)
def test_pause(windows, change):
    key = start(windows)
    share = windows.current(key)
    mac = share.mac
    q = mac.quartz
    if change == "title":
        mac.get.return_value = "other"
    if change == "pid":
        mac.running.return_value["TextEdit"] = 2
    if change == "bounds":
        mac.identify.return_value = (55, {})
    if change == "lock":
        q.CGSessionCopyCurrentDictionary.return_value["CGSSessionScreenIsLocked"] = True
    if change == "heartbeat":
        share.expiry = 0
    if change == "rules":
        windows.rules.read.return_value["apps"]["TextEdit"] = "block"
    if change == "size":
        mac.pixels.return_value = b"." * 4000001
    if change == "input":
        q.CGEventGetLocation.return_value = SimpleNamespace(x=1, y=1)
        q.CGEventSourceCounterForEventType.return_value = 1
        windows.request("poll", key, panel=[0, 0, 10, 10, 1234])
        q.CGEventGetLocation.return_value.x = 100
        q.CGEventSourceCounterForEventType.return_value = 2
    with pytest.raises((InterruptedError, ValueError)):
        windows.request("poll", key, panel=[0, 0, 10, 10, 1234])
    with pytest.raises(InterruptedError):
        share.check()


def test_permissions_and_selection(windows, monkeypatch):
    key = start(windows)
    share = windows.current(key)
    with pytest.raises(ValueError):
        windows.request("poll", key, panel=[True])
    start(windows)
    assert share.closed
    with pytest.raises(ValueError):
        windows.request("start", "unknown")
    monkeypatch.setattr(live.mac_control, "access", dict)
    with pytest.raises(ValueError, match="Permissions"):
        windows.request("list")


def test_unresponsive_app_does_not_hide_others(windows):
    mac = live.mac_control.Mac()
    assert isinstance(mac, Mock)
    mac.running.return_value = {"Calendar": 3, "TextEdit": 1}
    mac.windows.side_effect = [ValueError("not responding"), ["editor"]]
    assert start(windows)


def test_focus_and_panel_occlusion(windows):
    key = start(windows)
    share = windows.current(key)
    share.point, share.point_until = [50, 50], float("inf")
    share.panel = [-300, 20, 200, 200, 0]
    assert share.visible_point() is None
    panel = [0, 0, 20, 20, 1234]
    before = (0, 0)
    assert not live.takeover(share.mac, before, (0, 1), panel)
    front = share.mac.kit.NSWorkspace.sharedWorkspace().frontmostApplication()
    front.processIdentifier.return_value = 9999
    assert live.takeover(share.mac, before, (0, 1), panel)


def test_same_titles(windows):
    mac = live.mac_control.Mac()
    assert isinstance(mac, Mock)
    mac.windows.return_value = ["one", "two"]
    mac.identify.side_effect = [(n, dict(X=n, Y=20, Width=300, Height=400)) for n in [20, 50]]
    a, b = windows.request("list")
    assert a["title"] != b["title"]
