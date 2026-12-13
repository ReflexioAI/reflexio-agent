"""One chat turn's native window references and approval boundary."""

import threading
import time
from importlib.resources import files
from uuid import uuid4

from reflexio_agent.configuration.permissions import SUPPORTED_APPS
from reflexio_agent.tools import mac_control

# Approval can take minutes. Serialize only the final recheck, operation and observation.
_CONTROL = threading.Lock()
STALE = "Window or control changed. Inspect again before acting."
ACTIONS = {"set_value", "insert_text", "press", "scroll_up", "scroll_down"}


class Computer:
    def __init__(self):
        self.windows = {}
        self.window = None
        self.items = {}
        self.rows = {}
        self.next_id = 1
        self.snapshot = ""
        self.image = None

    def execute(self, args, approve, check):
        op = args["op"]
        self.image = None
        if op == "help":
            return {"guide": files("reflexio_agent.tools").joinpath("computer.md").read_text()}
        if op not in ACTIONS | {"apps", "windows", "inspect", "wait", "raise", "screenshot"}:
            raise ValueError("Unknown computer operation. Use help.")
        access = mac_control.access()
        if not access.get("accessibility") or (op == "screenshot" and not access["capture"]):
            raise ValueError(
                "Check Accessibility and Screen Recording in Settings → macOS permissions."
            )
        details = {"operation": op}
        if op in {"inspect", "windows"}:
            app = args["app"]
            if app not in SUPPORTED_APPS:
                raise ValueError("Choose a supported Mac app.")
            details["app"] = app
        elif op != "apps":
            if not self.snapshot or args.get("snapshot") != self.snapshot:
                raise ValueError(STALE)
            details.update(app=self.app, window=self.title)
        if op in ACTIONS:
            index = args["element"]
            if type(index) is not int or index not in self.rows:
                raise ValueError(STALE)
            details["control"] = self.rows[index]
        if op in {"set_value", "insert_text"}:
            value = args["value"]
            if not isinstance(value, str) or len(value) > 4000:
                raise ValueError("Provide up to 4000 characters.")
            details["value"] = value
        query = args.get("query", "")
        if not isinstance(query, str) or (op == "wait" and not query.strip()):
            raise ValueError("Provide query text.")
        approve("computer", details, None)
        check()
        with _CONTROL:
            check()
            mac = mac_control.Mac()
            running = mac.running()
            if op == "apps":
                return {"apps": list(running)}
            app = details["app"]
            if app not in running:
                raise ValueError("App unavailable. Check running apps.")
            pid = running[app]
            windows = mac.windows(pid)
            if op == "windows":
                self.windows = {uuid4().hex[:10]: (app, pid, w) for w in windows}
                return {
                    "windows": {key: mac.get(w, "Title") for key, (_, _, w) in self.windows.items()}
                }
            if op == "inspect":
                selected = self.windows.get(args.get("window"))
                if "window" not in args and len(windows) == 1:
                    selected = (app, pid, windows[0])
                if not selected or selected[:2] != (app, pid) or selected[2] not in windows:
                    raise ValueError("List windows and choose a current window ID.")
                self.app, self.pid, self.window = selected
                self.items, self.rows = {}, {}
                self.snapshot = ""
                return self.observe(mac, check, query)
            if (
                pid != self.pid
                or self.window not in windows
                or time.monotonic() - self.created > 120
                or mac.get(self.window, "Title") != self.title
            ):
                raise ValueError(STALE)
            if op == "screenshot":
                self.image = mac.capture(pid, self.window)
                return {"captured": self.title}
            if op == "wait":
                deadline = time.monotonic() + 5
                while True:
                    state = self.observe(mac, check, query)
                    if state["elements"] or time.monotonic() >= deadline:
                        return {**state, "matched": bool(state["elements"])}
                    time.sleep(0.2)
            item = self.window
            if op in ACTIONS:
                index = args["element"]
                item = self.items[index]
                if (
                    mac.get(item, "Window") != self.window
                    or self.describe(mac, item)
                    != {k: v for k, v in self.rows[index].items() if k != "parent"}
                    or mac.get(item, "Enabled") is False
                ):
                    raise ValueError(STALE)
            check()
            self.snapshot = ""
            mac.act(item, op, args.get("value"))
            verification = "unverified"
            if op == "set_value":
                actual = mac.get(item, "Value")
                if actual is not None:
                    verification = "verified" if actual == args["value"] else "value_mismatch"
            return {"verification": verification, **self.observe(mac, check, "", diff=True)}

    def describe(self, mac, item):
        if mac.get(item, "Subrole") == "AXSecureTextField":
            return None
        row = {}
        for key in ("Role", "Title", "Description", "Value"):
            value = mac.get(item, key)
            if isinstance(value, (str, int, float)):
                row[key] = str(value)[:1000]
        return row

    def observe(self, mac, check, query, diff=False):
        previous = {item: index for index, item in self.items.items()}
        items, rows = {}, {}
        pending: list[tuple[object, int | None]] = [(self.window, None)]
        deadline = time.monotonic() + 4
        size = 0
        while pending and len(items) < 200 and size < 20000 and time.monotonic() < deadline:
            check()
            item, parent = pending.pop()
            row = self.describe(mac, item)
            if not row:
                continue
            index = previous.get(item)
            if index is None:
                index = self.next_id
                self.next_id += 1
            items[index] = item
            rows[index] = {**row, "parent": parent}
            size += len(str(row))
            children = mac.get(item, "Children") or []
            pending.extend((child, index) for child in reversed(children[:200]))
        self.title = mac.get(self.window, "Title")
        self.created = time.monotonic()
        self.snapshot = uuid4().hex[:12]
        result = {"snapshot": self.snapshot, "truncated": bool(pending)}
        if diff and rows.keys() == self.rows.keys():
            result["changes"] = {i: r for i, r in rows.items() if self.rows[i] != r}
        else:
            result["elements"] = {
                i: r for i, r in rows.items() if query.casefold() in str(r).casefold()
            }
        self.items, self.rows = items, rows
        return result
