import threading
import time
from uuid import uuid4


class BrowserRequests:
    """Keep browser decisions on the authenticated host interface."""

    def __init__(self):
        self.pending = {}
        self.lock = threading.Lock()

    def current(self, session):
        with self.lock:
            item = self.pending.get(session)
            return item["request"] if item and item["answer"] is None else None

    def control(self, session, token, viewer):
        with self.lock:
            item = self.pending.get(session)
            if item and item["answer"] is None and item["request"]["token"] == token:
                control = item["control"]
                if control and control.viewer == viewer:
                    return control
            return None

    def answer(self, session, token, allow, *, persist=None):
        with self.lock:
            item = self.pending.get(session)
            if not item or item["request"]["token"] != token or item["answer"] is not None:
                return False
            if persist is not None:
                persist(item["request"])
            item["answer"] = allow
            item["signal"].set()
            return True

    def ask(self, session, action, site, check, pump):
        return self.request(session, {"action": action, "site": site}, check, pump)

    def request(self, session, details, check, pump=None, *, control=None):
        request = {**details, "token": str(uuid4())}
        signal = threading.Event()
        item = {"control": control, "request": request, "signal": signal, "answer": None}
        with self.lock:
            self.pending[session] = item
        kind = {
            "computer": "Computer use",
            "app": "Desktop app",
            "personal": "Personal data",
            "gmail": "Gmail",
            "review": "Action",
        }.get(details.get("action"), "Browser" if "site" in details else "Command")
        try:
            deadline = time.monotonic() + 300
            while not signal.wait(0.01 if control else 0.2):
                check()
                if time.monotonic() >= deadline:
                    raise ValueError(f"{kind} request expired.")
                if pump:
                    pump()
            check()
            if not item["answer"]:
                raise ValueError(f"{kind} request declined.")
        finally:
            with self.lock:
                self.pending.pop(session, None)
