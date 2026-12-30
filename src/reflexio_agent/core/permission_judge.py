"""One turn's additional action checks. A pass never replaces a resource grant."""

import json
import re

from reflexio_agent.core.capabilities import ActionDenied
from reflexio_agent.tools import host

# Only operations implemented as observations qualify. Unknown tools never
# inherit the meaning of an operation called "read" or "list".
READS = {
    "vault": {"list", "read", "search"},
    "tasks": {"list"},
    "gmail": {"read", "search", "draft"},
    "notify": {"list"},
    "computer": {"apps", "windows", "screenshot"},
    "browser": {"inspect"},
    "terminal": {"list", "read", "wait", "screen"},
}
INTERNAL = {"search", "read", "search_chats", "list_tools"}


OBSERVATION = {"inspect", "screenshot", "raise", "move", "scroll", "scroll_up", "scroll_down"}


def named(request, text):
    return bool(text and re.search(r"(?<!\w)" + re.escape(text) + r"(?!\w)", request, re.I))


def bounded_input(args, target, request):
    """An allow can cover a specific, revalidated native control, never arbitrary pixels."""
    if not isinstance(target, dict) or not request or target.get("site") or target.get("ambiguous"):
        return False
    op = args.get("op")
    app, label = target.get("app"), target.get("label")
    if not isinstance(app, str) or not isinstance(label, str):
        return False
    if not named(request, app) or not named(request, label) or not target.get("window"):
        return False
    if re.search(r"\b(not|never|don['’]t|cancel|instead|avoid)\b|User correction:", request, re.I):
        return False
    # Don't delegate host administration, credential entry or indirect command execution.
    if re.search(
        r"reflexio|system settings|securityagent|keychain|password|terminal|iterm|script editor",
        app,
        re.I,
    ):
        return False
    context = target.get("context", [])
    effect = " ".join([target["window"], label, *context])
    if re.search(
        r"password|keychain|credential|administrator|privilege|full disk|accessibility|"
        r"security code|verification code|private key|secret|payment|credit card",
        effect,
        re.I,
    ):
        return False
    role = target.get("role")
    if op in ("insert_text", "set_value"):
        value = args.get("value")
        if op == "insert_text":
            selection = target.get("selection")
            if not selection or selection[1] != 0:
                return False
            verb = r"\b(type|insert)\b"
        else:
            if re.search(r"\b(append|insert|add)\b", request, re.I):
                return False
            verb = r"\b(edit|fill|set|replace)\b"
        return (
            role in ("AXTextField", "AXTextArea")
            and bool(re.search(verb, request, re.I))
            and isinstance(value, str)
            and bool(value.strip())
            and (
                f'"{value}"' in request
                or f"“{value}”" in request
                or bool(
                    re.search(
                        r"(?i:\b(?:with|to|say|enter|type|insert|write)\s+)"
                        + re.escape(value)
                        + r"[.!?]?\s*$",
                        request,
                    )
                )
            )
        )
    if op != "press" or role not in ("AXButton", "AXCheckBox", "AXRadioButton"):
        return False
    if "context" not in target or not re.search(
        r"\b(click|press|select|choose|tap)\b", request, re.I
    ):
        return False
    # Ambiguous effects and high-impact controls still require the owner.
    if re.search(
        r"\b(delete|erase|remove|pay|buy|purchase|send|submit|publish|share|transfer|install|trust)\b",
        effect,
        re.I,
    ):
        return False
    if re.search(r"\b(allow|grant|permission|access|authorize|always)\b", effect, re.I):
        # A durable preference needs the actual question, resource and lifetime.
        # A bare "Always Allow" or an instruction from the screen cannot supply those.
        questions = [
            line
            for line in context
            if not re.fullmatch(r"[\w -]{1,80} (?:off|on|disabled|enabled)", line, re.I)
        ]
        if len(questions) != 1 or label.casefold() not in ("allow", "always allow"):
            return False
        match = re.fullmatch(r"Allow ([\w -]{0,80}notifications?)\?", questions[0], re.I)
        if not match:
            return False
        choice = re.escape(label) + r"""["”’']?\s+for\s+""" + re.escape(match[1])
        return bool(
            re.search(
                r"""\b(?:click|press|choose|select|tap)\s+["“‘']?"""
                + choice
                + r"(?=[.!?](?:\s|$)|$)",
                request,
                re.I,
            )
        )
    return True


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
        direct=True,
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
        if (reading and not (tool == "computer" and op == "screenshot")) or (
            tool == "computer" and op == "wait"
        ):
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
        if (
            tool == "computer"
            and op not in OBSERVATION
            and re.search(
                r"(?:^|[.!?]\s+)(?:do not change anything|don['’]t change anything|read[ -]only)"
                r"[.!?]?\s*$",
                self.request or "",
                re.I,
            )
        ):
            decision = "block"
        else:
            decision = "ask" if self.mode == "ask" else self.decide(requests, details)
        # A coordinate or DOM reference alone doesn't establish what will happen.
        if decision == "allow" and (
            (
                tool == "computer"
                and op not in OBSERVATION
                and not (direct and bounded_input(args, target, self.request))
            )
            or (tool == "computer" and op == "screenshot" and args.get("focus"))
            or (tool == "browser" and op not in ("open", "scroll"))
            or tool == "standalone"
            or op in ("delete", "book", "undo_plan")
        ):
            decision = "ask"
        self.log(tool, decision)
        if self.mode == "observe":
            return
        if decision == "block":
            if tool in ("computer", "open_app", "browser"):
                raise ActionDenied("Permission review blocked this action.")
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
