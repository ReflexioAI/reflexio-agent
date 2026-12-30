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

from reflexio_agent.tools import assistance, notifications


def configured():
    return all(os.getenv("REFLEXIO_APNS_" + field) for field in ("KEY_FILE", "KEY_ID", "TEAM_ID"))


@lru_cache(maxsize=1)
def _provider_token(_period: int):  # Cache key rotates the token every 45 minutes.
    key = Path(os.environ["REFLEXIO_APNS_KEY_FILE"]).read_bytes()
    return jwt.encode(
        {"iss": os.environ["REFLEXIO_APNS_TEAM_ID"], "iat": int(time.time())},
        key,
        algorithm="ES256",
        headers={"kid": os.environ["REFLEXIO_APNS_KEY_ID"]},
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
    production = os.getenv("REFLEXIO_APNS_ENV") == "production"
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
            "authorization": "bearer " + _provider_token(int(time.time()) // 2700),
            "apns-topic": os.getenv("REFLEXIO_APNS_TOPIC", "ai.reflexio.iphone"),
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
