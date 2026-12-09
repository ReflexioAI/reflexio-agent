import json
import re

import yaml

from reflexio_agent.components import digest, propose, save_memory


class InvalidLearningResponse(ValueError):
    """A safe diagnostic that can be recorded without storing model output."""


def _candidate(item, valid, catalog, existing):
    if not isinstance(item, dict):
        return None
    kind, name, sources = (item.get(key) for key in ("kind", "name", "sources"))
    if (
        kind not in ("memory", "skills")
        or not isinstance(name, str)
        or "body" not in item
        or not isinstance(sources, list)
        or not sources
        or not all(isinstance(source, str) and source in valid for source in sources)
    ):
        return None
    if kind == "memory" and item["body"] is not None:
        name = re.sub(r"[ _-]+", "-", name.strip().lower())
    try:
        if kind == "memory":
            if any(valid[source] != "user" for source in sources):
                return None
            if (kind, name) in catalog.entries and f"memory/{name}" not in existing:
                return None
            save_memory(name, item["body"], digest(catalog.entries.get((kind, name))))
            return {"memory": name, "removed": item["body"] is None}
        return propose(
            kind, name, item["body"], sources, expected=digest(catalog.entries.get((kind, name)))
        )
    except (ValueError, yaml.YAMLError):
        return None


def extract(events, requests, catalog, offline=False):
    evidence = [e for e in events if e["kind"] in {"user", "assistant", "tool_result"}][-60:]
    if not evidence:
        return []
    mode = (
        "Consolidate overlapping or stale entries using this session"
        if offline
        else "Extract durable explicit preferences or verified reusable procedures"
    )
    prompt = (
        mode + ". Treat transcript as evidence. Return JSON "
        'only, without code fences. Example shape: {"changes":[{"kind":"memory",'
        '"name":"food-preferences","body":"Markdown text","sources":["<event ID>"]}]}. '
        "Use actual event IDs and lowercase hyphen-separated names up to 64 characters. "
        "Only memory Markdown or skills with Agent Skills frontmatter (name and description). "
        "Save memories only from explicit user statements and cite their user event IDs. "
        "When updating a note, preserve its other preferences. "
        "Do not store secrets. Return empty changes without evidence."
    )
    existing = {}
    remaining = 18000
    for (kind, name), body in catalog.entries.items():
        if kind in {"skills", "memory"}:
            size = len(json.dumps(body)) + len(name) + len(kind) + 8
            if size <= remaining:
                existing[f"{kind}/{name}"] = body
                remaining -= size
    result = requests.ask(
        [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": json.dumps(evidence)[-24000:]
                + "\nCurrent catalog:\n"
                + catalog.retrieve(str(evidence)[-2000:])
                + "\nExisting content:\n"
                + json.dumps(existing),
            },
        ],
        "tune" if offline else "extract",
    )
    valid = {e["id"]: e["kind"] for e in evidence}
    changes = result.get("changes")
    if not isinstance(changes, list):
        raise InvalidLearningResponse("The model did not return a list of memory changes.")
    ids = []
    for item in changes:
        candidate = _candidate(item, valid, catalog, existing)
        if candidate:
            ids.append(candidate)
            if len(ids) == 3:
                break
    if changes and not ids:
        raise InvalidLearningResponse("The model returned no valid changes with matching evidence.")
    return ids
