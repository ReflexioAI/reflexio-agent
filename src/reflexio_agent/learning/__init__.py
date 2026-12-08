import json

from reflexio_agent.components import digest, propose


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
        "{changes:[{kind,name,body,sources:[event IDs]}]}. "
        "Only memory Markdown or skills with Agent Skills frontmatter (name and description). "
        "Do not store secrets. Return empty changes without evidence."
    )
    result = requests.ask(
        [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": json.dumps(evidence)[-24000:]
                + "\nCurrent catalog:\n"
                + catalog.retrieve(str(evidence)[-2000:])
                + "\nExisting content:\n"
                + json.dumps(
                    {
                        f"{k}/{n}": b
                        for (k, n), b in catalog.entries.items()
                        if k in {"skills", "memory"}
                    }
                )[:18000],
            },
        ],
        "tune" if offline else "extract",
    )
    valid = {e["id"] for e in evidence}
    ids = []
    for item in result.get("changes", [])[:3]:
        if (
            item["kind"] in {"memory", "skills"}
            and item.get("sources")
            and set(item["sources"]) <= valid
        ):
            ids.append(
                propose(
                    item["kind"],
                    item["name"],
                    item["body"],
                    item["sources"],
                    expected=digest(catalog.entries.get((item["kind"], item["name"]))),
                )
            )
    return ids
