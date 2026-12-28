"""Fit structured learning requests without turning summaries into source evidence."""

import json
import re

from reflexio_agent.context.budget import CapacityError, allowance, cost


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def edits(body, changes, visible):
    """Match against the original text, never against an earlier replacement."""
    if not isinstance(changes, list) or not changes:
        raise ValueError("Expected edits")
    ranges = []
    for edit in changes:
        if not isinstance(edit, dict):
            raise ValueError("Invalid edit")
        old, new = edit.get("old"), edit.get("new")
        if not isinstance(old, str) or not old.strip() or not isinstance(new, str):
            raise ValueError("Expected text edits")
        start = body.find(old)
        if (
            start < 0
            or body.find(old, start + 1) >= 0
            or not any(old in section for section in visible)
        ):
            raise ValueError("Edit needs a unique visible match")
        ranges.append((start, start + len(old), new))
    end = len(body)
    for start, stop, new in sorted(ranges, reverse=True):
        if stop > end:
            raise ValueError("Overlapping edits")
        body = body[:start] + new + body[stop:]
        end = start
    if not body.strip():
        raise ValueError("Use an explicit removal")
    return body


def messages(prompt, rows, context):
    labels = {}
    labeled = []
    for i, row in enumerate(rows, 1):
        if row["kind"] == "reviewed":
            labeled.append({"kind": "reviewed", "data": row["data"]})
            continue
        label = f"e{i}" if len(row["id"]) > 16 else row["id"]
        labels[label] = row["id"]
        labeled.append({**row, "id": label})
    return [
        {"role": "system", "content": prompt},
        {"role": "user", "content": encode(labeled) + "\nCurrent catalog:\n" + context},
    ], labels


def ask(requests, purpose, prompt, rows, context, **options):
    payload, labels = messages(prompt, rows, context)
    result = requests.ask(payload, purpose, **options)
    if purpose == "extract" and result.get("reference_only") is True:
        return []
    changes = result.get("changes")
    if isinstance(changes, list):
        for item in changes:
            if isinstance(item, dict) and isinstance(item.get("sources"), list):
                item["sources"] = [
                    labels.get(k, k) if isinstance(k, str) else k for k in item["sources"]
                ]
    return changes


def size(prompt, rows, context):
    return sum(map(cost, messages(prompt, rows, context)[0]))


def limit(requests, purpose, retry=False):
    config = getattr(requests, "config", None)
    return allowance(config if isinstance(config, dict) else {}, purpose, retry)[0]


def sections(body, query):
    """Rank original passages. Keep whole lines so exact replacements stay local."""
    from reflexio_agent.context.related import terms

    words = terms(query)
    passages = []
    for line in body.splitlines(keepends=True):
        if passages and len(passages[-1]) + len(line) <= 600:
            passages[-1] += line
        else:
            passages.append(line)

    def score(text):
        return len(words.intersection(terms(text)))

    return sorted(dict.fromkeys(passages), key=score, reverse=True)


def removal_request(key, body, text):
    from reflexio_agent.memory import asks_to_forget

    kind, name = key
    if kind == "memory":
        return asks_to_forget(text, name, body)
    return bool(
        re.fullmatch(
            rf"(?:please )?(?:remove|delete|forget) (?:the )?(?:{kind[:-1]} )?"
            rf"{re.escape(name)}(?: from (?:the|my) library)?(?: now|,? please)?[.!]?",
            text.strip(),
            re.I,
        )
    )


def tune(requests, prompt, key, rows, body, *, recheck=None):
    kind, name = key
    label = f"{kind}/{name}"
    query = " ".join(r["data"] for r in rows if r["kind"] == "user")
    removal = any(r["kind"] == "user" and removal_request(key, body, r["data"]) for r in rows)
    original = encode({label: json.loads(body) if kind == "workflows" else body})
    for retry in (False, True):
        room = limit(requests, "tune", retry)
        context = original
        visible = [body]
        text = prompt
        # Preserve the most recent feedback and its use. Drop older examples before
        # shortening the capability itself. Cited IDs are validated against this list.
        if size(prompt, rows, context) > room:
            for event_kind in ("receipt", "user"):
                group = [
                    r
                    for r in rows
                    if r["kind"] != "reviewed" and (r["kind"] == "user") == (event_kind == "user")
                ]
                for row in group[:-1]:
                    if size(prompt, rows, "") <= room // 2:
                        break
                    rows.remove(row)
        if size(prompt, rows, context) > room:
            if removal:
                raise CapacityError("removal requires the full original")
            if kind not in {"memory", "skills"}:
                raise CapacityError("full implementation does not fit")
            text = (
                "Only exact excerpts are shown. Return edits only or no changes. "
                "Never replace or delete the document. "
                + prompt.replace("body (full replacement)", "edits")
            )
            visible = []
            for part in sections(body, query):
                candidate = encode({label: [*visible, part]})
                if size(text, rows, candidate) <= room:
                    context = candidate
                    visible.append(part)
                if len(visible) >= (2 if retry else 5):
                    break
            if not visible:
                raise CapacityError("required evidence does not fit")
        options = {}
        if context != original or (kind == "skills" and not removal):
            options["shape"] = "edits"
            text = text.replace("body (full replacement)", "edits")
        elif kind == "workflows" and not removal:
            options["shape"] = "steps"
        if recheck:
            recheck()
        try:
            result = ask(requests, "tune", text, rows, context, **options)
        except CapacityError as exc:
            if (
                retry
                or not requests.left
                or exc.reason not in {"provider input limit", "generation limit"}
            ):
                raise
            prompt += " Use one short exact edit for a correction. Minimize output."
            continue
        if isinstance(result, list):
            for item in result:
                if isinstance(item, dict) and "edits" in item:
                    if "body" in item:
                        raise ValueError("Choose edits or replacement")
                    item["body"] = edits(body, item.pop("edits"), visible)
                elif context != original:
                    raise ValueError("Cannot replace a partially visible capability")
        return result


def extract(requests, prompt, rows, matches, existing, extra, prior):
    """Discard duplicate previews and optional context before touching user evidence."""

    def render():
        return (
            matches
            + "\nExisting content:\n"
            + encode({f"{k}/{n}": b for (k, n), b in existing.items()})
            + extra
            + "\nEarlier conversation for context only. Cite and learn facts only "
            + "from the evidence above, not from this context:\n"
            + encode(prior)
        )

    for retry in (False, True):
        room = limit(requests, "extract", retry)

        context = render()
        if size(prompt, rows, context) > room:
            prior = ()
            matches = ""
            context = render()
            while existing and size(prompt, rows, context) > room:
                existing.popitem()
                context = render()
            if size(prompt, rows, context) > room:
                raise CapacityError("required evidence does not fit")
        try:
            return ask(requests, "extract", prompt, rows, context)
        except CapacityError as exc:
            if (
                retry
                or not requests.left
                or exc.reason not in {"provider input limit", "generation limit"}
            ):
                raise
            prompt += " Limit this decision to the single strongest change."
