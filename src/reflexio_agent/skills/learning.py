"""Extract reusable procedures and tune installed skill revisions."""

from importlib.resources import files

from reflexio_agent.components import digest, stage_learned_skill


def prompt(offline: bool) -> str:
    return files(__package__).joinpath("tune.md" if offline else "extract.md").read_text("utf-8")


def stage_change(name, body, sources, evidence, existing, *, offline):
    previous = existing.get(("skills", name))
    if body is None or (previous is None) == offline:
        raise ValueError("Unexpected skill operation")
    cited = [evidence[source] for source in sources]
    feedback = [event for event in cited if event["kind"] == "user"]
    if not feedback:
        raise ValueError("Skill requires user evidence")
    expected = digest(previous)
    if offline and not any(
        use["kind"] == "skill_used"
        and use["data"] == {"name": name, "revision": expected}
        and any(user["seq"] > use["seq"] for user in feedback)
        for use in cited
    ):
        raise ValueError("Tuning requires feedback on this skill revision")
    if previous == body:
        return None
    return stage_learned_skill(name, body, sources, expected)
