"""Usage reported by model responses observed during this agent process."""

import math
import re
import time
from datetime import datetime
from threading import Lock

_latest: dict[tuple[str, str], dict] = {}
_generation: dict[str, int] = {}
_lock = Lock()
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
    for kind in ("primary", "secondary") if plan else ("tokens", "requests"):
        try:
            if plan:
                prefix = f"x-codex-{kind}-"
                used = float(headers[prefix + "used-percent"])
                reset = headers.get(prefix + "reset-at")
                label = kind.capitalize()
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
                label = kind.capitalize()
            expires = _reset(reset, now, provider)
            if 0 <= used <= 100 and (expires is None or math.isfinite(expires)):
                windows.append({"label": label, "used": round(used, 1), "reset": expires})
        except (KeyError, ValueError, OverflowError, OSError):
            continue
    return windows


def generation(provider):
    with _lock:
        return _generation.get(provider, 0)


def invalidate(provider):
    with _lock:
        _generation[provider] = _generation.get(provider, 0) + 1
        for key in list(_latest):
            if key[0] == provider:
                del _latest[key]


def record(config, epoch, observed, limits, tokens=None):
    key = (config["provider"], config["base_url"])
    with _lock:
        if epoch != _generation.get(key[0], 0):
            return
        if observed >= _latest.get(key, {}).get("observed", 0):
            _latest[key] = {"observed": observed, "limits": limits, "tokens": tokens}


def snapshot(config):
    key = (config["provider"], config["base_url"])
    with _lock:
        data = _latest.get(key, {})
    return {
        "provider": key[0],
        "observed": data.get("observed"),
        "tokens": data.get("tokens"),
        "limits": [w for w in data.get("limits", []) if not w["reset"] or w["reset"] > time.time()],
    }
