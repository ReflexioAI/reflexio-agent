import re
from dataclasses import dataclass

from reflexio_agent.components import FILES, digest, target
from reflexio_agent.configuration import home
from reflexio_agent.memory import excerpt
from reflexio_agent.skills import metadata


@dataclass(frozen=True)
class Catalog:
    entries: dict
    descriptions: dict

    @classmethod
    def load(cls):
        entries = {}
        descriptions = {}
        for kind, file in FILES.items():
            for path in sorted((home() / kind).glob("*/" + file)):
                name = path.parent.name
                entry = target(kind, name)
                if entry.stat().st_size > 200000:
                    continue
                body = entry.read_text()
                if kind == "skills":
                    try:
                        description = metadata(name, body)
                    except ValueError:
                        continue
                elif kind == "memory":
                    description = excerpt(body)
                else:
                    description = name
                entries[kind, name] = body
                descriptions[kind, name] = description
        return cls(entries, descriptions)

    def retrieve(self, query):
        words = set(re.findall(r"\w+", query.lower()))
        results = []
        for (kind, name), description in self.descriptions.items():
            score = len(words.intersection(re.findall(r"\w+", (name + " " + description).lower())))
            results.append((score, f"{kind}/{name}: {description}"))
        return "\n".join(value for _, value in sorted(results, reverse=True)[:20])[:6000]

    def versions(self):
        return {f"{k}/{n}": digest(body) for (k, n), body in self.entries.items()}
