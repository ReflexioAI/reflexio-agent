"""Conservative automatic admission of replayable, offline operations."""

import ast
import json
import re

from reflexio_agent.components import apply, digest, show
from reflexio_agent.tools import program
from reflexio_agent.tools.shell import shell
from reflexio_agent.tools.workspace import disposable_workspace


def fingerprint(value):
    return digest(json.dumps(value, sort_keys=True, allow_nan=False))


def read_only(script):
    # No shell expansion, redirects, command substitution, execution or output-file flags.
    return (
        all(
            re.fullmatch(r"(?:wc|sort|head|tail|ls)(?: -[lcnr]+)?(?: [\w.][\w.-]*)?", part.strip())
            or re.fullmatch(r"find \. -type f(?: -name '[\w.*-]+')?", part.strip())
            for part in script.split("|")
        )
        and "\n" not in script
        and len(script.split("|")) <= 4
    )


def pure_step(code):
    tree = ast.parse(code)
    return (
        len(tree.body) == 1
        and isinstance(tree.body[0], ast.Assign)
        and all(
            isinstance(
                node,
                (
                    ast.Module,
                    ast.Assign,
                    ast.Store,
                    ast.Load,
                    ast.Constant,
                    ast.List,
                    ast.Dict,
                    ast.Subscript,
                    ast.Call,
                    ast.Compare,
                    ast.Eq,
                ),
            )
            or isinstance(node, ast.Name)
            and node.id
            in {"previous", "result", "sorted", "len", "sum", "min", "max", "set", "all", "any"}
            for node in ast.walk(tree)
        )
    )


def replay(item, env, calls):
    body = item["body"]
    if item["kind"] == "tools":
        if not read_only(body) or len(calls) != 1:
            return False
        example = env.examples[calls[0]]
        if example.get("script") != body:
            return False
        with disposable_workspace(env.workspace, env.scratch_root) as scratch:
            result = shell(scratch, body)
        return (
            not result.get("truncated")
            and result["returncode"] == 0
            and fingerprint(result["output"]) == env.outcomes[calls[0]]
        )
    sequence = json.loads(body)
    if len(sequence) != len(calls) or any(not pure_step(s["code"]) for s in sequence):
        return False
    result = None
    for step, call in zip(sequence, calls, strict=True):
        if "code" not in env.examples[call]:
            return False
        result = program.run(step["code"], result, env.requests.check, None)
        if (
            not isinstance(result, dict)
            or fingerprint(result) != env.outcomes[call]
            or any(
                k not in result or fingerprint(result[k]) != fingerprint(v)
                for k, v in step["expect"].items()
            )
        ):
            return False
    return True


def activate(identity, env, events):
    """Never verify by executing in the real workspace or dispatching host actions."""
    item = json.loads(show(identity))
    if item["installed"] or item["base"] is not None or not item["body"] or "turn" not in item:
        return None
    cited = [
        e["data"] for e in events if e["kind"] == "tool_result" and e["id"] in item["evidence"]
    ]
    calls = [data["call"] for data in cited]
    if not calls or any(c not in env.outcomes or c not in env.examples for c in calls):
        return None
    if item["kind"] == "workflows" and len({d.get("operation") for d in cited} - {None}) < 2:
        return None
    try:
        if not replay(item, env, calls):
            return None
    except InterruptedError:
        raise
    except (ValueError, OSError, RuntimeError, TypeError):
        return None
    env.requests.check()
    with env.session.learning_commit():
        return apply(identity, verified=item)
