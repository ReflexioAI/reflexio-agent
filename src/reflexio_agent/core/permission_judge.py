"""One turn's additional action checks. A pass never replaces a resource grant."""

import json

from reflexio_agent.tools import host

# Only operations implemented as observations qualify. Unknown tools never
# inherit the meaning of an operation called "read" or "list".
READS = {
    "vault": {"list", "read", "search"},
    "tasks": {"list"},
    "gmail": {"read", "search", "draft"},
    "mail": {"accounts", "search", "read", "drafts", "read_draft", "compose"},
    "calendar": {"list"},
    "notify": {"list"},
    "computer": {"apps", "windows", "screenshot"},
    "browser": {"inspect"},
    "terminal": {"list", "read", "wait", "screen"},
}
INTERNAL = {"search", "read", "search_chats", "list_tools"}


class Judge:
    def __init__(self, mode, request, event):
        self.mode = mode
        self.request = request
        self.event = event

    def decide(self, requests, details, *, prior=()):
        decision = host.review(details, self.request, requests, prior_approvals=prior)
        requests.check()
        return decision

    def guard(
        self,
        tool,
        args,
        requests,
        prompt,
        *,
        target=None,
        parallel=False,
        confirmed_by_source=False,
    ):
        op = args.get("action" if tool == "terminal" else "op")
        if self.mode == "standard" or tool in INTERNAL or (tool == "computer" and op == "help"):
            return
        reading = (
            isinstance(op, str)
            and op in READS.get(tool, ())
            and not (tool == "computer" and args.get("focus"))
        )
        if self.mode == "read":
            if not reading:
                raise ValueError("Read-only mode prevents this action.")
            return
        # Host commands are reviewed after executable and directory resolution.
        # Interactive input has a mandatory one-use, revision-bound prompt.
        if tool == "host_command" or (tool == "terminal" and op in ("start", "send")):
            return
        if reading or (tool == "computer" and op == "wait"):
            return
        if parallel:
            # Parallel workers have no interactive decision channel or shared
            # model budget. Never let them race for a single approval.
            if self.mode != "observe":
                raise ValueError("Run this action in the main conversation for review.")
            return
        details = {"tool": tool, "arguments": args}
        if target:
            details["target"] = target
        text = json.dumps(details, ensure_ascii=False, indent=2)
        if len(text) > 16000 or (requests.secret and requests.secret in text):
            if self.mode == "observe":
                self.log(tool, "unavailable")
                return
            raise ValueError("Cannot safely review this action. Split it or remove secrets.")
        decision = "ask" if self.mode == "ask" else self.decide(requests, details)
        # A coordinate or DOM reference alone doesn't establish what will happen.
        if decision == "allow" and (
            (tool == "computer" and op not in ("inspect", "raise", "move", "scroll"))
            or (tool == "browser" and op not in ("open", "scroll"))
            or tool == "standalone"
            or op in ("delete", "book", "undo_plan")
        ):
            decision = "ask"
        self.log(tool, decision)
        if self.mode == "observe":
            return
        if decision == "block":
            raise ValueError("Permission review blocked this action.")
        prompted = decision != "allow" and not confirmed_by_source
        if prompted:
            if not prompt:
                raise ValueError("This action requires approval in local chat.")
            prompt("review", details, None)
        requests.check()
        return prompted

    def log(self, tool, decision):
        self.event("permission_review", {"tool": tool, "decision": decision, "mode": self.mode})
