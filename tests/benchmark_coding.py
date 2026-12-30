"""Opt-in paired pilot. Use only disposable public examples for the selected clients."""

import argparse
import json
import os
import shlex
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces.shared import send
from reflexio_agent.tools.shell import shell

# Small reproductions of actual defects. Keep the final regression oracle outside
# the assigned tree. Do not infer routing quality from these few examples.
CASES = {
    # 5ce52253, Linux permission UI truth table.
    "microphone": (
        "Offer microphone access when status is unknown on Linux and the media API works. "
        "Preserve the automation exception and every other result.",
        """def offer(kind, status, linux, media):
    return status == "prompt" or (status == "unknown" and kind == "automation")
""",
        """from subject import offer
assert offer("microphone","unknown",True,True)
assert not offer("microphone","unknown",True,False)
""",
        """from subject import offer
for kind in ("microphone","camera","automation"):
    for linux in (True, False):
        for media in (True,False):
            assert offer(kind,"prompt",linux,media)
            assert not offer(kind,"granted",linux,media)
            assert not offer(kind,"denied",linux,media)
            if kind != "microphone" or not linux:
                assert offer(kind,"unknown",linux,media) == (kind == "automation")
""",
    ),
    # fd7b33c0, dates and integer Retry-After values must share a ceiling.
    "retry": (
        "Bound Retry-After delays to one year (365 days) for both dates and integers. "
        "Preserve the existing minimum and invalid header behavior.",
        """from email.utils import parsedate_to_datetime
def delay(value, now, minimum):
    try:
        seconds = (min(int(value),31536000) if value.isdecimal()
                   else parsedate_to_datetime(value).timestamp()-now)
        return max(minimum,seconds)
    except (ValueError,OverflowError,TypeError):
        return minimum
""",
        """from subject import delay
assert delay("Fri, 01 Jan 2100 00:00:00 GMT",0,60) == 31536000
""",
        """from subject import delay
assert delay("86400",0,60)==86400 and delay("0",0,60)==60
assert delay("99999999",0,60)==31536000
assert delay("Fri, 02 Jan 1970 00:00:00 GMT",100,60)==86300
assert delay("bad",0,62)==62
""",
    ),
}


def verify(isolated, subject, oracle):
    # A successful process exit alone does not prove the assertions ran.
    isolated.mkdir()
    if subject.is_file() and not subject.is_symlink():
        (isolated / "subject.py").write_bytes(subject.read_bytes())
    marker = uuid4().hex
    script = oracle + f"\nprint({marker!r})\n"
    result = shell(isolated, "python -B -c " + shlex.quote(script))
    if result["exception_info"]:
        raise RuntimeError("Independent verifier unavailable")
    return result["returncode"] == 0 and result["output"].strip() == marker


class PilotSession(Session):
    """Observe the edit at the delegation boundary, apart from parent verification."""

    subject: Path
    before: bytes | None = None
    after: bytes | None = None

    def snapshot(self):
        if self.subject.is_file() and not self.subject.is_symlink():
            return self.subject.read_bytes()

    def add(self, run, kind, data, *, generations=None):
        if kind == "tool_started" and data == "delegate":
            self.before = self.snapshot()
        if kind == "tool_result" and isinstance(data, dict) and data.get("tool") == "delegate":
            self.after = self.snapshot()
        return super().add(run, kind, data, generations=generations)


def followed_route(rows, route, session, source):
    starts = [
        i for i, r in enumerate(rows) if r["kind"] == "tool_started" and r["data"] == "delegate"
    ]
    if route == "native":
        return not starts
    if len(starts) != 1:
        return False
    start = starts[0]
    for end, row in enumerate(rows):
        if row["kind"] != "tool_result" or row["data"].get("call") != rows[start]["id"]:
            continue
        result = row["data"]["result"]
        if route != "internal":
            return (
                isinstance(result, dict)
                and result.get("after") == 0
                and "patch" in result
                and any(
                    r["kind"] == "specialist_check" and r["data"]["agent"] == route
                    for r in rows[start:end]
                )
            )
        return (
            isinstance(result, list)
            and session.before == source.encode()
            and session.after is not None
            and session.before != session.after == session.snapshot()
            and any(
                r["kind"] == "specialist_used" and r["data"].get("name") == "editor"
                for r in rows[start:end]
            )
        )
    return False


