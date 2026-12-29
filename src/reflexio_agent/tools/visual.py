"""One-use, window-relative input for the Mac computer tool."""

import time
from dataclasses import dataclass
from uuid import uuid4

from reflexio_agent.tools import desktop_apps
from reflexio_agent.tools.live_window import inputs

POINTER = {"move", "click", "double_click", "triple_click", "drag", "scroll"}
ACTIONS = POINTER | {"key", "type", "drag_between", "batch"}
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


def pixel_arrays(mac, bounds, images):
    import numpy as np

    width, height = int(bounds["Width"]), int(bounds["Height"])
    frames = []
    for image in images:
        bitmap = mac.kit.NSBitmapImageRep.imageRepWithData_(image)
        if (
            not bitmap
            or bitmap.bitsPerPixel() != 32
            or bitmap.isPlanar()
            or bitmap.pixelsWide() != width
            or bitmap.pixelsHigh() != height
            or bitmap.bytesPerRow() != width * 4
        ):
            return None
        frames.append(
            np.frombuffer(bytes(bitmap.bitmapData()), dtype=np.uint32).reshape(height, width)
        )
    return frames


def caret_change(mac, bounds, before, after):
    """A narrow vertical change can warrant waiting, never sending input."""
    import numpy as np

    frames = pixel_arrays(mac, bounds, (before, after))
    if not frames:
        return False
    changed = frames[0] != frames[1]
    if not 8 <= changed.sum() <= 3 * 64:
        return False
    rows, cols = np.nonzero(changed)
    return bool(np.ptp(cols) < 3 and 8 <= np.ptp(rows) + 1 <= 64)


