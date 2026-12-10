import threading
import time
from uuid import uuid4


class BrowserRequests:
    """Keep browser decisions on the authenticated host interface."""

    def __init__(self):
        self.pending = {}
        self.grants = {}
        self.lock = threading.Lock()

    def current(self, session, *, client=None):
        with self.lock:
            item = self.pending.get(session)
            if item and item["answer"] is None:
                if client and client == item["client"]:
                    return {**item["request"], "canGrant": True}
                return item["request"]
            return None

    def granted(self, session, client):
        with self.lock:
            return bool(client and self.grants.get(session) == client)

    def revoke(self, session, *, client=None):
        with self.lock:
            if client is not None and self.grants.get(session) != client:
                return False
            return self.grants.pop(session, None) is not None

    def answer(self, session, token, allow, *, remember_for=None):
        with self.lock:
            item = self.pending.get(session)
            if not item or item["request"]["token"] != token or item["answer"] is not None:
                return False
            if remember_for is not None:
                if not allow or not remember_for or remember_for != item["client"]:
                    return False
                self.grants[session] = remember_for
            item["answer"] = allow
            item["signal"].set()
            return True

    def ask(self, session, action, site, check, pump):
        return self.request(session, {"action": action, "site": site}, check, pump)

    def request(self, session, details, check, pump=None, *, client=None):
        request = {**details, "token": str(uuid4())}
        signal = threading.Event()
        item = {"request": request, "signal": signal, "answer": None, "client": client}
        with self.lock:
            if client and self.grants.get(session) == client:
                return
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
