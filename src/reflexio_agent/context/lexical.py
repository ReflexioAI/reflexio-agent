import re
import unicodedata


def _normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def unicode_matches(entries, query):
    """Use the OSS Unicode coverage approach for unsegmented and mixed-script text."""
    if not any(char.isalnum() and not char.isascii() for char in query):
        return []
    terms = {}
    for run in re.findall(r"[a-z0-9]+|[^\W\x00-\x7f]+", _normalize(query)):
        tokens = (
            (run,)
            if run.isascii() or len(run) == 1
            else (run[index : index + 2] for index in range(len(run) - 1))
        )
        terms.update(dict.fromkeys(tokens))
        if len(terms) >= 16:
            break
    terms = list(terms)[:16]
    matches = []
    for (kind, name), body in entries.items():
        title = _normalize(name) + " "
        text = title + _normalize(body)
        positions = [position for term in terms if (position := text.find(term)) >= 0]
        if positions:
            offset = max(0, min(positions) - len(title) - 80)
            matches.append((-len(positions), kind, name, body[offset : offset + 600]))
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
