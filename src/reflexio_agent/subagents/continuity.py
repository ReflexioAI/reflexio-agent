"""Recover only independently checked work from the host's existing journal."""

import re
from contextlib import suppress
from heapq import nlargest

from reflexio_agent.components import digest
from reflexio_agent.context.handoff import recall
from reflexio_agent.context.related import MAX_CHATS, eligible, journals, tail
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import delivery


def scope(job):
    return digest(f"{job.source}\n{job.args['test']}")


def previous(job):
    session = job.env.session
    candidates = [session.log]
    if recall(job.env):
        candidates.extend(path for _, path in nlargest(MAX_CHATS, journals(session.path)))
    matches = []
    for path in candidates:
        with suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
            if any(
                (path.parent / flag).exists() for flag in ("archived", "deleted", "delete-pending")
            ):
                continue
            rows = tail(path)
            finished = {row["run"] for row in eligible(rows, include_slash=True)}
            for row in rows:
                if (
                    row["kind"] == "specialist_check"
                    and row["run"] in finished
                    and row["data"].get("scope") == scope(job)
                    and row["data"].get("patch")
                ):
                    matches.append((row, path.parent.name))
    if not matches:
        raise ValueError("No recent verified patch for this repository and check. Start fresh.")
    row, sid = max(matches, key=lambda pair: pair[0]["time"])
    record = row["data"]
    if record["base"] != job.base:
        raise ValueError("The source commit changed. Start fresh.")
    patch = delivery.view(Session(sid), record["patch"])
    if not isinstance(patch, str) or digest(patch) != record["digest"]:
        raise ValueError("The previous patch is missing or changed. Start fresh.")
    return dict(
        session=sid, source=row["id"], agent=record["agent"], patch=patch, time=row["time"]
    ), record.get("sources", [])


def routing(history, task, clients):
    """Expose observations for judgment, without caching a route or a permission."""
    if not re.search(
        r"(?i)\b(codex|claude|opencode|coding|repository|repo|refactor|patch|delegate|specialist)\b",
        task,
    ):
        return ""
    installed = []
    for name in clients.CLIENTS:
        with suppress(OSError, ValueError):
            if clients.find(name):
                installed.append(name)
    observations = []
    for row in reversed(history[-160:]):
        if row["kind"] == "specialist_check":
            data = row["data"]
            result = "passed" if data["after"] == 0 else "failed"
            observations.append(
                f"{data['agent']} {result} in {data['seconds']}s ({data['approvals']} approvals)"
            )
            if len(observations) == 4:
                break
    return (
        "\nInstalled specialist clients: "
        + (", ".join(installed) or "none")
        + ". Recent independent checks in this chat: "
        + (", ".join(observations) or "none")
        + ". Use these observations only for similar work. Honor explicit choices."
    )
