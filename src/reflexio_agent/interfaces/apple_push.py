"""Optional, content-free completion alerts for an opted-in iPhone connection."""

import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import httpx
import jwt
from dotenv import dotenv_values

from reflexio_agent.configuration import home
from reflexio_agent.tools import assistance, notifications


def _settings():
    # Choose one source as a unit. Never blend sandbox and distribution credentials.
    prefix = "REFLEXIO_APNS_"
    values = os.environ
    if not any(k.startswith(prefix) for k in values):
        try:
            values = dotenv_values(home() / ".env", interpolate=False)
        except (OSError, ValueError):
            return {}
    return {k.removeprefix(prefix): v for k, v in values.items() if k.startswith(prefix) and v}


def configured():
    values = _settings()
    return (
        all(values.get(k) for k in ("KEY_FILE", "KEY_ID", "TEAM_ID"))
        and Path(values["KEY_FILE"]).is_file()
    )


@lru_cache(maxsize=1)
def _provider_token(settings):
    _period, path, team, key_id = settings  # Cache key rotates the token every 45 minutes.
    key = Path(path).read_bytes()
    return jwt.encode(
        {"iss": team, "iat": int(time.time())},
        key,
        algorithm="ES256",
        headers={"kid": key_id},
    )


def deliver(registry, attempt):
    def deliver_one(registration):
        device = registry.destinations().get(registration)
        if not device:
            return
        for kind in attempt["kinds"]:
            status = send(
                device,
                kind=kind,
                current=lambda: (
                    assistance.phone_current(attempt, datetime.now())
                    and registry.destinations().get(registration) == device
                ),
            )
            if status == 410:
                registry.expire_assistance(registration)
                return

    # Phones share a short deadline. Preserve order within each phone only.
    registrations = attempt["destinations"]
    if len(registrations) == 1:
        return deliver_one(registrations[0])
    with ThreadPoolExecutor(max_workers=32) as pool:
        list(pool.map(deliver_one, registrations))


def send(device: str, *, unlock=False, attention=False, kind="", current=lambda: False):
    if not configured() or not re.fullmatch(r"[0-9a-f]{32,512}", device):
        return
    values = _settings()
    production = values.get("ENV") == "production"
    domain = "api.push.apple.com" if production else "api.sandbox.push.apple.com"
    try:
        with notifications.store() as state:
            prefs = state["prefs"]
        if not prefs["enabled"] or not prefs["reminders" if kind else "tasks"]:
            return
        if not kind and notifications.quiet(prefs, datetime.now()):
            return
        aps = {
            "alert": "Unlock your Mac to continue Computer Use."
            if unlock
            else "Reflexio needs your attention."
            if attention
            else "Reflexio has a chat update."
        }
        if kind:
            aps = {
                "alert": "Your daily brief is ready."
                if kind == "briefing"
                else "An urgent item needs your attention.",
                "category": "REFLEXIO_ASSISTANCE",
            }
        if prefs["sound"]:
            aps["sound"] = "default"
        headers = {
            "authorization": "bearer "
            + _provider_token(
                (
                    int(time.time()) // 2700,
                    values.get("KEY_FILE"),
                    values.get("TEAM_ID"),
                    values.get("KEY_ID"),
                )
            ),
            "apns-topic": values.get("TOPIC", "ai.reflexio.iphone"),
            "apns-push-type": "alert",
            "apns-expiration": "0" if kind else str(int(time.time()) + 3600),
        }
        with httpx.Client(http2=True, trust_env=False, timeout=8) as client:
            if kind and not current():
                return
            response = client.post(
                f"https://{domain}/3/device/{device}",
                headers=headers,
                json={"aps": aps},
            )
        if not response.is_success:
            logging.warning("Apple push rejected (HTTP %s)", response.status_code)
        return response.status_code
    except (OSError, ValueError, TypeError, jwt.PyJWTError, httpx.HTTPError):
        logging.warning("Apple push unavailable. Check provider settings and network.")
