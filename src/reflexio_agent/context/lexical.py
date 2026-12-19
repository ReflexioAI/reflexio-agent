import unicodedata

EXCERPT_SIZE = 800
EXCERPT_STEP = 200


def _normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def _latin_or_ascii(char):
    return char.isascii() or unicodedata.name(char, "").startswith("LATIN ")


def _latin_word(char):
    return unicodedata.category(char).startswith("M") or (
        char.isalnum() and _latin_or_ascii(_normalize(char)[0])
    )


def _complete_window(body, start, end):
    while start and start < end and _latin_word(body[start - 1]) and _latin_word(body[start]):
        start += 1
    while start < end < len(body) and _latin_word(body[end - 1]) and _latin_word(body[end]):
        end -= 1
    return body[start:end]


def _runs(text):
    run = []
    latin = None
    for char in _normalize(text):
        if not char.isascii() and unicodedata.category(char).startswith("M"):
            if run:
                run.append(char)
            continue
        script = _latin_or_ascii(char) if char.isalnum() else None
        if script != latin and run:
            yield latin, "".join(run)
            run.clear()
        latin = script
        if latin is not None:
            run.append(char)
    if run:
        yield latin, "".join(run)


def _coverage(text, words, grams):
    hits = set()
    for latin, run in _runs(text):
        if latin:
            if run in words:
                hits.add(run)
        else:
            hits.update(gram for gram in grams if gram in run)
    return hits


def unicode_matches(entries, query, limit=20):
    """Use OSS Unicode coverage for unsegmented and mixed-script text."""
    if not any(char.isalnum() and not char.isascii() for char in query):
        return []
    grams = {}
    words = {}
    for latin, run in _runs(query[:4000]):
        if latin:
            words[run] = None
        else:
            terms = (run,) if len(run) == 1 else (run[i : i + 2] for i in range(len(run) - 1))
            grams.update(dict.fromkeys(terms))
    grams = tuple(grams)[:16]
    words = set(list(words)[: 16 - len(grams)])
    title_words = {word for word in words if not word.isdecimal()}
    term_count = len(words) + len(grams)
    matches = []
    for (kind, name), body in entries.items():
        title_hits = _coverage(name, title_words, grams)
        score, best = 0, ""
        # Score overlapping slices of the original text. A group of hits spanning
        # up to 600 source characters fits in at least one 800-character slice.
        for offset in range(0, max(1, len(body) - (EXCERPT_SIZE - EXCERPT_STEP)), EXCERPT_STEP):
            excerpt = _complete_window(body, offset, min(len(body), offset + EXCERPT_SIZE))
            coverage = len(title_hits | _coverage(excerpt, words, grams))
            if coverage > score:
                score, best = coverage, excerpt
            if score == term_count:
                break
        if score:
            matches.append((-score, kind, name, best))
    return [(kind, name, text) for _, kind, name, text in sorted(matches)[:limit]]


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
