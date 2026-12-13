"""Public macOS accessibility APIs. Never inject global input or read the clipboard."""

import importlib
import sys

from reflexio_agent.configuration.permissions import SUPPORTED_APPS

BUNDLES = {
    "TextEdit": "com.apple.TextEdit",
    "Notes": "com.apple.Notes",
    "Calendar": "com.apple.iCal",
    "Calculator": "com.apple.calculator",
    "Reminders": "com.apple.reminders",
}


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
                if app.bundleURL().path() == f"/System/Applications/{name}.app":
                    apps[name] = app.processIdentifier()
        return apps

    def get(self, item, key):
        self.ax.AXUIElementSetMessagingTimeout(item, 0.5)
        error, value = self.ax.AXUIElementCopyAttributeValue(item, "AX" + key, None)
        if error == -25204:  # kAXErrorCannotComplete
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

    def act(self, item, op, value):
        if op in ("set_value", "insert_text"):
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

    def capture(self, pid, window):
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
        if (
            len(matches) != 1
            or not matches[0].get("kCGWindowIsOnscreen")
            or not matches[0].get("kCGWindowName")
            or matches[0]["kCGWindowName"] != self.get(window, "Title")
            or self.get(window, "Minimized")
        ):
            raise ValueError("Show the window with unique bounds and inspect again.")
        image = q.CGWindowListCreateImage(
            q.CGRectNull,
            q.kCGWindowListOptionIncludingWindow,
            matches[0]["kCGWindowNumber"],
            q.kCGWindowImageBoundsIgnoreFraming | q.kCGWindowImageNominalResolution,
        )
        if not image:
            raise ValueError("Window capture failed. Check screen recording access.")
        bitmap = self.kit.NSBitmapImageRep.alloc().initWithCGImage_(image)
        return bytes(
            bitmap.representationUsingType_properties_(self.kit.NSBitmapImageFileTypePNG, {})
        )
