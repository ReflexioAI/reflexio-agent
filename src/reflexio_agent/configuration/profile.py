import base64
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from filelock import FileLock

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal

LIMITS = {
    "name": 100,
    "email": 254,
    "home_address": 500,
    "work_address": 500,
    "about": 2000,
    "avatar": 180000,
}


def read_profile() -> dict[str, str]:
    defaults = dict.fromkeys(LIMITS, "")
    try:
        return defaults | json.loads(internal(home(), "profile.json").read_text())
    except FileNotFoundError:
        return defaults


def update_profile(changes: dict) -> dict[str, str]:
    if not isinstance(changes, dict) or changes.keys() - LIMITS.keys():
        raise ValueError("Unknown profile field.")
    updates = {}
    for key, value in changes.items():
        if not isinstance(value, str) or len(value) > LIMITS[key]:
            raise ValueError(f"Invalid {key}.")
        if key == "avatar" and value:
            prefix, _, encoded = value.partition(",")
            if prefix != "data:image/png;base64" or not base64.b64decode(
                encoded, validate=True
            ).startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("Invalid avatar image.")
        updates[key] = value.strip()
    path = internal(home(), "profile.json")
    with FileLock(internal(home(), "profile.json.lock")):
        profile = read_profile() | updates
        with NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as tmp:
            json.dump(profile, tmp)
        Path(tmp.name).replace(path)
    return profile


def chat_background() -> str:
    profile = read_profile()
    details = {k: profile[k] for k in ("name", "about") if profile.get(k)}
    return "\nUser-provided profile: " + json.dumps(details, ensure_ascii=False) if details else ""
