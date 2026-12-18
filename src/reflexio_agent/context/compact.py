"""Lossless recent turns and an extractive checkpoint rebuilt from source events."""

import json
from itertools import groupby

from reflexio_agent.context.budget import cost, tokens
from reflexio_agent.context.related import terms
from reflexio_agent.conversation_learning import ATTACHED
from reflexio_agent.core.sessions import conversation_role


def encode(value):
    return json.dumps(value, ensure_ascii=False)


class History:
    def __init__(self, events: list[dict], query, document_run=None, question=None):
        self.turns = []
        self.size = 0
        self.query = terms(query[:2000])
        for run, rows in groupby(events, key=lambda e: e["run"]):
            turn = list(rows)
            pairs = [
                (
                    conversation_role(e),
                    question
                    if run == document_run and e["kind"] == "user"
                    else ATTACHED.sub("[file omitted]", e["data"]),
                )
                for e in turn
            ]
            text = encode(pairs)[1:-1]
            size = tokens(text) + 2
            self.turns.append((turn, text, size))
            self.size += size

    def render(self, recent, working):
        keep = []
        for _, text, size in reversed(self.turns):
            if size > recent:
                break
            keep.append(text)
            recent -= size
        older = self.turns[: len(self.turns) - len(keep)]
        # Put the latest matching statement next to the checkpoint so the model
        # can distinguish an earlier decision from a newer one in the verbatim tail.
        latest = self.latest(len(older), working) if older else ""
        summary, ids = self.checkpoint(older, working - tokens(latest))
        if latest:
            summary += "\n" + latest
        return summary, "[" + ", ".join(reversed(keep)) + "]", ids, len(older)

    def latest(self, start, space):
        for turn, _, _ in reversed(self.turns[start:]):
            for row in reversed(turn):
                text = row["data"]
                if (
                    row["kind"] in {"user", "direction"}
                    and 0 < len(text) <= 500
                    and not text.endswith(("?", "？"))
                    and not ATTACHED.search(text)
                    and len(self.query & terms(text)) >= 2
                ):
                    line = "Most recent matching user statement: " + encode(text)
                    return line if tokens(line) < space else ""
                if row["kind"] == "direction":
                    break
        return ""

    def checkpoint(self, older, space):
        # Never summarize a summary. Extract complete, attributable statements only.
        ranked = []
        for index, (turn, _, _) in enumerate(older):
            # If space runs out, retain the newest correction before its predecessors.
            corrections = [r["id"] for r in turn if r["kind"] == "direction"]
            for position, row in enumerate(turn):
                text = row["data"]
                if ATTACHED.search(text) or len(text) > 1200:
                    continue
                kind = row["kind"]
                label = {
                    "direction": "correction",
                    "assistant": "assistant report",
                    "user": "user question" if text.endswith(("?", "？")) else "user",
                }[kind]
                score = (
                    kind == "direction",
                    0 if kind == "direction" else len(terms(text) & self.query),
                    index == 0,
                    kind != "assistant",
                    index,
                    position,
                )
                required = corrections if kind == "user" else []
                if kind == "direction":
                    required = corrections[corrections.index(row["id"]) + 1 :]
                ranked.append((score, row["id"], encode([label, row["id"], text]), required))
        chosen = set()
        for _, key, text, required in sorted(ranked, reverse=True):
            size = tokens(text) + 2
            if space >= size and chosen.issuperset(required):
                chosen.add(key)
                space -= size
        return "\n".join(line for _, key, line, _ in ranked if key in chosen), [
            key for _, key, _, _ in ranked if key in chosen
        ]


class Results:
    """One invocation owns these references. No profile files or cross-worker access."""

    def __init__(self):
        self.items = {}

    def attachment(self, text, space, prefix="file"):
        if isinstance(text, list):
            remaining = space - 2048 * sum(part["type"] != "text" for part in text)
            parts = []
            for i, part in enumerate(text):
                if part["type"] == "text":
                    value = self.attachment(part["text"], remaining, f"file{i}-")
                    remaining -= tokens(value)
                    part = dict(part, text=value)
                parts.append(part)
            return parts
        if tokens(text) <= space:
            return text

        def offload(match):
            value = match.group()
            ref = f"{prefix}{match.start()}"
            self.items[ref] = value
            return f"[Attached file ref={ref}, {len(value)} characters. Use read_result.]"

        return ATTACHED.sub(offload, text)

    def read(self, args):
        ref = args.get("ref")
        offset, limit = args.get("offset", 0), args.get("limit", 1500)
        if not isinstance(ref, str) or ref not in self.items:
            return {"error": "Unknown result in this invocation"}
        data = self.items[ref]
        if (
            type(offset) is not int
            or type(limit) is not int
            or not 0 <= offset <= len(data)
            or not 1 <= limit <= 3000
        ):
            return {"error": "Use a valid character offset and limit from 1 to 3000"}
        return {"ref": ref, "text": data[offset : offset + limit], "length": len(data)}

    def project(self, messages, indices, space, pressure):
        # Keep tool calls paired. User corrections can appear between pairs.
        seen, offloaded, receipts = {}, [], []
        for index in reversed(indices):
            action, observation = messages[index - 1 : index + 1]
            body = observation["content"]
            text = body if isinstance(body, str) else body[0]["text"]
            raw = text.removeprefix("Tool observation: ")
            tool = json.loads(action["content"])["tool"]
            duplicate = pressure >= 60 and raw in seen
            ref = seen.setdefault(raw, f"r{index}")
            size = tokens(text) + cost(action) + 6
            if (
                not duplicate
                and size <= space
                and not (pressure >= 75 and size > 1200 and tool != "read_result")
            ):
                space -= size
                continue
            # Equal results can come from different operations.
            action_ref = f"a{index}"
            self.items[action_ref] = action["content"]
            self.items[ref] = raw
            offloaded.append(ref)
            if index != indices[-1] and (duplicate or pressure >= 85 or size > space):
                messages[index - 1 : index + 1] = [None, None]
                receipts.append([tool, action_ref, ref])
                continue
            brief = "Tool observation: " + encode(
                [{"ref": ref, "length": len(raw), "preview": raw[:240], "end": raw[-140:]}]
            )
            messages[index - 1] = dict(
                action, content=encode({"tool": tool, "action_ref": action_ref})
            )
            messages[index] = dict(
                observation,
                content=brief if isinstance(body, str) else [dict(body[0], text=brief), *body[1:]],
            )
            space -= tokens(brief) + 40 + tokens(action.get("reasoning_content", ""))
        return list(filter(None, messages)), offloaded, receipts[::-1]
