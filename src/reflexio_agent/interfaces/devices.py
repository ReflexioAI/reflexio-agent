"""Recent authenticated client activity for the running service."""

import re
import secrets
import threading
import time
from enum import Enum
from typing import TypedDict

ACTIVE_SECONDS = 90
MAX_CLIENTS = 128
PLATFORMS = (
    (r"ipad", "iPadOS"),
    (r"iphone|ipod", "iOS"),
    (r"android", "Android"),
    (r"cros", "ChromeOS"),
    (r"windows", "Windows"),
    (r"macintosh|mac os x", "macOS"),
    (r"linux", "Linux"),
)
CLIENTS = (
    (r"electron/", "Reflexio desktop app"),
    (r"edg(?:e|ios|a)?/", "Microsoft Edge"),
    (r"firefox/|fxios/", "Firefox"),
    (r"samsungbrowser/", "Samsung Internet"),
    (r"opr/", "Opera"),
    (r"chrome/|crios/", "Chrome"),
    (r"safari/", "Safari"),
)


class Access(Enum):
    HOST = "host"
    WORKSPACE = "workspace"
    PAIRED = "paired"

    @property
    def administer(self):
        return self is Access.HOST

    @property
    def workspace(self):
        return self in (Access.HOST, Access.WORKSPACE)


class Device(TypedDict):
    client: str
    platform: str
    local: bool
    last_seen: float


class DevicePresence:
    def __init__(self):
        self.lock = threading.Lock()
        # The client-provided display ID never authorizes a request. Bind grants to
        # a separate server-issued key, kept only for this connection's lifetime.
        self.grants: dict[tuple[str, str], tuple[str, Access]] = {}
        self.push_tokens: dict[str, str] = {}
        self.devices: dict[tuple[bool, str], tuple[float, Device]] = {}

    def access(self, scheme: str, key: str) -> Access:
        with self.lock:
            return self.grants.get((scheme, key), ("", Access.PAIRED))[1]

    def phone_push(self, key: str, token: str | None = None) -> str:
        with self.lock:
            if ("https", key) not in self.grants or not self.grants["https", key][1].workspace:
                return ""
            if token is not None:
                if token and not re.fullmatch(r"(?:[0-9a-f]{2}){16,256}", token):
                    raise ValueError("Invalid push destination.")
                self.push_tokens[key] = token
            return self.push_tokens.get(key, "")

    def approve(self, code: str, enabled: bool):
        with self.lock:
            for connection, (label, _) in self.grants.items():
                if label == code:
                    if not enabled:
                        self.push_tokens.pop(connection[1], None)
                    self.grants[connection] = (code, Access.WORKSPACE if enabled else Access.PAIRED)
                    return
            raise ValueError("Connection expired.")

    def observe(
        self,
        device_id: object,
        user_agent: str,
        local: bool,
        *,
        ipad=False,
        scheme="",
        connection="",
    ) -> dict:
        if not isinstance(device_id, str) or not re.fullmatch(r"[a-f0-9]{32}", device_id):
            raise ValueError("Invalid device identifier.")
        agent = user_agent.lower()[:512]
        platform = next((name for pattern, name in PLATFORMS if re.search(pattern, agent)), "")
        if ipad and platform == "macOS":
            platform = "iPadOS"
        client = next(
            (name for pattern, name in CLIENTS if re.search(pattern, agent)), "Web browser"
        )
        result = {}
        with self.lock:
            if not local and scheme:
                if (scheme, connection) not in self.grants:
                    connection = secrets.token_urlsafe(32)
                    result["connection"] = connection
                    self.grants[scheme, connection] = (secrets.token_hex(6).upper(), Access.PAIRED)
                code, role = self.grants[scheme, connection]
                result.update(code=code, workspace=role.workspace)
                device_id = connection
            key = (local, device_id)
            self.devices.pop(key, None)
            self.devices[key] = (
                time.monotonic(),
                Device(client=client, platform=platform, local=local, last_seen=time.time()),
            )
            if len(self.devices) > MAX_CLIENTS:
                oldest = next(iter(self.devices))
                self.devices.pop(oldest)
                if not oldest[0]:
                    self.push_tokens.pop(oldest[1], None)
                    for protocol in ("http", "https"):
                        self.grants.pop((protocol, oldest[1]), None)
        return result

    def snapshot(self, current: str | None) -> list[dict]:
        with self.lock:
            now = time.monotonic()
            labels = {
                key: {"code": code, "workspace": role.workspace, "scheme": scheme}
                for (scheme, key), (code, role) in self.grants.items()
            }
            return [
                {
                    **record,
                    **labels.get(key[1], {}),
                    "current": key == (True, current),
                    "active": now - observed <= ACTIVE_SECONDS,
                }
                for key, (observed, record) in reversed(self.devices.items())
            ]
