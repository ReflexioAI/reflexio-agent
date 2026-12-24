"""One short-lived local window share. No journal, filesystem or remote frame cache."""

import base64
import importlib
import sys
import threading
import time
from collections import Counter
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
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
        self.page = mac_control.WebDocument(mac, window) if app in mac_control.BROWSERS else None
        self.lock = threading.RLock()
        self.closed = False
        self.expiry = time.monotonic() + 3
        self.panel = []
        self.last_input = inputs(mac)
        self.point_until = 0.0
        self.point: list[float] | None = None
        self.digest = ""
        self.changed = 0.0
        self.session = ""
        self.latest = None

    def close(self):
        self.closed = True
        self.point = None
        self.latest = None

    def check(self):
        if self.closed or time.monotonic() >= self.expiry:
            self.close()
            raise InterruptedError(EXPIRED)

    def validate(self):
        self.check()
        mac = self.mac
        if self.page:
            try:
                self.page.check(mac, active=True)
                if self.rules.website_decision(self.page.site) == "block":
                    raise ValueError(EXPIRED)
            except ValueError as exc:
                self.close()
                raise InterruptedError(EXPIRED) from exc
        state = mac.quartz.CGSessionCopyCurrentDictionary()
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
        ):
            self.close()
            raise InterruptedError(EXPIRED)
        self.check_input()

    def check_input(self):
        self.check()
        current = inputs(self.mac)
        if takeover(self.mac, self.last_input, current, self.panel):
            self.close()
            raise InterruptedError(EXPIRED)
        self.last_input = current

    def sample(self, *, preview=False):
        with self.lock:
            try:
                self.validate()
                if preview and self.latest and time.monotonic() - self.latest[0] < 0.3:
                    return self.latest[1], self.digest
                image = self.mac.pixels(self.identity[0])
                if len(image) > 4_000_000:
                    raise ValueError("Choose a smaller window.")
                self.validate()
                digest = sha256(image).hexdigest()
                if digest != self.digest:
                    self.digest = digest
                    self.changed = time.monotonic()
                    self.point = None
                if not preview:
                    self.latest = time.monotonic(), image
                self.check()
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
        width, height = self.point[2:] or (0, 0)
        dx, dy = width * b["Width"] / 200, height * b["Height"] / 200

        def overlaps(left, top, w, h):
            return x + dx >= left and x - dx < left + w and y + dy >= top and y - dy < top + h

        if self.panel and overlaps(*self.panel[:4]):
            return None
        q = self.mac.quartz
        for info in q.CGWindowListCopyWindowInfo(q.kCGWindowListOptionOnScreenOnly, 0):
            if info["kCGWindowLayer"] != 0:
                continue
            rect = info["kCGWindowBounds"]
            if overlaps(rect["X"], rect["Y"], rect["Width"], rect["Height"]):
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
            image, digest = self.sample(preview=True)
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
        self.history: list[tuple[float, str, bytes]] = []
        self.watching = False
        self.due = 0.0
        self.settle_until = 0.0

    def tick(self):
        self.share.check_input()
        if time.monotonic() < self.due:
            return
        image, digest = self.share.sample()
        if self.watching and (not self.history or self.history[-1][1] != digest):
            self.history.append((time.monotonic(), digest, image))
            # Preserve the reveal and the latest movement. Evict the least
            # separated interior sample instead of losing the start of a watch.
            frames = self.history
            while len(frames) > 8 or sum(len(f[2]) for f in frames) > 12_000_000:
                index = min(
                    range(1, len(frames) - 1),
                    key=lambda i: frames[i + 1][0] - frames[i - 1][0],
                    default=0,
                )
                del frames[index]
        self.due = time.monotonic() + (0.12 if self.watching else 0.28)

    @contextmanager
    def tracking(self):
        """Observe locally even while waiting for a model. Only the UI renews consent."""
        stop = threading.Event()

        def capture():
            try:
                pool = (
                    importlib.import_module("objc").autorelease_pool
                    if sys.platform == "darwin"
                    else nullcontext
                )
                while not stop.wait(0.025):
                    with pool(), self.share.lock:
                        if stop.is_set():
                            return
                        self.tick()
            except Exception:
                self.share.close()

        worker = threading.Thread(target=capture, daemon=True)
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join()
            self.share.latest = None
            self.history.clear()

    def watch(self, ms, check):
        with self.share.lock:
            self.history.clear()
            self.watching = True
            self.due = 0.0
        end = time.monotonic() + ms / 1000
        while (remaining := end - time.monotonic()) > 0:
            check()
            self.share.check()
            time.sleep(min(0.05, remaining))
        # The last animation may have restarted the window border fade.
        self.settle_until = max(self.settle_until, self.share.changed + 1.05)

    def views(self, actionable, limit):
        """Only the final image is actionable. Discard older samples after one decision."""
        with self.share.lock:
            self.watching = False
            frames = list(self.history)
            self.history.clear()
        image = self.observe()
        bounds = self.share.identity[1]
        edge = max(bounds["Width"], bounds["Height"])
        scale = self.share.mac.thumbnail
        now = time.monotonic()
        if frames and frames[-1][1] == self.revision:
            frames.pop()
        recent = []
        for index, (at, _, pixels) in enumerate(frames):
            until = frames[index + 1][0] if index + 1 < len(frames) else self.share.changed
            if until - at >= 0.1 and now - at <= 7:
                recent.append((round((now - at) * 1000), pixels))
        if limit <= 1:
            recent = recent[-1:] if limit else []
        elif len(recent) > limit:
            recent = [recent[round(i * (len(recent) - 1) / (limit - 1))] for i in range(limit)]
        size = 720 if len(recent) > 2 else 960
        views = [(age, scale(data, size) if edge > size else data) for age, data in recent]
        if not actionable and edge > 1440:
            image = scale(image, 1440)
        self.share.check()
        return [*views, (0, image)]

    def pointer_changed(self):
        # AX hit tests and foreground changes can redraw the macOS window
        # borders for one second. This overlaps the post-action capture.
        self.settle_until = time.monotonic() + 1.15

    def observe(self):
        while self.settle_until > time.monotonic():
            self.share.check()
            time.sleep(0.05)
        deadline = time.monotonic() + 0.55
        while True:
            image, self.revision = self.share.sample()
            now = time.monotonic()
            if now >= deadline or now - self.share.changed >= 0.16:
                return image
            time.sleep(0.08)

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


