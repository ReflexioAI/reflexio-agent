import threading
import time
from dataclasses import dataclass
from uuid import uuid4

from reflexio_agent.core.capabilities import ActionDenied


@dataclass(frozen=True)
class OriginDecision:
    """Bind one approval to the requesting client and connection."""

    viewer: str
    connection: str
    grant: str | None = None


class BrowserRequests:
    """Keep browser decisions on the authenticated host interface."""

    def __init__(self):
        self.pending = {}
        self.offers = {}
        self.lock = threading.Lock()

    def offer(self, session, viewer, site, connection=""):
        """Only offer control while the owner thread is awaiting a decision."""
        with self.lock:
            if site:
                self.offers[session] = (
                    viewer,
                    connection,
                    {"site": site, "action": "offer", "token": str(uuid4())},
                )
                return False
            _, _, item = self.offers.pop(session)
            return item["action"] == "requested"

    def _offered(self, session, viewer, connection):
        owner, required, details = self.offers.get(session, (None, None, None))
        return details if viewer == owner and (not required or required == connection) else None

    def available(self, session, viewer, connection=""):
        with self.lock:
            details = self._offered(session, viewer, connection)
            return dict(details) if details else None

    def take(self, session, viewer, token, connection=""):
        with self.lock:
            details = self._offered(session, viewer, connection)
            if not details or details["token"] != token:
                return False
            details["action"] = "requested"
            return True

    def current(self, session):
        with self.lock:
            item = self.pending.get(session)
            return item["request"] if item and item["answer"] is None else None

    def control(self, session, token, viewer, connection=None):
        with self.lock:
            item = self.pending.get(session)
            if item and item["answer"] is None and item["request"]["token"] == token:
                control = item["control"]
                if (
                    control
                    and control.viewer == viewer
                    and (not control.connection or control.connection == connection)
                ):
                    return control
            return None

    def answer(self, session, token, allow, *, persist=None):
        with self.lock:
            item = self.pending.get(session)
            if not item or item["request"]["token"] != token or item["answer"] is not None:
                return False
            if persist is not None:
                item["result"] = persist(item["request"])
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
            "phone_city": "Nearby city",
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
                if details.get("action") in (
                    None,
                    "app",
                    "computer",
                    "chrome",
                    "allow",
                    "handoff",
                    "verify",
                ) or (
                    details.get("action") == "review"
                    and details["site"]["tool"]
                    in ("computer", "open_app", "browser", "use_tool", "build_tool")
                ):
                    raise ActionDenied(f"{kind} request declined.")
                raise ValueError(f"{kind} request declined.")
            return item.get("result")
        finally:
            with self.lock:
                self.pending.pop(session, None)
