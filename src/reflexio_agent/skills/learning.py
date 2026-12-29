"""Extract reusable procedures and tune installed skill revisions."""

from importlib.resources import files

from reflexio_agent.components import digest, install_learned_skill


def prompt(offline: bool) -> str:
    return files(__package__).joinpath("tune.md" if offline else "extract.md").read_text("utf-8")


# Typographic quotes normalize to ASCII, as in Reflexio's verbatim span check.
OMITTED = "[Attached file omitted from learning]"
QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})


def _quotes(quote, text):
    """Whether `quote` is the user's own typed words in `text`, never a redaction marker."""
    if not isinstance(quote, str) or not isinstance(text, str) or not quote.strip():
        return False
    typed = text.replace(OMITTED, "\0")
    words = quote.strip().translate(QUOTES)
    # Short quotes are fine when they are the whole message, e.g. "以后都用公制".
    whole = typed.replace("\0", "").strip().translate(QUOTES)
    return words in typed.translate(QUOTES) and (len(words) >= 8 or words == whole)


def stage_change(
    name, body, sources, evidence, existing, *, offline, quote=None, turn=None, guard=None
):
    previous = existing.get(("skills", name))
    # Tuning revises an installed skill. Extraction creates one, or replaces or
    # removes an installed one when the user explicitly changes or revokes it.
    if previous is None and (offline or body is None):
        raise ValueError("Unexpected skill operation")
    cited = [evidence[source] for source in sources]
    feedback = [event for event in cited if event["kind"] == "user"]
    if not feedback:
        raise ValueError("Skill requires user evidence")
    # Like Reflexio's playbook evidence, the change must quote the user's own words verbatim,
    # so wording from a reply, tool result or attachment cannot authorize it.
    quoted = [user for user in feedback if _quotes(quote, user["data"])]
    if not quoted:
        raise ValueError("Skill change needs a verbatim quote from a cited user message")
    expected = digest(previous)
    revision = {"name": name, "revision": expected}
    if offline and not any(
        (
            (use["kind"] == "skill_used" and use["data"] == revision)
            or (use["kind"] == "rules_used" and revision in use["data"])
        )
        # The quoted message itself must come after the recorded use.
        and any(user["seq"] > use["seq"] for user in quoted)
        for use in cited
    ):
        raise ValueError("Tuning requires feedback on this skill revision")
    if body is None and previous is not None and len(previous) > 50000:
        # /undo restores through a proposal, which caps text at 50,000 characters.
        raise ValueError("Revoke a skill this large by removing its folder directly")
    if previous == body:
        return None
    change = install_learned_skill(name, body, sources, expected, turn, guard)
    return change and {"skill": name, "removed": body is None, "change": change}


EXAMPLE = (
    "\nCommands to the agent about future behavior: reference_only=false. "
    'Example: "Always show totals first" -> {"kind":"skills","name":"totals-first",'
    '"quote":"Always show totals first","sources":["e1"],'
    '"body":"---\\nname: totals-first\\ndescription: Show totals first in reports'
    '\\nmetadata:\\n  type: rule\\n---\\nLead with totals."}'
)
