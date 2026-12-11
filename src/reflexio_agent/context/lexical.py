import unicodedata
from bisect import bisect_left
from collections import Counter


def _normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def _runs(text):
    start = 0
    script = None
    for index, char in enumerate(text):
        folded = char if char.isascii() else _normalize(char)
        first = folded[0]
        if len(folded) > 1 and not first.isalnum():
            first = next((item for item in folded if item.isalnum()), first)
        if unicodedata.category(first).startswith("M"):
            continue
        next_script = (
            first.isascii() or unicodedata.name(first, "").startswith("LATIN ")
            if first.isalnum()
            else None
        )
        if next_script != script:
            if script is not None:
                yield script, start, text[start:index]
            start, script = index, next_script
    if script is not None:
        yield script, start, text[start:]


def _positions(text, words, grams):
    for latin, offset, source in _runs(text):
        run = _normalize(source)
        if latin:
            if run in words:
                yield offset, offset + len(source), run
        else:
            for gram in grams:
                index = run.find(gram)
                while index >= 0:
                    start, end = index, index + len(gram)
                    if source != run:

                        def length(pos, source=source):
                            return len(_normalize(source[:pos]))

                        start = bisect_left(range(len(source) + 1), start, key=length)
                        end = bisect_left(range(len(source) + 1), end, key=length)
                    yield offset + start, offset + end, gram
                    index = run.find(gram, index + 1)


def _excerpt(body, positions):
    hits = sorted((hit for hit in positions if hit[1] - hit[0] <= 600), key=lambda hit: hit[1])
    counts = Counter()
    left, best, offset = 0, 0, 0
    for start, end, term in hits:
        counts[term] += 1
        while end - hits[left][0] > 600:
            old = hits[left][2]
            counts[old] -= 1
            if not counts[old]:
                del counts[old]
            left += 1
        if len(counts) > best:
            best = len(counts)
            offset = max(0, end - 600, min(start, hits[left][0]) - 80)
    return body[offset : offset + 600]


def unicode_matches(entries, query):
    """Use the OSS Unicode coverage approach for unsegmented and mixed-script text."""
    if not any(char.isalnum() and not char.isascii() for char in query):
        return []
    grams = {}
    words = {}
    for latin, _, original in _runs(query[:4000]):
        run = _normalize(original)
        if latin:
            words[run] = None
        else:
            terms = (run,) if len(run) == 1 else (run[i : i + 2] for i in range(len(run) - 1))
            grams.update(dict.fromkeys(terms))
    grams = tuple(grams)[:16]
    words = set(list(words)[: 16 - len(grams)])
    matches = []
    for (kind, name), body in entries.items():
        positions = list(_positions(body, words, grams))
        score = len(
            {hit[2] for hit in positions} | {hit[2] for hit in _positions(name, words, grams)}
        )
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
                excerpt = f"{previous[2]} … {excerpt}"
            elif previous and excerpt in previous[2]:
                excerpt = previous[2]
            results[key] = (kind, name, excerpt)
    return sorted(results.values(), key=lambda row: -scores[row[:2]])
