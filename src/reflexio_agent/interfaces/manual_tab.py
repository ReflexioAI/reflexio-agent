"""Short-lived pointer control for the requesting device. Playwright stays on its owner thread."""

import time
from concurrent.futures import Future
from queue import Empty, Full, Queue

from reflexio_agent.tools.browser import origin


class ManualTab:
    def __init__(self, viewer, site, page):
        self.viewer = viewer
        self.site = site
        self.page = page
        self.commands = Queue(maxsize=2)
        self.held = False
        self.position = None
        self.last_seen = time.monotonic()

    def submit(self, args):
        action = args["action"]
        x, y = args.get("x", -1), args.get("y", -1)
        if action in {"down", "move", "up"}:
            if not (0 <= x <= 1 and 0 <= y <= 1):
                raise ValueError
        elif action not in {"frame", "release", "scroll-up", "scroll-down"}:
            raise ValueError
        result = Future()
        try:
            self.commands.put_nowait((action, x, y, result))
            return result.result(timeout=5)
        except (Full, TimeoutError):
            result.cancel()
            raise ValueError from None

    def release(self):
        if self.held:
            self.held = False
            self.page.mouse.up()

    def check_site(self):
        if origin(self.page.url) != self.site:
            raise ValueError("Browser site changed. Request a new handoff.")

    def pump(self):
        self.check_site()
        if self.held and time.monotonic() - self.last_seen > 3:
            self.release()
        try:
            action, x, y, result = self.commands.get_nowait()
        except Empty:
            self.page.wait_for_timeout(20)
            return
        if not result.set_running_or_notify_cancel():
            return
        try:
            value = self.execute(action, x, y)
            self.check_site()
            self.last_seen = time.monotonic()
            result.set_result(value)
        except Exception:
            result.set_exception(ValueError())
            raise

    def execute(self, action, x, y):
        if action == "frame":
            return self.page.screenshot(type="jpeg", quality=75, scale="css", timeout=2500)
        if action == "release":
            self.release()
        elif action.startswith("scroll-"):
            self.page.mouse.wheel(0, 350 if action == "scroll-down" else -350)
        else:
            size = self.page.viewport_size
            if action != "up" or self.position != (x, y):
                self.page.mouse.move(x * (size["width"] - 1), y * (size["height"] - 1))
                self.position = (x, y)
            if action == "down" and not self.held:
                self.held = True
                self.page.mouse.down()
            elif action == "up":
                self.release()
        return {}
