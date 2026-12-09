import re
import sqlite3
from contextlib import closing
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
            folder = home() / kind
            names = {path.parent.name for path in folder.glob("*/" + file)}
            if kind == "memory":
                names.update(path.stem for path in folder.glob("*.md"))
            for name in sorted(names):
                try:
                    entry = target(kind, name)
                    if not entry.is_file() or entry.stat().st_size > 200000:
                        continue
                    body = entry.read_text()
                except (FileNotFoundError, ValueError):
                    continue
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
        if not isinstance(query, str):
            raise ValueError("Expected a text query")
        terms = list(dict.fromkeys(re.findall(r"[^\W_]+", query.lower())))[:64]
        if not terms:
            return ""
        # Reflexio's lexical search uses SQLite FTS5 and BM25. The Markdown
        # files remain authoritative, so this index only lives for the lookup.
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "CREATE VIRTUAL TABLE docs USING fts5("
                "kind UNINDEXED, name, body, tokenize='porter unicode61')"
            )
            db.executemany(
                "INSERT INTO docs VALUES (?, ?, ?)",
                (
                    (kind, name, body)
                    for (kind, name), body in self.entries.items()
                    if kind in {"memory", "skills"}
                ),
            )
            matches = db.execute(
                "SELECT kind, name, snippet(docs, 2, '', '', ' … ', 48) FROM docs "
                "WHERE docs MATCH ? ORDER BY bm25(docs), kind, name LIMIT 20",
                (" OR ".join(f'"{term}"' for term in terms),),
            )
            return "\n".join(f"{k}/{n}: {snippet[:600]}" for k, n, snippet in matches)[:6000]

    def versions(self):
        return {f"{k}/{n}": digest(body) for (k, n), body in self.entries.items()}
