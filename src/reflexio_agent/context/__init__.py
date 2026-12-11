import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass

from reflexio_agent.components import FILES, digest, target
from reflexio_agent.configuration import home
from reflexio_agent.skills import metadata


def _memory_excerpt(body: str) -> str:
    """Keep discovery proportional to the number of relevant notes."""
    return next((part.strip()[:400] for part in body.split("\n\n") if part.strip()), "")


@dataclass(frozen=True)
class Catalog:
    entries: dict
    descriptions: dict

    @classmethod
    def load(cls, kinds=FILES):
        entries = {}
        descriptions = {}
        for kind in kinds:
            file = FILES[kind]
            folder = home() / kind
            names = (
                {path.stem for path in folder.glob("*.md")}
                if kind == "memory"
                else {path.parent.name for path in folder.glob("*/" + file)}
            )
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
                    description = _memory_excerpt(body)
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
            try:
                db.execute(
                    "CREATE VIRTUAL TABLE docs USING fts5("
                    "kind UNINDEXED, name, body, tokenize='porter unicode61')"
                )
            except sqlite3.OperationalError as exc:
                if "no such module: fts5" not in str(exc):
                    raise
                return self._keyword_matches(terms)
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

    def _keyword_matches(self, terms):
        # Some system Python builds omit the optional SQLite FTS5 extension.
        matches = []
        for (kind, name), body in self.entries.items():
            if kind not in {"memory", "skills"}:
                continue
            text = (name + " " + body).lower()
            positions = [text.find(term) for term in terms if term in text]
            if positions:
                start = max(0, min(positions) - len(name) - 81)
                matches.append((-len(positions), kind, name, body[start : start + 600]))
        return "\n".join(f"{k}/{n}: {text}" for _, k, n, text in sorted(matches)[:20])[:6000]

    def versions(self):
        return {f"{k}/{n}": digest(body) for (k, n), body in self.entries.items()}