def distant_animation(mac, bounds, point, images):
    """Three distinct frames must differ only in one small area far from the click."""
    import numpy as np

    frames = pixel_arrays(mac, bounds, images)
    if not frames:
        return False
    a, b, c = frames
    if any(np.array_equal(x, y) for x, y in ((a, b), (a, c), (b, c))):
        return False
    changed = (a != b) | (a != c)
    if changed.sum() > min(1600, changed.size // 500):
        return False
    rows, cols = np.nonzero(changed)
    x, y = point[0] - bounds["X"], point[1] - bounds["Y"]
    return bool(
        np.ptp(rows) < 80
        and np.ptp(cols) < 192
        and (np.min(abs(rows - y)) > 128 or np.min(abs(cols - x)) > 128)
    )


def local_effect(mac, bounds, before, after, endpoints, pending, previous):
    """Require a local response at the click or drop, never at a pending target."""
    import numpy as np

    if before == after:
        return False
    frames = pixel_arrays(mac, bounds, [before, after])
    if not frames:
        return False
    changed = frames[0] != frames[1]
    if changed.sum() > min(24000, changed.size // 20):
        return False
    rows, cols = np.nonzero(changed)
    # Posting an event does not mean the app has processed it yet.
    x, y = endpoints[-1]
    if not np.any((abs(cols - x) <= 168) & (abs(rows - y) <= 48)):
        return False
    for x, y in pending:
        if np.any((abs(cols - x) <= 32) & (abs(rows - y) <= 32)):
            return False
    for x, y in endpoints:
        changed[max(0, y - 48) : y + 49, max(0, x - 168) : x + 169] = False
    # A repaint can re-rasterize rounded corners at earlier drop sites.
    if changed.sum() <= 128:
        for x, y in previous:
            changed[max(0, y - 48) : y + 49, max(0, x - 168) : x + 169] = False
    return not changed.any()


@dataclass
class Frame:
    token: str
    identity: tuple
    image: bytes
    focused: object
    user_input: tuple
    caret_end: int | None = None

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
        return cls(uuid4().hex[:12], identity, image, focused, inputs(mac)), image

    def describe(self):
        _, b = self.identity
        return {"frame": self.token, "width": b["Width"], "height": b["Height"]}

    def caret_hint(self, mac, window):
        """Locate an insertion point even during the invisible part of a blink."""
        field = self.focused
        if (
            not field
            or mac.get(field, "Window") != window
            or mac.get(field, "Subrole") == "AXSecureTextField"
            or mac.get(field, "Role") not in {"AXTextArea", "AXTextField"}
        ):
            return None
        end = mac.get(field, "NumberOfCharacters")
        if not isinstance(end, int) or end < 0 or mac.selection(field) != [end, 0]:
            return None
        rect = mac.frame(field)
        if not rect:
            return None
        bounds = self.identity[1]
        top = rect.origin.y - bounds["Y"]
        bottom = top + rect.size.height
        left = rect.origin.x - bounds["X"]
        if not (
            0 <= top < bottom <= bounds["Height"]
            and 0 <= left < left + rect.size.width <= bounds["Width"]
        ):
            return None
        self.caret_end = int(end)
        rows = f"Focused field at rows {int(top)}–{int(bottom)} px. "
        if end:
            return (
                rows + "Caret at the end of existing text. Typing continues the SAME line. "
                'For a new list item here use {"op":"key","key":"return"} with this frame first.'
            )
        return rows + "Caret in an empty field. Use type for text here without clicking."

    def resolve_click(self, args):
        """Resolve an explicitly scaled point to window pixels before action review."""
        args = args.copy()
        point = args.pop("point_1000")
        if (
            args["op"] != "click"
            or "x" in args
            or "y" in args
            or not isinstance(point, list)
            or len(point) != 2
            or not all(type(n) is int and 0 <= n <= 1000 for n in point)
        ):
            raise ValueError("For click use point_1000: [x, y] from 0 to 1000 or pixel x,y.")
        bounds = self.identity[1]
        for key, size, n in zip(("x", "y"), ("Width", "Height"), point, strict=True):
            args[key] = min(int(bounds[size]) - 1, int(n * bounds[size] / 1000))
        return args

    def point(self, args, prefix=""):
        _, b = self.identity
        x, y = args.get(prefix + "x"), args.get(prefix + "y")
        if not (type(x) is int and type(y) is int and 0 <= x < b["Width"] and 0 <= y < b["Height"]):
            raise ValueError("Use integer coordinates inside the screenshot.")
        return (b["X"] + x, b["Y"] + y)

    def batch(self, mac, pid, window, actions, check, live):
        if not live or not isinstance(actions, list) or not 2 <= len(actions) <= 4:
            raise ValueError("Batch requires a shared window and 2–4 clicks or drags.")
        points = []
        for item in actions:
            if not isinstance(item, dict) or item.get("op") not in ("click", "drag"):
                raise ValueError("Use only simple clicks or drags.")
            keys = {"op", "x", "y"}
            self.point(item)
            targets = [(item["x"], item["y"])]
            if item["op"] == "drag":
                keys.update(("to_x", "to_y"))
                self.point(item, "to_")
                targets.append((item["to_x"], item["to_y"]))
            if item.keys() != keys:
                raise ValueError("Use only coordinates in batch actions.")
            points.append(targets)
        before, digest = live.share.sample()
        if digest != live.revision:
            raise ChangedPixels(STALE)
        completed = 0
        try:
            for item in actions:
                self.perform(mac, pid, window, item, check, live, expected=digest)
                completed += 1
                if completed == len(actions):
                    break
                pending = [p for group in points[completed:] for p in group]
                previous = [p for group in points[: completed - 1] for p in group]
                # macOS can temporarily redraw the frame and title after a drag.
                # Wait locally for the original surroundings, never replay a gesture.
                for _ in range(8):
                    time.sleep(0.12)
                    check()
                    after, digest = live.share.sample()
                    if local_effect(
                        mac,
                        self.identity[1],
                        before,
                        after,
                        points[completed - 1],
                        pending,
                        previous,
                    ):
                        break
                else:
                    return completed
                before = after
        except InterruptedError as exc:
            raise InterruptedError(
                f"Batch stopped after {completed} completed actions. Check the window."
            ) from exc
        except (OSError, ValueError):
            if not completed:
                raise
        return completed

    def activate(self, mac, pid, window, check, live):
        """Click only an exposed standard title bar in the selected window."""
        button = mac.get(window, "CloseButton")
        rect = mac.frame(button) if button else None
        _, bounds = self.identity
        if not rect or mac.get(window, "Subrole") != "AXStandardWindow":
            raise ValueError(FOCUS)
        x = int(bounds["Width"] / 2)
        y = round(rect.origin.y + rect.size.height / 2 - bounds["Y"])
        if not 8 <= y <= 30 or x < 100:
            raise ValueError(FOCUS)
        self.perform(mac, pid, window, {"op": "click", "x": x, "y": y}, check, live, titlebar=True)

    def perform(
        self,
        mac,
        pid,
        window,
        args,
        check,
        live,
        destination=None,
        *,
        expected=None,
        titlebar=False,
    ):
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
                or (
                    not titlebar
                    and (not mac.get(app, "Frontmost") or mac.get(app, "FocusedWindow") != window)
                )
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
                if titlebar and item != window:
                    raise ValueError(FOCUS)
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

        # Wait for a blinking caret. Only a plain click outside window sharing can
        # tolerate a small, independently changing animation away from the target.
        plain_click = (
            op == "click"
            and args.get("button", "left") == "left"
            and not args.get("modifiers")
            and not args.get("hold_ms")
            and not live
        )
        start = time.monotonic()
        deadline = start + (2 if plain_click else 0.75)
        different = None
        caret = None
        while True:
            check()
            if inputs(mac) != self.user_input:
                raise InterruptedError("User took control.")
            if mac.identify(pid, window) != self.identity:
                raise ValueError(STALE)
            # The shared-window loop supplied a newer image at inference time.
            if expected is not None:
                if live.share.sample()[1] != expected:
                    raise ChangedPixels(STALE)
                break
            current = None
            if live:
                if live.unchanged():
                    break
            else:
                current = mac.pixels(self.identity[0])
                if current == self.image:
                    break
                if caret is not None and current != caret:
                    raise ChangedPixels(STALE)
                if plain_click and current != different:
                    if different is not None and distant_animation(
                        mac, self.identity[1], self.point(args), (self.image, different, current)
                    ):
                        break
                    different = current
            now = time.monotonic()
            if now >= deadline:
                # Wait through a longer blink only for the exact original frame.
                if (
                    current is None
                    or op not in {"key", "type"}
                    or now >= start + 2
                    or not caret_change(mac, self.identity[1], self.image, current)
                ):
                    raise ChangedPixels(STALE)
                caret = current
                deadline = start + 2
            time.sleep(0.08)
        if op == "drag_between":
            if live or not destination or destination.window == window:
                raise ValueError("Choose two different visible windows without sharing.")
            destination.drag(mac, self, args, guard)
        elif op in POINTER:
            self.pointer(q, args, guard)
        else:
            if self.caret_end is not None and (
                mac.selection(self.focused) != [self.caret_end, 0]
                or mac.get(self.focused, "NumberOfCharacters") != self.caret_end
            ):
                raise ValueError("Caret moved. Check the field before typing.")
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


@dataclass
class DropTarget:
    """An explicitly marked, single-use destination for a native drag."""

    app: str
    pid: int
    window: object
    title: str
    created: float
    frame: Frame

    def check_age(self):
        if time.monotonic() - self.created > 120:
            raise ValueError("Drop target expired. Mark the destination again.")

    def refresh(self, mac, check):
        def validate():
            check()
            self.check_age()
            if inputs(mac) != self.frame.user_input:
                raise InterruptedError("User took control.")
            if (
                self.window not in mac.windows(self.pid)
                or mac.get(self.window, "Title") != self.title
                or mac.identify(self.pid, self.window) != self.frame.identity
            ):
                raise ValueError(STALE)

        if mac.running().get(self.app) != self.pid:
            raise ValueError(STALE)
        self.frame, _ = Frame.capture(mac, self.pid, self.window, validate)

    def drag(self, mac, source, args, guard):
        if args.get("modifiers") or args.get("button", "left") != "left" or args.get("via"):
            raise ValueError("Only a direct primary drag between windows is supported.")
        start = source.point(args)
        end = self.frame.point(args, "to_")
        q = mac.quartz
        mouse = mouse_events(q, q.kCGMouseButtonLeft, 0)

        def validate(*, started=False):
            guard(start, started=started)
            self.check_age()
            if (
                source.user_input != self.frame.user_input
                or self.window not in mac.windows(self.pid)
                or mac.get(self.window, "Title") != self.title
                or mac.identify(self.pid, self.window) != self.frame.identity
            ):
                raise ValueError(STALE)
            hit = mac.ax.AXUIElementCopyElementAtPosition(
                mac.ax.AXUIElementCreateSystemWide(), *end, None
            )[1]
            if (
                not hit
                or (hit != self.window and mac.get(hit, "Window") != self.window)
                or mac.get(hit, "Subrole") == "AXSecureTextField"
            ):
                raise ValueError("The drop target must be visible and unobstructed.")

        if mac.running().get(self.app) != self.pid:
            raise ValueError(STALE)
        steps = [
            tuple(a + max(-d, min(d, b - a)) for a, b in zip(start, end, strict=True))
            for d in (2, 5, 9, 12)
        ]
        for step in steps:
            guard(step)

        # A brief animation in either window can settle before mouse down.
        # Never retry a drag once input has begun.
        deadline = time.monotonic() + 1.25
        while True:
            validate()
            if (
                mac.pixels(self.frame.identity[0]) == self.frame.image
                and mac.pixels(source.identity[0]) == source.image
            ):
                break
            if time.monotonic() >= deadline:
                raise ChangedPixels(STALE)
            time.sleep(0.1)
        validate()
        release = start
        mouse(q.kCGEventMouseMoved, start)
        time.sleep(0.08)
        # Hover can change the selection or reveal a new control. Sample in
        # reverse order to catch destination changes during the source read.
        for step in steps:
            guard(step)
        if (
            mac.pixels(source.identity[0]) != source.image
            or mac.pixels(self.frame.identity[0]) != self.frame.image
        ):
            raise ChangedPixels(STALE)
        validate()
        mouse(q.kCGEventLeftMouseDown, start, 1)
        try:
            time.sleep(0.18)
            # Let the source start its native drag session before entering the
            # destination. Never send motion to intervening windows.
            for step in steps:
                guard(step, started=True)
                mouse(q.kCGEventLeftMouseDragged, step, 1)
                time.sleep(0.055)
            # Drag entry and drag update are separate events in native apps.
            for _ in range(3):
                validate(started=True)
                mouse(q.kCGEventLeftMouseDragged, end, 1)
                time.sleep(0.09)
            validate(started=True)
            release = end
        except ValueError as exc:
            raise InterruptedError(
                "Drag interrupted. Inspect both windows before attempting another drop."
            ) from exc
        finally:
            mouse(q.kCGEventLeftMouseUp, release, 1)
