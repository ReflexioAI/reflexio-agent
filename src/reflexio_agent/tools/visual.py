"""One-use, window-relative input for the Mac computer tool."""

import time
from dataclasses import dataclass
from hashlib import sha256
from uuid import uuid4

from reflexio_agent.tools import desktop_apps
from reflexio_agent.tools.live_window import inputs

POINTER = {"move", "click", "double_click", "triple_click", "drag", "scroll"}
ACTIONS = POINTER | {"key", "type"}
STALE = "Window changed. Take a fresh screenshot before acting."
FOCUS = "Bring the requested window forward and take a fresh screenshot."
# macOS virtual key codes for the ANSI layout. Literal text uses Unicode instead.
KEYS = {
    **dict(zip("asdfhgzxcv", range(10), strict=True)),
    **dict(zip("bqweryt123465=97-80]ou[ip", range(11, 36), strict=True)),
    **dict(zip("lj'k;\\,/nm.", range(37, 48), strict=True)),
    "return": 36,
    "enter": 36,
    "tab": 48,
    "space": 49,
    "`": 50,
    "backspace": 51,
    "escape": 53,
    "home": 115,
    "pageup": 116,
    "delete": 117,
    "end": 119,
    "pagedown": 121,
    "left": 123,
    "right": 124,
    "down": 125,
    "up": 126,
}
MODIFIERS = {"command": 1 << 20, "shift": 1 << 17, "option": 1 << 19, "control": 1 << 18}


class ChangedPixels(ValueError):
    """No events sent. Return the current image for a new decision."""


def keyboard(args):
    if args["op"] == "type":
        text = args.get("text")
        if not isinstance(text, str) or not 1 <= len(text) <= 1000 or not text.isprintable():
            raise ValueError("Type 1–1000 printable characters. Use key for Return or Tab.")
        # A Quartz event carries at most 20 UTF-16 units. Keep surrogate pairs intact.
        return [(0, 0, text[i : i + 10]) for i in range(0, len(text), 10)]
    key = args.get("key")
    if not isinstance(key, str) or key.lower() not in KEYS:
        raise ValueError("Choose one supported key.")
    return [(KEYS[key.lower()], modifier_flags(args), "")]


def modifier_flags(args):
    modifiers = args.get("modifiers", [])
    if not isinstance(modifiers, list) or any(
        not isinstance(m, str) or m not in MODIFIERS for m in modifiers
    ):
        raise ValueError("Use command, shift, option or control modifiers.")
    return sum(MODIFIERS[m] for m in set(modifiers))


def focus(mac, pid):
    app = mac.ax.AXUIElementCreateApplication(pid)
    return mac.get(app, "FocusedUIElement")


def mouse_events(q, number, flags):
    def mouse(kind, point, count=0):
        event = q.CGEventCreateMouseEvent(None, kind, point, number)
        q.CGEventSetFlags(event, flags)
        q.CGEventSetIntegerValueField(event, q.kCGMouseEventClickState, count)
        q.CGEventPost(q.kCGSessionEventTap, event)

    return mouse


def click_dock(mac, application, check):
    """Click one application icon. Never expose or click arbitrary Dock contents."""
    q, ax = mac.quartz, mac.ax
    _, target, _ = application
    previous = inputs(mac)

    def guard():
        check()
        state = q.CGSessionCopyCurrentDictionary()
        if (
            not state
            or state.get("CGSSessionScreenIsLocked")
            or not state.get("kCGSSessionOnConsoleKey", True)
        ):
            raise InterruptedError("Mac is locked.")
        if previous != inputs(mac):
            raise InterruptedError("User took control.")

    guard()
    mouse = mouse_events(q, q.kCGMouseButtonLeft, 0)
    docks = mac.kit.NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.dock")
    if len(docks) != 1:
        raise ValueError("Mac Dock unavailable.")
    dock = ax.AXUIElementCreateApplication(docks[0].processIdentifier())

    def matches(item):
        if not item or mac.get(item, "Subrole") != "AXApplicationDockItem":
            return False
        url = mac.get(item, "URL")
        return bool(url and url.isFileURL() and url.path() == str(target))

    items = [
        item
        for group in mac.get(dock, "Children") or []
        if mac.get(group, "Role") == "AXList"
        for item in mac.get(group, "Children") or []
        if matches(item)
    ]
    if len(items) != 1:
        raise ValueError("No unique application icon in the Dock.")
    item = items[0]
    displays = [
        q.CGDisplayBounds(s.deviceDescription()["NSScreenNumber"])
        for s in mac.kit.NSScreen.screens()
    ]
    system = ax.AXUIElementCreateSystemWide()
    for _ in range(16):
        guard()
        frame = mac.frame(item)
        if not frame or not displays:
            break
        x, y = q.CGRectGetMidX(frame), q.CGRectGetMidY(frame)
        # The center of a hidden Dock icon is just outside the display.
        point = min(
            (
                (
                    max(b.origin.x, min(x, b.origin.x + b.size.width - 1)),
                    max(b.origin.y, min(y, b.origin.y + b.size.height - 1)),
                )
                for b in displays
            ),
            key=lambda p: (x - p[0]) ** 2 + (y - p[1]) ** 2,
        )
        mouse(q.kCGEventMouseMoved, point, 0)
        time.sleep(0.075)
        guard()
        hit = ax.AXUIElementCopyElementAtPosition(system, *point, None)[1]
        if hit == item and matches(hit):
            desktop_apps.verify_target(*application)
            guard()
            hit = ax.AXUIElementCopyElementAtPosition(system, *point, None)[1]
            if hit != item or not matches(hit):
                break
            mouse(q.kCGEventLeftMouseDown, point, 1)
            try:
                time.sleep(0.04)
            finally:
                mouse(q.kCGEventLeftMouseUp, point, 1)
            return {"delivered": True, "verification": "unverified"}
    raise ValueError("Dock icon is covered or hidden. No click sent.")


