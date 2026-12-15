"""Read the matching ChatGPT account's quota from the host Codex CLI."""

import asyncio
import json
import os
import time
from threading import Lock

import jwt

from reflexio_agent.configuration import host_search_path
from reflexio_agent.models.usage import stream_limits

_lock = Lock()
_cache = {}


async def _read():
    process = await asyncio.create_subprocess_exec(
        "codex",
        "app-server",
        "--listen",
        "stdio://",
        cwd="/",
        # npm-installed Codex also needs Node on the child process search path.
        env={**os.environ, "PATH": host_search_path()},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    assert process.stdin and process.stdout
    writer, reader = process.stdin, process.stdout

    async def request(sequence, method, params):
        writer.write(
            json.dumps({"id": sequence, "method": method, "params": params}).encode() + b"\n"
        )
        await writer.drain()
        while line := await reader.readline():
            message = json.loads(line)
            if message.get("id") == sequence:
                return message["result"]
        raise EOFError

    try:
        async with asyncio.timeout(8):
            await request(
                1, "initialize", {"clientInfo": {"name": "reflexio-agent", "version": "1"}}
            )
            writer.write(b'{"method":"initialized"}\n')
            account = (await request(2, "account/read", {}))["account"]
            if not account or account.get("type") != "chatgpt":
                return {}, {}
            return account, await request(3, "account/rateLimits/read", {})
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        await process.wait()


def host_reading(refresh=False):
    with _lock:
        age = time.monotonic() - _cache.get("time", float("-inf"))
        if age >= (3 if refresh else 300):
            try:
                account, report = asyncio.run(_read())
            except (OSError, LookupError, ValueError, EOFError, TimeoutError):
                account, report = {}, {}
            if report:
                report["observed"] = time.time()
            _cache.update(time=time.monotonic(), account=account, report=report)
        return _cache["account"], _cache["report"]


def matching_usage(grant, refresh=False):
    # These claims come from the host's previously authenticated OAuth grant.
    try:
        claims = jwt.decode(grant["id_token"], options={"verify_signature": False})
    except (KeyError, jwt.PyJWTError):
        return {}
    if claims.get("sub") != grant["sub"]:
        return {}
    account, report = host_reading(refresh)
    if not (
        claims.get("email_verified") is True
        and claims.get("email")
        and claims["email"] == account.get("email")
    ):
        return {}
    auth = claims.get("https://api.openai.com/auth") or {}
    workspace = auth.get("chatgpt_account_id")
    if workspace and report.get("accountId"):
        if workspace != report["accountId"]:
            return {}
    else:
        # Email alone cannot distinguish two workspaces belonging to the same user.
        personal = {"free", "plus", "pro", "prolite", "promax", "go"}
        plan = auth.get("chatgpt_plan_type")
        if not (plan in personal and plan == account.get("planType")):
            return {}
    return provider_usage(account, report)


def quota_windows(report):
    buckets = report.get("rateLimitsByLimitId") or {}
    bucket = buckets.get("codex") or report.get("rateLimits")
    if not bucket or bucket.get("limitId") not in (None, "codex"):
        return []
    return _windows(bucket)


def _windows(bucket):
    limits = []
    for key in ("primary", "secondary"):
        window = bucket.get(key) or {}
        sample = {"used_percent": window.get("usedPercent"), "reset_at": window.get("resetsAt")}
        for limit in stream_limits({"rate_limits": {key: sample}}):
            minutes = window.get("windowDurationMins")
            if type(minutes) is int and minutes > 0:
                limit["label"] = (
                    "Weekly"
                    if minutes == 10080
                    else f"{minutes // 60}-hour"
                    if minutes % 60 == 0
                    else f"{minutes}-minute"
                )
            if not limit["reset"] or limit["reset"] > time.time():
                limits.append(limit)
    return limits


def _fields(data, names):
    """Expose only the display fields of provider objects on the paired-device API."""
    return {
        key: data[key]
        for key in names
        if isinstance(data, dict) and type(data.get(key)) in (str, int, bool)
    }


def provider_usage(account, report):
    if not report:
        return {}
    groups = []
    buckets = dict(report.get("rateLimitsByLimitId") or {})
    legacy = report.get("rateLimits") or {}
    if legacy:
        buckets.setdefault(legacy.get("limitId") or "codex", legacy)
    for key, bucket in buckets.items():
        if not isinstance(bucket, dict):
            continue
        groups.append(
            {
                "name": bucket.get("limitName") or key,
                "primary": key == "codex",
                "limits": _windows(bucket),
                **_fields(
                    bucket,
                    ("planType", "normalModelSlug", "rateLimitReachedType", "spendControlReached"),
                ),
                "credits": _fields(bucket.get("credits"), ("balance", "unlimited", "hasCredits")),
                "spending": _fields(
                    bucket.get("individualLimit"), ("limit", "used", "remainingPercent", "resetsAt")
                ),
            }
        )
    resets = report.get("rateLimitResetCredits") or {}
    details = {
        **_fields(account, ("planType", "workspaceName", "email")),
        **_fields(report, ("ordinaryUsageAllowed",)),
        **_fields(resets, ("availableCount",)),
        "resetCredits": [
            _fields(item, ("title", "description", "status", "grantedAt", "expiresAt", "resetType"))
            for item in resets.get("credits") or []
        ],
        "groups": sorted(groups, key=lambda group: not group["primary"]),
    }
    return {
        "details": details,
        "limits": quota_windows(report),
        "provider_observed": report.get("observed"),
    }