@dataclass(frozen=True)
class VoiceFocus:
    """Local identity at speech onset. Never persist titles, URLs or field contents."""

    app: str
    pid: int
    window: object
    field: object
    selection: list | None
    page: mac_control.WebDocument | None = None
    document: bytes = b""

    @staticmethod
    def identity(mac, window):
        # Native editors can switch documents without replacing the AX window.
        return sha256(
            repr((mac.get(window, "Document"), mac.get(window, "Title"))).encode()
        ).digest()

    @classmethod
    def capture(cls, mac, running, rules):
        owner = mac.get(mac.ax.AXUIElementCreateSystemWide(), "FocusedApplication")
        if not owner:
            return None
        error, pid = mac.ax.AXUIElementGetPid(owner, None)
        app = next((name for name, p in running.items() if p == pid), "")
        if error or not app or app in WECHAT_APPS:
            return None
        window = mac.get(owner, "FocusedWindow")
        field = mac.get(owner, "FocusedUIElement")
        if not window or not field or mac.get(field, "Subrole") == "AXSecureTextField":
            return None
        page = mac_control.WebDocument(mac, window) if app in mac_control.BROWSERS else None
        if page and rules.website_decision(page.site) == "block":
            return None
        return cls(app, pid, window, field, mac.selection(field), page, cls.identity(mac, window))

    def verify(self, mac, *, prompted=False):
        if self.page:
            self.page.check(mac, active=True)
        owner = mac.ax.AXUIElementCreateApplication(self.pid)
        # Clicking an explicit review in the Mac app can activate Reflexio.
        # Only a targeted AX action can tolerate that change. The original
        # window, field and selection must still match, even after approval.
        front = mac.get(owner, "Frontmost")
        if not front and prompted:
            reviewers = mac.kit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(
                "ai.reflexio.agent"
            )
            front = any(
                mac.get(mac.ax.AXUIElementCreateApplication(app.processIdentifier()), "Frontmost")
                for app in reviewers
            )
        if (
            not front
            or mac.get(owner, "FocusedWindow") != self.window
            or (self.document and self.document != self.identity(mac, self.window))
            or mac.get(owner, "FocusedUIElement") != self.field
            or mac.get(self.field, "Subrole") == "AXSecureTextField"
            or mac.selection(self.field) != self.selection
        ):
            raise InterruptedError("Focus changed. Ask again with the intended field selected.")


class Windows:
    def __init__(self, rules):
        self.rules = rules
        self.lock = threading.RLock()
        self.choices = {}
        self.active = None
        self.key = ""
        self.focus = None

    def take_focus(self, key, session):
        with self.lock:
            if self.focus and self.focus[:2] == (key, session):
                _, _, expiry, focus = self.focus
                self.focus = None
                if time.monotonic() < expiry:
                    return focus
            return None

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
            if action == "focus":
                self.focus = None
                if self.active or not self.rules.mac_allowed(key) or mac_control.desktop_locked():
                    return {}
                if not mac_control.access().get("accessibility"):
                    return {}
                mac = mac_control.Mac()
                blocked = self.rules.read()["apps"]
                running = {
                    name: pid
                    for name, pid in mac.running().items()
                    if name != "Reflexio Agent" and blocked.get(name) != "block"
                }
                # Only the local client receives vocabulary, never the model.
                result: dict = {"apps": list(running)}
                try:
                    focus = VoiceFocus.capture(mac, running, self.rules)
                except ValueError:
                    # The focused app can decline AX while speech is starting.
                    # Named tasks and conversation still work.
                    return result
                if focus:
                    token = uuid4().hex
                    self.focus = (token, key, time.monotonic() + 45, focus)
                    result["key"] = token
                    result["app"] = focus.app
                return result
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
