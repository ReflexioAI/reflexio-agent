import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from itertools import zip_longest

from reflexio_agent.components import FILES, digest, target
from reflexio_agent.configuration import home
from reflexio_agent.context.lexical import fuse, unicode_matches
from reflexio_agent.skills import metadata
from reflexio_agent.subagents import library


def _memory_excerpt(body: str) -> str:
    """Keep discovery proportional to the number of relevant notes."""
    return next((part.strip()[:400] for part in body.split("\n\n") if part.strip()), "")


def _fts_excerpt(marked: str) -> str:
    hit = marked.find("\x01")
    start = hit - 100 if hit > 500 else 0
    return marked[start:].replace("\x01", "").replace("\x02", "")[:600]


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
                    if kind == "subagents" and library.info(name)["retired"]:
                        continue
                    body = entry.read_text()
                except (OSError, ValueError):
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

    def searchable(self):
        return {key: body for key, body in self.entries.items() if key[0] in {"memory", "skills"}}

    def retrieve(self, query, *, expansion="", semantic=()):
        ranked = self.rank(self.searchable(), query, expansion=expansion, semantic=semantic)
        return "\n".join(f"{kind}/{name}: {snippet}" for kind, name, snippet in ranked)[:6000]

    @staticmethod
    def rank(entries, query, *, expansion="", semantic=()):
        if not isinstance(query, str):
            raise ValueError("Expected a text query")
        queries = [
            terms
            for text in (expansion, query)
            if (terms := list(dict.fromkeys(re.findall(r"[^\W_]+", text.lower())))[:64])
        ]
        if not queries:
            return []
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
                ranked = [Catalog._keyword_matches(entries, terms) for terms in queries]
            else:
                db.executemany(
                    "INSERT INTO docs VALUES (?, ?, ?)",
                    ((kind, name, body) for (kind, name), body in entries.items()),
                )
                ranked = [
                    db.execute(
                        "SELECT kind, name, snippet(docs, 2, char(1), char(2), ' … ', 48) "
                        "FROM docs WHERE docs MATCH ? ORDER BY bm25(docs), kind, name LIMIT 20",
                        (" OR ".join(f'"{term}"' for term in terms),),
                    ).fetchall()
                    for terms in queries
                ]
            # Give both queries room before applying the result cap.
            matches = {}
            for pair in zip_longest(*ranked):
                for index, match in enumerate(pair):
                    if match is not None:
                        kind, name, snippet = match
                        key = (kind, name)
                        # Prefer the original query's excerpt for shared matches.
                        if index == 1 or key not in matches:
                            matches[key] = _fts_excerpt(snippet)
        ranked = [(kind, name, snippet) for (kind, name), snippet in matches.items()]
        unicode_rank = unicode_matches(entries, query + " " + expansion)
        if unicode_rank:
            ranked = fuse(ranked, unicode_rank)
        if semantic:
            ranked = fuse(ranked, semantic)
        return ranked[:20]

    @staticmethod
    def _keyword_matches(entries, terms):
        # Some system Python builds omit the optional SQLite FTS5 extension.
        matches = []
        for (kind, name), body in entries.items():
            text = (name + " " + body).lower()
            positions = [text.find(term) for term in terms if term in text]
            if positions:
                start = max(0, min(positions) - len(name) - 81)
                matches.append((-len(positions), kind, name, body[start : start + 600]))
        return [(kind, name, text) for _, kind, name, text in sorted(matches)[:20]]

    def versions(self):
        return {f"{k}/{n}": digest(body) for (k, n), body in self.entries.items()}
