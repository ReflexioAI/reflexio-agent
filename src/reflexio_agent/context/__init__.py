import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from functools import cached_property
from itertools import zip_longest

from filelock import FileLock

from reflexio_agent.components import FILES, digest, revisions, target
from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.context.lexical import fuse, unicode_matches
from reflexio_agent.memory import parts as memory_parts
from reflexio_agent.skills import instructions, is_rule, metadata
from reflexio_agent.subagents import library


def interleave(*groups):
    return [item for row in zip_longest(*groups) for item in row if item is not None]


def named(query):
    """Match whole component names, including ones beyond the lexical query limit."""
    return set(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", query.casefold()))


def fit(lines, budget):
    """Keep complete records. An oversized record must not hide a later small one."""
    selected = []
    for line in lines:
        cost = len(line) + bool(selected)
        if cost <= budget:
            selected.append(line)
            budget -= cost
    return "\n".join(selected)


# Common question words alone are weak evidence for disclosing personal context.
_FILLER = frozenset(
    "a an and are at be can do for how i in is it "
    "me my of on or please the to what which with you".split()
)


def _memory_excerpt(body: str) -> str:
    """Keep discovery proportional to the number of relevant notes."""
    return next(
        (part.strip()[:400] for part in memory_parts(body)[1].split("\n\n") if part.strip()), ""
    )


def _fts_excerpt(marked: str) -> str:
    hit = marked.find("\x01")
    start = hit - 100 if hit > 500 else 0
    return marked[start:].replace("\x01", "").replace("\x02", "")[:600]


@dataclass(frozen=True)
class Catalog:
    entries: dict
    descriptions: dict
    lineage: dict = field(default_factory=dict)

    @classmethod
    def load(cls, kinds=FILES):
        with FileLock(internal(home(), "changes.lock")):
            return cls._load(tuple(kinds))

    @classmethod
    def _load(cls, kinds):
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
        lineage = revisions.reconcile(entries, kinds)
        for key in entries.keys() - lineage.keys():
            del entries[key], descriptions[key]
        return cls(entries, descriptions, lineage)

    def check_entry(self, kind, name):
        """A model can ask for an entry that was removed while it was deciding."""
        key = kind, name
        if key not in self.lineage:
            return
        entry = target(kind, name)
        if (
            not entry.is_file()
            or entry.stat().st_size > 200000
            or entry.read_text() != self.entries[key]
            or (kind == "subagents" and library.info(name)["retired"])
        ):
            raise ValueError("Component changed. No matching revision. Start a new turn.")

    def restrict(self, kinds):
        """Keep inactive revisions out of model context without changing the index."""
        if all(kind in kinds for kind, _ in self.entries):
            return self
        return Catalog(
            *(
                {key: value for key, value in items.items() if key[0] in kinds}
                for items in (self.entries, self.descriptions, self.lineage)
            )
        )

    def searchable(self):
        """Index the name once, separately from the description and instructions."""
        entries = {}
        for key, body in self.entries.items():
            if key[0] == "memory":
                entries[key] = body
            elif key[0] == "skills":
                entries[key] = (self.descriptions.get(key, "") + "\n" + instructions(body)).strip()
        return entries

    @cached_property
    def rule_names(self):
        return tuple(n for (k, n), body in self.entries.items() if k == "skills" and is_rule(body))

    def retrieve(self, query, *, expansion="", semantic=()):
        matches = self.select(
            self.searchable(), query, expansion=expansion, semantic=semantic, rules=self.rule_names
        )
        return self.excerpts(matches)

    def facts(self, matches, *, profile=False):
        """Keep each fact with its identifier when the prompt is fitted line by line."""
        # A greeting need not match any words in the name. Use only the active
        # catalog revision, within the usual budget for background facts.
        identity = ("memory", "display-name")
        name = self.entries.get(identity, "").strip() if profile else ""
        facts = []
        if name and len(name) <= 100 and name.isprintable():
            facts.append((*identity, "The user's name is " + json.dumps(name, ensure_ascii=False)))
        for k, n, text in matches:
            if k == "memory" and not (profile and (k, n) == identity):
                # Headings aid discovery but aren't part of the statement itself.
                facts.append((k, n, " ".join(memory_parts(text)[1].split())))
        return self.excerpts(facts)

    @staticmethod
    def excerpts(matches):
        return fit((f"{k}/{n}: {snippet}" for k, n, snippet in matches), 6000)

    @staticmethod
    def select(entries, query, *, expansion="", semantic=(), limit=20, rules=(), preview=False):
        """Rank within each kind, then lend unused places to the other kinds.

        Source prefixes distinguish e.g. saved and temporary tools. Explicit names
        take precedence even when a long body would fall below the BM25 cutoff.
        """
        if not isinstance(query, str):
            raise ValueError("Expected a text query")
        names = named(query)
        qualified = set(re.findall(r"\b[a-z]+/[a-z0-9-]+", query.casefold()))

        def public_name(key):
            return key[0].rsplit("/", 1)[-1] + "/" + key[1]

        rules = set(rules)
        groups = defaultdict(dict)
        direct = {}
        for key, body in entries.items():
            kind, name = key
            group = kind.rsplit("/", 1)[-1]
            if kind == "skills" and name in rules:
                if preview:
                    continue
                group = "rules"
            groups[group][key] = body
            if name in names and (
                (name not in _FILLER and not name.isdecimal())
                or query.strip().casefold() == name
                or public_name(key) in qualified
            ):
                direct[key] = body[:600]
        rankings = []
        for kind, group in groups.items():
            related = [row for row in semantic if row[:2] in group]
            # Rank all names, including aliases. Allow room for duplicate facts
            # before collapsing them so the cutoff counts distinct previews.
            distinct = preview and kind == "memory"
            extra = len(group) - len(set(group.values())) if distinct else 0
            hits = Catalog.rank(
                group, query, expansion=expansion, semantic=related, limit=limit + extra
            )
            seen = {group[key] for key in direct if key in group} if distinct else set()
            selected = []
            for row in hits:
                key = row[:2]
                if key in direct:
                    direct[key] = row[2]
                elif not distinct or group[key] not in seen:
                    selected.append(row)
                    if distinct:
                        seen.add(group[key])
            rankings.append(selected)
        first = sorted(direct, key=lambda key: public_name(key) not in qualified)
        pinned = [(k, n, direct[k, n]) for k, n in first]
        return (pinned + interleave(*rankings))[:limit]

    @staticmethod
    def listing(lines, index, query, budget):
        """Offer a small inventory in full. Search a larger one on demand."""
        if not query or sum(len(line) + 1 for line in lines.values()) <= budget + 1:
            names = named(query)
            keys = sorted(lines, key=lambda key: key[1] not in names)
        else:
            keys = [row[:2] for row in Catalog.select(index, query)]
        return fit((lines[key] for key in keys), budget)

    def specialists(self):
        return {
            key: " ".join(body.split("## Specialist memory", 1)[0].split())
            for key, body in self.entries.items()
            if key[0] == "subagents"
        }

    def roles(self, query, *, search=False, budget=3000):
        index = self.specialists()
        lines = {key: f"subagents/{key[1]} — {role[:120]}" for key, role in index.items()}
        if search:
            return fit((lines[row[:2]] for row in self.select(index, query)), budget)
        return self.listing(lines, index, query, budget)

    @staticmethod
    def rank(entries, query, *, expansion="", semantic=(), limit=20):
        if not isinstance(query, str):
            raise ValueError("Expected a text query")
        queries = [
            terms
            for text in (expansion, query)
            if (
                terms := list(
                    dict.fromkeys(
                        w for w in re.findall(r"[^\W_]+", text.lower()) if w not in _FILLER
                    )
                )[:64]
            )
        ]
        if not queries:
            return list(semantic)[:limit]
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
                ranked = [Catalog._keyword_matches(entries, terms, limit) for terms in queries]
            else:
                db.executemany(
                    "INSERT INTO docs VALUES (?, ?, ?)",
                    ((kind, name, body) for (kind, name), body in entries.items()),
                )
                ranked = [
                    db.execute(
                        "SELECT kind, name, snippet(docs, 2, char(1), char(2), ' … ', 48) "
                        "FROM docs WHERE docs MATCH ? ORDER BY bm25(docs), kind, name LIMIT ?",
                        # Bare numbers in a question must not select arbitrary numbered files.
                        (
                            " OR ".join(
                                f'body : "{term}"' if term.isdecimal() else f'"{term}"'
                                for term in terms
                            ),
                            limit,
                        ),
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
        unicode_rank = unicode_matches(entries, query + " " + expansion, limit)
        if unicode_rank:
            ranked = fuse(ranked, unicode_rank)
        if semantic:
            ranked = fuse(ranked, semantic)
        return ranked[:limit]

    @staticmethod
    def _keyword_matches(entries, terms, limit=20):
        # Some system Python builds omit the optional SQLite FTS5 extension.
        matches = []
        for (kind, name), body in entries.items():
            text = (name + " " + body).lower()
            positions = [
                text.find(term)
                for term in terms
                if term in text and (not term.isdecimal() or term in body)
            ]
            if positions:
                start = max(0, min(positions) - len(name) - 81)
                matches.append((-len(positions), kind, name, body[start : start + 600]))
        return [(kind, name, text) for _, kind, name, text in sorted(matches)[:limit]]

    def versions(self):
        return {f"{k}/{n}": digest(body) for (k, n), body in self.entries.items()}
