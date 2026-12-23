from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock

import pytest

from reflexio_agent.tools import live_window as live

pytestmark = pytest.mark.unit


@pytest.fixture
def windows(monkeypatch):
    mac = Mock()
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


def test_voice_focus_needs_access_and_expires_after_one_utterance(windows, monkeypatch):
    mac = cast(Mock, live.mac_control.Mac())
    monkeypatch.setattr(live.mac_control, "desktop_locked", lambda: False)
    windows.rules.mac_allowed.return_value = False
    assert not windows.request("focus", "one")
    mac.get.assert_not_called()
    windows.rules.mac_allowed.return_value = True
    mac.ax.AXUIElementGetPid.return_value = (0, 2)
    assert windows.request("focus", "one") == {"apps": ["TextEdit"]}  # Notes blocked
    mac.ax.AXUIElementGetPid.return_value = (0, 1)
    mac.get.side_effect = ValueError("App did not respond")
    assert windows.request("focus", "one") == {"apps": ["TextEdit"]}
    mac.get.side_effect = lambda _item, key: {
        "FocusedApplication": "app",
        "FocusedWindow": "editor",
        "FocusedUIElement": "field",
        "Frontmost": True,
    }.get(key)
    mac.selection.return_value = [0, 2]
    token = windows.request("focus", "one")["key"]
    assert windows.take_focus(token, "two") is None
    focus = windows.take_focus(token, "one")
    assert focus and focus.app == "TextEdit"
    assert windows.take_focus(token, "one") is None
    focus.verify(mac)
    mac.selection.return_value = [2, 0]
    with pytest.raises(InterruptedError, match="Focus changed"):
        focus.verify(mac)
    token = windows.request("focus", "one")["key"]
    monkeypatch.setattr(live.time, "monotonic", lambda: float("inf"))
    assert windows.take_focus(token, "one") is None


def test_voice_focus_excludes_passwords_and_rechecks_page(windows, monkeypatch):
    mac = cast(Mock, live.mac_control.Mac())
    monkeypatch.setattr(live.mac_control, "desktop_locked", lambda: False)
    mac.ax.AXUIElementGetPid.return_value = (0, 1)
    mac.running.return_value = {"Safari": 1}
    values = {
        "FocusedApplication": "app",
        "Frontmost": True,
        "FocusedWindow": "window",
        "FocusedUIElement": "field",
        "Subrole": "AXSecureTextField",
    }
    mac.get.side_effect = lambda _, key: values.get(key)
    page = Mock()
    monkeypatch.setattr(live.mac_control, "WebDocument", page)
    assert "key" not in windows.request("focus")
    page.assert_not_called()
    del values["Subrole"]
    windows.rules.website_decision.return_value = "block"
    assert "key" not in windows.request("focus")
    windows.rules.website_decision.return_value = "allow"
    focus = windows.take_focus(windows.request("focus")["key"], "")
    assert focus
    focus.verify(mac)
    page.return_value.check.assert_called_once_with(mac, active=True)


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
    turn.mark([50, 50, 80, 40])
    assert turn.share.visible_point() == [50, 50, 80, 40]
    turn.share.panel = [-140, 90, 50, 50, 1]  # Covers the right edge, not the center.
    assert turn.share.visible_point() is None
    turn.share.panel = []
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
    share.mac.ax.AXUIElementCreateApplication.assert_called_with(1234)
    share.mac.get.return_value = False
    assert live.takeover(share.mac, before, (0, 1), panel)


def test_same_titles(windows):
    mac = live.mac_control.Mac()
    assert isinstance(mac, Mock)
    mac.windows.return_value = ["one", "two"]
    mac.identify.side_effect = [(n, dict(X=n, Y=20, Width=300, Height=400)) for n in [20, 50]]
    a, b = windows.request("list")
    assert a["title"] != b["title"]


def test_changed_frames_only_in_next_decision(windows):
    share = windows.current(start(windows))
    turn = share.bind("chat")
    mac = share.mac
    share.identity[1]["Width"] = 1800
    mac.thumbnail.side_effect = lambda data, edge: data + str(edge).encode()
    with turn.tracking():
        assert turn.views(False, 4) == [(0, b"blue1440")]
        turn.watch(420, share.check)
        assert len(turn.history) == 1
        mac.pixels.return_value = b"green"
        views = turn.views(True, 4)
        assert [pixels for _, pixels in views] == [b"blue960", b"green"]
        assert views[0][0] > 0 and turn.unchanged()
        assert turn.views(True, 4) == [(0, b"green")]
        turn.watch(320, share.check)
        assert turn.views(True, 4) == [(0, b"green")]
    assert not turn.history


def test_watch_selects_spaced_frames(windows, monkeypatch):
    monkeypatch.setattr(live, "time", SimpleNamespace(monotonic=lambda: 100))
    share = windows.current(start(windows))
    turn = share.bind("chat")
    share.identity[1]["Width"] = 1200
    share.mac.thumbnail.side_effect = lambda data, edge: data + str(edge).encode()
    monkeypatch.setattr(turn, "observe", lambda: b"final")
    share.changed = 100
    for i in range(7):
        turn.history.append((93 + i, str(i), str(i).encode()))
    views = turn.views(False, 3)
    assert [data for _, data in views] == [b"0720", b"3720", b"6720", b"final"]
    turn.history.extend([(92.5, "old", b"expired"), (93, "start", b"start")])
    assert turn.views(False, 3) == [(7000, b"start960"), (0, b"final")]


def test_watch_revoked(windows):
    share = windows.current(start(windows))
    turn = share.bind("chat")
    with pytest.raises(InterruptedError), turn.tracking():
        share.mac.quartz.CGEventSourceCounterForEventType.return_value = 1
        turn.watch(1000, share.check)
    assert share.closed and not turn.history


def test_motion_sampling_preserves_reveal_and_latest_without_unbounded_history(windows):
    turn = windows.current(start(windows)).bind("motion")
    turn.watching = True
    for n in range(20):
        turn.share.mac.pixels.return_value = bytes([n])
        turn.due = 0
        turn.tick()
    assert len(turn.history) == 8
    assert [turn.history[i][2] for i in (0, -1)] == [bytes([0]), bytes([19])]


def test_preview_can_reuse_capture_but_never_for_actions(windows):
    share = windows.current(start(windows))
    turn = share.bind("chat")
    turn.observe()
    mac = share.mac
    mac.pixels.reset_mock()
    mac.pixels.return_value = b"new"
    share.poll([], turn.revision)
    mac.pixels.assert_not_called()
    assert not turn.unchanged()
    share.close()
    assert share.latest is None


@pytest.mark.parametrize("change", ["navigation", "block"])
def test_shared_site_must_remain_authorized(windows, change):
    mac = live.mac_control.Mac()
    assert isinstance(mac, Mock)
    mac.running.return_value = {"Safari": 1}
    url = "https://shop.example/page"
    attrs = {
        "editor": {"Title": "Shop", "Document": url, "Children": ["page"]},
        "page": {"Role": "AXWebArea", "URL": url, "Window": "editor"},
    }
    mac.get.side_effect = lambda item, key: attrs[item].get(key)
    (choice,) = windows.request("list")
    key = windows.request("start", choice["id"])["key"]
    assert windows.request("poll", key)["image"]
    captures = mac.pixels.call_count
    if change == "navigation":
        attrs["editor"]["Document"] = "https://other.example"
    else:
        windows.rules.website_decision.return_value = "block"
    with pytest.raises(InterruptedError):
        windows.request("poll", key)
    assert mac.pixels.call_count == captures
