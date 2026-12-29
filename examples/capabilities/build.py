"""Build portable examples outside the wheel. No host data or network access."""

import json
import sys
from pathlib import Path

from reflexio_agent.components.packages import fingerprint, validate

HERE = Path(__file__).parent


def release(name, purpose, **parts):
    return validate(
        dict(
            format=1,
            name=name,
            author="Reflexio examples",
            revision=1,
            purpose=purpose,
            parts=parts,
        )
    )


def examples():
    for kind in ("Tasks", "Notes"):
        yield release(
            kind.lower() + "-board",
            "Group tasks by progress and review completion."
            if kind == "Tasks"
            else "Browse notes by folder and open the original document.",
            page=f"<title>{kind}</title>" + (HERE / "library.html").read_text(),
        )
    yield release(
        "weather-walk",
        "Compare days for a walk using the local forecast and rain risk.",
        skills="""---
name: weather-walk
description: Compare the weather for a walk or run across several days
---
Use an explicit city, or ask for one if the user has not shared a nearby city.
Use the forecast connector with local dates, temperature units, daily lows and
highs, weather code and maximum rain probability. Ask about timing if relevant.
Show the forecast and explain the tradeoff. Do not infer hourly conditions from
daily values. Never create a repeating schedule without an explicit request.
""",
        workflows=json.dumps(
            [
                "Confirm the city and preferred units.",
                "Use the weather-walk skill to compare forecast days.",
                "Explain the best day and uncertainty in the underlying data.",
            ]
        ),
    )
    yield release(
        "related",
        "Follow direct and two-hop memory links.",
        retriever=(HERE / "related.py").read_text(),
    )


def build(folder):
    folder.mkdir(parents=True, exist_ok=True)
    releases = list(examples())
    for item in releases:
        (folder / (item["name"] + ".json")).write_text(json.dumps(item, indent=2))
    catalog = dict(releases=releases, revoked=[])
    (folder / "catalog.json").write_text(json.dumps(catalog, indent=2))
    print(fingerprint(catalog))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
