"""Per-turn Mac desktop availability, separate from device and app consent."""

import secrets
import threading
import time

from reflexio_agent.tools.mac_control import desktop_locked, desktop_state


class CompanionCall:
    """One live Mac microphone. A lock can narrow the call, never expand it."""

    def __init__(self, permissions):
        self.permissions = permissions
        self.lock = threading.Lock()
        self.key = ""
        self.session = ""
        self.last_seen = self.deadline = 0.0
        self.version = 0
        self.document = None

    def request(self, action, key=""):
        with self.lock:
            if action == "voice-start":
                if desktop_state() != "unlocked":
                    raise ValueError("Unlock your Mac to start Companion.")
                rules = self.permissions.read()
                self.key = secrets.token_urlsafe(24)
                self.session = key
                self.document = None
                self.version = rules.get("mac_voice_locked_version", 0)
                self.last_seen = time.monotonic()
                self.deadline = 0.0
                return {"key": self.key}
            if action == "voice-end":
                if key == self.key:
                    self.key = ""
                    self.document = None
                return {}
            locked = self.verify(key)
            self.last_seen = time.monotonic()
            return {"locked": locked}

    def verify(self, key):
        if not self.key or self.key != key:
            raise InterruptedError("Voice session ended.")
        now = time.monotonic()
        state = desktop_state()
        if state == "locked" and not self.deadline:
            self.deadline = now + 900
            self.document = None
        rules = self.permissions.read()
        if (
            now - self.last_seen > 6
            or state == "unavailable"
            or self.version != rules.get("mac_voice_locked_version", 0)
            or (
                self.deadline
                and (
                    state != "locked"
                    or now >= self.deadline
                    or rules.get("mac_voice_locked") is not True
                )
            )
        ):
            self.key = ""
            self.document = None
            raise InterruptedError("Voice session ended. Restart Companion on the unlocked Mac.")
        return state == "locked"

    def target(self, key, focus):
        """A fresh observation per turn. Never carry a stale editable field forward."""
        with self.lock:
            if self.verify(key):
                raise InterruptedError("Unlock your Mac to continue.")
            current = (focus.pid, focus.window, focus.document) if focus else None
            if self.document and self.document != current:
                self.document = None
                raise InterruptedError(
                    "The focused document changed. Select the intended document and ask again."
                )

            self.document = current

    def bind(self, key, session, locked):
        def check():
            with self.lock:
                if self.verify(key) != locked:
                    raise InterruptedError("The Mac lock state changed. Ask again.")
                if self.session and session != self.session:
                    raise InterruptedError("Voice conversation changed.")
                self.session = session

        check()
        # Ending the microphone leaves work already requested while unlocked alone.
        # A locked reply, in contrast, always needs the original live call.
        return check if locked else self.require_unlocked

    @staticmethod
    def require_unlocked():
        if desktop_state() != "unlocked":
            raise InterruptedError("The Mac lock state changed. Ask again.")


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
