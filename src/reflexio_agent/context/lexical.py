import re
import unicodedata
from bisect import bisect_left
from itertools import groupby


def _normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def _latin_or_ascii(char):
    return char.isascii() or unicodedata.name(char, "").startswith("LATIN ")


def _runs(text):
    for token in re.finditer(r"[^\W_]+", text):
        offset = token.start()
        for latin, chars in groupby(token[0], _latin_or_ascii):
            run = "".join(chars)
            yield latin, offset, run
            offset += len(run)


def _positions(text, words, grams):
    positions = {}
    for latin, offset, run in _runs(_normalize(text)):
        if latin:
            if run in words:
                positions.setdefault(run, offset)
        else:
            for gram in grams:
                if gram not in positions and (index := run.find(gram)) >= 0:
                    positions[gram] = offset + index
    return positions


def _excerpt(body, positions):
    if not positions:
        return body[:600]
    offsets = sorted(positions.values())
    anchor = max(offsets, key=lambda start: sum(start <= pos < start + 500 for pos in offsets))
    # Normalization can expand characters. Convert the anchor back to a source offset.
    start = bisect_left(
        range(len(body) + 1), max(0, anchor - 80), key=lambda offset: len(_normalize(body[:offset]))
    )
    return body[start : start + 600]


def unicode_matches(entries, query):
    """Use the OSS Unicode coverage approach for unsegmented and mixed-script text."""
    if not any(char.isalnum() and not char.isascii() for char in query):
        return []
    grams = {}
    words = {}
    for latin, _, run in _runs(_normalize(query)[:4000]):
        if latin:
            words[run] = None
        else:
            terms = (run,) if len(run) == 1 else (run[i : i + 2] for i in range(len(run) - 1))
            grams.update(dict.fromkeys(terms))
    grams = tuple(grams)[:16]
    words = set(list(words)[: 16 - len(grams)])
    matches = []
    for (kind, name), body in entries.items():
        positions = _positions(body, words, grams)
        score = len(positions.keys() | _positions(name, words, grams).keys())
        if score:
            matches.append((-score, kind, name, _excerpt(body, positions)))
    return [(kind, name, text) for _, kind, name, text in sorted(matches)[:20]]


def fuse(lexical, semantic):
    """Fuse independently ranked candidates by reciprocal rank."""
    results = {}
    scores = {}
    for ranking in (lexical, semantic):
        for rank, (kind, name, excerpt) in enumerate(ranking, 1):
            key = (kind, name)
            scores[key] = scores.get(key, 0.0) + 1 / (60 + rank)
            previous = results.get(key)
            if previous and excerpt not in previous[2] and previous[2] not in excerpt:
                # Leave room for the matching passage from the second ranking.
                prefix = previous[2][: max(0, 597 - len(excerpt))]
                excerpt = f"{prefix} … {excerpt}" if prefix else excerpt
            elif previous and excerpt in previous[2]:
                excerpt = previous[2]
            results[key] = (kind, name, excerpt)
    return sorted(results.values(), key=lambda row: -scores[row[:2]])
