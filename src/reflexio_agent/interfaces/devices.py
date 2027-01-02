"""Recent authenticated client activity for the running service."""

import hashlib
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
        self.lock = threading.RLock()
        # The client-provided display ID never authorizes a request. Bind grants to
        # a separate server-issued key, kept only for this connection's lifetime.
        self.grants: dict[tuple[str, str], tuple[str, Access]] = {}
        self.pairs: dict[tuple[str, str], str] = {}
        self.owners: dict[tuple[str, str], str] = {}
        self.computers: dict[str, object] = {}
        self.browsers: dict[str, object] = {}
        self.alert_settings: dict[str, str] = {}
        self.push_tokens: dict[str, str] = {}
        self.assistance_tokens: dict[str, tuple[str, str]] = {}
        self.devices: dict[tuple[bool, str], tuple[float, Device]] = {}

    def pair(self, scheme: str) -> str:
        bearer = secrets.token_urlsafe(32)
        with self.lock:
            if len(self.pairs) >= MAX_CLIENTS:
                self._forget(*next(iter(self.pairs)))
            self.pairs[scheme, bearer] = hashlib.sha256(bearer.encode()).hexdigest()
        return bearer

    def owner_session(self, *, computer=False, browser=False):
        # Dedicated registry for the owner listener. Never grant host administration.
        bearer = self.pair("https")
        key = secrets.token_urlsafe(32)
        with self.lock:
            self.owners["https", key] = bearer
            self.grants["https", key] = (secrets.token_hex(6).upper(), Access.WORKSPACE)
            self.alert_settings[key] = secrets.token_urlsafe(16)
            if computer:
                self.computers[key] = object()
            if browser:
                self.browsers[key] = object()
        return bearer, key

    def forget_owner(self, bearer):
        with self.lock:
            self._forget("https", bearer)

    def paired(self, scheme, bearer):
        with self.lock:
            return (scheme, bearer) in self.pairs

    def proof_key(self, scheme, selector):
        with self.lock:
            return next(
                (
                    key
                    for (protocol, key), digest in self.pairs.items()
                    if scheme == protocol and digest == selector
                ),
                None,
            )

    def _forget(self, scheme, bearer):
        self.pairs.pop((scheme, bearer))
        for client, owner in list(self.owners.items()):
            if owner == bearer and client[0] == scheme:
                self.owners.pop(client)
                self.grants.pop(client)
                self.computers.pop(client[1], None)
                self.browsers.pop(client[1], None)
                self.alert_settings.pop(client[1], None)
                self.push_tokens.pop(client[1], None)
                self.assistance_tokens.pop(client[1], None)
                self.devices.pop((False, client[1]), None)

    def disconnect(self, code=None):
        with self.lock:
            if code is None:
                for pair in list(self.pairs):
                    self._forget(*pair)
                return
            for client, (label, _) in self.grants.items():
                if label == code:
                    self._forget(client[0], self.owners[client])
                    return
            raise ValueError("Connection expired.")

    def access(self, scheme: str, key: str, bearer="") -> Access:
        with self.lock:
            if self.owners.get((scheme, key)) != bearer:
                return Access.PAIRED
            return self.grants.get((scheme, key), ("", Access.PAIRED))[1]

    def access_check(self, scheme, key, bearer):
        # Capture the actual grant, so a downgrade followed by a re-grant cannot
        # revive a turn that was waiting on policy review.
        with self.lock:
            original = self.grants.get((scheme, key))

        def check():
            with self.lock:
                if (
                    (scheme, bearer) not in self.pairs
                    or self.grants.get((scheme, key)) is not original
                    or (original and self.owners.get((scheme, key)) != bearer)
                ):
                    raise ValueError("Device access changed. Reopen the conversation.")

        return check

    def computer_grant(self, scheme, key, bearer, *, browser=False):
        # A new grant has a distinct identity, even if the same device reconnects.
        with self.lock:
            if scheme == "https" and bearer and self.owners.get((scheme, key)) == bearer:
                return (self.browsers if browser else self.computers).get(key)
            return None

    def set_computer(self, code, enabled, *, browser=False):
        grants = self.browsers if browser else self.computers
        with self.lock:
            for (scheme, key), (label, role) in self.grants.items():
                if label == code and scheme == "https" and role.workspace:
                    if enabled:
                        grants.setdefault(key, object())
                    else:
                        grants.pop(key, None)
                    return
            raise ValueError("Computer Use requires a paired HTTPS workspace connection.")

    def set_alert_settings(self, code, enabled):
        with self.lock:
            for (scheme, key), (label, role) in self.grants.items():
                if label == code and scheme == "https" and role.workspace:
                    if enabled:
                        self.alert_settings.setdefault(key, secrets.token_urlsafe(16))
                    else:
                        self.alert_settings.pop(key, None)
                        self.assistance_tokens.pop(key, None)
                    return
            raise ValueError("Notification settings require an HTTPS workspace connection.")

    def alert_grant(self, scheme, key, bearer):
        with self.lock:
            if scheme == "https" and bearer and self.owners.get((scheme, key)) == bearer:
                return self.alert_settings.get(key)
            return None

    def phone_push(self, key: str, token: str | None = None) -> str:
        with self.lock:
            if ("https", key) not in self.grants or not self.grants["https", key][1].workspace:
                return ""
            if token is not None:
                if token and not re.fullmatch(r"(?:[0-9a-f]{2}){16,256}", token):
                    raise ValueError("Invalid push destination.")
                self.push_tokens[key] = token
            return self.push_tokens.get(key, "")

    def assistance_push(self, key, bearer, token=None, refresh=None):
        """Separate from chat updates. A re-enrollment never inherits an in-flight alert."""
        with self.lock:
            if key not in self.alert_settings or self.owners.get(("https", key)) != bearer:
                raise PermissionError
            active, previous = self.assistance_tokens.get(key, ("", ""))
            if refresh is not None:
                # A delayed refresh cannot restore opt-in or displace another connection.
                if not active or active != refresh or not token or token == previous:
                    return active
                if any(token == other for _, other in self.assistance_tokens.values()):
                    return active
            if token is not None:
                if token and not re.fullmatch(r"(?:[0-9a-f]{2}){16,256}", token):
                    raise ValueError("Invalid push destination.")
                self.assistance_tokens.pop(key, None)
                if token:
                    for other, (_, previous) in list(self.assistance_tokens.items()):
                        if token == previous:
                            del self.assistance_tokens[other]
                    self.assistance_tokens[key] = (secrets.token_hex(16), token)
            return self.assistance_tokens.get(key, ("", ""))[0]

    def expire_assistance(self, registration):
        with self.lock:
            for key, (active, _) in self.assistance_tokens.items():
                if active == registration:
                    del self.assistance_tokens[key]
                    return

    def destinations(self):
        with self.lock:
            return dict(self.assistance_tokens.values())

    def approve(self, code: str, enabled: bool):
        with self.lock:
            for connection, (label, _) in self.grants.items():
                if label == code:
                    if not enabled:
                        self.computers.pop(connection[1], None)
                        self.browsers.pop(connection[1], None)
                        self.alert_settings.pop(connection[1], None)
                        self.push_tokens.pop(connection[1], None)
                        self.assistance_tokens.pop(connection[1], None)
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
        bearer="",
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
                if bearer and (scheme, bearer) not in self.pairs:
                    raise ValueError("Connection expired.")
                if self.owners.get((scheme, connection)) != bearer:
                    connection = secrets.token_urlsafe(32)
                    self.owners[scheme, connection] = bearer
                    result["connection"] = connection
                    self.grants[scheme, connection] = (secrets.token_hex(6).upper(), Access.PAIRED)
                code, role = self.grants[scheme, connection]
                result.update(code=code, workspace=role.workspace)
                if connection in self.alert_settings:
                    result["alerts"] = True
                if connection in self.computers:
                    result["computer"] = True
                if connection in self.browsers:
                    result["browser"] = True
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
                    self.computers.pop(oldest[1], None)
                    self.browsers.pop(oldest[1], None)
                    self.alert_settings.pop(oldest[1], None)
                    self.push_tokens.pop(oldest[1], None)
                    self.assistance_tokens.pop(oldest[1], None)
                    for protocol in ("http", "https"):
                        self.owners.pop((protocol, oldest[1]), None)
                        self.grants.pop((protocol, oldest[1]), None)
        return result

    def snapshot(self, current: str | None) -> list[dict]:
        with self.lock:
            now = time.monotonic()
            labels = {
                key: {
                    "code": code,
                    "workspace": role.workspace,
                    "scheme": scheme,
                    **({"computer": True} if key in self.computers else {}),
                    **({"alerts": True} if key in self.alert_settings else {}),
                    **({"browser": True} if key in self.browsers else {}),
                }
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
