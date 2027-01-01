"""One turn's additional action checks. A pass never replaces a resource grant."""

import json
import re

from reflexio_agent.configuration.permissions import WECHAT_APPS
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
INTERNAL = {"search", "read", "search_chats", "inspect_execution", "list_tools"}


OBSERVATION = {"inspect", "screenshot", "raise", "move", "scroll", "scroll_up", "scroll_down"}


def native_instruction(target, request):
    """Only the user's own words can identify the resolved destination."""
    if not isinstance(target, dict) or not request or target.get("site") or target.get("ambiguous"):
        return ""
    app = target.get("app")
    if not isinstance(app, str) or not app or not target.get("window"):
        return ""
    # The app must be the destination, not a string in the label or proposed value.
    destination = re.match(
        rf"""\s*(?:please\s+)?in\s+(?:the (?:running )?(?:Mac )?app (?:named )?)?"""
        rf"""["“']?{re.escape(app)}["”']?,?\s+(?:please\s+)?""",
        request,
        re.I,
    )
    if not destination or re.search(
        r"\b(not|never|don['’]t|cancel|instead|avoid)\b|User correction:", request, re.I
    ):
        return ""
    # Don't delegate host administration, credential entry or indirect command execution.
    if re.search(
        r"reflexio|system settings|securityagent|keychain|password|terminal|iterm|script editor",
        app,
        re.I,
    ):
        return ""
    return request[destination.end() :].strip()


def explicit_local_action(tool, args, target, request):
    """Narrow cases where a second model call adds no decision."""
    if tool == "tasks" and args.get("op") == "create" and set(args) == {"op", "title"}:
        match = re.fullmatch(
            r"(?:please )?(?:add|create) (?:a )?task(?: called| titled| named)?:? +"
            r'(?:"([^"\r\n]+)"|“([^”\r\n]+)”|([\w -]+))[.!]?',
            request or "",
            re.I,
        )
        if not match:
            return False
        quoted, curly, plain = match.groups()
        # An unquoted title must not swallow a second instruction.
        if plain and re.search(
            r"\b(?:ask|confirm|before|after|unless|wait|if|but|cancel)\b", plain, re.I
        ):
            return False
        return (quoted or curly or plain) == args["title"]
    if tool == "computer" and args.get("op") == "inspect" and not args.get("focus"):
        instruction = native_instruction(target, request)
        # WeChat inspection can navigate conversations. Browser reads have a site.
        return bool(
            instruction
            and target.get("single_window") is True
            and target["app"] not in WECHAT_APPS
            # Match the entire instruction. A prefix can hide an approval
            # condition or a restriction on which document may be read.
            and re.fullmatch(
                r"(?:(?:inspect|check|read)(?: the (?:app|status|window))?|"
                r'(?:click|press) (?:"[^"\n]{1,80}"|(?:always )?allow for '
                r"(?:[\w-]+ ){0,2}notifications?))(?:[.!] verify the result)?[.!]?",
                instruction,
                re.I,
            )
        )
    return False


def bounded_input(args, target, request):
    """An allow can cover a specific, revalidated native control, never arbitrary pixels."""
    instruction = native_instruction(target, request)
    if not instruction or "context" not in target:
        return False
    op, label = args.get("op"), target.get("label")
    if not isinstance(label, str) or not label:
        return False
    context = target["context"]
    effect = " ".join(
        [target["window"], label, target.get("control", ""), target.get("container", ""), *context]
    )
    if re.search(
        r"password|keychain|credential|administrator|privilege|full disk|accessibility|"
        r"security code|verification code|private key|secret|payment|credit card",
        effect,
        re.I,
    ):
        return False
    role = target.get("role")
    field = re.escape(label)
    if op in ("insert_text", "set_value"):
        value = args.get("value")
        if (
            role not in ("AXTextField", "AXTextArea")
            or not isinstance(value, str)
            or not value.strip()
        ):
            return False
        # Match the destination of the edit, never just a substring or source text.
        literal = rf"""(?:{re.escape(value)}|"{re.escape(value)}"|“{re.escape(value)}”)"""
        if op == "insert_text":
            selection = target.get("selection")
            if not selection or selection[1] != 0:
                return False
            edit = (
                rf"(?i:\b(?:insert|type)\s+){literal}"
                rf"(?i:\s+(?:in|into) (?:the )?{field}(?: field)?)"
            )
        else:
            edit = (
                rf"(?i:\b(?:replace|set|edit) (?:the )?{field}(?: field)? "
                rf"(?:with|to|to say) ){literal}"
            )
        return bool(re.fullmatch(edit + r"[.!?]?", instruction))
    # AXPress can turn off a checked box. Leave toggle decisions to a person.
    if op != "press" or role != "AXButton":
        return False
    choice = rf"""\b(?:click|press|choose|select|tap)\s+["“‘']?{field}["”’']?"""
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
            if line != target["window"]
            and not re.fullmatch(r"notifications? (?:off|on|disabled|enabled)", line, re.I)
        ]
        if len(questions) != 1 or label.casefold() not in ("allow", "always allow"):
            return False
        match = re.fullmatch(r"Allow ([\w -]{0,80}notifications?)\?", questions[0], re.I)
        if not match or re.search(
            r"\b(and|or|access|camera|location|contacts|microphone|files|photos|grant|"
            r"permission|trust|authorize)\b",
            effect,
            re.I,
        ):
            return False
        choice += r"\s+for\s+" + re.escape(match[1])
    return bool(re.match(choice + r"(?=[.!?](?:\s|$)|$)", instruction, re.I))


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
            # A Shortcut or custom connector named "read" can still have side effects.
            if (
                tool == "personal"
                and op == "read"
                and (target or {}).get("provider") in ("system", "files", "browser", "iPhone")
            ):
                return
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
        elif (
            self.mode == "automatic"
            and direct
            and explicit_local_action(tool, args, target, self.request)
        ):
            decision = "allow"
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
            or (
                tool == "browser"
                and op not in ("open", "scroll")
                and not (
                    op == "verify" and isinstance(target, dict) and target.get("isolated_site")
                )
            )
            or tool == "standalone"
            or op in ("delete", "book", "undo_plan")
        ):
            decision = "ask"
        self.log(tool, decision)
        if self.mode == "observe":
            return
        if decision == "block":
            if tool in ("computer", "open_app", "browser", "use_tool", "build_tool"):
                raise ActionDenied("Permission review blocked this action.")
            raise ValueError("Permission review blocked this action.")
        if tool == "personal" and confirmed_by_source:
            # Narrow an existing source grant with a single in-context confirmation.
            return decision != "allow"
        prompted = decision != "allow" and not confirmed_by_source
        if prompted:
            if not prompt:
                raise ValueError("This action requires approval in local chat.")
            prompt("review", details, None)
        requests.check()
        return prompted

    def log(self, tool, decision):
        self.event("permission_review", {"tool": tool, "decision": decision, "mode": self.mode})
