"""One short-lived local window share. No journal, filesystem or remote frame cache."""

import base64
import threading
import time
from collections import Counter
from hashlib import sha256
from uuid import uuid4

from reflexio_agent.configuration.permissions import WECHAT_APPS
from reflexio_agent.tools import mac_control

EXPIRED = "Window sharing paused. Select the window again."
CHANGED = "The shared window changed. Check the new view and ask again."


def inputs(mac):
    q = mac.quartz
    count = q.CGEventSourceCounterForEventType
    return tuple(
        count(q.kCGEventSourceStateHIDSystemState, kind)
        for kind in (
            q.kCGEventMouseMoved,
            q.kCGEventLeftMouseDown,
            q.kCGEventRightMouseDown,
            q.kCGEventOtherMouseDown,
            q.kCGEventLeftMouseDragged,
            q.kCGEventRightMouseDragged,
            q.kCGEventOtherMouseDragged,
            q.kCGEventFlagsChanged,
            q.kCGEventScrollWheel,
            q.kCGEventKeyDown,
        )
    )


def takeover(mac, previous, current, panel):
    if previous == current:
        return False
    if not panel or not panel[4]:
        return True
    # A focus change between polls (e.g. Command-Tab) invalidates the exemption.
    if not 0 < panel[4] < 2**31 or not mac.get(
        mac.ax.AXUIElementCreateApplication(panel[4]), "Frontmost"
    ):
        return True
    if previous[:-1] == current[:-1]:
        return False
    x, y, width, height = panel[:4]
    point = mac.quartz.CGEventGetLocation(mac.quartz.CGEventCreate(None))
    return not (x <= point.x < x + width and y <= point.y < y + height)


class Share:
    """A selection cannot silently migrate to a different window or process."""

    def __init__(self, mac, rules, app, pid, window, identity, title):
        self.mac, self.rules = mac, rules
        self.app, self.pid, self.window = app, pid, window
        self.identity = identity
        self.title = title
        self.lock = threading.RLock()
        self.closed = False
        self.expiry = time.monotonic() + 3
        self.panel = []
        self.last_input = inputs(mac)
        self.point_until = 0.0
        self.point = None
        self.digest = ""
        self.changed = 0.0
        self.session = ""

    def close(self):
        self.closed = True
        self.point = None

    def check(self):
        if self.closed or time.monotonic() >= self.expiry:
            raise InterruptedError(EXPIRED)

    def validate(self):
        self.check()
        mac = self.mac
        state = mac.quartz.CGSessionCopyCurrentDictionary()
        current = inputs(mac)
        access = mac_control.access()
        if (
            not state
            or state.get("CGSSessionScreenIsLocked")
            or not state.get("kCGSSessionOnConsoleKey", True)
            or not access.get("capture")
            or not access.get("accessibility")
            or mac.get(self.window, "Title") != self.title
            or self.rules.read()["apps"].get(self.app) == "block"
            or mac.running().get(self.app) != self.pid
            or self.window not in mac.windows(self.pid)
            or mac.identify(self.pid, self.window) != self.identity
            or takeover(mac, self.last_input, current, self.panel)
        ):
            self.close()
            raise InterruptedError(EXPIRED)
        self.last_input = current

    def sample(self):
        with self.lock:
            try:
                self.validate()
                image = self.mac.pixels(self.identity[0])
                if len(image) > 4_000_000:
                    raise ValueError("Choose a smaller window.")
                self.validate()
                digest = sha256(image).hexdigest()
                if digest != self.digest:
                    self.digest = digest
                    self.changed = time.monotonic()
                    self.point = None
                return image, digest
            except Exception:
                self.close()
                raise

    def visible_point(self):
        if not self.point or time.monotonic() >= self.point_until:
            return None
        number, b = self.identity
        x = b["X"] + self.point[0] * b["Width"] / 100
        y = b["Y"] + self.point[1] * b["Height"] / 100
        if self.panel:
            left, top, width, height = self.panel[:4]
            if left <= x < left + width and top <= y < top + height:
                return None
        q = self.mac.quartz
        for info in q.CGWindowListCopyWindowInfo(q.kCGWindowListOptionOnScreenOnly, 0):
            if info["kCGWindowLayer"] != 0:
                continue
            rect = info["kCGWindowBounds"]
            if 0 <= x - rect["X"] < rect["Width"] and 0 <= y - rect["Y"] < rect["Height"]:
                if info["kCGWindowNumber"] == number:
                    return self.point
                break
        self.point = None
        return None

    def poll(self, panel, previous):
        with self.lock:
            if len(panel) not in (0, 5) or not all(type(v) is int for v in panel):
                raise ValueError(EXPIRED)
            self.panel = panel
            image, digest = self.sample()
            self.check()
            self.expiry = time.monotonic() + 3
            bounds = self.identity[1]
            result = {
                "revision": digest,
                "point": self.visible_point(),
                "bounds": [bounds[k] for k in ("X", "Y", "Width", "Height")],
            }
            if previous != digest:
                result["image"] = base64.b64encode(image).decode()
            return result

    def bind(self, session):
        with self.lock:
            self.check()
            if self.session and self.session != session:
                raise ValueError(EXPIRED)
            self.session = session
            self.point = None
            return LiveTurn(self)


