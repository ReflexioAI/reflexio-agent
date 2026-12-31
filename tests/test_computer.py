import time
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexio_agent.core.capabilities import ActionDenied, Capabilities
from reflexio_agent.core.engine import Environment
from reflexio_agent.tools import mac_control
from reflexio_agent.tools.computer import Computer


@pytest.mark.unit
@pytest.mark.parametrize("companion", [False, True])
def test_open_page_instructions_without_browser_driver(monkeypatch, companion):
    from reflexio_agent.context import prompt

    monkeypatch.setattr(prompt, "BROWSER_AVAILABLE", False)
    caps = Capabilities(app_access=True, companion=companion)
    instructions = prompt.build_system_prompt([], caps)
    assert prompt.VISIBLE_PAGE in instructions
    if companion:
        assert "mouse-only requests read computer help" in instructions
    assert "install.sh --browser" not in instructions


@pytest.mark.unit
def test_spoken_confirmation_only_for_voice_chat():
    from reflexio_agent.context.prompt import build_system_prompt

    voice = Capabilities(spoken_reply=True)
    instruction = "Companion is reading your reply aloud"
    assert instruction in build_system_prompt([], voice)
    assert "sound-alike" in build_system_prompt([], voice)
    assert "sound-alike" not in build_system_prompt([], Capabilities())
    assert instruction not in build_system_prompt([], voice.delegated())
    assert instruction not in build_system_prompt([], Capabilities())


@pytest.fixture
def desktop(monkeypatch):
    mac = Mock()
    mac.running.return_value = {"TextEdit": 10}
    mac.selection.return_value = [0, 0]
    mac.windows.return_value = ["editor"]
    attributes = {
        "editor": {"Title": "Example", "Role": "AXWindow", "Children": ["field", "secret"]},
        "field": {"Parent": "editor", "Window": "editor", "Role": "AXTextArea", "Value": "before"},
        "secret": {"Subrole": "AXSecureTextField", "Value": "private"},
    }
    mac.get.side_effect = lambda item, key: attributes[item].get(key)
    mac.capture.return_value = b"image"
    mac.identify.return_value = (1, dict(X=20, Y=10, Width=800, Height=600))
    mac.pixels.return_value = b"image"
    mac.ax.AXUIElementCreateApplication.return_value = "editor"
    monkeypatch.setattr(mac_control, "Mac", lambda: mac)
    monkeypatch.setattr(mac_control, "access", lambda: dict(accessibility=True, capture=True))
    computer = Computer()
    approve = Mock()

    def run(op, *, show_frame=None, **kwargs):
        args = {"op": op, "snapshot": computer.snapshot, **kwargs}
        return computer.execute(args, approve, Mock(), show_frame)

    return run, mac, attributes, approve


@pytest.fixture
def pad(desktop, monkeypatch):
    from reflexio_agent.tools import visual

    run, mac, attrs, approve = desktop
    attrs["editor"].update(Frontmost=True, FocusedWindow="editor", FocusedUIElement="field")
    mac.ax.AXUIElementCopyElementAtPosition.return_value = (0, "field")
    mac.quartz.CGSessionCopyCurrentDictionary.return_value = {"kCGSSessionOnConsoleKey": True}
    monkeypatch.setattr(
        visual, "time", SimpleNamespace(sleep=lambda _: None, monotonic=time.monotonic)
    )
    (window,) = run("windows", app="TextEdit")["windows"]
    return run, window, mac, attrs, approve


