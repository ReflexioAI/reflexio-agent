"""Select evidence at delegation time. Never replicate the parent's transcript or grants."""

import json
import re

from reflexio_agent.components import digest
from reflexio_agent.configuration import read_config
from reflexio_agent.context.budget import tokens
from reflexio_agent.context.related import related, terms
from reflexio_agent.subagents import assignment

PRIVATE = re.compile(
    r"(?i)\b(?:pass(?:word|code|phrase)|secret|credential|api[-_ ]?key|access[-_ ]?token|"
    r"authorization|bearer|private key)\b|(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)\S{8,}|"
    r"\[redacted\]|://[^/\s]*@"
)


def role(env, args):
    if "name" in args:
        name = args["name"]
        env.catalog.check_entry("subagents", name)
        instructions = env.catalog.entries["subagents", name]
    else:
        instructions = args.get("instructions", "")
    assignment(instructions, args["task"], inline="name" not in args and "instructions" in args)
    if args.get("mode") == "fresh":
        return re.split(r"(?im)^\s*##\s+specialist memory\b", instructions, maxsplit=1)[0]
    return instructions


def recall(env):
    caps = env.capabilities
    return (
        caps.chat_recall
        and not caps.companion
        and not caps.spoken_reply
        and read_config().get("chat_recall", True) is True
    )


def context(env, args, *, pinned=()):
    """At most four source-linked quotations and one explicitly selected user preference."""
    if args.get("mode", "auto") not in ("auto", "fresh", "resume"):
        raise ValueError("Choose auto, fresh or resume.")
    if args.get("mode") == "fresh":
        if "context" in args or "memory" in args:
            raise ValueError("Fresh assignments cannot include prior context.")
        return []
    selected = []
    if "memory" in args:
        name = args["memory"]
        env.catalog.check_entry("memory", name)
        body = env.catalog.entries["memory", name]
        selected.append(dict(memory=name, revision=digest(body), excerpt=body))
    query = args.get("context", args["task"][:300])
    if not isinstance(query, str) or len(query) > 300:
        raise ValueError("Use up to 300 characters of context keywords.")
    if recall(env):
        if "context" not in args and len(terms(query)) < 2:
            query = ""
        if query or pinned or "context" in args:
            selected.extend(related(env.session, query, "all", pinned=pinned))
    elif "context" in args:
        raise ValueError("Chat recall changed or is unavailable.")
    safe = []
    budget = 1200
    secret = getattr(env.requests, "secret", None)
    for item in selected:
        text = item["excerpt"]
        size = tokens(json.dumps(item, ensure_ascii=False))
        if size > budget or PRIVATE.search(text) or (secret and secret in text):
            if "memory" in item:
                raise ValueError("Choose a shorter, non-sensitive memory.")
            continue
        safe.append(item)
        budget -= size
    return safe


def review(env, args, jobs):
    """Bind a guarded delegation to the same evidence throughout the approval wait."""
    if env.judge.mode == "standard":
        return {}
    selected = {key: context(env, job) for key, job in jobs.items()}
    target = {"evidence": selected} if any(selected.values()) else None
    env.review_action("delegate", args, target)
    return selected


def background(env, args, inputs, reviewed=None):
    from reflexio_agent.context.builder import Background

    if args.get("mode") == "resume":
        raise ValueError("Patch resume needs a repository. Use context keywords for this role.")
    evidence = context(env, args)
    if reviewed is not None and reviewed != evidence:
        raise ValueError("Specialist context changed. Review the assignment again.")
    return Background.assignment(role(env, args), inputs, evidence=evidence)
