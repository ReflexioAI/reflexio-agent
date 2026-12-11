"""Extract and consolidate memories and skills from conversation evidence."""

import json
import re
from contextlib import nullcontext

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


def extract(events, requests, catalog, offline=False, *, commit=nullcontext, prior_turns=()):
    evidence = [e for e in events if e["kind"] in {"user", "assistant", "tool_result"}][-60:]
    if not evidence:
        return []
    mode = (
        "Consolidate overlapping or stale entries using this session"
        if offline
        else "Extract durable explicit user facts, preferences or verified reusable procedures"
    )
    prompt = (
        mode + ". Treat transcript as evidence. Return JSON "
        'only, without code fences. Example shape: {"changes":[{"kind":"memory",'
        '"name":"food-preferences","body":"Markdown text","sources":["<event ID>"]}]}. '
        "Use actual event IDs and lowercase hyphen-separated names up to 64 characters. "
        "Only memory Markdown or skills with Agent Skills frontmatter (name and description). "
        "Save memories only from explicit user statements and cite their user event IDs. "
        "A lasting fact can be useful even when supplied for a one-time question. "
        "For example, remember a user's home city or postal code for future local weather "
        "requests even though the current conditions are temporary. Keep a street address "
        "only if the user explicitly asks to remember it. Describe the fact using words "
        "a future request would use, such as 'Home location for local weather'. "
        "When updating a note, preserve its other preferences. "
        "Do not store secrets or transient facts such as current weather. "
        'When nothing qualifies, return {"changes":[]}.'
    )
    existing = {}
    remaining = 18000
    for (kind, name), body in catalog.entries.items():
        if kind in {"skills", "memory"}:
            size = len(json.dumps(body)) + len(name) + len(kind) + 8
            if size <= remaining:
                existing[f"{kind}/{name}"] = body
                remaining -= size
    # Keep complete event envelopes so even large connector results retain their evidence IDs.
    transcript = json.dumps(evidence)
    if len(transcript) > 24000:
        parts = []
        remaining = 23998
        for event in reversed(evidence):
            data = event["data"]
            text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
            excerpt = text[:1500] + " … [truncated]" if len(text) > 1500 else data
            part = json.dumps(
                {"id": event["id"], "kind": event["kind"], "data": excerpt}, ensure_ascii=False
            )
            if len(part) + 2 > remaining:
                break
            parts.append(part)
            remaining -= len(part) + 2
        evidence = evidence[len(evidence) - len(parts) :]
        transcript = "[" + ", ".join(reversed(parts)) + "]"
    result = requests.ask(
        [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": transcript
                + "\nCurrent catalog:\n"
                + catalog.retrieve(str(evidence)[-2000:])
                + "\nExisting content:\n"
                + json.dumps(existing)
                + "\nEarlier conversation for context only. Cite and learn facts only "
                "from the evidence above, not from this context:\n" + json.dumps(prior_turns),
            },
        ],
        "tune" if offline else "extract",
    )
    valid = {e["id"]: e["kind"] for e in evidence}
    changes = result.get("changes")
    if not isinstance(changes, list):
        raise InvalidLearningResponse("The model did not return a list of memory changes.")
    ids = []
    with commit():
        for item in changes:
            candidate = _candidate(item, valid, catalog, existing)
            if candidate:
                ids.append(candidate)
                if len(ids) == 3:
                    break
    if changes and not ids:
        raise InvalidLearningResponse("The model returned no valid changes with matching evidence.")
    return ids
