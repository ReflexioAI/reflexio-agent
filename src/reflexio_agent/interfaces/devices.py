"""Recent authenticated client activity for the running service."""

import re
import threading
import time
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


class Device(TypedDict):
    client: str
    platform: str
    local: bool
    last_seen: float


class DevicePresence:
    def __init__(self):
        self.lock = threading.Lock()
        self.devices: dict[tuple[bool, str], tuple[float, Device]] = {}

    def observe(self, device_id: object, user_agent: str, local: bool, *, ipad=False) -> None:
        if not isinstance(device_id, str) or not re.fullmatch(r"[a-f0-9]{32}", device_id):
            raise ValueError("Invalid device identifier.")
        agent = user_agent.lower()[:512]
        platform = next((name for pattern, name in PLATFORMS if re.search(pattern, agent)), "")
        if ipad and platform == "macOS":
            platform = "iPadOS"
        client = next(
            (name for pattern, name in CLIENTS if re.search(pattern, agent)), "Web browser"
        )
        key = (local, device_id)
        with self.lock:
            self.devices.pop(key, None)
            self.devices[key] = (
                time.monotonic(),
                Device(client=client, platform=platform, local=local, last_seen=time.time()),
            )
            if len(self.devices) > MAX_CLIENTS:
                self.devices.pop(next(iter(self.devices)))

    def snapshot(self, current: str | None) -> list[dict]:
        with self.lock:
            now = time.monotonic()
            return [
                {
                    **record,
                    "current": key == (True, current),
                    "active": now - observed <= ACTIVE_SECONDS,
                }
                for key, (observed, record) in reversed(self.devices.items())
            ]
