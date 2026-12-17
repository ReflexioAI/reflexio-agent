"""One-use, window-relative input for the Mac computer tool."""

import time
from dataclasses import dataclass
from hashlib import sha256
from uuid import uuid4

from reflexio_agent.tools.live_window import inputs

POINTER = {"move", "click", "double_click", "drag", "scroll"}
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
    modifiers = args.get("modifiers", [])
    if not isinstance(key, str) or key.lower() not in KEYS:
        raise ValueError("Choose one supported key.")
    if not isinstance(modifiers, list) or any(
        not isinstance(m, str) or m not in MODIFIERS for m in modifiers
    ):
        raise ValueError("Use command, shift, option or control modifiers.")
    return [(KEYS[key.lower()], sum(MODIFIERS[m] for m in set(modifiers)), "")]


def focus(mac, pid):
    app = mac.ax.AXUIElementCreateApplication(pid)
    return mac.get(app, "FocusedUIElement")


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

        def mouse(kind, point, count=0):
            event = q.CGEventCreateMouseEvent(None, kind, point, q.kCGMouseButtonLeft)
            q.CGEventSetFlags(event, 0)
            q.CGEventSetIntegerValueField(event, q.kCGMouseEventClickState, count)
            q.CGEventPost(q.kCGSessionEventTap, event)

        if op == "move":
            guard(start)
            mouse(q.kCGEventMouseMoved, start)
            return
        if op == "scroll":
            dy = args.get("dy")
            if type(dy) is not int or not 0 < abs(dy) <= 2000:
                raise ValueError("Use dy in pixels, positive down, up to 2000.")
            event = q.CGEventCreateScrollWheelEvent(None, q.kCGScrollEventUnitPixel, 1, -dy)
            q.CGEventSetLocation(event, start)
            q.CGEventSetFlags(event, 0)
            guard(start)
            q.CGEventPost(q.kCGSessionEventTap, event)
            return
        end = self.point(args, "to_") if op == "drag" else None
        if end:
            guard(end)
        for count in range(1, 3 if op == "double_click" else 2):
            guard(start, started=count > 1)
            last = start
            mouse(q.kCGEventLeftMouseDown, start, count)
            try:
                time.sleep(0.025)
                if end:
                    for step in range(1, 11):
                        time.sleep(0.012)
                        point = tuple(
                            a + (b - a) * step / 10 for a, b in zip(start, end, strict=True)
                        )
                        guard(point, started=True)
                        mouse(q.kCGEventLeftMouseDragged, point)
                        last = point
            finally:
                mouse(q.kCGEventLeftMouseUp, last, count)
            if op == "double_click" and count == 1:
                time.sleep(0.04)
