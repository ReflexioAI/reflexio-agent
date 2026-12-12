import re
from pathlib import Path

import yaml


def metadata(name, body):
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", body, re.S)
    try:
        meta = yaml.safe_load(match[1]) if match else None
    except yaml.YAMLError as exc:
        raise ValueError("SKILL.md needs valid YAML frontmatter") from exc
    if not isinstance(meta, dict) or meta.get("name") != name:
        raise ValueError("SKILL.md needs matching name frontmatter")
    description = meta.get("description")
    if not isinstance(description, str) or not 0 < len(description.strip()) <= 1024:
        raise ValueError("SKILL.md needs a description of at most 1024 characters")
    return description


def is_rule(body):
    """Whether a skill declares itself a standing behavior rule."""
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", body, re.S)
    try:
        meta = yaml.safe_load(match[1]) if match else None
    except yaml.YAMLError:
        return False
    extra = meta.get("metadata") if isinstance(meta, dict) else None
    return isinstance(extra, dict) and extra.get("type") == "rule"


def resource(entry: Path, relative: str):
    path = (entry.parent / relative).resolve()
    if not path.is_relative_to(entry.parent) or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Choose a text resource inside the skill bundle (64 KiB maximum)")
    return path.read_text()
