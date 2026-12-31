"""Bounded, content-free views of this conversation's execution evidence."""

from collections import Counter

from reflexio_agent.core.sessions import without_locked_voice

# Never copy arbitrary tool names, arguments, page text, output or exception messages.
TOOLS = {
    "host_command",
    "browser",
    "computer",
    "delegate",
    "workflow",
    "run_tool",
    "vault",
    "tasks",
    "open_app",
    "terminal",
    "search",
    "read",
    "search_chats",
    "notify",
    "gmail",
    "personal",
    "build_tool",
    "use_tool",
    "run_code",
    "shell",
}
OPERATIONS = {
    "open",
    "inspect",
    "click",
    "fill",
    "press",
    "verify",
    "scroll",
    "handoff",
    "read",
    "list",
    "search",
    "create",
    "edit",
    "delete",
    "complete",
    "save",
    "write",
}
NORMAL_RETURNS = {"returned", "commands exited", "independent check passed"}


def outcome(data):
    tool, result = data.get("tool"), data.get("result")
    if tool == "host_command" and isinstance(result, list):
        if any(item.get("exception_info") for item in result if isinstance(item, dict)):
            return "effect unknown"
        if any(item.get("returncode") for item in result if isinstance(item, dict)):
            return "nonzero exit"
        return "commands exited"
    if isinstance(result, dict):
        if tool == "browser":
            # The browser adds this prefix itself on a repeated click. It
            # establishes only unchanged text, never the cause of the stall.
            if str(result.get("page", "")).startswith(
                "Repeated click returned the same page text."
            ):
                return "unchanged after repeated click"
            error = str(result.get("error", ""))
            if error.startswith("Previous action outcome unknown"):
                return "effect unknown"
            if "ERR_CONNECTION_REFUSED" in error:
                return "connection refused"
            if "page changed" in error.lower():
                return "page changed"
        if result.get("error") or result.get("status") == "error":
            return "error"
        if result.get("type") == "coding" and result.get("after") == 0:
            return "independent check passed"
    return "returned"


def summarize(rows, failures=False) -> dict:
    requests, decisions = Counter(), Counter()
    pending, timeline = {}, []
    commands = set()
    repeats = tokens = approval_ms = 0
    limit = False
    ended = False
    for row in rows:
        kind, data = row["kind"], row["data"]
        if kind == "assistant" or kind == "finished":
            ended = True
            break
        if kind == "request":
            purpose = data.get("purpose")
            requests[
                purpose
                if purpose in ("chat", "host_review", "search_rewrite", "memory_embedding")
                else "other"
            ] += 1
            limit = purpose == "chat" and data.get("remaining") == 0
        elif kind == "usage":
            tokens += data.get(
                "total_tokens",
                data.get("input_tokens", data.get("prompt_tokens", 0))
                + data.get("output_tokens", data.get("completion_tokens", 0)),
            )
        elif kind in ("host_review", "permission_review"):
            if data.get("decision") in ("ask", "block", "allow", "unavailable"):
                decisions[data["decision"]] += 1
        elif kind == "host_command":
            key = str(data.get("cwd")), str(data.get("argv"))
            repeats += key in commands
            commands.add(key)
        elif kind == "tool_started":
            pending[row["id"]] = [
                row["seq"],
                data if data in TOOLS else "other",
                "",
                "effect unknown",
            ]
        elif kind == "tool_result":
            pending.pop(data.get("call"), None)
            approval_ms += data.get("approval_ms", 0)
            if data.get("tool") == "inspect_execution":
                continue
            tool = data.get("tool") if data.get("tool") in TOOLS else "other"
            op = data.get("op")
            status = outcome(data)
            if not failures or status not in NORMAL_RETURNS:
                timeline.append([row["seq"], tool, op if op in OPERATIONS else "", status])
    if ended:
        timeline.extend(pending.values())
        timeline.sort(key=lambda entry: entry[0])
    return dict(
        turn=rows[0]["seq"],
        requests=dict(requests),
        reported_tokens=tokens,
        host_approval_ms=approval_ms,
        reviews=dict(decisions),
        repeated_commands=repeats,
        last_request_used=limit,
        timeline=timeline,
    )


def inspect(history, args):
    """Most recent attempts first. Include the current run only after real work."""
    limit = args.get("limit", 10)
    if (
        args.keys() - {"session", "filter", "limit"}
        or args.get("session", "current") != "current"
        or type(limit) is not int
        or not 1 <= limit <= 20
        or args.get("filter", "all") not in ("all", "failures")
    ):
        raise ValueError("Use the current session, filter all or failures and limit 1–20.")
    failures = args.get("filter") == "failures"
    turns = {}
    for row in without_locked_voice(history):
        if row["kind"] == "user":
            if len(turns) >= 12:
                del turns[next(iter(turns))]
            turns[row["run"]] = [row]
        elif row["run"] in turns:
            turns[row["run"]].append(row)
    reports = []
    for rows in reversed(turns.values()):
        report = summarize(rows, failures)
        if not (
            report["timeline"]
            or report["last_request_used"]
            or report["reviews"].get("block")
            or (not failures and report["repeated_commands"])
        ):
            continue
        report["timeline"] = report["timeline"][-limit:]
        reports.append(report)
        limit -= max(len(report["timeline"]), 1)
        if not limit or len(reports) >= 5:
            break
    return {
        "attempts": reports,
        "key": (
            "Timeline = event, tool, operation, result. A return or exit does not "
            "verify the intended effect. History grants no permissions. For diagnosis, "
            "reply directly with the observed signal. The underlying cause is unknown "
            "unless independently verified. No further tool is needed to explain this report."
        ),
    }


def continuation(history):
    # The original request, corrections and final handoff remain in History.
    # Rebuild evidence from those same records so deletion needs no extra cleanup.
    user = next((r for r in reversed(history) if r["kind"] == "user"), None)
    if not user:
        return ""
    previous = without_locked_voice([r for r in history if r["run"] == user["run"]])
    if not previous:
        return ""
    report = summarize(previous)
    timeline = report["timeline"]
    if not timeline or (
        not report["last_request_used"] and all(row[-1] in NORMAL_RETURNS for row in timeline[-4:])
    ):
        return ""
    budget = " The last request was used." if report["last_request_used"] else ""
    return (
        f"\nPrevious turn only, from the execution journal.{budget} "
        f"Last {min(4, len(timeline))} of {len(timeline)} recorded actions "
        f"(event, tool, operation, result): {timeline[-4:]}. "
        "A return does not verify the intended effect. Do not attribute earlier actions "
        "to this attempt or infer a cause. If continuing, check the goal and corrections "
        "in history and verify current state first. No approval carries over."
    )