class LiveTurn:
    def __init__(self, share):
        self.share = share
        self.revision = ""

    def observe(self):
        # AX inspection can briefly redraw the titlebar. Let transient changes
        # settle before inference, but never weaken the pre-action comparison.
        deadline = time.monotonic() + 1.6
        while True:
            image, self.revision = self.share.sample()
            now = time.monotonic()
            if now >= deadline or now - self.share.changed >= 1:
                return image
            time.sleep(0.2)

    def unchanged(self):
        return self.share.sample()[1] == self.revision

    def verify(self):
        if not self.unchanged():
            raise InterruptedError(CHANGED)

    def mark(self, point):
        with self.share.lock:
            self.verify()
            self.share.point = point
            self.share.point_until = time.monotonic() + 8


class Windows:
    def __init__(self, rules):
        self.rules = rules
        self.lock = threading.RLock()
        self.choices = {}
        self.active = None
        self.key = ""

    def choices_for(self, mac):
        access = mac_control.access()
        if not access.get("accessibility") or not access.get("capture"):
            raise ValueError("Check Accessibility and Screen Recording in Permissions.")
        choices = {}
        for app, pid in mac.running().items():
            if app in WECHAT_APPS or self.rules.read()["apps"].get(app) == "block":
                continue
            try:
                windows = mac.windows(pid)
            except ValueError:
                continue
            for window in windows:
                try:
                    identity = mac.identify(pid, window)
                    key = uuid4().hex
                    choices[key] = (app, pid, window, identity, mac.get(window, "Title"))
                except ValueError:
                    continue
        self.choices = choices
        counts = Counter((app, title) for app, _, _, _, title in choices.values())
        result = []
        for key, (app, _, _, identity, title) in choices.items():
            label = f"{app} — {title}"
            if counts[app, title] > 1:
                b = identity[1]
                label += f" ({b['Width']:g}×{b['Height']:g} at {b['X']:g}, {b['Y']:g})"
            result.append({"id": key, "title": label})
        return result

    def current(self, key):
        with self.lock:
            if not self.active or key != self.key:
                raise ValueError(EXPIRED)
            return self.active

    def request(self, action, key="", panel=None, revision=""):
        with self.lock:
            if action == "list":
                return self.choices_for(mac_control.Mac())
            if action == "start":
                if key not in self.choices:
                    raise ValueError(EXPIRED)
                app, pid, window, identity, title = self.choices[key]
                mac = mac_control.Mac()
                if mac.get(window, "Title") != title:
                    raise ValueError(CHANGED)
                if self.active:
                    self.active.close()
                self.active = Share(mac, self.rules, app, pid, window, identity, title)
                self.key = uuid4().hex
                return {"key": self.key}
            share = self.current(key)
            if action == "stop":
                share.close()
                self.active = None
                return {}
            if action != "poll":
                raise ValueError(EXPIRED)
        return share.poll(panel or [], revision)
