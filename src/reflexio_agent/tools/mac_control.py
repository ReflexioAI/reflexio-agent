"""Public macOS accessibility APIs. Never inject global input or read the clipboard."""

import importlib
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

from reflexio_agent.configuration.permissions import (
    SUPPORTED_APPS,
    WECHAT_APPS,
    app_path,
    discover_apps,
    running_bundles,
    website_origin,
)

BUNDLES = {
    **dict.fromkeys(WECHAT_APPS, "com.tencent.xinWeChat"),
    "Notion": "notion.id",
    "TextEdit": "com.apple.TextEdit",
    "Notes": "com.apple.Notes",
    "Calendar": "com.apple.iCal",
    "Calculator": "com.apple.calculator",
    "Reminders": "com.apple.reminders",
}


def validate_bundle(name):
    import plistlib

    path = app_path(name)
    with (path / "Contents/Info.plist").open("rb") as source:
        metadata = plistlib.load(source)
        if (
            path.is_symlink()
            or not isinstance(metadata, dict)
            or metadata.get("CFBundleIdentifier") != BUNDLES[name]
        ):
            raise ValueError("Check the installed app and try again.")


# Never let the native input tool act as its own approver. Check the running
# bundle identity even when the application has been renamed.
OWNER_ONLY = {
    "ai.reflexio.agent",
    "com.apple.SecurityAgent",
    "com.apple.keychainaccess",
    "com.apple.Passwords",
}

BROWSERS = {
    "Google Chrome",
    "Google Chrome Canary",
    "Google Chrome for Testing",
    "Chromium",
    "Safari",
    "Safari Technology Preview",
    "Firefox",
    "Brave Browser",
    "Microsoft Edge",
    "Arc",
    "Vivaldi",
    "Opera",
    "Orion",
    "Zen",
}


def default_browser():
    kit = importlib.import_module("AppKit")
    handler = kit.NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(
        kit.NSURL.URLWithString_("https://example.com/")
    )
    if handler:
        path = Path(handler.path()).resolve()
        if discover_apps().get(path.stem) == path:
            return path.stem
    raise ValueError("Ask which web browser to use.")


def same_address(actual: str, expected: str) -> bool:
    # For launch confirmation only. Preserve path, query and fragment boundaries,
    # including escaped delimiters, and keep document identity checks exact.
    def address(url):
        parts = urlsplit(url)
        return website_origin(url), tuple(
            quote(value, safe="/%:@!$&'()*+,;=?")
            for value in (parts.path or "/", parts.query, parts.fragment)
        )

    try:
        return address(actual) == address(expected)
    except ValueError:
        return False


class WebDocument:
    """Pin a visible browser document, never a tab inferred from its title."""

    def __init__(self, mac, window):
        self.window = window
        self.url = str(mac.get(window, "Document") or "")
        try:
            self.site = website_origin(self.url)
        except ValueError:
            raise ValueError(
                "Open an HTTP or HTTPS page in a normal browser window first."
            ) from None
        self.root = self.active_root(mac)
        self.check(mac)

    def active_root(self, mac):
        root = self.find_area(mac, self.window, self.url)
        if root is None:
            raise ValueError("Cannot verify the active browser page. Ask to show the page.")
        return root

    @staticmethod
    def find_area(mac, window, url, *, safari=False):
        # Find the displayed web area without reading tabs, address fields or page text.
        pending = [window]
        for _ in range(200):
            if not pending:
                break
            item = pending.pop()
            role = mac.get(item, "Role")
            if role == "AXWebArea":
                actual = str(mac.get(item, "URL"))
                if actual == url or (safari and same_address(actual, url)):
                    return item
                continue
            if role == "AXTabGroup" and not safari:
                continue
            if role not in {"AXToolbar", "AXMenu", "AXButton", "AXRadioButton"}:
                pending.extend(reversed((mac.get(item, "Children") or [])[:200]))
        return None

    def check(self, mac, *, active=False):
        if (
            str(mac.get(self.window, "Document")) != self.url
            or str(mac.get(self.root, "URL")) != self.url
            or mac.get(self.root, "Window") != self.window
            or (active and self.active_root(mac) != self.root)
        ):
            raise ValueError("Browser page changed. Inspect the current page before continuing.")


def desktop_state():
    if sys.platform != "darwin":
        return "unlocked"
    try:
        state = importlib.import_module("Quartz").CGSessionCopyCurrentDictionary()
        if state and state.get("kCGSSessionOnConsoleKey", False):
            return "locked" if state.get("CGSSessionScreenIsLocked") else "unlocked"
    except Exception:
        pass
    return "unavailable"


def desktop_locked():
    return desktop_state() != "unlocked"


