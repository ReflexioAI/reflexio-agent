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


def save_change(name, body, sources, evidence, existing, quote=None):
    if not all(evidence[source]["kind"] == "user" for source in sources):
        raise ValueError("Memory requires user evidence")
    if isinstance(body, str) and re.search(
        r"(?im)^\s*(?:(?:next time|from now on)\b|下次|以后请)", body
    ):
        raise ValueError("Behavior instructions belong in skills")
    if (
        body
        and isinstance(quote, str)
        and re.search(
            r"\b(save|create|remember|build)\b[^.!?]*\b(tool|workflow|skill|subagent|specialist)\b",
            quote,
            re.I,
        )
    ):
        raise ValueError("A request to create a capability is not a user fact")
    name = re.sub(r"[ _-]+", "-", name.strip().lower())
    key = ("memory", name)
    previous = existing.get(key)
    if previous == body:
        return None
    save_memory(name, body, digest(previous))
    return {"memory": name, "removed": body is None}
