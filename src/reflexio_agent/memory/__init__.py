"""Learn durable facts from explicit user statements."""

import re
from importlib.resources import files

from reflexio_agent.components import digest, save_memory


def prompt(offline: bool) -> str:
    return files(__package__).joinpath("tune.md" if offline else "extract.md").read_text("utf-8")


def save_change(name, body, sources, evidence, existing):
    if not all(evidence[source]["kind"] == "user" for source in sources):
        raise ValueError("Memory requires user evidence")
    name = re.sub(r"[ _-]+", "-", name.strip().lower())
    key = ("memory", name)
    previous = existing.get(key)
    if previous == body:
        return None
    save_memory(name, body, digest(previous))
    return {"memory": name, "removed": body is None}
