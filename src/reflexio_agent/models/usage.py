"""Last reported metrics for each model connection."""

import hashlib
import json
import math
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal

_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)")
_SECONDS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}


def _reset(value, now, provider):
    if not value or len(value) > 64:
        return None
    if provider == "chatgpt":
        return int(value)
    if provider == "anthropic":
        return datetime.fromisoformat(value).timestamp()
    parts = _DURATION.findall(value)
    if parts and "".join(n + unit for n, unit in parts) == value:
        return now + sum(float(n) * _SECONDS[unit] for n, unit in parts)
    return None


def response_limits(provider, headers, now):
    windows = []
    plan = provider == "chatgpt"
    kinds = ("primary", "secondary") if plan else ("tokens", "requests")
    if provider == "anthropic":
        kinds += ("input-tokens", "output-tokens")
    for kind in kinds:
        try:
            counts = {}
            if plan:
                prefix = f"x-codex-{kind}-"
                used = float(headers[prefix + "used-percent"])
                reset = headers.get(prefix + "reset-at")
                label = kind.replace("-", " ").capitalize()
            else:
                other = provider == "anthropic"
                prefix = f"anthropic-ratelimit-{kind}-" if other else "x-ratelimit-"
                suffix = "" if other else "-" + kind
                limit = int(headers[prefix + "limit" + suffix])
                remaining = int(headers[prefix + "remaining" + suffix])
                if not 0 <= remaining <= limit or not limit:
                    continue
                used = 100 * (limit - remaining) / limit
                reset = headers.get(prefix + "reset" + suffix)
                label = kind.replace("-", " ").capitalize()
                counts = {"limit": limit, "remaining": remaining}
            expires = _reset(reset, now, provider)
            if 0 <= used <= 100 and (expires is None or math.isfinite(expires)):
                window = {"label": label, "used": round(used, 1), "reset": expires}
                window.update(counts)
                windows.append(window)
        except (KeyError, ValueError, OverflowError, OSError):
            continue
    return windows


def stream_limits(event):
    # A named bucket can have a different allowance from the account-wide quota.
    bucket = event.get("metered_limit_name") or event.get("limit_name")
    if bucket not in (None, "codex") or not isinstance(event.get("rate_limits"), dict):
        return []
    windows = []
    for key in ("primary", "secondary"):
        window = event["rate_limits"].get(key)
        if not isinstance(window, dict):
            continue
        used, reset = window.get("used_percent"), window.get("reset_at")
        if isinstance(used, bool) or not isinstance(used, (int, float)) or not 0 <= used <= 100:
            continue
        if reset is not None and (type(reset) is not int or not 0 < reset < 253402300800):
            continue
        windows.append({"label": key.capitalize(), "used": round(used, 1), "reset": reset})
    return windows


def connection_id(provider, endpoint, identity):
    parts = json.dumps([provider, endpoint.rstrip("/"), identity]).encode()
    return hashlib.sha256(parts).hexdigest()


def record(connection, observed, limits, tokens=None, *, accepted=False):
    samples = []
    if limits:
        samples.append((connection, "limits", observed, json.dumps(limits)))
    if tokens is not None:
        samples.append((connection, "tokens", observed, json.dumps(tokens)))
    if not samples and not accepted:
        return
    try:
        with closing(sqlite3.connect(internal(home(), "usage.sqlite3"))) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS samples (
                connection TEXT, metric TEXT, observed REAL, value TEXT,
                PRIMARY KEY (connection, metric))""")
            if accepted:
                db.execute(
                    """INSERT INTO samples VALUES (?, 'requests', ?, '1')
                    ON CONFLICT(connection, metric) DO UPDATE SET
                        observed=max(samples.observed, excluded.observed),
                        value=samples.value + 1""",
                    (connection, observed),
                )
            db.executemany(
                """INSERT INTO samples VALUES (?, ?, ?, ?)
                ON CONFLICT(connection, metric) DO UPDATE SET
                    observed=excluded.observed, value=excluded.value
                WHERE excluded.observed >= samples.observed""",
                samples,
            )
    except (OSError, sqlite3.Error):
        # Telemetry must not interrupt a model response.
        pass


def snapshot(provider, connection):
    result = {"provider": provider, "tokens": None, "limits": [], "observed": None}
    path = internal(home(), "usage.sqlite3")
    if connection and path.exists():
        try:
            with closing(sqlite3.connect(path)) as db:
                rows = db.execute(
                    "SELECT metric, observed, value FROM samples WHERE connection=?", (connection,)
                ).fetchall()
        except sqlite3.Error:
            return result
        for metric, observed, value in rows:
            value = json.loads(value)
            if metric == "limits":
                value = [w for w in value if not w["reset"] or w["reset"] > time.time()]
                if not value:
                    continue
            result[metric] = value
            result[metric + "_observed"] = observed
        result["observed"] = result.get(
            "limits_observed", result.get("tokens_observed", result.get("requests_observed"))
        )
    return result
