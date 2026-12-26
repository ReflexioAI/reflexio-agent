"""A reversible view of saved GET tools. Dispatch always uses an original definition."""

import re
from collections import defaultdict
from dataclasses import dataclass
from itertools import takewhile
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Family:
    name: str
    members: dict[str, dict]
    common: list[str]

    def choices(self):
        return {
            name: [key for key in spec["parameters"] if key not in self.common]
            for name, spec in self.members.items()
        }

    def select(self, inputs):
        provided = set(inputs)
        incomplete = []
        for name, spec in self.members.items():
            fields = set(spec["parameters"])
            if provided == fields:
                return name
            if provided < fields:
                incomplete.append(fields - provided)
        if len(incomplete) == 1:
            raise ValueError("Missing required variant inputs: " + ", ".join(sorted(incomplete[0])))
        raise ValueError(
            "Expected common inputs plus exactly one variant: "
            + ", ".join(self.common)
            + summary(self.choices())
        )


def summary(options):
    return " + one of " + " | ".join(
        dict.fromkeys("(" + ", ".join(fields) + ")" for fields in options.values())
    )


def matching_keys(options, query):
    """An explicit variant or a unique keyword can narrow the prompt, never authority."""
    terms = set(re.findall(r"[a-z0-9_]+", query.lower()))
    unique = set()
    for name, keys in options.items():
        if name in query.split():
            return keys
        for term in terms.intersection([*name.split("-"), *keys]):
            if all(
                other == name or term not in [*other.split("-"), *fields]
                for other, fields in options.items()
            ):
                unique.add(name)
    return options[unique.pop()] if len(unique) == 1 else None


def group(specs, reserved):
    """Group only compatible signatures. Avoid inventing options from a union of fields."""
    by_url = defaultdict(dict)
    for name, spec in sorted(specs.items()):
        endpoint = spec.get("endpoint")
        if isinstance(endpoint, str) and endpoint.startswith("https://"):
            by_url[endpoint][name] = spec
    candidates = defaultdict(list)
    for endpoint, members in by_url.items():
        if not 2 <= len(members) <= 12:
            continue
        words = zip(*(name.split("-") for name in members), strict=False)
        prefix = [column[0] for column in takewhile(lambda col: len(set(col)) == 1, words)]
        if not prefix:
            continue
        try:
            url = urlsplit(endpoint)
        except ValueError:
            continue
        if not url.hostname or url.username or url.query or url.fragment:
            continue
        # Only reuse words already public in tool names. Never publish a private URL.
        leaf = url.path.rstrip("/").split("/")[-1]
        if leaf not in prefix and any(leaf in name.split("-") for name in members):
            prefix.append(leaf)
        alias = "-".join(prefix)
        if alias in reserved or len(alias) > 64:
            continue
        first = next(iter(members.values()))["parameters"]
        common = [p for p in first if all(p in s["parameters"] for s in members.values())]
        if not common:
            continue
        family = Family(alias, members, common)
        # Prove the projected interface routes each old call back to the same contract.
        # Ambiguous variants with identical keys and different purposes stay separate.
        if all(family.select(s["parameters"]) == n for n, s in members.items()):
            candidates[alias].append(family)
    return {name: items[0] for name, items in candidates.items() if len(items) == 1}
