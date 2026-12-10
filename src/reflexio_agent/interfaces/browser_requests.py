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

    def answer(self, session, token, allow):
        with self.lock:
            item = self.pending.get(session)
            if not item or item["request"]["token"] != token or item["answer"] is not None:
                return False
            item["answer"] = allow
            item["signal"].set()
            return True

    def ask(self, session, action, site, check, pump):
        return self.request(session, {"action": action, "site": site}, check, pump)

    def request(self, session, details, check, pump=None):
        request = {**details, "token": str(uuid4())}
        signal = threading.Event()
        item = {"request": request, "signal": signal, "answer": None}
        with self.lock:
            self.pending[session] = item
        try:
            deadline = time.monotonic() + 300
            while not signal.wait(0.2):
                check()
                if time.monotonic() >= deadline:
                    raise ValueError(
                        f"{'Browser' if 'site' in details else 'Command'} request expired."
                    )
                if pump:
                    pump()
            check()
            if not item["answer"]:
                raise ValueError(
                    f"{'Browser' if 'site' in details else 'Command'} request declined."
                )
        finally:
            with self.lock:
                self.pending.pop(session, None)
