"""Per-turn Mac desktop availability, separate from device and app consent."""

import time

from reflexio_agent.tools.mac_control import desktop_locked


class DesktopWait:
    def __init__(self, authorized, report):
        self.authorized = authorized
        self.report = report
        self.remaining = 1800.0
        self.interrupted = False

    def verify(self):
        if not self.authorized():
            raise InterruptedError("Computer Use revoked.")

    def guard(self):
        # Never wait inside a gesture, approval check, or native input lock.
        self.verify()
        if desktop_locked():
            self.interrupted = True
            raise ValueError("Mac locked. Inspect the target again after unlocking.")

    def before(self, check):
        check()
        self.verify()
        if desktop_locked():
            self.interrupted = True
            start = time.monotonic()
            try:
                self.report(True)
                while desktop_locked():
                    check()
                    self.verify()
                    if time.monotonic() - start >= self.remaining:
                        raise InterruptedError("Timed out waiting for the Mac to unlock.")
                    time.sleep(0.5)
            finally:
                self.remaining -= time.monotonic() - start
                self.report(False)
            check()
            self.verify()
        reset, self.interrupted = self.interrupted, False
        return reset
