"""Learn durable facts from explicit user statements."""

import re
from importlib.resources import files

from reflexio_agent.components import digest, save_memory


def prompt(offline: bool) -> str:
    return files(__package__).joinpath("tune.md" if offline else "extract.md").read_text(
        "utf-8"
    ) + (
        "\nGroup facts by subject across chats, even when the user changes topics mid-message. "
        "Preserve explicit scope in the topic name and text. For example, a preference for "
        "hotels near stations on a Japan trip belongs with that trip, never all travel. "
        "Merge it with matching saved knowledge regardless of the chat title. "
        "Leave tracked task status and due dates in Tasks."
    )


def canonical_name(name):
    return re.sub(r"[ _-]+", "-", name.strip().lower())


def save_change(name, body, sources, evidence, existing):
    if not all(evidence[source]["kind"] == "user" for source in sources):
        raise ValueError("Memory requires user evidence")
    if isinstance(body, str) and re.search(
        r"(?im)^\s*(?:(?:next time|from now on)\b|下次|以后请)", body
    ):
        raise ValueError("Behavior instructions belong in skills")
    name = canonical_name(name)
    previous = existing.get(("memory", name))
    if previous == body:
        return None
    # Guard new records copied from a tool-backed answer. Ordinary replies,
    # corrections and partial removals can legitimately restate a user's facts.
    if previous is None and isinstance(body, str) and (fact := body.strip()):
        runs = {e.get("run") for e in evidence.values() if e["kind"] == "tool_result"}
        copied = any(
            e["kind"] == "assistant"
            and e.get("run") in runs
            and isinstance(e["data"], str)
            and e["data"].strip() == fact
            for e in evidence.values()
        )
        if copied:
            words = " ".join(fact.casefold().split()).rstrip(".。")
            cited = " ".join(evidence[source]["data"] for source in sources)
            if words not in " ".join(cited.casefold().split()):
                return None
    if body is None:
        # A model can quote "forget my pets" from "do not forget my pets".
        # Require a whole request naming this topic or its entire saved fact.
        if not any(asks_to_forget(evidence[source]["data"], name, previous) for source in sources):
            raise ValueError("Need an explicit request to forget the entire memory")
    save_memory(name, body, digest(previous))
    return {"memory": name, "removed": body is None}


def asks_to_forget(text, name, previous):
    match = re.fullmatch(
        r"(?:please )?(?:forget|delete|remove) (?:(?:the|my) )?"
        r"(?:memory (?:about |of )?)?(.+?)[.!]?",
        text.strip().casefold(),
    )
    return bool(
        match
        and match[1] in {name, name.replace("-", " "), previous.strip().rstrip(".").casefold()}
    )