@pytest.fixture
def dock(pad, monkeypatch):
    from reflexio_agent.tools import desktop_apps

    run, window, mac, attrs, approve = pad
    monkeypatch.setattr(desktop_apps, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(desktop_apps, "discover_apps", lambda: {})
    monkeypatch.setattr(desktop_apps, "command", pytest.fail)
    docks = mac.kit.NSRunningApplication.runningApplicationsWithBundleIdentifier_
    docks.return_value = [Mock()]
    mac.ax.AXUIElementCreateApplication.return_value = "dock"
    url = Mock()
    url.path.return_value = "/System/Applications/TextEdit.app"
    attrs.update(
        dock={"Children": ["list"]},
        list={"Role": "AXList", "Children": ["document", "target"]},
        document={"Subrole": "AXDocumentDockItem"},
        target={"Subrole": "AXApplicationDockItem", "URL": url},
    )
    q = mac.quartz
    mac.kit.NSScreen.screens.return_value = [
        SimpleNamespace(deviceDescription=lambda: {"NSScreenNumber": 1})
    ]
    q.CGDisplayBounds.return_value = SimpleNamespace(
        origin=SimpleNamespace(x=-1200, y=-20), size=SimpleNamespace(width=1200, height=900)
    )
    q.CGRectGetMidX.return_value = -78
    q.CGRectGetMidY.return_value = 898
    q.CGEventCreateMouseEvent.side_effect = lambda _, kind, point, button: (kind, point)
    mac.ax.AXUIElementCopyElementAtPosition.return_value = (0, "target")
    return run, window, mac, attrs, approve


@pytest.mark.unit
def test_dock_reveals_hidden_icon_and_rechecks_exact_app(dock):
    run, window, mac, _, approve = dock
    q = mac.quartz
    q.CGRectGetMidY.side_effect = [898, 850]
    hit = mac.ax.AXUIElementCopyElementAtPosition
    hit.side_effect = [(0, "other"), (0, "target"), (0, "target")]
    result = run("dock_click", app="text edit")
    assert result == {"delivered": True, "verification": "unverified"}
    assert approve.call_args.args[1] == {"operation": "dock_click", "app": "TextEdit"}
    assert [c.args[1] for c in q.CGEventPost.call_args_list] == [
        (q.kCGEventMouseMoved, (-78, 879)),
        (q.kCGEventMouseMoved, (-78, 850)),
        (q.kCGEventLeftMouseDown, (-78, 850)),
        (q.kCGEventLeftMouseUp, (-78, 850)),
    ]
    with pytest.raises(ValueError, match="window ID"):
        run("screenshot", window=window)
    mac.bring_forward.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize(
    "case",
    [
        "lock",
        "missing",
        "wrong_url",
        "changed_url",
        "duplicate",
        "obscured",
        "moved",
        "takeover",
        "revoke",
        "hidden",
        "sharing",
    ],
)
def test_dock_no_click_on_unsafe_or_ambiguous_target(dock, case):
    run, _, mac, attrs, approve = dock
    q = mac.quartz
    hit = mac.ax.AXUIElementCopyElementAtPosition
    if case == "lock":
        q.CGSessionCopyCurrentDictionary.return_value = {"CGSSessionScreenIsLocked": True}
    if case == "missing":
        mac.kit.NSRunningApplication.runningApplicationsWithBundleIdentifier_.return_value = []
    if case == "wrong_url":
        attrs["target"]["URL"].path.return_value = "/different/TextEdit.app"
    if case == "changed_url":
        path = attrs["target"]["URL"].path
        path.side_effect = [path.return_value, path.return_value, "/different/TextEdit.app"]
    if case == "duplicate":
        attrs["list"]["Children"].append("target")
    if case == "obscured":
        hit.return_value = (0, "other")
    if case == "moved":
        hit.side_effect = [(0, "target"), (0, "other")]
    if case == "hidden":
        mac.frame.return_value = None
    if case == "sharing":
        tool = Computer()
        tool.live = Mock()
        with pytest.raises(ValueError, match="sharing"):
            tool.execute({"op": "dock_click", "app": "TextEdit"}, approve, Mock())
        return
    if case == "takeover":
        q.CGEventPost.side_effect = lambda *_: setattr(
            q.CGEventSourceCounterForEventType, "return_value", 123
        )
    if case == "revoke":
        approve.return_value = Mock()
        q.CGEventPost.side_effect = lambda *_: setattr(
            approve.return_value, "side_effect", ValueError("revoked")
        )
    with pytest.raises((ValueError, InterruptedError)):
        run("dock_click", app="TextEdit")
    assert all(c.args[1][0] == q.kCGEventMouseMoved for c in q.CGEventPost.call_args_list)


@pytest.mark.unit
@pytest.mark.parametrize("change", ["content", "user", "unchanged"])
def test_scroll_comparison_is_transient_and_read_only(pad, change):
    _, _, mac, _, approve = pad
    tool = Computer()

    def act(op, **kwargs):
        return tool.execute({"op": op, **kwargs}, approve, Mock())

    def scroll(*_):
        if change != "unchanged":
            mac.pixels.return_value = b"after"
        if change == "user":
            mac.quartz.CGEventSourceCounterForEventType.return_value = 42

    mac.quartz.CGEventPost.side_effect = scroll
    (window,) = act("windows", app="TextEdit")["windows"]
    old = act("screenshot", window=window)["frame"]
    state = act("scroll", frame=old, x=100, y=100, dy=320)
    assert state["delivered"] and state["frame"] != old
    assert tool.before_scroll == (b"image" if change == "content" else None)
    assert "before_scroll" not in state
    with pytest.raises(ValueError, match="Window changed"):
        act("click", frame=old, x=100, y=100)
    assert tool.before_scroll is None
    mac.quartz.CGEventPost.assert_called_once()


@pytest.mark.unit
@pytest.mark.parametrize(
    "point,pixels", [([508, 607], (670, 515)), ([1000, 1000], (1319, 848)), ([0, 0], (0, 0))]
)
def test_scaled_click_reviews_and_delivers_the_same_window_pixels(pad, point, pixels):
    _, _, mac, _, approve = pad
    mac.identify.return_value = (1, dict(X=20, Y=10, Width=1320, Height=849))
    tool = Computer()
    (window,) = tool.execute({"op": "windows", "app": "TextEdit"}, approve, Mock())["windows"]
    frame = tool.execute({"op": "screenshot", "window": window}, approve, Mock())["frame"]
    review = Mock()
    args = {"op": "click", "frame": frame, "point_1000": point}
    result = tool.execute(args, approve, Mock(), review=review)
    x, y = pixels
    assert result["delivered"]
    assert review.call_args.args[1] == {"op": "click", "frame": frame, "x": x, "y": y}
    assert mac.quartz.CGEventCreateMouseEvent.call_args.args[2] == (x + 20, y + 10)
    with pytest.raises(ValueError, match="Window changed"):
        tool.execute(args, approve, Mock(), review=review)
    review.assert_called_once()


@pytest.mark.unit
@pytest.mark.parametrize(
    "point,extra",
    [([1, 2], {"x": 3}), ([4, 5], {"y": 0}), ([False, 0], {}), ([1001, 0], {}), ([1], {})],
)
def test_invalid_or_mixed_click_units_never_send_input(pad, point, extra):
    run, window, mac, _, _ = pad
    frame = run("screenshot", window=window)["frame"]
    with pytest.raises(ValueError, match="point_1000"):
        run("click", frame=frame, point_1000=point, **extra)
    mac.quartz.CGEventPost.assert_not_called()


@pytest.mark.unit
def test_visual_pointer_follows_window_and_checks_each_result(pad):
    run, window, mac, _, _ = pad
    q = mac.quartz
    q.CGEventCreateMouseEvent.side_effect = lambda _, kind, point, button: (kind, point)
    view = Mock()
    state = run("screenshot", window=window, focus=True)
    assert (state["width"], state["height"]) == (800, 600)
    mac.bring_forward.assert_called_once_with(10, "editor")
    for op, count in (("move", 1), ("click", 2), ("double_click", 4), ("drag", 12), ("scroll", 1)):
        q.CGEventPost.reset_mock()
        before = state["frame"]
        state = run(op, frame=before, x=3, y=7, to_x=103, to_y=57, dy=200, show_frame=view)
        assert state["delivered"] and state["verification"] == "unverified"
        assert not state["screen_changed"] and state["frame"] != before
        assert q.CGEventPost.call_count == count
        view.assert_called_with("TextEdit", "screenshot", b"image", [20, 10, 800, 600])
        if op == "scroll":
            q.CGEventSetLocation.assert_called_with(
                q.CGEventCreateScrollWheelEvent.return_value, (23, 17)
            )
            q.CGEventCreateScrollWheelEvent.assert_called_once_with(
                None, q.kCGScrollEventUnitPixel, 1, -200
            )
        else:
            assert q.CGEventPost.call_args_list[0].args[1][1] == (23, 17)
        if op == "drag":
            assert q.CGEventPost.call_args.args[1] == (q.kCGEventLeftMouseUp, (123, 67))
        if op == "double_click":
            assert q.CGEventSetIntegerValueField.call_args.args[-1] == 2

    with pytest.raises(ValueError, match="changed"):
        run("move", frame=before, x=3, y=7)
    with pytest.raises(ValueError, match="window ID"):
        run("screenshot", window=window, app="Safari")


@pytest.mark.unit
@pytest.mark.parametrize(
    "button,number,kind", [("right", "Right", "Right"), ("middle", "Center", "Other")]
)
def test_visual_modified_clicks_and_drag_path(pad, button, number, kind):
    run, window, mac, _, approve = pad
    q = mac.quartz
    frame = run("screenshot", window=window)["frame"]
    state = run(
        "triple_click",
        frame=frame,
        x=10,
        y=20,
        button=button,
        modifiers=["shift", "option", "shift"],
    )
    assert approve.call_args.args[1]["requires_grant"]
    assert [c.args[-1] for c in q.CGEventSetIntegerValueField.call_args_list] == [1, 1, 2, 2, 3, 3]
    assert all(c.args[-1] == (1 << 17 | 1 << 19) for c in q.CGEventSetFlags.call_args_list)
    q.CGEventCreateMouseEvent.reset_mock()
    run(
        "drag",
        frame=state["frame"],
        button=button,
        x=10,
        y=20,
        via=[dict(x=10, y=100), dict(x=200, y=100)],
        to_x=200,
        to_y=20,
        hold_ms=150,
    )
    events = [c.args for c in q.CGEventCreateMouseEvent.call_args_list]
    assert all(args[-1] == getattr(q, "kCGMouseButton" + number) for args in events)
    assert events[0][1] == getattr(q, "kCGEvent" + kind + "MouseDown")
    assert events[-1][1] == getattr(q, "kCGEvent" + kind + "MouseUp")
    assert all(args[1] == getattr(q, "kCGEvent" + kind + "MouseDragged") for args in events[1:-1])
    points = [args[2] for args in events]
    assert (30, 110) in points and (220, 110) in points and points[-1] == (220, 30)
    assert all(x in (30, 220) or y == 110 for x, y in points)


@pytest.mark.unit
def test_visual_hover_and_scroll_axes(pad):
    run, window, mac, _, _ = pad
    q = mac.quartz
    state = run("screenshot", window=window)
    state = run("move", frame=state["frame"], x=10, y=20, hold_ms=100)
    for dy in (0, -50):
        state = run(
            "scroll", frame=state["frame"], x=10, y=20, dx=200, dy=dy, modifiers=["command"]
        )
        q.CGEventCreateScrollWheelEvent.assert_called_with(
            None, q.kCGScrollEventUnitPixel, 2, -dy, -200
        )
        assert q.CGEventSetFlags.call_args.args[-1] == 1 << 20


@pytest.mark.unit
@pytest.mark.parametrize(
    "option",
    [
        dict(button="primary"),
        dict(hold_ms=True),
        dict(hold_ms=2001),
        dict(modifiers=["meta"]),
        dict(via=[{}] * 17),
        dict(via=[None]),
        dict(via=[dict(x=1, y=1), dict(x=800, y=1)]),
        dict(op="scroll", dx=True),
        dict(op="scroll", dx=-2001),
        dict(op="move", button="right"),
        dict(op="triple_click", hold_ms=1),
    ],
)
def test_invalid_gesture_never_starts(pad, option):
    run, window, mac, _, _ = pad
    frame = run("screenshot", window=window)["frame"]
    with pytest.raises(ValueError):
        run(
            option.get("op", "drag"),
            frame=frame,
            x=10,
            y=20,
            to_x=100,
            to_y=150,
            **{k: v for k, v in option.items() if k != "op"},
        )
    mac.quartz.CGEventPost.assert_not_called()


@pytest.mark.unit
def test_visual_takeover_during_secondary_hold(pad):
    run, window, mac, _, _ = pad
    q = mac.quartz
    q.CGEventSourceCounterForEventType.side_effect = lambda _, event: int(
        event == q.kCGEventOtherMouseDown and q.CGEventPost.called
    )
    frame = run("screenshot", window=window)["frame"]
    with pytest.raises(InterruptedError):
        run("drag", frame=frame, x=10, y=20, to_x=100, to_y=150, button="right", hold_ms=400)
    assert q.CGEventPost.call_count == 2
    q.CGEventCreateMouseEvent.assert_called_with(
        None, q.kCGEventRightMouseUp, (30, 30), q.kCGMouseButtonRight
    )


@pytest.mark.unit
@pytest.mark.parametrize("end", [0, 116])
def test_companion_reports_the_current_field_without_text_and_rechecks_before_input(pad, end):
    _, _, mac, attrs, approve = pad
    tool = Computer(companion=Mock())

    def run(op, **kwargs):
        return tool.execute({"op": op, **kwargs}, approve, Mock())

    (window,) = run("windows", app="TextEdit")["windows"]
    attrs["field"].update(NumberOfCharacters=end, Value="private text")
    mac.selection.return_value = [end, 0]
    mac.frame.return_value = SimpleNamespace(
        origin=SimpleNamespace(x=30, y=482), size=SimpleNamespace(width=650, height=59)
    )
    state = run("screenshot", window=window)
    assert ("at the end" if end else "empty") in state["caret"]
    assert "472–531" in state["caret"] and "private" not in str(state)
    mac.selection.return_value = [1, 0]
    with pytest.raises(ValueError, match="Caret moved"):
        run("key", key="return", frame=state["frame"])
    mac.quartz.CGEventPostToPid.assert_not_called()
    assert "caret" not in run("screenshot", window=window)
    mac.selection.return_value = [end, 0]
    attrs["field"]["Subrole"] = "AXSecureTextField"
    assert "caret" not in run("screenshot", window=window)
    attrs["field"]["Subrole"] = None
    mac.frame.return_value = None
    assert "caret" not in run("screenshot", window=window)


@pytest.mark.unit
def test_visual_keys_and_unicode(pad):
    run, window, mac, _, _ = pad
    q = mac.quartz
    state = run("screenshot", window=window)
    mac.bring_forward.assert_not_called()
    state = run("key", frame=state["frame"], key="a", modifiers=["command", "shift"])
    assert q.CGEventCreateKeyboardEvent.call_args.args == (None, 0, False)
    assert q.CGEventSetFlags.call_args.args[-1] == (1 << 20) | (1 << 17)
    state = run("key", frame=state["frame"], key="Left")
    assert q.CGEventCreateKeyboardEvent.call_args.args == (None, 123, False)
    state = run("type", frame=state["frame"], text="123456789🌊世界")
    strings = [c.args[1:] for c in q.CGEventKeyboardSetUnicodeString.call_args_list]
    assert strings == [(11, "123456789🌊")] * 2 + [(2, "世界")] * 2
    assert [c.args[0] for c in q.CGEventPostToPid.call_args_list] == [10] * 8
    q.CGEventPost.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize(
    "args",
    [
        dict(op="click", x=True, y=1),
        dict(op="move", x=0, y=-1),
        dict(op="drag", x=3, y=2, to_x=800, to_y=25),
        dict(op="scroll", x=1, y=2, dy=0),
        dict(op="key", key="cmd+v"),
        dict(op="key", key="c", modifiers="control"),
        dict(op="type", text="a\nb"),
        dict(op="type", text="x" * 1001),
    ],
)
def test_invalid_visual_input_never_posts(pad, args):
    run, window, mac, _, _ = pad
    frame = run("screenshot", window=window)["frame"]
    with pytest.raises(ValueError):
        run(**args, frame=frame)
    mac.quartz.CGEventPost.assert_not_called()
    mac.quartz.CGEventPostToPid.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize(
    "case", ["animation", "near", "wide", "large", "static", "bad_size", "modified", "type"]
)
def test_only_distant_animation_can_pass_a_plain_click(pad, monkeypatch, case):
    from reflexio_agent.tools import visual

    run, window, mac, _, _ = pad

    # A rotating status icon well away from a stationary button.
    def decode(raw):
        b = Mock()
        b.bitsPerPixel.return_value = 32
        b.isPlanar.return_value = False
        b.pixelsWide.return_value = 801 if case == "bad_size" else 800
        b.pixelsHigh.return_value = 600
        b.bytesPerRow.return_value = 3200
        data = bytearray(800 * 600 * 4)
        offset = 4 * (500 * 800 + 100)
        n = 4 * (1200 if case == "large" else 20)
        data[offset : offset + n] = raw * n
        if case == "wide":
            data[0] = raw[0]
        b.bitmapData.return_value = data
        return b

    mac.kit.NSBitmapImageRep.imageRepWithData_.side_effect = decode
    mac.pixels.side_effect = [b"a", b"a", b"b", b"b" if case == "static" else b"c", b"d", b"d"]
    monkeypatch.setattr(visual.time, "monotonic", Mock(side_effect=[1, 1.1, 4]))
    frame = run("screenshot", window=window)["frame"]
    if case == "type":
        result = run("type", frame=frame, text="hello")
    else:
        result = run(
            "click",
            frame=frame,
            x=100,
            y=470 if case == "near" else 45,
            modifiers=["shift"] if case == "modified" else [],
        )
    assert result["delivered"] == (case == "animation")
    assert mac.quartz.CGEventPost.call_count == (2 if case == "animation" else 0)
    mac.quartz.CGEventPostToPid.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize(
    "case",
    [
        "ok",
        "revoked",
        "reuse",
        "wrong_id",
        "covered",
        "user",
        "replaced",
        "stale",
        "expired_refresh",
        "edge",
        "source_hover",
        "destination_redraw",
        "transient",
        "moved",
        "shared",
        "interrupted",
        "invalid",
    ],
)
def test_two_window_drag_rechecks_both_bindings(pad, case, monkeypatch):
    from reflexio_agent.tools import visual

    run, _, mac, attrs, approve = pad
    attrs["target"] = {"Title": "Page", "FocusedUIElement": "target"}
    mac.running.return_value["Notes"] = 11
    mac.windows.side_effect = lambda pid: ["editor" if pid == 10 else "target"]
    mac.ax.AXUIElementCreateApplication.side_effect = lambda pid: mac.windows(pid)[0]
    orig = mac.identify.return_value
    mac.identify.side_effect = lambda pid, w: orig if pid == 10 else (2, dict(orig[1], X=-800))
    mac.ax.AXUIElementCopyElementAtPosition.side_effect = lambda _, x, y, out: (
        0,
        "target" if x < 0 else "field",
    )
    q = mac.quartz
    q.CGEventCreateMouseEvent.side_effect = lambda _, kind, point, number: (kind, point)
    (dest,) = run("windows", app="Notes")["windows"]
    if case == "shared":
        tool = Computer()
        tool.live = Mock()
        with pytest.raises(ValueError, match="without focus"):
            tool.execute({"op": "screenshot", "window": dest, "drop_target": True}, approve, Mock())
        return
    drop = run("screenshot", window=dest, drop_target=True)["frame"]
    (src,) = run("windows", app="TextEdit")["windows"]
    source = run("screenshot", window=src)
    assert source["to_frame"] == drop
    assert source["source_in_destination"] == [820, 0, 800, 600]
    frame = source["frame"]
    if case == "wrong_id":
        drop = "other"
    if case == "reuse":
        with pytest.raises(ValueError):
            run("drag_between", frame=frame, to_frame=drop, x=4, y=8, to_x=950, to_y=22)
        frame = run("screenshot", window=src)["frame"]
    if case in ("stale", "expired_refresh"):
        mac.pixels.side_effect = lambda n: b"updated" if n == 2 else b"image"
        now = time.monotonic()
        ticks = iter([now, now, now, now + 2])
        after = now + (121 if case == "expired_refresh" else 2)
        monkeypatch.setattr(visual.time, "monotonic", lambda: next(ticks, after))
    if case == "transient":
        mac.pixels.side_effect = [b"image", b"blinking"] + [b"image"] * 6
    if case in ("source_hover", "destination_redraw"):
        changed = 1 if case == "source_hover" else 2
        mac.pixels.side_effect = lambda n: (
            b"updated" if n == changed and q.CGEventPost.called else b"image"
        )
    if case == "edge":
        mac.ax.AXUIElementCopyElementAtPosition.side_effect = lambda _, x, y, out: (
            0,
            "target" if x < 92 else "field",
        )
    if case == "covered":
        mac.ax.AXUIElementCopyElementAtPosition.side_effect = lambda *a: (0, "field")
    if case == "user":
        q.CGEventSourceCounterForEventType.return_value = 13
    if case == "replaced":
        mac.running.return_value["Notes"] = 12
    if case == "moved":
        attrs["target"]["Title"] = "other"
    if case == "revoked":
        approve.side_effect = lambda _, d, check: Mock(
            side_effect=ValueError("denied") if d["app"] == "Notes" else None
        )
    if case == "interrupted":

        def cover_after_down(_, event):
            if event[0] == q.kCGEventLeftMouseDown:
                attrs["target"]["Title"] = "moved"

        q.CGEventPost.side_effect = cover_after_down
    params = dict(
        frame=frame, to_frame=drop, x=80, y=60, to_x=42, to_y=-3 if case == "invalid" else 100
    )
    if case in ("stale", "source_hover", "destination_redraw"):
        refreshed = run("drag_between", **params)
        assert not refreshed["delivered"]
        assert refreshed["frame"] != frame and refreshed["to_frame"] != drop
        if case == "stale":
            q.CGEventPost.assert_not_called()
        else:
            assert [c.args[1][0] for c in q.CGEventPost.call_args_list] == [q.kCGEventMouseMoved]
    elif case in ("ok", "transient"):
        result = run("drag_between", **params)
        assert result["delivered"] and result["captured"] == "Page"
        assert mac.pixels.call_args.args == (2,)
        assert approve.call_args_list[-1].args[1]["app"] == "Notes"
        assert [c.args[1] for c in q.CGEventPost.call_args_list] == [
            (q.kCGEventMouseMoved, (100, 70)),
            (q.kCGEventLeftMouseDown, (100, 70)),
            (q.kCGEventLeftMouseDragged, (98, 72)),
            (q.kCGEventLeftMouseDragged, (95, 75)),
            (q.kCGEventLeftMouseDragged, (91, 79)),
            (q.kCGEventLeftMouseDragged, (88, 82)),
            (q.kCGEventLeftMouseDragged, (-758, 110)),
            (q.kCGEventLeftMouseDragged, (-758, 110)),
            (q.kCGEventLeftMouseDragged, (-758, 110)),
            (q.kCGEventLeftMouseUp, (-758, 110)),
        ]
    else:
        with pytest.raises((ValueError, InterruptedError)):
            run("drag_between", **params)
        if case == "interrupted":
            assert q.CGEventPost.call_args.args[1] == (q.kCGEventLeftMouseUp, (100, 70))
        else:
            q.CGEventPost.assert_not_called()
    with pytest.raises(ValueError):
        run("drag_between", **params)


@pytest.mark.unit
@pytest.mark.parametrize("case", ["key", "type", "persistent", "redraw", "wide", "moved", "user"])
def test_keyboard_waits_for_caret_but_requires_exact_frame(pad, monkeypatch, case):
    import numpy as np

    from reflexio_agent.tools import visual

    run, window, mac, _, _ = pad
    frame = run("screenshot", window=window)["frame"]
    before = np.zeros((600, 800), dtype=np.uint32)
    after = before.copy()
    after[478:499, 454] = 1
    if case == "wide":
        after[478, 472] = 1
    monkeypatch.setattr(visual, "pixel_arrays", lambda *_: (before, after))
    now = 0.0

    def wait(seconds):
        nonlocal now
        now += seconds
        if case == "user" and now >= 1:
            mac.quartz.CGEventSourceCounterForEventType.return_value = 12

    def pixels(_):
        if now < 1.15 or case == "persistent":
            return b"blink"
        if case == "redraw" and now < 1.4:
            return b"other"
        return b"image"

    mac.pixels.side_effect = pixels
    monkeypatch.setattr(visual, "time", SimpleNamespace(sleep=wait, monotonic=lambda: now))
    if case == "moved":
        mac.identify.side_effect = lambda *_: mac.identify.return_value if now < 1 else (2, {})
        with pytest.raises(ValueError):
            run("type", frame=frame, text="x")
    elif case == "user":
        with pytest.raises(InterruptedError):
            run("key", frame=frame, key="right")
    elif case == "key":
        assert run("key", frame=frame, key="right")["delivered"]
    else:
        result = run("type", frame=frame, text="x")
        assert result["delivered"] == (case == "type")
    assert mac.quartz.CGEventPostToPid.call_count == (2 if case in {"key", "type"} else 0)
    assert now < 2.5


@pytest.mark.unit
def test_stale_pixels_refresh_without_delivery(pad, monkeypatch):
    from reflexio_agent.tools import visual

    run, window, mac, _, _ = pad
    frame = run("screenshot", window=window)["frame"]
    mac.pixels.return_value = b"changed"
    monkeypatch.setattr(visual.time, "monotonic", Mock(side_effect=[1, 1.1, 4]))
    result = run("click", frame=frame, x=3, y=7)
    assert not result["delivered"] and result["screen_changed"]
    assert result["frame"] != frame
    mac.quartz.CGEventPost.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize(
    "problem",
    [
        "locked",
        "blocked",
        "moved",
        "background",
        "focus",
        "covered",
        "secure",
        "user",
        "permission",
    ],
)
def test_visual_input_stops_on_changed_target(pad, problem, monkeypatch):
    run, window, mac, attrs, approve = pad
    state = run("screenshot", window=window)
    if problem == "locked":
        mac.quartz.CGSessionCopyCurrentDictionary.return_value = {"CGSSessionScreenIsLocked": True}
    if problem == "blocked":
        approve.return_value = Mock(side_effect=ValueError("App blocked"))
    if problem == "moved":
        mac.identify.return_value = (11, mac.identify.return_value[1])
    if problem == "focus":
        attrs["editor"]["FocusedUIElement"] = "secret"
    if problem == "background":
        attrs["editor"]["Frontmost"] = False
    if problem == "covered":
        mac.ax.AXUIElementCopyElementAtPosition.return_value = (1, None)
    if problem == "secure":
        attrs["field"]["Subrole"] = "AXSecureTextField"
    if problem == "user":
        mac.quartz.CGEventSourceCounterForEventType.return_value = 91
    if problem == "permission":
        monkeypatch.setattr(mac_control, "access", lambda: dict(accessibility=True))
    with pytest.raises((ValueError, InterruptedError)):
        if problem == "covered":
            run("click", frame=state["frame"], x=1, y=2)
        else:
            run("key", frame=state["frame"], key="return")
    mac.quartz.CGEventPost.assert_not_called()
    mac.quartz.CGEventPostToPid.assert_not_called()


@pytest.mark.unit
def test_interrupted_typing_never_continues_in_another_field(pad):
    run, window, mac, attrs, _ = pad
    frame = run("screenshot", window=window)["frame"]

    def redirect(*args):
        attrs["editor"]["FocusedUIElement"] = "secret"

    mac.quartz.CGEventPostToPid.side_effect = redirect
    with pytest.raises(InterruptedError, match="mid-action"):
        run("type", frame=frame, text="first ten characters only")
    assert mac.quartz.CGEventPostToPid.call_count == 2


@pytest.mark.unit
def test_visual_interrupted_drag_releases_button(pad):
    run, window, mac, _, _ = pad
    frame = run("screenshot", window=window)["frame"]
    q = mac.quartz

    def interrupt(*args):
        q.CGEventSourceCounterForEventType.return_value = 2

    q.CGEventPost.side_effect = interrupt
    with pytest.raises(InterruptedError):
        run("drag", frame=frame, x=1, y=2, to_x=100, to_y=150)
    assert q.CGEventPost.call_count == 2
    assert q.CGEventCreateMouseEvent.call_args.args[1:3] == (q.kCGEventLeftMouseUp, (21, 12))


@pytest.mark.unit
def test_visual_lost_observation_is_not_a_failed_click(pad):
    run, window, mac, _, _ = pad
    frame = run("screenshot", window=window)["frame"]

    def close(*args):
        mac.windows.return_value = []

    mac.quartz.CGEventPost.side_effect = close
    result = run("click", frame=frame, x=20, y=50)
    assert result["delivered"] and "observation_error" in result and "frame" not in result
    assert mac.quartz.CGEventPost.call_count == 2


@pytest.mark.unit
def test_shared_input_binds_to_the_last_image_sent_to_the_model(pad):
    _, _, mac, _, approve = pad
    computer = Computer()
    turn = Mock()
    turn.share.app, turn.share.pid, turn.share.window = "TextEdit", 10, "editor"
    computer.live = turn

    def run(op, **args):
        return computer.execute(dict(op=op, **args), approve, Mock())

    (window,) = run("windows", app="TextEdit")["windows"]
    first = run("screenshot", window=window, focus=True)
    turn.verify.assert_called_once()
    assert computer.image is None
    turn.unchanged.side_effect = [False, True]
    mac.pixels.return_value = b"new live view"
    result = run("move", frame=first["frame"], x=50, y=60)
    assert turn.unchanged.call_count == 2 and result["delivered"]
    assert computer.image is None
    turn.unchanged.side_effect = InterruptedError("Sharing stopped")
    with pytest.raises(InterruptedError):
        run("click", frame=result["frame"], x=50, y=60)
    assert mac.quartz.CGEventPost.call_count == 1


@pytest.mark.unit
def test_visual_waits_for_settled_frame_and_rechecks_user(pad):
    run, window, mac, _, _ = pad
    mac.pixels.side_effect = [b"transient", b"steady", b"steady"]
    state = run("screenshot", window=window)
    assert mac.pixels.call_count == 3

    def takeover(number):
        mac.quartz.CGEventSourceCounterForEventType.return_value = 8
        return b"steady"

    mac.pixels.side_effect = takeover
    with pytest.raises(InterruptedError, match="User took control"):
        run("double_click", frame=state["frame"], x=3, y=6)
    mac.quartz.CGEventPost.assert_not_called()


@pytest.mark.unit
def test_spoken_app_uses_canonical_permissions(desktop, monkeypatch):
    from reflexio_agent.configuration.permissions import resolve_app
    from reflexio_agent.tools import desktop_apps

    run, _, _, approve = desktop
    run("windows", app="Text Edit")
    assert approve.call_args.args[1]["app"] == "TextEdit"
    monkeypatch.setattr(desktop_apps, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(desktop_apps, "command", Mock(return_value={"returncode": 0}))
    desktop_apps.open_app("text edit", approve, Mock())
    assert approve.call_args.args[1] == "TextEdit"
    with pytest.raises(ValueError):
        resolve_app("visualpad", {"Visual Pad": 1, "VisualPad": 2})


@pytest.mark.unit
def test_invalid_and_missing_spoken_apps_do_not_prompt(monkeypatch, tmp_path):
    from reflexio_agent.tools import desktop_apps

    monkeypatch.setattr(desktop_apps, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(desktop_apps, "discover_apps", lambda: {})
    monkeypatch.setattr(desktop_apps, "app_path", lambda name: tmp_path / f"{name}.app")
    for name in (None, "We Chat 2"):
        with pytest.raises(ValueError, match="supported Mac app"):
            desktop_apps.open_app(name, pytest.fail, pytest.fail)


@pytest.mark.unit
def test_visual_capture_rechecks_identity_and_blocks_wechat(pad):
    run, window, mac, _, _ = pad
    mac.running.return_value["WeChat"] = 42
    mac.identify.side_effect = [(1, {}), (2, {})]
    with pytest.raises(ValueError, match="changed"):
        run("screenshot", window=window)
    (wechat,) = run("windows", app="WeChat")["windows"]
    with pytest.raises(ValueError, match="supported"):
        run("screenshot", window=wechat, focus=True)
    mac.bring_forward.assert_not_called()


@pytest.mark.unit
def test_inspection_only_trusts_a_fresh_unique_window(desktop):
    _, mac, attrs, approve = desktop
    computer = Computer()
    review = Mock(return_value=False)
    inspect = {"op": "inspect", "app": "TextEdit"}
    computer.execute(inspect, approve, Mock(), review=review)
    assert review.call_args.args[2]["single_window"] is True

    attrs["other"] = {"Title": "Other", "Role": "AXWindow", "Children": []}
    mac.windows.return_value.append("other")
    choices = computer.execute(inspect, approve, Mock(), review=review)["windows"]
    assert len(choices) == 2
    computer.execute(
        dict(inspect, window=next(iter(choices)), single_window=True),
        approve,
        Mock(),
        review=review,
    )
    assert "single_window" not in review.call_args.args[2]

    mac.windows.side_effect = [["editor"], ["editor", "other"]]
    with pytest.raises(ValueError, match="Window or control changed"):
        computer.execute(inspect, approve, Mock(), review=review)


@pytest.mark.unit
def test_window_preview_requires_opt_in(desktop):
    run, mac, _, approve = desktop
    show = Mock()
    (window,) = run("windows", app="TextEdit")["windows"]
    run("inspect", app="TextEdit", window=window, show_frame=show)
    mac.capture.assert_not_called()
    assert approve.call_args.args[1]["can_preview"]
    approve.side_effect = lambda _, details, *args: details.update(preview=True)
    run("inspect", app="TextEdit", window=window, show_frame=show)
    show.assert_called_once_with("TextEdit", "inspect", b"image")
    mac.capture.side_effect = ValueError("unavailable")
    assert run("raise", show_frame=show)["verification"] == "unverified"
    show.assert_called_with("TextEdit", "raise", b"")
    mac.capture.side_effect = ActionDenied("Revoked")
    show.reset_mock()
    with pytest.raises(ActionDenied, match="Revoked"):
        run("raise", show_frame=show)
    show.assert_not_called()


@pytest.mark.unit
def test_observe_change_and_verify(desktop):
    run, mac, attrs, approve = desktop
    assert "set_value" in run("help")["guide"]
    approve.assert_not_called()
    assert run("apps")["apps"] == ["TextEdit"]
    (window,) = run("windows", app="TextEdit")["windows"]
    state = run("inspect", app="TextEdit", window=window)
    assert "private" not in str(state)
    assert run("screenshot")["captured"] == "Example"
    assert run("wait", query="before")["matched"]

    def write(item, op, value):
        attrs[item]["Value"] = value

    mac.act.side_effect = write
    result = run("set_value", element=2, value="after")
    assert result["verification"] == "verified"
    assert result["changes"][2]["Value"] == "after"
    assert approve.call_args.args[1]["value"] == "after"
    with pytest.raises(ValueError):
        run("press", element=2, snapshot=state["snapshot"])
    mac.act.side_effect = None
    assert run("set_value", element=2, value="wrong")["verification"] == "value_mismatch"
    assert run("raise")["verification"] == "unverified"


@pytest.mark.unit
def test_revalidate_after_prompt(desktop, monkeypatch):
    run, mac, attrs, approve = desktop
    for op, args in [("inspect", {"app": "Terminal"}), ("bad", {}), ("raise", {})]:
        with pytest.raises(ValueError):
            run(op, **args)
    (window,) = run("windows", app="TextEdit")["windows"]
    run("inspect", app="TextEdit", window=window)
    for op, args in [
        ("wait", {}),
        ("press", {"element": 77}),
        ("insert_text", {"element": 2, "value": 3}),
    ]:
        with pytest.raises(ValueError):
            run(op, **args)

    def change(*args):
        attrs["field"]["Value"] = "user edit"

    approve.side_effect = change
    with pytest.raises(ValueError, match="changed"):
        run("set_value", element=2, value="replace")
    mac.windows.return_value = ["other"]
    with pytest.raises(ValueError, match="changed"):
        run("raise")
    with pytest.raises(ValueError, match="List windows"):
        run("inspect", app="TextEdit", window="unknown")
    mac.running.return_value = {}
    with pytest.raises(ValueError, match="unavailable"):
        run("windows", app="TextEdit")
    mac.act.assert_not_called()
    monkeypatch.setattr(mac_control, "access", lambda: {})
    with pytest.raises(ValueError, match="Accessibility"):
        run("apps")


@pytest.mark.unit
def test_only_visual_actions_with_new_frames_use_bounded_default_reserve(tmp_path, monkeypatch):
    from reflexio_agent.configuration import settings

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    config = settings({})
    from reflexio_agent.models import Requests

    requests = Requests(config, Mock(), Mock())
    requests.left = 4
    requests.reserve = config["request_reserve"]
    env = Environment(
        Mock(path=tmp_path),
        Mock(return_value={"id": "test"}),
        requests,
        Mock(),
        Mock(),
        workspace=tmp_path,
        capabilities=Capabilities(app_access=True),
    )
    computer = Mock()
    env.computer = computer

    def action(**result):
        computer.execute.return_value = result
        env.execute({"tool": "computer", "args": {}})

    action(frame="screenshot")
    action(delivered=True, observation_error="closed")
    assert requests.left == 4
    action(frame="changed", delivered=False)
    assert requests.left == 5
    for i in range(15):
        action(frame=str(i), delivered=True)
    assert requests.left == 16
    assert settings({"calls": 12})["request_reserve"] == 0
    monkeypatch.setenv("REFLEXIO_CALLS", "8")
    assert settings({})["request_reserve"] == 0


@pytest.mark.unit
def test_local_only_and_private_results(desktop, tmp_path):
    event = Mock(return_value={"id": "test"})
    env = Environment(
        Mock(path=tmp_path),
        event,
        Mock(config={"otlp_endpoint": ""}),
        Mock(),
        Mock(),
        workspace=tmp_path,
        capabilities=Capabilities(app_access=True),
    )
    windows = env.execute({"tool": "computer", "args": {"op": "windows", "app": "TextEdit"}})[
        "result"
    ]["windows"]
    action = {
        "tool": "computer",
        "args": {"op": "inspect", "app": "TextEdit", "window": next(iter(windows))},
    }
    assert "before" in str(env.execute(action))
    assert "before" not in str(event.call_args_list)
    env.execute(
        {"tool": "computer", "args": {"op": "screenshot", "snapshot": env.computer.snapshot}}
    )
    assert env.requests.image == b"image"
    env.capabilities = env.capabilities.delegated()
    assert "error" in env.execute(action)["result"]


@pytest.mark.unit
def test_mac_provider(monkeypatch):
    monkeypatch.setattr(mac_control, "sys", SimpleNamespace(platform="linux"))
    assert not mac_control.access()
    mac_control.sys.platform = "darwin"
    api = Mock()
    monkeypatch.setattr(mac_control, "importlib", SimpleNamespace(import_module=lambda name: api))
    assert mac_control.access()["capture"]
    mac = mac_control.Mac()
    app = Mock()
    app.bundleURL.return_value.path.return_value = "/System/Applications/TextEdit.app"
    app.processIdentifier.return_value = 10
    api.NSRunningApplication.runningApplicationsWithBundleIdentifier_.return_value = [app]
    safari = Mock()
    safari.bundleIdentifier.return_value = "com.apple.Safari"
    safari.processIdentifier.return_value = 11
    from pathlib import Path

    path = Path("/Applications/Safari.app").resolve()
    monkeypatch.setattr(mac_control, "discover_apps", lambda: {"Safari": path})
    monkeypatch.setattr(mac_control, "running_bundles", lambda: [(path, safari)])
    assert mac.running() == {"TextEdit": 10, "Safari": 11}
    safari.bundleIdentifier.return_value = "ai.reflexio.agent"
    assert mac.running() == {"TextEdit": 10}
    api.AXUIElementCopyAttributeValue.return_value = (0, ["editor"])
    assert mac.windows(10) == ["editor"]
    api.AXUIElementSetAttributeValue.return_value = 0
    api.AXUIElementCopyAttributeValue.return_value = (0, False)
    mac.request_web_controls(10)
    api.AXUIElementSetAttributeValue.assert_called_once_with(
        api.AXUIElementCreateApplication.return_value, "AXEnhancedUserInterface", True
    )
    api.AXUIElementCopyAttributeValue.return_value = (0, ["editor"])
    mac.act("field", "insert_text", "abc")
    mac.act("field", "set_value", "abc")
    with pytest.raises(ValueError, match="AX error"):
        mac.act("button", "press", None)
    api.AXValueGetValue.return_value = (True, (1, 2))
    assert mac.selection("field") == [1, 2]
    mac.get = Mock(
        side_effect=lambda w, key: {"Title": "Example", "Position": 1, "Size": 2}.get(key)
    )
    api.AXValueGetValue.return_value = (True, SimpleNamespace(x=1, y=2, width=3, height=4))
    api.CGWindowListCopyWindowInfo.return_value = []
    with pytest.raises(ValueError, match="unique"):
        mac.capture(10, "editor")
    api.CGWindowListCopyWindowInfo.return_value = [
        dict(
            kCGWindowNumber=77,
            kCGWindowIsOnscreen=True,
            kCGWindowName="Example",
            kCGWindowLayer=0,
            kCGWindowOwnerPID=10,
            kCGWindowBounds=dict(X=1, Y=2, Width=3, Height=4),
        )
    ]
    api.kCGWindowImageBoundsIgnoreFraming = 1
    api.kCGWindowImageNominalResolution = 2
    api.CGWindowListCreateImage.return_value = None
    with pytest.raises(ValueError, match="capture failed"):
        mac.capture(10, "editor")
    api.CGWindowListCreateImage.return_value = "image"
    bitmap = api.NSBitmapImageRep.alloc.return_value.initWithCGImage_.return_value
    bitmap.representationUsingType_properties_.return_value = b"png"
    assert mac.capture(10, "editor") == b"png"
    info = api.CGWindowListCopyWindowInfo.return_value[0]
    info["kCGWindowOwnerName"] = "Google Chrome"
    mac.get = Mock(
        side_effect=lambda w, key: {
            "Title": "Example - Google Chrome",
            "Position": 1,
            "Size": 2,
        }.get(key)
    )
    assert mac.capture(10, "editor") == b"png"
    info["kCGWindowName"] = "Another tab"
    with pytest.raises(ValueError, match="unique"):
        mac.capture(10, "editor")
    assert mac.thumbnail(b"image", 720) == b"png"
    api.CGImageSourceCreateThumbnailAtIndex.return_value = None
    with pytest.raises(ValueError, match="scale"):
        mac.thumbnail(b"image", 720)


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_computer_approval(chat_page, tmp_path):
    from playwright.sync_api import expect

    chat_page.add_init_script("""
      window.reflexioNotifications = {
        show: () => {}, onOpen: () => {},
        onMinimized: callback => { window.minimize = callback; }
      };
    """)
    chat_page.reload()
    message = chat_page.get_by_role("textbox", name="Message")
    message.fill("computer New agenda")
    message.press("Enter")
    expect(chat_page.get_by_text("Replace field contents", exact=True)).to_be_visible()
    expect(chat_page.get_by_text('"New agenda"', exact=True)).to_be_visible()
    expect(chat_page.get_by_role("button", name="Always allow this app")).to_have_count(0)
    chat_page.get_by_role("button", name="Decline", exact=True).click()
    expect(chat_page.get_by_text("Computer use request declined.")).to_be_visible()
    chat_page.get_by_role("button", name="Open settings").click()
    chat_page.get_by_role("button", name="Computer Use").click()
    preview = chat_page.get_by_role("switch", name="Show window previews")
    expect(preview).not_to_be_checked()
    preview.check()
    expect(preview).to_be_enabled()
    chat_page.get_by_role("button", name="Back to chat").click()
    message.fill("computer Update")
    message.press("Enter")
    with chat_page.expect_response("**/preview/*") as fetched:
        chat_page.get_by_role("button", name="Allow all Mac apps this session").click()
    assert fetched.value.headers["cache-control"] == "no-store"
    chat_page.locator("#previewOpen").click()
    expect(chat_page.locator("#previewViewer strong")).to_have_text("TextEdit")
    chat_page.evaluate("window.minimize(true)")
    expect(chat_page.locator("#previewViewer")).to_be_hidden()
    expect(chat_page.locator("#previewOpen")).to_be_hidden()
    chat_page.evaluate("window.minimize(false)")
    chat_page.locator("#previewOpen").click()
    (tmp_path / "next-approval").touch()
    expect(chat_page.locator("#previewViewer")).to_be_hidden()
    chat_page.get_by_role("button", name="Decline", exact=True).click()
    expect(chat_page.locator("#previewOpen")).to_be_hidden()
    assert (
        chat_page.request.get(fetched.value.url, headers=fetched.value.request.headers).status
        == 404
    )


@pytest.mark.unit
def test_companion_keeps_visual_target_when_large_tree_omits_editor(desktop):
    from reflexio_agent.tools.live_window import VoiceFocus

    _, _, attrs, _ = desktop
    children = [f"control{i}" for i in range(201)]
    attrs.update({key: {"Title": key, "Role": "AXButton"} for key in children})
    attrs["editor"].update(
        Frontmost=True, FocusedWindow="editor", FocusedUIElement="field", Children=children
    )
    computer = Computer(True, VoiceFocus("TextEdit", 10, "editor", "field", [0, 0]))
    approve = Mock(return_value=None)
    state = computer.execute({"op": "inspect"}, approve, Mock())
    assert state["truncated"] and state["focused"] is None and not state["elements"]
    assert state["window"] in computer.windows and "screenshot" in state["next"]
    assert len(str(state)) < 400
    result = computer.execute({"op": "inspect", "query": "control54"}, approve, Mock())
    assert {row["Title"] for row in result["elements"].values()} == {"control54"}


@pytest.mark.unit
def test_companion_edits_verified_selection_and_checks_focus_after_review(desktop):
    from reflexio_agent.tools.live_window import VoiceFocus

    _, mac, attrs, _ = desktop
    attrs["editor"].update(Frontmost=True, FocusedWindow="editor", FocusedUIElement="field")
    attrs["field"]["Value"] = "Hi 🦊 Thursday!"
    mac.selection.return_value = [6, 8]
    focus = VoiceFocus("TextEdit", 10, "editor", "field", [6, 8])
    computer = Computer(True, focus)
    approve = Mock(return_value=None)
    check = Mock()
    with pytest.raises(ValueError, match="No voice target"):
        Computer(True).execute({"op": "inspect"}, approve, check)
    state = computer.execute({"op": "inspect"}, approve, check)
    assert state["focused"] == 2 and state["app"] == "TextEdit"
    state = computer.execute({"op": "inspect", "app": "TextEdit"}, approve, check)
    assert computer.items[state["focused"]] == "field"
    args = dict(
        op="insert_text", snapshot=state["snapshot"], element=state["focused"], value="Friday"
    )
    with pytest.raises(InterruptedError, match="Focus changed"):
        computer.execute(
            args, approve, check, review=lambda *_: attrs["editor"].update(Frontmost=False)
        )
    mac.act.assert_not_called()
    attrs["editor"]["Frontmost"] = True
    state = computer.execute({"op": "inspect"}, approve, check)
    args.update(snapshot=state["snapshot"], element=state["focused"])
    mac.act.side_effect = lambda *_: attrs["field"].update(Value="Hi 🦊 Friday!")
    assert computer.execute(args, approve, check)["verification"] == "verified"
    mac.act.assert_called_once_with("field", "insert_text", "Friday")


def prepare_voice_review(mac, attrs):
    attrs["editor"].update(Frontmost=True, FocusedWindow="editor", FocusedUIElement="field")
    attrs["review"] = {"Frontmost": False}
    mac.ax.AXUIElementCreateApplication.side_effect = {10: "editor", 12: "review"}.__getitem__
    app = Mock()
    app.processIdentifier.return_value = 12
    mac.kit.NSRunningApplication.runningApplicationsWithBundleIdentifier_.return_value = [app]


@pytest.mark.unit
def test_voice_review_checks_the_field_while_reflexio_is_frontmost(desktop):
    from reflexio_agent.tools.live_window import VoiceFocus

    _, mac, attrs, _ = desktop
    prepare_voice_review(mac, attrs)
    computer = Computer(True, VoiceFocus("TextEdit", 10, "editor", "field", [0, 0]))
    approve = Mock(return_value=None)
    previous = computer.execute({"op": "inspect", "app": "TextEdit"}, approve, Mock())
    attrs["editor"]["Frontmost"] = False
    with pytest.raises(InterruptedError):
        computer.execute({"op": "inspect"}, approve, Mock(), review=lambda *_: True)
    assert not computer.snapshot and not computer.rows
    args = dict(op="set_value", snapshot=previous["snapshot"], element=2, value="after")
    with pytest.raises(ValueError, match="changed"):
        computer.execute(args, approve, Mock())
    attrs["review"]["Frontmost"] = True
    with pytest.raises(InterruptedError):
        computer.execute({"op": "inspect"}, approve, Mock())
    state = computer.execute({"op": "inspect"}, approve, Mock(), review=lambda *_: True)
    args.update(snapshot=state["snapshot"], element=state["focused"])
    mac.act.side_effect = lambda *_: attrs["field"].update(Value="after")
    assert (
        computer.execute(args, approve, Mock(), review=lambda *_: True)["verification"]
        == "verified"
    )
    mac.act.assert_called_once_with("field", "set_value", "after")


@pytest.mark.unit
@pytest.mark.parametrize("moved", [False, True])
def test_voice_review_can_press_a_control_only_in_the_original_context(desktop, moved):
    from reflexio_agent.tools.live_window import VoiceFocus

    _, mac, attrs, _ = desktop
    prepare_voice_review(mac, attrs)
    attrs["editor"]["Children"].append("box")
    attrs["box"] = dict(Parent="editor", Window="editor", Role="AXCheckBox", Title="Include agenda")
    computer = Computer(True, VoiceFocus("TextEdit", 10, "editor", "field", [0, 0]))
    approve = Mock(return_value=None)
    state = computer.execute({"op": "inspect"}, approve, Mock())
    box = next(i for i, item in computer.items.items() if item == "box")
    args = dict(op="press", snapshot=state["snapshot"], element=box)

    def review(*_):
        attrs["editor"]["Frontmost"] = False
        attrs["review"]["Frontmost"] = True
        if moved:
            attrs["editor"]["FocusedUIElement"] = "box"
        return True

    if moved:
        with pytest.raises(InterruptedError, match="Focus changed"):
            computer.execute(args, approve, Mock(), review=review)
        mac.act.assert_not_called()
    else:
        assert computer.execute(args, approve, Mock(), review=review)["delivered"]
        mac.act.assert_called_once_with("box", "press", None)


@pytest.mark.unit
def test_voice_target_survives_screenshot_and_pixel_retry(pad, monkeypatch):
    from reflexio_agent.tools import visual
    from reflexio_agent.tools.live_window import VoiceFocus

    _, _, mac, _, _ = pad
    computer = Computer(True, VoiceFocus("TextEdit", 10, "editor", "field", [0, 0]))

    def run(op, **kwargs):
        return computer.execute({"op": op, **kwargs}, Mock(return_value=None), Mock())

    window = run("inspect")["window"]
    frame = run("screenshot", window=window)["frame"]
    mac.pixels.return_value = b"changed"
    monkeypatch.setattr(visual.time, "monotonic", Mock(side_effect=[1, 1.1, 4]))
    result = run("click", frame=frame, x=3, y=7)
    assert not result["delivered"]
    mac.selection.return_value = [1, 0]
    with pytest.raises(InterruptedError, match="Focus changed"):
        run("click", frame=result["frame"], x=3, y=7)
    mac.quartz.CGEventPost.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize("selection", [[0, 3], [1, 0], [-1, 0]])
def test_invalid_selection_cannot_split_an_emoji(desktop, selection):
    run, mac, attrs, _ = desktop
    attrs["field"]["Value"] = "🦊"
    mac.selection.return_value = selection
    run("inspect", app="TextEdit")
    with pytest.raises(ValueError, match="changed"):
        run("insert_text", element=2, value="no")
    mac.act.assert_not_called()


@pytest.mark.unit
def test_changed_window_selection_and_clipped_field(desktop):
    run, mac, attrs, approve = desktop
    (window,) = run("windows", app="TextEdit")["windows"]
    attrs["editor"]["Title"] = "Other"
    with pytest.raises(ValueError, match="changed"):
        run("inspect", app="TextEdit", window=window)
    assert approve.call_args.args[1]["window"] == "Example"
    attrs["editor"]["Title"] = "Example"
    run("inspect", app="TextEdit", window=window)
    mac.selection.return_value = [2, 1]
    with pytest.raises(ValueError, match="changed"):
        run("insert_text", element=2, value="replace")
    attrs["field"]["Value"] = "a" * 5000
    assert run("inspect", app="TextEdit", window=window, query="parent")["elements"] == {}
    with pytest.raises(ValueError, match="truncated"):
        run("set_value", element=4, value="overwrite")
    mac.act.assert_not_called()


@pytest.mark.unit
def test_guard_after_approval_and_cyclic_tree(desktop):
    run, mac, attrs, approve = desktop
    attrs["editor"]["Children"].append("editor")
    (window,) = run("windows", app="TextEdit")["windows"]
    assert len(run("inspect", app="TextEdit", window=window)["elements"]) == 2
    guard = Mock(side_effect=[None, ValueError("blocked")])
    approve.return_value = guard
    with pytest.raises(ValueError, match="blocked"):
        run("set_value", element=2, value="update")
    mac.act.assert_not_called()


@pytest.mark.unit
def test_wait_cannot_follow_a_document_switch(desktop, monkeypatch):
    run, mac, attrs, approve = desktop
    (window,) = run("windows", app="TextEdit")["windows"]
    attrs["field"].pop("Value")
    run("inspect", app="TextEdit", window=window)
    with pytest.raises(ValueError, match="unreadable"):
        run("set_value", element=2, value="text")

    def switch(seconds):
        attrs["editor"]["Title"] = "Another document"
        attrs["field"]["Value"] = "secret"

    monkeypatch.setattr("reflexio_agent.tools.computer.time.sleep", switch)
    with pytest.raises(ValueError, match="changed"):
        run("wait", query="secret")


@pytest.mark.unit
def test_timeout_preserves_elements_and_delivery_survives_window_close(desktop, monkeypatch):
    run, mac, attrs, approve = desktop
    (window,) = run("windows", app="TextEdit")["windows"]
    run("inspect", app="TextEdit", window=window)
    clock = Mock()
    clock.monotonic.return_value = 1

    def timeout(_):
        clock.monotonic.return_value = 6

    clock.sleep.side_effect = timeout
    monkeypatch.setattr("reflexio_agent.tools.computer.time", clock)
    assert not run("wait", query="missing")["matched"]

    def close(*args):
        mac.windows.return_value = []

    mac.act.side_effect = close
    result = run("set_value", element=2, value="new")
    assert result["delivered"] and "observation_error" in result
    mac.act.assert_called_once()


@pytest.mark.unit
def test_button_identity_and_timeout_mid_poll(desktop, monkeypatch):
    run, mac, attrs, approve = desktop
    attrs["field"] = {"Role": "AXButton", "Parent": "editor", "Window": "editor"}
    (window,) = run("windows", app="TextEdit")["windows"]
    run("inspect", app="TextEdit", window=window)
    with pytest.raises(ValueError, match="unlabeled"):
        run("press", element=2)
    attrs["field"]["Subrole"] = "AXCloseButton"
    run("inspect", app="TextEdit", window=window)
    clock = Mock()
    clock.monotonic.return_value = 0
    monkeypatch.setattr("reflexio_agent.tools.computer.time", clock)

    def expire(item, key):
        if key == "Children":
            clock.monotonic.return_value = 6
        return attrs[item].get(key)

    mac.get.side_effect = expire
    assert not run("wait", query="pending")["matched"]
    assert approve.call_args.args[1]["query"] == "pending"
    run("press", element=4)
    assert approve.call_args.args[1]["control"]["Subrole"] == "AXCloseButton"


@pytest.mark.unit
def test_same_control_under_different_parents(desktop):
    run, mac, attrs, approve = desktop
    attrs["editor"]["Children"] = ["a", "b"]
    for group in ["a", "b"]:
        attrs[group] = {"Role": "AXGroup", "Children": [group + "button"]}
        attrs[group + "button"] = {
            "Role": "AXButton",
            "Title": "Delete",
            "Parent": group,
            "Window": "editor",
        }
    (window,) = run("windows", app="TextEdit")["windows"]
    run("inspect", app="TextEdit", window=window)
    with pytest.raises(ValueError, match="Ambiguous"):
        run("press", element=3)
    attrs["abutton"]["Title"] = "Delete\nMonday"
    attrs["bbutton"]["Description"] = "Monday"
    run("inspect", app="TextEdit", window=window)
    with pytest.raises(ValueError, match="Ambiguous"):
        run("press", element=8)
    attrs["a"]["Title"] = "Monday"
    run("inspect", app="TextEdit", window=window)

    def repurpose(*args):
        attrs["a"]["Title"] = "Tuesday"

    approve.side_effect = repurpose
    with pytest.raises(ValueError, match="changed"):
        run("press", element=13)
    assert approve.call_args.args[1]["container"] == "Monday"
    mac.act.assert_not_called()


@pytest.mark.unit
def test_only_prompt_for_required_access(desktop, monkeypatch):
    run, mac, _, approve = desktop
    access = {"accessibility": False, "capture": False}
    monkeypatch.setattr(mac_control, "access", lambda: access)
    with pytest.raises(ValueError, match="Accessibility") as exc:
        run("windows", app="TextEdit")
    assert "Screen Recording" not in str(exc.value)
    assert approve.call_args.args[1]["permission"] == "accessibility"
    mac.running.assert_not_called()

    def grant(action, details, pump):
        access[details["permission"]] = True

    approve.side_effect = grant
    (window,) = run("windows", app="TextEdit")["windows"]
    approve.side_effect = None
    run("inspect", app="TextEdit", window=window)
    assert "permission" not in approve.call_args.args[1]
    with pytest.raises(ValueError, match="Screen Recording"):
        run("screenshot")
    assert approve.call_args.args[1]["permission"] == "capture"
    mac.capture.assert_not_called()
    approve.side_effect = grant
    assert run("screenshot")["captured"] == "Example"


@pytest.mark.browser
@pytest.mark.integration
@pytest.mark.parametrize("launch_link", ["computer_privacy"], indirect=True)
def test_chat_permission_guidance(chat_page, tmp_path):
    from playwright.sync_api import expect

    message = chat_page.get_by_role("textbox", name="Message")
    message.fill("accessibility")
    message.press("Enter")
    expect(
        chat_page.get_by_text("enable Accessibility in System Settings", exact=False)
    ).to_be_visible()
    expect(chat_page.get_by_text("Reflexio uses the macOS access of Terminal.")).to_be_visible()
    chat_page.get_by_role("button", name="Allow all Mac apps this session").click()
    expect(chat_page.get_by_text("Waiting for Accessibility on the Mac…")).to_be_visible()
    assert chat_page.evaluate(
        "async () => (await (await api('/sidebar')).json()).some(s => s.activity === 'attention')"
    )
    (tmp_path / "granted").touch()
    expect(chat_page.get_by_text("Waiting for Screen Recording on the Mac…")).to_be_visible()
    (tmp_path / "screen").touch()
    expect(chat_page.get_by_text("Opened accessibility,capture", exact=True)).to_be_visible()
    (tmp_path / "screen").unlink()
    message.fill("capture")
    message.press("Enter")
    expect(chat_page.get_by_text("Could not open Screen Recording.", exact=False)).to_be_visible()
    expect(chat_page.get_by_role("button", name="Allow all Mac apps this session")).to_have_count(0)


@pytest.mark.unit
def test_live_companion_rechecks_after_approval(desktop):
    _, mac, _, approve = desktop
    computer = Computer()
    turn = Mock()
    turn.share.app, turn.share.pid, turn.share.window = "TextEdit", 10, "editor"
    computer.live = turn

    def run(op, **args):
        return computer.execute(dict(op=op, snapshot=computer.snapshot, **args), approve, Mock())

    with pytest.raises(ValueError, match="selected window"):
        run("windows", app="Notes")
    approve.assert_not_called()
    mac.windows.return_value.append("other")
    assert run("apps") == {"apps": ["TextEdit"]}
    (key,) = run("windows", app="TextEdit")["windows"]
    run("inspect", app="TextEdit", window=key)
    approve.side_effect = lambda *_: setattr(turn.verify, "side_effect", InterruptedError())
    with pytest.raises(InterruptedError):
        run("set_value", element=2, value="after")
    mac.act.assert_not_called()
    mac.windows.return_value.remove("editor")
    with pytest.raises(InterruptedError):
        run("windows", app="TextEdit")


@pytest.mark.browser
@pytest.mark.integration
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_mac_access_scopes_and_revocation(chat_page, tmp_path):
    from playwright.sync_api import expect

    from reflexio_agent.configuration.permissions import PermissionRules

    def button(label):
        return chat_page.get_by_role("button", name=label, exact=True)

    def ask(text):
        message = chat_page.get_by_role("textbox", name="Message")
        message.fill(text)
        message.press("Enter")

    def settings():
        button("Open settings").click()
        button("Computer Use").click()
        expect(toggle).to_be_enabled()

    session = button("Allow all Mac apps this session")
    every = button("Allow all Mac apps for all sessions")
    toggle = chat_page.get_by_role("switch", name="Allow all Mac apps for all sessions")
    clear = button("Clear session approvals")
    ask("app Safari")
    expect(chat_page.locator('[data-kind="browser_request"] button')).to_have_text(
        ["Allow all Mac apps this session", "Allow all Mac apps for all sessions", "Decline"]
    )
    session.click()
    expect(chat_page.locator("article").get_by_text("Approved Safari", exact=True)).to_be_visible()
    ask("app Calculator")
    expect(
        chat_page.locator("article").get_by_text("Approved Calculator", exact=True)
    ).to_be_visible()
    settings()
    expect(toggle).not_to_be_checked()
    expect(clear).to_be_visible()
    button("Settings · Back to chat").click()
    button("New chat").click()
    ask("app Safari")
    every.click()
    expect(chat_page.locator("article").get_by_text("Approved Safari", exact=True)).to_be_visible()
    button("New chat").click()
    ask("app Calculator")
    expect(
        chat_page.locator("article").get_by_text("Approved Calculator", exact=True)
    ).to_be_visible()

    PermissionRules(tmp_path).set("apps", "Notes", "block")
    ask("app Safari")
    expect(
        chat_page.locator("article").get_by_text("Notes is blocked in Computer Use settings.")
    ).to_be_visible()
    settings()
    expect(toggle).to_be_checked()
    expect(clear).to_be_hidden()
    chat_page.route(
        "**/access-rules",
        lambda route: route.fulfill(status=503, json={"error": "Host unavailable."}),
        times=1,
    )
    toggle.click()
    expect(chat_page.locator("#macAccessStatus")).to_have_text("Host unavailable.")
    expect(toggle).to_be_checked()
    toggle.uncheck()
    expect(toggle).to_be_enabled()
    button("Settings · Back to chat").click()
    ask("computer Next task")
    session.click()
    expect(chat_page.locator("article").get_by_text("Approved {", exact=False)).to_be_visible()
    settings()
    clear.click()
    expect(clear).to_be_hidden()
    button("Settings · Back to chat").click()
    ask("computer Next task")
    button("Decline").click()
    expect(
        chat_page.locator("article").get_by_text("Computer use request declined.")
    ).to_be_visible()


@pytest.mark.unit
def test_only_system_finder_can_use_fndr_package(monkeypatch, tmp_path):
    import plistlib
    from io import BytesIO
    from pathlib import Path

    from reflexio_agent.configuration.permissions import bundle_id

    info = {"CFBundlePackageType": "FNDR", "CFBundleIdentifier": "com.apple.finder"}
    monkeypatch.setattr(Path, "open", lambda *args: BytesIO(plistlib.dumps(info)))
    finder = Path("/System/Library/CoreServices/Finder.app")
    assert bundle_id(finder) == "com.apple.finder"
    assert bundle_id(tmp_path / "Finder.app") is None
    info["CFBundleIdentifier"] = "test.other"
    assert bundle_id(finder) is None


@pytest.mark.unit
def test_discovered_mac_app(desktop, monkeypatch, tmp_path):
    import plistlib

    from reflexio_agent.configuration import permissions
    from reflexio_agent.tools import desktop_apps

    run, mac, _, _ = desktop
    path = tmp_path / "Example.app" / "Contents"
    path.mkdir(parents=True)
    (path / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleIdentifier": "test.Example", "CFBundlePackageType": "APPL"})
    )
    monkeypatch.setattr(permissions, "APP_ROOTS", (tmp_path,), raising=False)
    monkeypatch.setattr(desktop_apps, "sys", SimpleNamespace(platform="darwin"))
    assert "Example" in permissions.installed_apps()
    mac.running.return_value = {"Example": 10}
    assert run("windows", app="Example")["windows"]
    command = Mock(return_value={"returncode": 0})
    monkeypatch.setattr(desktop_apps, "command", command)
    desktop_apps.open_app("Example", Mock(), Mock())
    assert command.call_args.args[0][-1] == str(path.parent)
    rules = permissions.PermissionRules(tmp_path)
    rules.set("apps", "Example", "block")
    assert rules.read()["apps"] == {"Example": "block"}
    with pytest.raises(ValueError):
        rules.set("apps", "Example", "allow")

    def swap(*args):
        (path / "Info.plist").unlink()

    with pytest.raises(ValueError, match="changed"):
        desktop_apps.open_app("Example", swap, Mock())
    command.assert_called_once()
    (tmp_path / "Other/Example.app").mkdir(parents=True)
    (tmp_path / "Alias.app").symlink_to(path.parent)
    assert "Example" not in permissions.installed_apps()
    assert "Alias" not in permissions.installed_apps()


@pytest.mark.unit
def test_running_app_outside_applications(monkeypatch, tmp_path):
    from reflexio_agent.configuration import permissions
    from reflexio_agent.tools import desktop_apps

    kit = Mock()
    external, background = Mock(), Mock()
    external.activationPolicy.return_value = 0
    external.bundleURL.return_value.path.return_value = str(tmp_path / "External.app")
    background.activationPolicy.return_value = 1
    background.processIdentifier.return_value = 1
    background.isTerminated.return_value = external.isTerminated.return_value = False
    kit.NSWorkspace.sharedWorkspace.return_value.runningApplications.return_value = [background]
    kit.CGWindowListCopyWindowInfo.return_value = [
        {"kCGWindowOwnerPID": 2, "kCGWindowLayer": 0},
        {"kCGWindowOwnerPID": 3, "kCGWindowLayer": 0},
        {"kCGWindowOwnerPID": 4, "kCGWindowLayer": 1},
    ]
    kit.NSRunningApplication.runningApplicationWithProcessIdentifier_.side_effect = {
        1: background,
        2: external,
        3: None,
    }.__getitem__
    monkeypatch.setattr(permissions, "importlib", SimpleNamespace(import_module=lambda _: kit))
    monkeypatch.setattr(permissions, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(desktop_apps, "sys", permissions.sys)
    root = tmp_path / "Applications"
    (root / ".hidden" / "Private.app").mkdir(parents=True)
    (root / "Example.app" / "Contents").mkdir(parents=True)
    monkeypatch.setattr(permissions, "APP_ROOTS", (root,))
    assert set(permissions.discover_apps()) == {"Example", "External"}
    with pytest.raises(ValueError, match="installed"):
        desktop_apps.open_app("Example", pytest.fail, pytest.fail)
    with pytest.raises(ValueError, match="supported"):
        desktop_apps.open_app("../../External", pytest.fail, pytest.fail)
    (root / "External.app").mkdir()
    assert "External" not in permissions.discover_apps()


@pytest.mark.unit
@pytest.mark.parametrize(
    "case",
    [
        "success",
        "delayed",
        "unchanged",
        "source_only",
        "stale",
        "unrelated",
        "pending",
        "large",
        "unreadable",
        "covered",
        "takeover",
        "shift",
        "invalid",
        "extra",
        "key",
        "short",
        "unshared",
    ],
)
def test_shared_batch(pad, case, monkeypatch):
    import numpy as np

    from reflexio_agent.tools import visual

    _, _, mac, attrs, approve = pad
    computer = Computer()
    turn = Mock()
    turn.share.app, turn.share.pid, turn.share.window = "TextEdit", 10, "editor"
    turn.revision = "seen"
    computer.live = None if case == "unshared" else turn

    def run(op, **args):
        return computer.execute(dict(op=op, **args), approve, Mock())

    (window,) = run("windows", app="TextEdit")["windows"]
    frame = run("screenshot", window=window)["frame"]
    actions = [dict(op="drag", x=40, y=50, to_x=80, to_y=150), dict(op="click", x=200, y=150)]
    if case == "invalid":
        actions[1]["x"] = -1
    if case == "extra":
        actions[1]["hold_ms"] = 1
    if case == "key":
        actions[1]["op"] = "key"
    if case == "short":
        actions.pop()
    q = mac.quartz
    samples_after_input = 0

    def sample():
        nonlocal samples_after_input
        if case == "stale":
            return b"stale", "stale"
        if not q.CGEventPost.called:
            return b"first", "seen"
        samples_after_input += 1
        if case == "unchanged" or (case == "delayed" and samples_after_input <= 2):
            return b"first", "seen"
        if case == "takeover":
            raise InterruptedError("user")
        if case == "covered":
            mac.ax.AXUIElementCopyElementAtPosition.return_value = (0, None)
        return (
            b"second",
            "shift" if case == "shift" and turn.share.sample.call_count > 3 else "after",
        )

    turn.share.sample.side_effect = sample
    a = np.zeros((600, 800), dtype=np.uint32)
    b = a.copy()
    b[139:154, 50:112] = 1
    if case == "source_only":
        b = a.copy()
        b[50, 40] = 1
    if case == "unrelated":
        b[420, 20] = 1
    if case == "pending":
        b[149, 180] = 1
    if case == "large":
        b[:, :] = 1
    monkeypatch.setattr(visual, "pixel_arrays", lambda *_: None if case == "unreadable" else [a, b])

    def batch():
        return run("batch", frame=frame, actions=actions)

    if case in ("invalid", "extra", "key", "short", "unshared"):
        with pytest.raises(ValueError):
            batch()
        q.CGEventPost.assert_not_called()
    elif case == "takeover":
        with pytest.raises(InterruptedError, match="after 1"):
            batch()
        assert q.CGEventPost.call_count == 12
    elif case == "stale":
        assert not batch()["delivered"]
        q.CGEventPost.assert_not_called()
    else:
        result = batch()
        assert result["delivered"] and result["frame"] != frame
        success = case in ("success", "delayed")
        assert result["completed"] == (2 if success else 1)
        assert q.CGEventPost.call_count == (14 if success else 12)
        if case == "delayed":
            assert samples_after_input >= 3
    with pytest.raises(ValueError):
        batch()


@pytest.mark.unit
def test_watch_only_for_current_shared_window(pad):
    _, _, mac, _, approve = pad
    computer = Computer()
    check = Mock()

    def run(op, **args):
        return computer.execute(dict(op=op, **args), approve, check)

    with pytest.raises(ValueError):
        run("watch", watch_ms=1000)
    turn = Mock()
    turn.share.app, turn.share.pid, turn.share.window = "TextEdit", 10, "editor"
    computer.live = turn
    for invalid in [1, 5001, True, 300.0]:
        with pytest.raises(ValueError):
            run("watch", watch_ms=invalid)
    (window,) = run("windows", app="TextEdit")["windows"]
    frame = run("screenshot", window=window)["frame"]
    assert run("watch", watch_ms=1000) == {"watched_ms": 1000}
    turn.watch.assert_called_once_with(1000, check)
    with pytest.raises(ValueError):
        run("click", frame=frame, x=10, y=10)
    mac.quartz.CGEventPost.assert_not_called()
    frame = run("screenshot", window=window)["frame"]
    assert run("click", frame=frame, x=10, y=10, watch_ms=500)["watched_ms"] == 500
    assert turn.watch.call_args.args[0] == 500 and mac.quartz.CGEventPost.call_count == 2


@pytest.mark.unit
@pytest.mark.parametrize("case", ["background", "covered", "no_bar", "offset", "foreground"])
def test_mouse_focus_requires_exposed_shared_window(pad, case):
    _, _, mac, attrs, approve = pad
    computer = Computer()
    turn = Mock()
    turn.share.app, turn.share.pid, turn.share.window, turn.share.title = (
        "TextEdit",
        10,
        "editor",
        "Example",
    )
    computer.live = turn
    attrs["editor"].update(
        Frontmost=case == "foreground",
        Subrole="AXStandardWindow",
        CloseButton=None if case == "no_bar" else "close",
    )
    mac.frame.return_value = SimpleNamespace(
        origin=SimpleNamespace(y=90 if case == "offset" else 18), size=SimpleNamespace(height=16)
    )
    if case != "covered":
        mac.ax.AXUIElementCopyElementAtPosition.return_value = (0, "editor")

    def request():
        return computer.execute({"op": "screenshot", "focus": "mouse"}, approve, Mock())

    if case in ("covered", "no_bar", "offset"):
        with pytest.raises(ValueError, match="forward"):
            request()
        mac.quartz.CGEventPost.assert_not_called()
    else:
        assert request()["frame"]
        if case == "background":
            assert mac.quartz.CGEventPost.call_count == 2
            assert mac.quartz.CGEventCreateMouseEvent.call_args.args[2] == (420, 26)
            turn.unchanged.assert_called_once()
        else:
            mac.quartz.CGEventPost.assert_not_called()


@pytest.mark.unit
def test_companion_distinguishes_a_focused_document_from_a_general_question():
    from reflexio_agent.context.prompt import build_system_prompt
    from reflexio_agent.context.working import WorkingContext

    target = Mock(app="Private app", document=b"Private document")
    caps = Capabilities(companion=Mock(), voice_focus=target)
    prompt = build_system_prompt([], caps)
    assert 'start with {"tool":"computer","args":{"op":"inspect"}}' in prompt
    assert "unrelated questions" in prompt
    context = WorkingContext(caps, None).describe(Mock())
    assert "Current document" in context
    assert "Private" not in prompt + context
    for unavailable in (
        Capabilities(companion=Mock()),
        Capabilities(companion=Mock(), locked_voice=True, voice_focus=target),
    ):
        assert "ask which app" in build_system_prompt([], unavailable)
        assert WorkingContext(unavailable, None).describe(Mock()) == ""


@pytest.mark.unit
def test_companion_only_exposes_native_control(tmp_path):
    from reflexio_agent.context.prompt import build_system_prompt

    caps = Capabilities(companion=Mock(), app_access=True, spoken_reply=True)
    assert "Reflexio Companion" in build_system_prompt([], caps)
    assert "sound-alike" in build_system_prompt([], caps)
    session = SimpleNamespace(path=tmp_path, id="test")
    env = Environment(
        session, Mock(), Mock(), Mock(), Mock(), capabilities=caps, workspace=tmp_path
    )
    assert "guide" in env.dispatch("computer", {"op": "help"}, "")
    for tool in ("shell", "browser", "gmail", "delegate", "run_tool"):
        with pytest.raises(ValueError, match="Companion"):
            env.dispatch(tool, {}, "")


@pytest.mark.unit
def test_companion_uses_only_current_window_and_one_frame(pad, monkeypatch):
    from reflexio_agent.tools import computer as tool

    _, _, mac, _, approve = pad
    rules = Mock()
    computer = Computer(rules)
    turn = Mock()
    turn.tracking.return_value = nullcontext()
    turn.views.return_value = [(410, b"receipt"), (0, b"current")]
    create = Mock(return_value=turn)
    monkeypatch.setattr(tool, "LiveTurn", create)
    check = Mock()

    def run(op, **args):
        return computer.execute(dict(op=op, **args), approve, check)

    with pytest.raises(ValueError):
        run("watch", watch_ms=900)
    (window,) = run("windows", app="TextEdit")["windows"]
    frame = run("screenshot", window=window, focus="mouse")["frame"]
    result = run("click", frame=frame, x=40, y=50, watch_ms=900)
    assert result["watched_ms"] == 900
    share = create.call_args.args[0]
    assert (share.rules, share.window, share.pid) == (rules, "editor", 10)
    turn.watch.assert_called_once_with(900, approve.return_value)
    assert computer.live is None and computer.recent == [(410, b"receipt")]
    with pytest.raises(ValueError):
        run("click", frame=frame, x=40, y=50, watch_ms=900)
    assert not computer.recent
    create.assert_called_once()
    frame = run("screenshot", window=window)["frame"]
    turn.share.sample.return_value = b"changed", "different"
    mac.quartz.CGEventPost.reset_mock()
    actions = [dict(op="click", x=40, y=50), dict(op="click", x=60, y=80)]
    assert not run("batch", frame=frame, actions=actions)["delivered"]
    mac.quartz.CGEventPost.assert_not_called()


@pytest.fixture
def web_desktop(desktop, monkeypatch):
    from reflexio_agent.tools import computer

    monkeypatch.setattr(computer, "discover_apps", lambda: {"Safari": "installed"})
    run, mac, attrs, approve = desktop
    mac.running.return_value = {"Safari": 10}
    mac.actions.return_value = ["AXPress"]
    url = "https://shop.example/product"
    attrs["editor"].update(Document=url, Children=["toolbar", "page"])
    attrs.update(
        toolbar=dict(Role="AXToolbar", Children=["secret"]),
        page=dict(Role="AXWebArea", URL=url, Window="editor", Children=["add", "frame"]),
        add=dict(Role="AXButton", Title="Add one", Parent="page", Window="editor"),
        frame=dict(Role="AXWebArea", URL="https://other.example", Children=["other"]),
        other=dict(Role="AXStaticText", Value="private"),
    )
    return run, mac, attrs, approve


@pytest.mark.unit
@pytest.mark.parametrize("change", ["unchanged", "saved_grant", "tab", "selection"])
def test_voice_website_approval_with_reflexio_in_front(web_desktop, change):
    from reflexio_agent.tools.live_window import VoiceFocus

    _, mac, attrs, _ = web_desktop
    prepare_voice_review(mac, attrs)
    attrs["page"]["Children"] = ["field"]
    attrs["field"]["Parent"] = "page"
    page = mac_control.WebDocument(mac, "editor")
    computer = Computer(True, VoiceFocus("Safari", 10, "editor", "field", [0, 0], page))

    def approve(action, target, _):
        if action == "website":
            assert target == page.site
            attrs["editor"]["Frontmost"] = False
            attrs["review"]["Frontmost"] = True
            return lambda: change != "saved_grant"

    def run(**args):
        return computer.execute(args, approve, Mock(), review=lambda *_: None)

    if change == "saved_grant":
        with pytest.raises(InterruptedError, match="Focus changed"):
            run(op="inspect")
        return
    state = run(op="inspect")
    args = dict(op="insert_text", snapshot=state["snapshot"], element=state["focused"], value="Hi")
    if change == "unchanged":
        assert run(**args)["delivered"]
        mac.act.assert_called_once_with("field", "insert_text", "Hi")
        return
    if change == "tab":
        attrs["copy"] = attrs["page"].copy()
        attrs["editor"]["Children"] = ["copy"]
    else:
        mac.selection.return_value = [0, 1]
    with pytest.raises((ValueError, InterruptedError), match="changed"):
        run(**args)
    mac.act.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize("initial", ["", "replace me"])
def test_browser_whole_selection_writes_once_and_waits_for_readback(
    web_desktop, monkeypatch, initial
):
    run, mac, attrs, _ = web_desktop
    attrs["page"]["Children"] = ["field"]
    attrs["field"].update(Parent="page", Value=initial)
    mac.selection.return_value = [0, len(initial)]
    index = max(run("inspect", app="Safari")["elements"])
    clock = SimpleNamespace(
        monotonic=time.monotonic, sleep=lambda _: attrs["field"].update(Value="Hi")
    )
    monkeypatch.setattr("reflexio_agent.tools.computer.time", clock)
    result = run("insert_text", element=index, value="Hi")
    mac.act.assert_called_once_with("field", "set_value", "Hi")
    assert result["verification"] == "verified"


@pytest.mark.unit
def test_browser_inspection_in_chat_and_companion(web_desktop):
    run, mac, attrs, approve = web_desktop
    result = run("inspect", app="Safari")
    assert result["site"] == "https://shop.example"
    approve.assert_called_with("website", result["site"], None)
    assert [r["Role"] for r in result["elements"].values()] == ["AXWebArea", "AXButton"]
    index = max(result["elements"])
    assert run("press", element=index)["delivered"]
    mac.act.assert_called_once_with("add", "press", None)
    mac.windows.return_value = ["editor", "editor"]
    choices = run("inspect", app="Safari")
    assert len(choices["windows"]) == 2
    assert "elements" not in choices
    window = next(iter(choices["windows"]))
    with pytest.raises(ValueError, match="dragging"):
        run("screenshot", window=window, drop_target=True)


@pytest.mark.unit
@pytest.mark.parametrize(
    "change", ["document", "page", "window", "same_url", "revocation", "no_guard", "unsupported"]
)
def test_native_browser_rechecks_before_input(web_desktop, change):
    run, mac, attrs, approve = web_desktop
    index = max(run("inspect", app="Safari")["elements"])

    def during_review(action, *args):
        if action != "website":
            return Mock()
        if change == "no_guard":
            return None
        if change == "document":
            attrs["editor"]["Document"] += "?other"
        if change == "page":
            attrs["page"]["URL"] += "?other"
        if change == "window":
            attrs["page"]["Window"] = "replacement"
        if change == "same_url":
            attrs["another"] = attrs["page"].copy()
            attrs["editor"]["Children"] = ["another"]
        if change == "unsupported":
            mac.actions.return_value = ["AXShowMenu"]
        return Mock(side_effect=ValueError("revoked") if change == "revocation" else None)

    approve.side_effect = during_review
    with pytest.raises(ValueError, match="changed|revoked|approval|No input"):
        run("press", element=index)
    mac.act.assert_not_called()


@pytest.mark.unit
def test_same_url_tab_switch_during_screenshot_review(web_desktop):
    _, mac, attrs, approve = web_desktop
    computer = Computer()
    windows = computer.execute({"op": "windows", "app": "Safari"}, approve, Mock())
    window = next(iter(windows["windows"]))

    def switch_tab(*_):
        attrs["another"] = attrs["page"].copy()
        attrs["editor"]["Children"] = ["another"]

    with pytest.raises(ValueError, match="Browser page changed"):
        computer.execute({"op": "screenshot", "window": window}, approve, Mock(), review=switch_tab)
    mac.capture.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize("change", ["missing", "different", "no_area"])
def test_no_browser_inspection_without_verified_document(web_desktop, change):
    run, mac, attrs, approve = web_desktop
    if change == "missing":
        del attrs["editor"]["Document"]
    elif change == "different":
        attrs["page"]["URL"] = "https://other.example"
    else:
        attrs["editor"]["Children"] = []
    with pytest.raises(ValueError, match="HTTP|verify"):
        run("inspect", app="Safari")
    mac.capture.assert_not_called()


@pytest.fixture
def browser_launch(monkeypatch, tmp_path):
    from reflexio_agent.tools import desktop_apps

    browser = tmp_path / "Google Chrome.app"
    monkeypatch.setattr(desktop_apps, "sys", SimpleNamespace(platform="darwin"))
    apps = {"Google Chrome": browser}
    monkeypatch.setattr(desktop_apps, "discover_apps", lambda: apps)
    monkeypatch.setattr(mac_control, "discover_apps", lambda: apps)
    monkeypatch.setattr(desktop_apps, "bundle_id", lambda _: "com.google.Chrome")
    kit = Mock()
    handler = kit.NSWorkspace.sharedWorkspace.return_value.URLForApplicationToOpenURL_.return_value
    handler.path.return_value = str(browser)
    monkeypatch.setattr(mac_control, "importlib", SimpleNamespace(import_module=lambda _: kit))
    launch = Mock(return_value={"returncode": 0})
    monkeypatch.setattr(desktop_apps, "command", launch)
    mac = Mock()
    monkeypatch.setattr(mac_control, "Mac", lambda: mac)
    grants = {"computer": Mock(), "website": Mock()}
    prompt = Mock(side_effect=lambda action, *_: grants[action])
    env = Environment(
        SimpleNamespace(path=tmp_path, id="test"),
        Mock(),
        Mock(),
        SimpleNamespace(prompt=prompt),
        Mock(),
        capabilities=Capabilities(companion=Mock(), app_access=True),
        workspace=tmp_path,
    )
    return env, browser, grants, launch, mac, handler


@pytest.mark.unit
def test_companion_launch_url_resolves_default_and_verifies(browser_launch, monkeypatch):
    from reflexio_agent.tools import desktop_apps

    env, browser, grants, launch, mac, handler = browser_launch
    url = "https://www.example.com/path?q=A%20B"
    mac.shows_url.side_effect = [ValueError("Transient"), False, True]
    env.review_action = Mock()
    assert env.dispatch("open_app", {"url": url}, "") == {
        "opened": "Google Chrome",
        "verification": "verified",
    }
    details = {"app": "Google Chrome", "operation": "open_url", "site": "https://www.example.com"}
    env.review_action.assert_called_once_with("open_app", {"url": url}, details)
    assert [c.args for c in env.browser.prompt.call_args_list] == [
        ("computer", details, None),
        ("website", details["site"], None),
    ]
    assert all(grant.call_count >= 3 for grant in grants.values())
    assert launch.call_args.args[0] == ["/usr/bin/open", "-a", str(browser), url]
    mac.shows_url.assert_called_with("Google Chrome", url)
    handler.path.return_value = "/Applications/Unknown.app"
    with pytest.raises(ValueError, match="which web browser"):
        env.dispatch("open_app", {"url": url}, "")
    clock = Mock()
    clock.monotonic.side_effect = [0, 1, 6]
    monkeypatch.setattr(desktop_apps, "time", clock)
    mac.shows_url.side_effect = ValueError("other tab")
    result = env.dispatch("open_app", {"name": "Google Chrome", "url": url}, "")
    assert result["verification"] == "unverified" and "other tab" not in str(result)
    assert launch.call_count == 2


@pytest.mark.unit
@pytest.mark.parametrize("reason", ["correction", "revoked", "cancel", "timeout"])
def test_website_interruption_during_launch_is_not_a_retry(browser_launch, reason):
    import sys

    from reflexio_agent.core.capabilities import ActionRedirected
    from reflexio_agent.tools import shell

    env, _, grants, launch, mac, _ = browser_launch
    if reason == "timeout":
        launch.return_value = {"returncode": -1, "exception_info": "Command timed out"}
    else:
        # Run a harmless subprocess through the real post-spawn polling loop.
        launch.side_effect = lambda args, **options: shell.command(
            [sys.executable, "-c", "pass"], **options
        )
        interrupt = {
            "correction": ActionRedirected,
            "revoked": ValueError,
            "cancel": InterruptedError,
        }
        grants["website"].side_effect = [None, interrupt[reason](reason)]
    if reason == "cancel":
        with pytest.raises(InterruptedError, match="cancel"):
            env.dispatch("open_app", {"url": "https://example.org"}, "")
    else:
        result = env.dispatch("open_app", {"url": "https://example.org"}, "")
        assert "opened" not in result and result["verification"] == "unverified"
        assert "may have been sent. Do not open it again" in result["next"]
    launch.assert_called_once()
    mac.shows_url.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize("when", [1, 2])
def test_companion_revoke_after_launch_keeps_delivery(browser_launch, when):
    env, _, grants, launch, mac, _ = browser_launch
    grants["computer"].side_effect = [None] * when + [ValueError("revoked")]
    result = env.dispatch("open_app", {"url": "https://example.org"}, "")
    assert result["verification"] == "unverified"
    assert "Navigation sent" in result["next"] and "revoked" in result["next"]
    assert mac.shows_url.call_count == when - 1
    launch.assert_called_once()


@pytest.mark.unit
def test_companion_website_checks_both_grants_and_scope(browser_launch):
    env, _, grants, launch, _, _ = browser_launch
    args = {"url": "https://example.com/"}
    for bad in (
        {"url": "file:///tmp/x"},
        {"url": "https://a b.com"},
        {"name": "TextEdit"},
        {"url": "https://example.com/a b"},
        {"op": "read"},
        {"url": None},
    ):
        with pytest.raises(ValueError):
            env.dispatch("open_app", {**args, **bad}, "")
    env.judge.mode = "read"
    with pytest.raises(ValueError, match="Read-only"):
        env.dispatch("open_app", args, "")
    env.browser.prompt.assert_not_called()
    env.judge.mode = "standard"
    for guard in grants.values():
        guard.side_effect = ValueError("revoked")
        with pytest.raises(ValueError, match="revoked"):
            env.dispatch("open_app", args, "")
        guard.side_effect = None
    env.browser.prompt.side_effect = None
    env.browser.prompt.return_value = None
    with pytest.raises(ValueError, match="required"):
        env.dispatch("open_app", args, "")
    launch.assert_not_called()


@pytest.mark.unit
def test_check_only_front_browser_address():
    mac = Mock()
    mac.ax.AXUIElementCreateApplication.return_value = "browser"
    requested = "https://example.com"

    def confirmed(name="Safari"):
        return mac_control.Mac.shows_url(mac, name, requested)

    mac.running.return_value = {}
    assert not confirmed()
    mac.running.return_value = {"Safari": 1, "Google Chrome": 2}
    state = {
        "browser": {"FocusedWindow": "window", "Frontmost": False},
        "window": {"Children": ["tabs"]},
        "tabs": {"Role": "AXTabGroup", "Children": ["tab", "page"]},
        "tab": {"Role": "AXRadioButton", "Children": ["hidden"]},
        "page": {"Role": "AXWebArea", "Window": "window", "URL": "https://elsewhere.example/"},
        "hidden": {"Role": "AXWebArea", "Window": "window", "URL": requested + "/"},
    }
    mac.get.side_effect = lambda item, attr: state[item].get(attr)
    assert not confirmed()
    state["browser"]["Frontmost"] = True
    assert not confirmed()
    state["page"]["URL"] = "https://EXAMPLE.com:443/"
    assert confirmed()
    assert not confirmed("Google Chrome")
    state["window"]["Document"] = requested + "/"
    assert confirmed("Google Chrome")
    state["window"]["Document"] = requested + "/other"
    assert not confirmed("Google Chrome")


@pytest.mark.unit
def test_navigation_url_comparison():
    address = "https://Example.com:443/wiki/東京?city=東京#東京"
    encoded = (
        "https://example.com/wiki/%E6%9D%B1%E4%BA%AC?city=%E6%9D%B1%E4%BA%AC#%E6%9D%B1%E4%BA%AC"
    )
    assert mac_control.same_address(encoded, address)
    for different in (
        encoded.split("#")[0],
        encoded + "X",
        "about:blank",
        encoded.replace("https:", "http:"),
        encoded.replace("/wiki/", "/wiki%2F"),
    ):
        assert not mac_control.same_address(different, address)


@pytest.mark.unit
def test_companion_document_rename_requires_fresh_frame(pad, monkeypatch):
    from reflexio_agent.tools import visual

    _, _, mac, attrs, approve = pad
    computer = Computer(Mock())

    def run(op, **args):
        return computer.execute(dict(op=op, **args), approve, Mock())

    (window,) = run("windows", app="TextEdit")["windows"]
    attrs["editor"]["Children"] = ["field"] * 201
    info = run("inspect", window=window)
    assert info["truncated"] and "screenshot" in info["next"]
    with pytest.raises(ValueError, match="Incomplete controls"):
        computer.require_unique(computer.rows[1])
    first = run("screenshot", window=window)
    action = Mock(side_effect=lambda *_: attrs["editor"].update(Title="Renamed"))
    monkeypatch.setattr(visual.Frame, "perform", action)
    change = run("type", frame=first["frame"], text="Renamed")
    assert change["delivered"] and change["title"] == "Renamed"
    assert "frame" not in change and change["window"] != window
    with pytest.raises(ValueError, match="fresh screenshot"):
        run("type", frame=first["frame"], text="Renamed")
    with pytest.raises(ValueError, match="window ID"):
        run("screenshot", window=window)
    assert run("screenshot", window=change["window"])["captured"] == "Renamed"
    action.assert_called_once()
    mac.windows.return_value = []
    computer.refresh_window(mac, Mock(), result := {})
    assert not result
    mac.windows.side_effect = OSError()
    computer.refresh_window(mac, Mock(), result)
    assert not result
    from reflexio_agent.core.capabilities import ActionRedirected

    computer.refresh_window(mac, Mock(side_effect=ActionRedirected("redirect")), result)
    assert "Input sent" in result["observation_error"] and "redirect" in result["observation_error"]
    with pytest.raises(InterruptedError):
        computer.refresh_window(mac, Mock(side_effect=InterruptedError()), result)


@pytest.mark.unit
def test_mac_grant_cannot_resume_after_reapproval(tmp_path):
    from reflexio_agent.configuration.permissions import PermissionRules

    rules = PermissionRules(tmp_path)
    rules._write({"apps": {}, "mac_sessions": ["existing"]})
    first = rules.mac_grant("existing")
    assert first is not None
    rules.approve_mac("other", "Notes", all_sessions=False)
    rules.forget_session("other")
    assert rules.mac_grant("existing") == first
    rules.configure_mac("clear_sessions", True)
    rules.approve_mac("existing", "Notes", all_sessions=False)
    assert rules.mac_grant("existing") not in (None, first)
    rules.configure_mac("mac_all", True)
    broad = rules.mac_grant("existing")
    rules.configure_mac("mac_all", True)
    assert rules.mac_grant("existing") == broad
    rules.configure_mac("mac_all", False)
    rules.configure_mac("mac_all", True)
    assert rules.mac_grant("existing") not in (None, broad)


@pytest.mark.browser
@pytest.mark.integration
@pytest.mark.parametrize("launch_link", ["computer_privacy"], indirect=True)
def test_mac_wait_cannot_inherit_a_replacement_grant(chat_page, tmp_path):
    from playwright.sync_api import expect

    from reflexio_agent.configuration.permissions import PermissionRules

    rules = PermissionRules(tmp_path)
    rules.configure_mac("mac_all", True)
    message = chat_page.get_by_role("textbox", name="Message")
    message.fill("accessibility")
    message.press("Enter")
    expect(chat_page.get_by_text("Waiting for Accessibility on the Mac…")).to_be_visible()
    rules.configure_mac("mac_all", False)
    rules.configure_mac("mac_all", True)
    (tmp_path / "granted").touch()
    (tmp_path / "screen").touch()
    expect(chat_page.get_by_text("Mac app access was revoked.", exact=True)).to_be_visible()


@pytest.mark.integration
@pytest.mark.parametrize("companion", [False, True])
def test_review_resolves_control_and_rechecks_question(desktop, companion):
    import json

    from reflexio_agent.core.permission_judge import Judge

    _, mac, attrs, approve = desktop
    attrs["editor"]["Children"].extend(["controls", "question"])
    attrs["controls"] = {"Role": "AXGroup", "Children": ["button"], "Parent": "editor"}
    attrs["question"] = {"Role": "AXStaticText", "Value": "Allow daily meeting notifications?"}
    attrs["button"] = {
        "Role": "AXButton",
        "Title": "Always Allow",
        "Window": "editor",
        "Parent": "controls",
    }
    tool = Computer(Mock() if companion else None)
    request = "In TextEdit, click Always Allow for daily meeting notifications."
    judge = Judge("automatic", request, Mock())
    model = Mock(left=9, secret="")
    model.ask.return_value = {"decision": "allow"}
    prompt = Mock()

    def review(name, args, target):
        return judge.guard(name, args, model, prompt, target=target)

    def press():
        result = tool.execute({"op": "inspect", "app": "TextEdit.app"}, approve, Mock())
        index = next(k for k, row in result["elements"].items() if row.get("Role") == "AXButton")
        return tool.execute(
            {"op": "press", "snapshot": result["snapshot"], "element": index},
            approve,
            Mock(),
            review=review,
        )

    assert press()["delivered"]
    prompt.assert_not_called()
    payload = json.loads(model.ask.call_args.args[0][-1]["content"])
    assert payload["target"]["context"] == ["Allow daily meeting notifications?"]
    assert "private" not in str(payload)
    mac.act.assert_called_once_with("button", "press", None)
    mac.act.reset_mock()

    def swap(*_):
        attrs["question"]["Value"] = "Allow contact uploads?"
        return {"decision": "allow"}

    model.ask.side_effect = swap
    with pytest.raises(ValueError, match="changed"):
        press()
    attrs["question"]["Value"] = "a" * 601
    prompt.side_effect = lambda *_: attrs["question"].update(Value="b" * 601)
    model.ask.side_effect = None
    with pytest.raises(ValueError, match="changed"):
        press()
    prompt.assert_called_once()
    mac.act.assert_not_called()

    # A separate group cannot lend its permission question to this button.
    attrs["question"]["Value"] = "Allow daily meeting notifications?"
    attrs["editor"]["Children"].remove("controls")
    attrs["editor"]["Children"].append("camera")
    attrs["camera"] = {
        "Role": "AXGroup",
        "Title": "Camera access",
        "Children": ["controls"],
        "Parent": "editor",
    }
    attrs["controls"]["Parent"] = "camera"
    prompt.side_effect = ActionDenied("Declined")
    with pytest.raises(ActionDenied, match="Declined"):
        press()
    target = prompt.call_args.args[1]["target"]
    assert target["ambiguous"] and "Camera access" in target["container"]
    mac.act.assert_not_called()


@pytest.mark.integration
def test_field_review_checks_surrounding_prompt(desktop):
    from reflexio_agent.core.permission_judge import Judge

    _, mac, attrs, approve = desktop
    attrs["field"].update(Role="AXTextField", Title="Code", Value="")
    attrs["editor"]["Children"].append("hint")
    attrs["hint"] = {"Role": "AXStaticText", "Value": "Enter your verification code"}
    tool = Computer()
    state = tool.execute({"op": "inspect", "app": "TextEdit"}, approve, Mock())
    model = Mock(left=9, secret="")
    model.ask.return_value = {"decision": "allow"}
    judge = Judge("automatic", "In TextEdit, set Code to 123456.", Mock())
    prompt = Mock(side_effect=ActionDenied("Declined"))

    def review(name, args, target):
        return judge.guard(name, args, model, prompt, target=target)

    with pytest.raises(ActionDenied, match="Declined"):
        tool.execute(
            {"op": "set_value", "element": 2, "snapshot": state["snapshot"], "value": "123456"},
            approve,
            Mock(),
            review=review,
        )
    assert prompt.call_args.args[1]["target"]["context"] == ["Enter your verification code"]
    mac.act.assert_not_called()


@pytest.mark.unit
def test_hints_only_identify_one_already_authorized_app(tmp_path, monkeypatch):
    from reflexio_agent.tools import computer

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    mac = Mock()
    mac.running.return_value = {"Example": 100, "Other": 101}
    monkeypatch.setattr(mac_control, "Mac", lambda: mac)
    monkeypatch.setattr(mac_control, "desktop_locked", lambda: False)
    request = 'In the app "Example" click Next'
    rules = computer.PermissionRules(tmp_path)
    assert not computer.app_hint(request, "chat")
    rules.configure_mac("mac_all", True)
    assert not computer.app_hint("Hello", "chat")
    mac.running.assert_not_called()
    hint = computer.app_hint(request, "chat")
    assert "Example" in hint and "Other" not in hint and "inspect" in hint
    assert not computer.app_hint(request + " and Other", "chat")
    rules._write({**rules.read(), "apps": {"Example": "block"}})
    assert not computer.app_hint(request, "chat")
    mac.running.side_effect = OSError
    assert not computer.app_hint(request, "chat")


@pytest.mark.unit
def test_snapshot_is_not_a_click_frame(desktop):
    run, mac, _, _ = desktop
    result = run("inspect", app="TextEdit")
    with pytest.raises(ValueError, match="Use press"):
        run("click", frame=result["snapshot"], x=10, y=12)
    mac.act.assert_not_called()


@pytest.mark.unit
def test_launch_review_bound_to_canonical_app_and_prior_grant(monkeypatch):
    from reflexio_agent.tools import desktop_apps

    monkeypatch.setattr(desktop_apps, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(desktop_apps, "discover_apps", lambda: {})
    monkeypatch.setattr(desktop_apps, "command", pytest.fail)
    guard = Mock()

    def review(tool, args, target):
        assert tool == "open_app"
        assert args == {"name": "TextEdit"}
        assert target["path"].endswith("TextEdit.app")
        guard.side_effect = ValueError("revoked")

    with pytest.raises(ValueError, match="revoked"):
        desktop_apps.open_app("text edit.app", Mock(return_value=guard), Mock(), review=review)


@pytest.mark.unit
def test_retry_only_a_timed_out_accessibility_read():
    mac = object.__new__(mac_control.Mac)
    mac.ax = ax = Mock()
    read = ax.AXUIElementCopyAttributeValue
    read.side_effect = [(-25204, None), (0, "Recovered"), (-25204, None), (-25204, None)]
    assert mac.get("sheet", "Title") == "Recovered"
    with pytest.raises(ValueError, match="did not respond"):
        mac.get("sheet", "Title")
    assert read.call_count == 4
    assert ax.AXUIElementSetMessagingTimeout.call_args.args == ("sheet", 0.5)
    ax.AXUIElementPerformAction.assert_not_called()
