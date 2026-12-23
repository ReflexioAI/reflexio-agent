"""Short-lived pointer control for the requesting device. Playwright stays on its owner thread."""

import time
import unicodedata
from concurrent.futures import Future
from queue import Empty, Full, Queue

from reflexio_agent.tools.browser import ManagedPage, UncertainAction
from reflexio_agent.tools.chromium import FrameTimeout
from reflexio_agent.tools.paired_chrome import ConnectedPage


class ManualTab:
    def __init__(self, viewer, site, page, check=None, *, keyboard=False):
        self.keyboard = keyboard and isinstance(page, ManagedPage)
        self.check = check
        self.connection = ""
        self.viewer = viewer
        self.site = site
        self.target = (
            page if isinstance(page, (ManagedPage, ConnectedPage)) else ManagedPage(page, site)
        )
        self.active = False
        self.commands = Queue(maxsize=2)
        self.held = False
        self.last_seen = time.monotonic()

    def submit(self, args):
        action = args["action"]
        x, y = args.get("x", -1), args.get("y", -1)
        if action in {"down", "move", "up"}:
            if not all(type(v) in (float, int) and 0 <= v <= 1 for v in (x, y)):
                raise ValueError
        elif action == "type":
            x = args.get("text")
            if (
                not self.keyboard
                or not isinstance(x, str)
                or not 0 < len(x) <= 500
                or any(unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} for c in x)
            ):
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
            self.target.release()

    def check_site(self):
        if self.check:
            self.check()
        self.target.check()

    def pump(self):
        self.check_site()
        elapsed = time.monotonic() - self.last_seen
        if self.held and elapsed > 3:
            self.release()
        if self.active and elapsed > 12:
            raise ValueError("Browser device disconnected. Request control again.")
        try:
            action, x, y, result = self.commands.get_nowait()
        except Empty:
            self.target.idle()
            return
        if not result.set_running_or_notify_cancel():
            return
        try:
            if action not in {"frame", "release"} and not self.active:
                raise ValueError("Open the current browser view before interacting.")
            try:
                value = self.execute(action, x, y)
            except (FrameTimeout, UncertainAction):
                if action != "frame":
                    raise
                self.release()
                self.active = False
                result.set_result(None)
                return
            self.active = action != "release"
            self.check_site()
            self.last_seen = time.monotonic()
            result.set_result(value)
        except Exception:
            result.set_exception(ValueError())
            raise

    def execute(self, action, x, y):
        if action == "type":
            if self.held or not self.keyboard or not isinstance(self.target, ManagedPage):
                raise ValueError
            page = self.target.page
            # No global events, shortcuts, submit key or clipboard access.
            field = page.locator(
                "textarea:focus, input:not([type]):focus, "
                'input[type="text"]:focus, input[type="search"]:focus'
            ).element_handles()
            if len(field) != 1 or not field[0].is_editable():
                return {"typed": False}
            self.check_site()
            # Resolve focus again inside the page. A changed field must not
            # receive the previous field's input.
            return {
                "typed": field[0].evaluate(
                    """(element, text) => {
                        if (element !== element.getRootNode().activeElement || element.disabled ||
                            element.readOnly ||
                            !['textarea','text','search'].includes(element.type))
                            return false;
                        return document.execCommand('insertText', false, text);
                    }""",
                    x,
                )
            }
        if action == "release":
            self.release()
            return {}
        if action == "down":
            if self.held:
                raise ValueError("Pointer already held.")
            self.held = True
        elif action in {"up", "move"} and not self.held:
            return {}
        result = self.target.command(action, x, y, self.check)
        if action == "up":
            self.held = False
        return result