def access():
    if sys.platform != "darwin":
        return {}
    return {
        "accessibility": importlib.import_module("ApplicationServices").AXIsProcessTrusted(),
        "capture": importlib.import_module("Quartz").CGPreflightScreenCaptureAccess(),
    }


class Mac:
    def __init__(self):
        self.ax = importlib.import_module("ApplicationServices")
        self.kit = importlib.import_module("AppKit")
        self.quartz = importlib.import_module("Quartz")

    def running(self):
        apps = {}
        for name in SUPPORTED_APPS:
            for app in self.kit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(
                BUNDLES[name]
            ):
                if app.bundleURL().path() == str(app_path(name)):
                    apps[name] = app.processIdentifier()
        extra = discover_apps()
        for path, app in running_bundles():
            name = path.stem
            identity = app.bundleIdentifier()
            if (
                extra.get(name) == path
                and identity not in BUNDLES.values()
                and identity not in OWNER_ONLY
            ):
                apps[name] = app.processIdentifier()
        return apps

    def get(self, item, key):
        self.ax.AXUIElementSetMessagingTimeout(item, 0.5)
        error, value = self.ax.AXUIElementCopyAttributeValue(item, "AX" + key, None)
        if error == -25204:  # kAXErrorCannotComplete
            # A busy app can miss the first read. Never replay an input.
            self.ax.AXUIElementSetMessagingTimeout(item, 1.5)
            try:
                error, value = self.ax.AXUIElementCopyAttributeValue(item, "AX" + key, None)
            finally:
                self.ax.AXUIElementSetMessagingTimeout(item, 0.5)
            if error == -25204:
                raise ValueError("App did not respond. Inspect before retrying any action.")
        return None if error else value

    def selection(self, item):
        value = self.get(item, "SelectedTextRange")
        if value is not None:
            valid, span = self.ax.AXValueGetValue(value, self.ax.kAXValueCFRangeType, None)
            if valid:
                return list(span)
        return None

    def windows(self, pid):
        app = self.ax.AXUIElementCreateApplication(pid)
        return list(self.get(app, "Windows") or [])[:32]

    def shows_url(self, name, url):
        pid = self.running().get(name)
        if not pid:
            return False
        app = self.ax.AXUIElementCreateApplication(pid)
        window = self.get(app, "FocusedWindow")
        if not window or not self.get(app, "Frontmost"):
            return False
        document = self.get(window, "Document")
        # Safari exposes the active address on its web area inside the tab
        # group. Only confirm the requested address, never grant page access.
        if not document and name in {"Safari", "Safari Technology Preview"}:
            area = WebDocument.find_area(self, window, url, safari=True)
            return area is not None and self.get(area, "Window") == window
        return bool(document) and same_address(str(document), url)

    def request_web_controls(self, pid):
        # Chromium's basic tree can report AXPress success without acting.
        # Request its full accessibility tree. Check actual support before input.
        app = self.ax.AXUIElementCreateApplication(pid)
        if self.get(app, "EnhancedUserInterface") is False:
            self.ax.AXUIElementSetAttributeValue(app, "AXEnhancedUserInterface", True)

    def act(self, item, op, value):
        if op == "focus":
            error = self.ax.AXUIElementSetAttributeValue(item, "AXFocused", True)
        elif op in ("set_value", "insert_text"):
            key = "AXValue" if op == "set_value" else "AXSelectedText"
            error = self.ax.AXUIElementSetAttributeValue(item, key, value)
        else:
            action = {
                "press": "AXPress",
                "scroll_up": "AXScrollUp",
                "scroll_down": "AXScrollDown",
                "raise": "AXRaise",
            }[op]
            error = self.ax.AXUIElementPerformAction(item, action)
        if error:
            raise ValueError(f"AX error {error}. Inspect before retrying. Use a supported control.")

    def frame(self, item):
        value = self.get(item, "Frame")
        if value is not None:
            valid, frame = self.ax.AXValueGetValue(value, self.ax.kAXValueCGRectType, None)
            if valid:
                return frame
        return None

    def visible(self, parent, item):
        viewport = self.frame(parent)
        frame = self.frame(item)
        return bool(viewport and frame and self.quartz.CGRectIntersectsRect(viewport, frame))

    def actions(self, item):
        error, names = self.ax.AXUIElementCopyActionNames(item, None)
        return None if error else list(names)

    def bring_forward(self, pid, window):
        app = self.kit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if not app or not app.activateWithOptions_(0):
            raise ValueError("Bring the requested app to the front first.")
        self.act(window, "raise", None)

    def scroll_list(self, pid, item, direction, check):
        # Some virtual lists report AXScrollUp success without moving. Send a
        # single wheel event only when the exact approved list is under the point.
        position = self.get(item, "Position")
        size = self.get(item, "Size")
        if not position or not size:
            raise ValueError("Cannot locate the list.")
        origin = self.ax.AXValueGetValue(position, 1, None)[1]
        bounds = self.ax.AXValueGetValue(size, 2, None)[1]
        point = (origin.x + bounds.width / 2, origin.y + bounds.height / 2)
        q = self.quartz
        pixels = max(1, int(bounds.height * 0.68))
        event = q.CGEventCreateScrollWheelEvent(
            None, 0, 1, pixels if direction == "older" else -pixels
        )
        q.CGEventSetLocation(event, point)
        check()
        self.verify_hit(pid, item, point)
        q.CGEventPost(q.kCGHIDEventTap, event)

    def verify_hit(self, pid, item, point):
        hit = self.ax.AXUIElementCopyElementAtPosition(
            self.ax.AXUIElementCreateSystemWide(), *point, None
        )[1]
        for _ in range(10):
            if hit is None or hit == item:
                break
            hit = self.get(hit, "Parent")
        if (
            hit != item
            or self.kit.NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier()
            != pid
        ):
            raise ValueError("Target is covered or focus changed. No input sent.")

    def click_result(self, pid, item, check, confirm):
        frame = self.frame(item)
        if not frame:
            raise ValueError("Cannot locate the search result.")
        point = (frame.origin.x + frame.size.width / 2, frame.origin.y + frame.size.height / 2)
        q = self.quartz
        events = [
            q.CGEventCreateMouseEvent(None, kind, point, q.kCGMouseButtonLeft)
            for kind in (q.kCGEventLeftMouseDown, q.kCGEventLeftMouseUp)
        ]
        check()
        self.verify_hit(pid, item, point)
        confirm()
        for event in events:
            q.CGEventPost(q.kCGHIDEventTap, event)

    def identify(self, pid, window):
        # Only capture an unambiguous single window owned by this application.
        pos = self.get(window, "Position")
        dimensions = self.get(window, "Size")
        if not pos or not dimensions:
            raise ValueError("Window bounds unavailable. Inspect again.")
        position = self.ax.AXValueGetValue(pos, 1, None)[1]
        size = self.ax.AXValueGetValue(dimensions, 2, None)[1]
        bounds = dict(X=position.x, Y=position.y, Width=size.width, Height=size.height)
        q = self.quartz
        matches = [
            info
            for info in q.CGWindowListCopyWindowInfo(q.kCGWindowListOptionAll, 0)
            if info["kCGWindowOwnerPID"] == pid
            and info["kCGWindowLayer"] == 0
            and dict(info["kCGWindowBounds"]) == bounds
        ]
        # Chromium adds the app name to its Accessibility title while Quartz
        # reports the bare tab title. Still require a unique PID and exact bounds.
        info = matches[0] if len(matches) == 1 else {}
        title, owner = info.get("kCGWindowName"), info.get("kCGWindowOwnerName")
        titles = [title]
        if owner in ("Google Chrome", "Google Chrome for Testing", "Chromium"):
            titles.append(f"{title} - {owner}")
        if (
            not info.get("kCGWindowIsOnscreen")
            or not title
            or self.get(window, "Title") not in titles
            or self.get(window, "Minimized")
        ):
            raise ValueError("Show the window with unique bounds and inspect again.")
        return matches[0]["kCGWindowNumber"], bounds

    def capture(self, pid, window):
        number, _ = self.identify(pid, window)
        return self.pixels(number)

    def pixels(self, number):
        q = self.quartz
        image = q.CGWindowListCreateImage(
            q.CGRectNull,
            q.kCGWindowListOptionIncludingWindow,
            number,
            q.kCGWindowImageBoundsIgnoreFraming | q.kCGWindowImageNominalResolution,
        )
        if not image:
            raise ValueError("Window capture failed. Check screen recording access.")
        return self.png(image)

    def thumbnail(self, data, edge):
        """Scale a copy for inference only. Keep native pixels for frame guards."""
        q = self.quartz
        source = q.CGImageSourceCreateWithData(data, None)
        image = q.CGImageSourceCreateThumbnailAtIndex(
            source,
            0,
            {
                q.kCGImageSourceCreateThumbnailFromImageAlways: True,
                q.kCGImageSourceThumbnailMaxPixelSize: edge,
            },
        )
        if not image:
            raise ValueError("Could not scale the shared window.")
        return self.png(image)

    def png(self, image):
        bitmap = self.kit.NSBitmapImageRep.alloc().initWithCGImage_(image)
        return bytes(
            bitmap.representationUsingType_properties_(self.kit.NSBitmapImageFileTypePNG, {})
        )
