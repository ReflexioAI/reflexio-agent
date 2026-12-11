import re
import unicodedata
from itertools import groupby


def _normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def _latin_or_ascii(char):
    return char.isascii() or unicodedata.name(char, "").startswith("LATIN ")


def unicode_matches(entries, query):
    """Use the OSS Unicode coverage approach for unsegmented and mixed-script text."""
    if not any(char.isalnum() and not char.isascii() for char in query):
        return []
    unicode_terms = {}
    words = {}
    for token in re.findall(r"[^\W_]+", _normalize(query)[:4000]):
        for latin, chars in groupby(token, _latin_or_ascii):
            run = "".join(chars)
            if latin:
                words[run] = None
            else:
                grams = (run,) if len(run) == 1 else (run[i : i + 2] for i in range(len(run) - 1))
                unicode_terms.update(dict.fromkeys(grams))
    terms = list(unicode_terms | words)[:16]
    matches = []
    for (kind, name), body in entries.items():
        title = _normalize(name) + " "
        score = 0
        best = ""
        # Measure coverage on normalized text, but return a slice of the original.
        for offset in range(0, max(1, len(body) - 120), 480):
            excerpt = body[offset : offset + 600]
            text = title + _normalize(excerpt)
            coverage = sum(term in text for term in terms)
            if coverage > score:
                score, best = coverage, excerpt
        if score:
            matches.append((-score, kind, name, best))
    return [(kind, name, text) for _, kind, name, text in sorted(matches)[:20]]


def fuse(lexical, semantic):
    """Fuse separately ranked candidates by reciprocal rank, keeping lexical excerpts."""
    results = {}
    scores = {}
    for ranking in (lexical, semantic):
        for rank, (kind, name, excerpt) in enumerate(ranking, 1):
            key = (kind, name)
            scores[key] = scores.get(key, 0.0) + 1 / (60 + rank)
            results.setdefault(key, (kind, name, excerpt))
    return sorted(results.values(), key=lambda row: -scores[row[:2]])