def evaluate(root, case, route) -> dict:
    request, source, check, regression = CASES[case]
    task = request + " Edit only subject.py. Verify with python check.py."
    home = root / f"{case}-{route}"
    os.environ["REFLEXIO_HOME"] = str(home)
    session = PilotSession(str(uuid4()))
    work = home / ".internal" / "workspaces" / session.id
    work.mkdir(parents=True)
    session.subject = work / "subject.py"
    session.subject.write_text(source)
    (work / "check.py").write_text(check)
    approvals = []

    def approve(details, _check):
        if details["target"]["operation"] != "prepare" or details["arguments"] != {
            "agent": route,
            "test": "python check.py",
            "task": task,
            "repository": str(work),
        }:
            raise ValueError("Unexpected request")
        approvals.append("assignment")

    def git(*args):
        subprocess.run(
            [
                "git",
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "user.name=Pilot",
                "-c",
                "user.email=pilot@localhost",
                *args,
            ],
            cwd=work,
            check=True,
            capture_output=True,
        )

    delegated = route in ("codex", "claude", "opencode")
    if route == "internal":
        from reflexio_agent.components import target

        role = target("subagents", "editor")
        role.parent.mkdir(parents=True)
        role.write_text("Use run_tool bash in this workspace to edit subject.py and verify.")
    if delegated:
        git("init", "-qb", "main")
        git("add", ".")
        git("commit", "-qm", "example")
    start = time.monotonic()
    send(
        session,
        f'/code --{route} "{work}" check.py {task}'
        if delegated
        else "Delegate to the saved editor specialist using delegate(name=editor, task=...). "
        + task
        if route == "internal"
        else task + " Use run_tool bash in the isolated workspace.",
        secret="ollama",
        capabilities=Capabilities(local_results=True, host_prompt=approve if delegated else None),
    )
    seconds = round(time.monotonic() - start, 2)
    rows = session.events()
    usage: dict[str, int | None] = {}
    application_failed = False
    if delegated:
        for row in rows:
            if row["kind"] == "local_result":
                try:
                    git("apply", str(session.path / "artifacts" / row["data"]))
                except subprocess.CalledProcessError:
                    application_failed = True
            if row["kind"] == "tool_result":
                usage = row["data"]["result"].get("usage", {})
    else:
        costs = [e["data"] for e in rows if e["kind"] == "usage"]
        if costs:
            usage = {
                f"{key}_tokens": sum(u.get(field, 0) for u in costs)
                for key, field in (("input", "prompt_tokens"), ("output", "completion_tokens"))
            }
        cached = [e["data"] for e in rows if e["kind"] == "cache_read"]
        usage["cached_input_tokens"] = sum(cached) if cached else None
    followed = followed_route(rows, route, session, source)
    subject = work / "subject.py"
    correct = not application_failed and verify(home / "check", subject, check)
    stable = verify(home / "regression", subject, regression)
    metrics = dict(
        seconds=seconds,
        approvals=len(approvals),
        patch_application_failed=application_failed,
        correct=correct,
        followed_route=followed,
        regression=not stable,
        usage=usage,
    )
    observation = dict(
        id=f"{case}-{route}",
        user_id="coding-pilot",
        outcome="success" if correct and stable and followed else "failure",
        messages=[dict(role="user", content=task), dict(role="tool", content=json.dumps(metrics))],
    )
    return observation


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--routes",
        nargs="+",
        choices=["native", "internal", "codex", "claude", "opencode"],
        default=["native", "codex"],
    )
    options = parser.parse_args()
    os.environ.update(
        REFLEXIO_PROVIDER="openai",
        REFLEXIO_MODEL="qwen3.5:4b",
        REFLEXIO_CALLS="5",
        REFLEXIO_BASE_URL="http://127.0.0.1:11434/v1",
        PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring",
    )
    with tempfile.TemporaryDirectory() as directory:
        for case in CASES:
            for route in dict.fromkeys(options.routes):
                print(json.dumps(evaluate(Path(directory).resolve(), case, route)), flush=True)
