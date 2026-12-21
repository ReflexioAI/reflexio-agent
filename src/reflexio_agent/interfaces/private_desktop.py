"""Human-only desktop access. Frames and input stay out of agent sessions."""

import base64
import hashlib
import secrets
import threading
import time

from reflexio_agent.tools import mac_control, visual
from reflexio_agent.tools.live_window import inputs


def readiness():
    permissions = mac_control.access()
    for kind in ("accessibility", "capture"):
        if not permissions.get(kind):
            return kind
    return "locked" if mac_control.desktop_locked() else "ready"


class ControlStopped(InterruptedError):
    """Local activity or a change of display invalidated the remote view."""


class MacDisplay:
    """Use the same responsible process and privacy grants as Computer Use."""

    def __init__(self):
        self.mac = mac_control.Mac()
        self.q = self.mac.quartz
        self.bounds = self.display()
        self.last_input = inputs(self.mac)

    def display(self):
        display = self.q.CGMainDisplayID()
        return display, self.q.CGDisplayBounds(display)

    def check(self):
        if self.display() != self.bounds:
            raise ControlStopped("display")
        if inputs(self.mac) != self.last_input:
            raise ControlStopped("local")

    def capture(self):
        q = self.q
        image = q.CGWindowListCreateImage(
            self.bounds[1],
            q.kCGWindowListOptionOnScreenOnly,
            q.kCGNullWindowID,
            q.kCGWindowImageNominalResolution,
        )
        if not image:
            raise InterruptedError
        kit = self.mac.kit
        bitmap = kit.NSBitmapImageRep.alloc().initWithCGImage_(image)
        return bytes(
            bitmap.representationUsingType_properties_(
                kit.NSBitmapImageFileTypeJPEG, {kit.NSImageCompressionFactor: 0.64}
            )
        )

    def perform(self, command):
        q = self.q
        kind = command["kind"]
        if kind in ("tap", "double", "scroll"):
            x, y = command["x"], command["y"]
            if not (0 <= x < 1 and 0 <= y < 1):
                raise ValueError
            rect = self.bounds[1]
            point = (rect.origin.x + x * rect.size.width, rect.origin.y + y * rect.size.height)
            if kind == "scroll":
                delta = command["delta"]
                if type(delta) is not int or not -600 <= delta <= 600:
                    raise ValueError
                event = q.CGEventCreateScrollWheelEvent(None, q.kCGScrollEventUnitPixel, 1, delta)
                q.CGEventSetLocation(event, point)
                q.CGEventPost(q.kCGSessionEventTap, event)
            else:
                mouse = visual.mouse_events(q, q.kCGMouseButtonLeft, 0)
                for count in range(1, 3 if kind == "double" else 2):
                    mouse(q.kCGEventLeftMouseDown, point, count)
                    mouse(q.kCGEventLeftMouseUp, point, count)
        else:
            if kind == "text":
                text = command["text"]
                if not isinstance(text, str) or len(text) > 10:
                    raise ValueError
                key, _, text = visual.keyboard({"op": "type", "text": text})[0]
            elif kind in ("return", "tab", "backspace", "escape", "up", "down", "left", "right"):
                key, _, text = visual.keyboard({"op": "key", "key": kind})[0]
            else:
                raise ValueError
            for down in (True, False):
                event = q.CGEventCreateKeyboardEvent(None, key, down)
                q.CGEventSetFlags(event, 0)
                if text:
                    q.CGEventKeyboardSetUnicodeString(
                        event, len(text.encode("utf-16-le")) // 2, text
                    )
                q.CGEventPost(q.kCGSessionEventTap, event)


class PrivateDesktop:
    """One short lease, owned by one user-verified device. Never queue input."""

    duration = 300

    def __init__(self):
        self.lock = threading.RLock()
        self.close()

    def close(self):
        with self.lock:
            self.lease = ""
            self.screen = None
            self.access = ""
            self.grant = ""
            self.digest = b""
            self.sequence = 0
            self.last_poll = False

    def active(self, owner):
        with self.lock:
            if self.lease and (
                time.monotonic() >= self.expires or owner.desktop_grant(self.access) != self.grant
            ):
                self.close()
            return bool(self.lease)

    def begin(self, owner, access, grant):
        with self.lock:
            # A lost start reply leaves the phone without a lease. Fresh passkey
            # verification may replace only its own still-unused connection.
            if self.active(owner) and (self.access != access or self.sequence):
                return {"state": "busy"}
            state = readiness()
            if state != "ready":
                return {"state": state}
            if not grant or owner.desktop_grant(access) != grant:
                raise PermissionError
            self.screen = MacDisplay()
            self.access, self.grant = access, grant
            self.lease = secrets.token_urlsafe(32)
            self.deadline = time.monotonic() + self.duration
            # Slow uplinks can delay the initial response after verification.
            # Input stays disabled until the client has received a frame.
            self.expires = time.monotonic() + 30
            return {"state": "connected", "lease": self.lease}

    def update(self, owner, access, args):
        with self.lock:
            if not self.active(owner) or access != self.access or args.get("lease") != self.lease:
                return {"state": "ended"}
            if args["action"] == "end":
                self.close()
                return {"state": "ended"}
            try:
                screen = self.screen
                if not screen:
                    raise InterruptedError
                state = readiness()
                if state != "ready":
                    self.close()
                    return {"state": state}
                screen.check()
                # A lost read may have reached the Mac. Allow one missing reply
                # only for a fresh, input-free capture after another read.
                sequence = args.get("sequence")
                refresh = args.get("refresh") is True
                if args["action"] != "frame" or type(sequence) is not int:
                    raise ValueError
                if refresh and "input" in args:
                    raise ValueError
                if sequence != self.sequence and not (
                    refresh and self.last_poll and sequence == self.sequence - 1
                ):
                    raise ValueError
                if command := args.get("input"):
                    if not self.sequence or time.monotonic() - self.last_frame > 3:
                        raise InterruptedError
                    screen.perform(command)
                image = screen.capture()
                screen.check()
                if not image or not self.active(owner) or mac_control.desktop_locked():
                    raise InterruptedError
                self.sequence += 1
                self.last_poll = "input" not in args
                self.last_frame = time.monotonic()
                self.expires = min(self.deadline, self.last_frame + 12)
                digest = hashlib.sha256(image).digest()
                frame = base64.b64encode(image).decode() if refresh or digest != self.digest else ""
                self.digest = digest
                return {"state": "connected", "sequence": self.sequence, "image": frame}
            except ControlStopped as stopped:
                self.close()
                return {"state": str(stopped)}
            except Exception:
                # Delivery may be uncertain. End rather than re-issue the gesture.
                self.close()
                return {"state": "interrupted"}
