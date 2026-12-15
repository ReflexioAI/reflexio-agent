"""Derive connections and maintenance suggestions without modifying Markdown."""

import re
import time
from collections import Counter, defaultdict
from difflib import get_close_matches
from pathlib import Path

from reflexio_agent.tools.note_search import TAG, WIKI

STOP = set("that this from have with about into their your when what will which they there".split())


def keywords(text):
    return [word for word in re.findall(r"[^\W_]{4,}", text.casefold()[:6000]) if word not in STOP]


def graph(docs):
    names = defaultdict(list)
    links = defaultdict(set)
    broken = defaultdict(set)
    for path in docs:
        names[Path(path).stem].append(path)
    for path, doc in docs.items():
        for name in WIKI.findall(doc["text"]):
            name = name.removesuffix(".md")
            target = name + ".md"
            if target not in docs:
                if len(names[name]) != 1:
                    broken[path].add(name)
                    continue
                target = names[name][0]
            links[target].add(path)
    return links, broken


def suggest(index, embed, text, path):
    docs = index.docs
    words = Counter(keywords(text))
    hits = index.search(" ".join(w for w, _ in words.most_common(8)), embed, limit=5)
    related = [hit["path"] for hit in hits if hit["path"] != path][:3]
    tags = Counter(tag for name in related for tag in docs[name]["tags"])
    tags.update(w for w, count in words.items() if count > 1)
    existing = set(TAG.findall(text))
    title = re.sub(r"[^\w -]", "", text.strip().split("\n")[0])[:64].strip() or "Note"
    folder = Path(related[0]).parent if related else Path("Inbox")
    if folder.parts and folder.parts[0] in {"Reflexio Sessions", "Archive", "Topics"}:
        folder = Path("Inbox")
    return dict(
        related=related,
        tags=[tag for tag, _ in tags.most_common() if tag not in existing][:3],
        backlinks=sorted(graph(docs)[0][path]) if path else [],
        target=str(folder / (title + ".md")),
    )


def review(docs):
    links, broken = graph(docs)
    seen = {}
    paragraphs = {}
    decisions = {}
    for source, incoming in links.items():
        for topic in incoming:
            if topic.startswith("Topics/") and docs[source]["modified"] > docs[topic]["modified"]:
                yield topic, "Updated source", source, ""
    for path, doc in docs.items():
        if path.startswith("Archive/"):
            continue
        text = doc["text"]
        key = doc["revision"]
        if key in seen:
            yield path, "Duplicate", seen[key], ""
            continue
        seen[key] = path
        for line in text.splitlines():
            paragraph = " ".join(line.casefold().split())
            if len(paragraph) >= 80 and paragraph in paragraphs and paragraphs[paragraph] != path:
                yield path, "Repeated passage", paragraphs[paragraph], line[:200]
                break
            paragraphs[paragraph] = path
        for match in re.finditer(r"(?im)^([\w -]{3,64}):\s*([^\n]+)$", text):
            label, value = match[1].casefold(), match[2]
            if label in {"status", "reflexio_session", "aliases", "tags", "date", "title"}:
                continue
            if label in decisions and decisions[label][0] != path and decisions[label][1] != value:
                other, previous = decisions[label]
                yield path, "Possible conflict", other, f"{match[1]} · {previous} / {value}"[:250]
            decisions[label] = (path, value)
        for name in sorted(broken[path]):
            closest = get_close_matches(name + ".md", docs, n=1)
            yield path, "Broken link", closest[0] if closest else "", name
        if path.startswith("Projects/") and re.search(
            r"(?im)^status: (complete|completed|done)$", text
        ):
            yield path, "Ready to archive", "", ""
        if time.time() - doc["modified"] > 180 * 86400:
            yield path, "Check freshness", "", ""
        if not links[path] and not WIKI.search(text):
            yield path, "Unlinked note", "", ""
