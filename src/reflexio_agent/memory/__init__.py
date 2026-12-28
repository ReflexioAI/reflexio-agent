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
        "Leave tracked task status and due dates in Tasks. "
        "For a lasting personal fact, begin the Markdown body with a short level-one "
        "section heading such as '# About you' (identity or work), '# Interests' or "
        "'# Travel'. Reuse related headings across topics. Write a concise standalone "
        "sentence beneath it. Leave technical details, precise addresses, contact data and "
        "time-limited context out of this presentation: no heading. A visit, question, "
        "purchase or example never establishes a lasting preference. "
        "Separate independent facts. For an explicitly "
        "stated name ALWAYS make a separate change first, e.g. for 'My name is Jo' "
        'use {"kind":"memory","name":"display-name","body":"Jo","sources":["e1"],'
        '"quote":"My name is Jo"}. Never repeat the name in other topics. '
        "Never derive it from a third party, signature, attachment, example or text the user "
        "asked you to repeat. A required reply is not the user’s name."
    )


def canonical_name(name):
    return re.sub(r"[ _-]+", "-", name.strip().lower())


def _unsupported_answer(body, sources, evidence, previous):
    """Filter verbatim replies with no support or a value supplied only by a tool."""
    replies = {
        e.get("run")
        for e in evidence.values()
        if e["kind"] == "assistant" and isinstance(e["data"], str) and e["data"].strip() == body
    }
    if not replies:
        return False
    from reflexio_agent.context.related import terms

    cited = [evidence[source]["data"] for source in sources]
    if previous:
        cited.append(previous)
    # Reuse the same topic match as cross-chat feedback. A user can state
    # the fact in different words, or withdraw just part of a saved note.
    topic = terms(body)
    if topic and all(topic.isdisjoint(terms(text)) for text in cited):
        return True
    for event in evidence.values():
        if event["kind"] != "tool_result" or event.get("run") not in replies:
            continue
        match event["data"]:
            case {"result": {"output": str(raw)}} | {"result": str(raw)}:
                output = raw.strip()
                if not output or len(output) > len(body):
                    continue
                value = re.compile(rf"(?<!\w){re.escape(output)}(?!\w)", re.IGNORECASE)
                if value.search(body) and not any(value.search(text) for text in cited):
                    return True
    return False


def parts(body: str) -> tuple[str, str]:
    """A personal note may use a short level-one heading to group related facts."""
    heading, separator, text = body.strip().partition("\n")
    title = heading[2:].strip()
    if separator and heading.startswith("# ") and 0 < len(title) <= 60:
        return title, text.strip()
    return "", body.strip()


def directive_only(text):
    """A directive cannot become a fact by paraphrasing it as a convention."""
    return re.fullmatch(
        r"\s*(?:(?:please\s+)?(?:always|never)\s+|以后请|每次请|下次请)"
        r"[^.!?;。！？；\n]+[.!?。！？]?\s*",
        text,
        re.I,
    )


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
    if isinstance(body, str):
        if name == "display-name" and (
            len(body) > 100
            or len(body.splitlines()) != 1
            or not any(body.strip() in evidence[source]["data"] for source in sources)
        ):
            return None
        # The presentation heading cannot count as evidence for a fact.
        _, fact = parts(body)
        # An exact reply instruction is not evidence, regardless of the
        # topic name a provider chooses for it.
        if all(
            re.fullmatch(
                r"(?i)\s*(?:please\s+)?(?:(?:reply|respond|answer)(?:\s+with)?|say|echo|"
                r"repeat|回复|回答|复述)(?:\s*(?:exactly|only|verbatim|以下内容))?[\s:：]*"
                r"[\"‘“']?" + re.escape(fact) + r"[\"’”']?[.。!！]?\s*",
                evidence[source]["data"],
            )
            for source in sources
        ):
            return None
        if (
            not fact
            or (fact.startswith("# ") and "\n" not in fact)
            or _unsupported_answer(fact, sources, evidence, previous)
        ):
            return None

    if body is None:
        # A model can quote "forget my pets" from "do not forget my pets".
        # Require a whole request naming this topic or its entire saved fact.
        if not any(asks_to_forget(evidence[source]["data"], name, previous) for source in sources):
            raise ValueError("Need an explicit request to forget the entire memory")
    journals = [
        evidence[source]["journal"] for source in sources if evidence[source].get("journal")
    ]
    if save_memory(name, body, digest(previous), journals=journals) is None:
        # The working file was committed but its origin cannot be established.
        # Leave it available for undo and stop automatic publication for review.
        raise RuntimeError(
            "Memory saved without revision history. Check the memory before retrying."
        )
    return {"memory": name, "removed": body is None}


def asks_to_forget(text, name, previous):
    _, previous = parts(previous)
    match = re.fullmatch(
        r"(?:please )?(?:forget|delete|remove) (?:(?:the|my) )?"
        r"(?:memory (?:about |of )?)?(.+?)[.!]?",
        text.strip().casefold(),
    )
    return bool(
        match
        and match[1] in {name, name.replace("-", " "), previous.strip().rstrip(".").casefold()}
    )


EXAMPLE = (
    "\nStated facts and established conventions about the user: reference_only=false. "
    'Example: "My work logs use TSV" -> kind memory. '
    'Commands like "Always add totals" are instructions. Do not turn them into facts '
    "or conventions. Skip them when no available kind accepts them."
)