@dataclass
class Frame:
    token: str
    identity: tuple
    digest: bytes
    focused: object
    user_input: tuple

    @classmethod
    def capture(cls, mac, pid, window, check):
        check()
        identity = mac.identify(pid, window)
        focused = focus(mac, pid)
        # Avoid handing the model a transient frame during a focus animation.
        image = mac.pixels(identity[0])
        for _ in range(6):
            time.sleep(0.07)
            check()
            current = mac.pixels(identity[0])
            if image == current:
                break
            image = current
        if mac.identify(pid, window) != identity or focus(mac, pid) != focused:
            raise ValueError(STALE)
        check()
        return cls(uuid4().hex[:12], identity, sha256(image).digest(), focused, inputs(mac)), image

    def describe(self):
        _, b = self.identity
        return {"frame": self.token, "width": b["Width"], "height": b["Height"]}

    def point(self, args, prefix=""):
        _, b = self.identity
        x, y = args.get(prefix + "x"), args.get(prefix + "y")
        if not (type(x) is int and type(y) is int and 0 <= x < b["Width"] and 0 <= y < b["Height"]):
            raise ValueError("Use integer coordinates inside the screenshot.")
        return (b["X"] + x, b["Y"] + y)

    def perform(self, mac, pid, window, args, check, live):
        q = mac.quartz
        op = args["op"]

        def validate(point):
            check()
            state = q.CGSessionCopyCurrentDictionary()
            # NSWorkspace can cache the old foreground process in the service,
            # which has no AppKit event loop. Query the target directly.
            app = mac.ax.AXUIElementCreateApplication(pid)
            if (
                not state
                or state.get("CGSSessionScreenIsLocked")
                or not state.get("kCGSSessionOnConsoleKey", True)
                or not mac.get(app, "Frontmost")
                or mac.get(app, "FocusedWindow") != window
                or mac.identify(pid, window) != self.identity
            ):
                raise ValueError(FOCUS)
            if point is None:
                item = focus(mac, pid)
                if (
                    item is None
                    or item != self.focused
                    or (item != window and mac.get(item, "Window") != window)
                ):
                    raise ValueError("Keyboard focus changed. Take a fresh screenshot.")
            else:
                item = mac.ax.AXUIElementCopyElementAtPosition(
                    mac.ax.AXUIElementCreateSystemWide(), *point, None
                )[1]
                if not item or (item != window and mac.get(item, "Window") != window):
                    raise ValueError("Target is covered. Check the window before retrying.")
            if mac.get(item, "Subrole") == "AXSecureTextField":
                raise ValueError("Handle secure fields yourself.")
            if inputs(mac) != self.user_input:
                raise InterruptedError("User took control.")
            check()

        def guard(point=None, *, started=False):
            try:
                validate(point)
            except ValueError as exc:
                if started:
                    raise InterruptedError(
                        "Input stopped mid-action. Check the result before continuing."
                    ) from exc
                raise

        # A blinking caret can temporarily change the image. Only act on an exact match.
        deadline = time.monotonic() + 0.75
        while True:
            check()
            if inputs(mac) != self.user_input:
                raise InterruptedError("User took control.")
            if mac.identify(pid, window) != self.identity:
                raise ValueError(STALE)
            # The shared-window loop supplied a newer image at inference time.
            matches = (
                live.unchanged()
                if live
                else sha256(mac.pixels(self.identity[0])).digest() == self.digest
            )
            if matches:
                break
            if time.monotonic() >= deadline:
                raise ChangedPixels(STALE)
            time.sleep(0.08)
        if op in POINTER:
            self.pointer(q, args, guard)
        else:
            for index, (code, flags, text) in enumerate(keyboard(args)):
                down, up = (
                    q.CGEventCreateKeyboardEvent(None, code, pressed) for pressed in (True, False)
                )
                for event in (down, up):
                    q.CGEventSetFlags(event, flags)
                    if text:
                        q.CGEventKeyboardSetUnicodeString(
                            event, len(text.encode("utf-16-le")) // 2, text
                        )
                guard(started=index > 0)
                q.CGEventPostToPid(pid, down)
                q.CGEventPostToPid(pid, up)

    def pointer(self, q, args, guard):
        op = args["op"]
        start = self.point(args)

        flags = modifier_flags(args)
        button = args.get("button", "left")
        hold = args.get("hold_ms", 0)
        if button not in ("left", "right", "middle") or (
            op in ("scroll", "move") and "button" in args
        ):
            raise ValueError("Choose left, right or middle for clicks and drags only.")
        if (
            type(hold) is not int
            or not 0 <= hold <= 2000
            or (hold and op not in ("move", "click", "drag"))
        ):
            raise ValueError("Use hold_ms from 0 to 2000 on move, click or drag.")

        def wait(ms):
            deadline = time.monotonic() + ms / 1000
            for _ in range(0, ms, 50):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(remaining, 0.05))
                guard(start, started=True)

        if op == "scroll":
            dx, dy = args.get("dx", 0), args.get("dy", 0)
            if not all(type(d) is int and abs(d) <= 2000 for d in (dx, dy)) or not (dx or dy):
                raise ValueError("Use dx or dy in pixels, right or down positive, up to 2000.")
            axes = (-dy, -dx) if dx else (-dy,)
            event = q.CGEventCreateScrollWheelEvent(
                None, q.kCGScrollEventUnitPixel, len(axes), *axes
            )
            q.CGEventSetLocation(event, start)
            q.CGEventSetFlags(event, flags)
            guard(start)
            q.CGEventPost(q.kCGSessionEventTap, event)
            return

        if button == "right":
            number = q.kCGMouseButtonRight
            down, up, drag = (
                q.kCGEventRightMouseDown,
                q.kCGEventRightMouseUp,
                q.kCGEventRightMouseDragged,
            )
        elif button == "middle":
            number = q.kCGMouseButtonCenter
            down, up, drag = (
                q.kCGEventOtherMouseDown,
                q.kCGEventOtherMouseUp,
                q.kCGEventOtherMouseDragged,
            )
        else:
            number = q.kCGMouseButtonLeft
            down, up, drag = (
                q.kCGEventLeftMouseDown,
                q.kCGEventLeftMouseUp,
                q.kCGEventLeftMouseDragged,
            )

        mouse = mouse_events(q, number, flags)
        if op == "move":
            guard(start)
            mouse(q.kCGEventMouseMoved, start)
            wait(hold)
            return
        path = []
        if op == "drag":
            via = args.get("via", [])
            if (
                not isinstance(via, list)
                or len(via) > 16
                or not all(isinstance(p, dict) for p in via)
            ):
                raise ValueError("Use up to 16 intermediate {x,y} points.")
            path = [self.point(p) for p in via] + [self.point(args, "to_")]
            for point in path:
                guard(point)
        clicks = {"double_click": 2, "triple_click": 3}.get(op, 1)
        for count in range(1, clicks + 1):
            guard(start, started=count > 1)
            last = start
            mouse(down, start, count)
            try:
                if hold:
                    wait(hold)
                else:
                    time.sleep(0.025)
                for end in path:
                    origin = last
                    steps = max(2, 10 // len(path))
                    for step in range(1, steps + 1):
                        time.sleep(0.012)
                        point = tuple(
                            a + (b - a) * step / steps for a, b in zip(origin, end, strict=True)
                        )
                        guard(point, started=True)
                        mouse(drag, point)
                        last = point
            finally:
                mouse(up, last, count)
            if count < clicks:
                time.sleep(0.04)
