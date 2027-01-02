"""Single-owner passkey pilot. A saved push destination never restores a session."""

import hashlib
import json
import re
import secrets
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fido2.server import Fido2Server, reject_cross_origin
from fido2.utils import websafe_decode as decode
from fido2.utils import websafe_encode as encode
from fido2.webauthn import (
    AttestedCredentialData,
    AuthenticationResponse,
    PublicKeyCredentialRpEntity,
    PublicKeyCredentialUserEntity,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .devices import DevicePresence


def reset_access(root: Path):
    """Local recovery requires a stopped service and fresh administrator verification."""
    from filelock import FileLock, Timeout

    from reflexio_agent.configuration.storage import internal

    if not sys.stdin.isatty() or not Path("/usr/bin/sudo").is_file():
        raise SystemExit("Run reset-remote-access from the host administrator's terminal.")
    try:
        with FileLock(internal(root, "service.lock"), timeout=0):
            record = internal(root, "owner.json")
            if not record.exists():
                raise SystemExit("Remote access is not configured.")
            if (
                input(
                    "Disconnect every device and remove the owner passkey? Type RESET to confirm: "
                )
                != "RESET"
            ):
                raise SystemExit("Cancelled.")
            # Validate only. No program or shell is launched with elevated rights.
            if subprocess.run(["/usr/bin/sudo", "-k", "-v"]).returncode:
                raise SystemExit("Administrator authentication failed.")
            record.unlink()
    except Timeout:
        raise SystemExit("Stop the Reflexio service before resetting remote access.") from None


class Owner:
    def __init__(
        self, record: Path, origin: str, devices: DevicePresence, *, computer=False, browser=False
    ):
        self.browser = browser
        self.computer = computer
        origin = origin.removesuffix(":443")
        url = urlsplit(origin)
        if (
            not url.hostname
            or not any(c.isalpha() for c in url.hostname)
            or not re.fullmatch(r"https://[a-z0-9.-]+(:[1-9][0-9]{0,4})?", origin)
        ):
            raise ValueError("Expected an HTTPS origin with a DNS hostname")
        self.origin = origin
        self.authority = url.netloc
        self.port = url.port or 443
        self.devices = devices
        self.lock = threading.RLock()
        self.pending: dict[str, tuple] = {}
        self.desktop_checks: dict[str, tuple] = {}
        self.sessions: dict[str, tuple[str, float]] = {}
        # Each live device has one internal viewer and connection. Only short-lived
        # access tokens cross the wire as bearers. Renewal keeps pending handoffs.
        self.viewers: dict[str, tuple[str, str]] = {}
        self.ticket = ""
        self.deadline = 0.0
        self.native_state = None
        self.file = record
        self.fido = Fido2Server(
            PublicKeyCredentialRpEntity(id=url.hostname, name="Reflexio"),
            verify_origin=lambda actual: actual == self.origin,
            verify_top_origin=reject_cross_origin,
        )
        self.record = (
            json.loads(self.file.read_text())
            if self.file.exists()
            else {"id": secrets.token_hex(16), "origin": origin, "devices": {}}
        )
        if not isinstance(self.record, dict) or not isinstance(self.record.get("devices"), dict):
            raise ValueError("Invalid owner record")
        if self.record["origin"] != origin:
            raise ValueError("The registered Reflexio origin changed")

        # A remembered routing token cannot authenticate. Generate a new
        # registration on every boot so interrupted sends cannot cross it.
        for identity, device in self.record["devices"].items():
            token = device.get("assistance")
            if token and re.fullmatch(r"(?:[0-9a-f]{2}){16,256}", token):
                self.devices.assistance_tokens[identity] = (secrets.token_hex(16), token)

    def destinations(self):
        return self.devices.destinations()

    def _save_destinations(self, preference=None):
        known = self.record["devices"].copy()
        for identity, device in known.items():
            key = self.viewers.get(identity, ("", identity))[1]
            remember = "assistance" in device
            if preference and preference[0] == key:
                remember = preference[1]
            token = self.devices.assistance_tokens.get(key, ("", None))[1] if remember else None
            if token != device.get("assistance"):
                updated = device.copy()
                updated.pop("assistance", None)
                if token:
                    updated["assistance"] = token
                known[identity] = updated
        if known != self.record["devices"]:
            self.save(devices=known)

    def assistance_push(self, key, bearer, args):
        with self.lock, self.devices.lock:
            identity = next((i for i, pair in self.viewers.items() if pair == (bearer, key)), None)
            if not identity:
                raise PermissionError
            if "remember" in args and ("token" in args or "refresh" in args):
                raise PermissionError
            before = self.devices.assistance_tokens.copy()
            registration = self.devices.assistance_push(
                key, bearer, args.get("token"), args.get("refresh")
            )
            remember = args.get("remember")
            if remember is not None and (
                not registration or args.get("registration") != registration
            ):
                raise PermissionError
            try:
                self._save_destinations((key, remember) if remember is not None else None)
            except OSError:
                self.devices.assistance_tokens = before
                raise
            return registration, "assistance" in self.record["devices"][identity]

    def expire_assistance(self, registration):
        with self.lock, self.devices.lock:
            self.devices.expire_assistance(registration)
            self._save_destinations()

    def save(self, **changes):
        updated = {**self.record, **changes}
        with NamedTemporaryFile(dir=self.file.parent, delete=False) as tmp:
            try:
                tmp.write(json.dumps(updated).encode())
                tmp.close()
                Path(tmp.name).replace(self.file)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        self.record = updated

    def status(self) -> dict:
        with self.lock:
            return dict(
                origin=self.origin,
                registered="credential" in self.record,
                devices=[
                    dict(
                        id=k,
                        label=k[:10].upper(),
                        name=v["name"],
                        **({"commands": True} if v.get("commands") else {}),
                        seen=v["seen"],
                        **({"desktop": True} if v.get("desktop") else {}),
                        **(
                            {"signIn": True}
                            if v.get("desktop") and v.get("sharedDisplay") == v["desktop"]
                            else {}
                        ),
                    )
                    for k, v in self.record["devices"].items()
                ],
            )

    def native_registration(self, args):
        # Apple's platform authenticator constructs the origin from the RP ID
        # without a port. Accept it only for local host enrollment, never login.
        with self.lock:
            if self.origin != "https://relay.reflexio.ai:9443" or "credential" in self.record:
                raise ValueError
            server = Fido2Server(
                PublicKeyCredentialRpEntity(id="relay.reflexio.ai", name="Reflexio"),
                verify_origin=lambda origin: origin == "https://relay.reflexio.ai",
                verify_top_origin=reject_cross_origin,
            )
            if not args:
                self.pending.clear()
                self.ticket = ""
                options, self.native_state = server.register_begin(
                    PublicKeyCredentialUserEntity(
                        id=bytes.fromhex(self.record["id"]),
                        name="Owner",
                        display_name="Reflexio owner",
                    ),
                    resident_key_requirement=ResidentKeyRequirement.REQUIRED,
                    user_verification=UserVerificationRequirement.REQUIRED,
                )
                self.deadline = time.monotonic() + 120
                return dict(options)
            state = self.native_state
            if (
                not state
                or args.get("challenge") != state["challenge"]
                or time.monotonic() >= self.deadline
            ):
                raise ValueError
            self.native_state = None
            credential = server.register_complete(state, args["response"]).credential_data
            if credential is None:
                raise ValueError
            self.save(credential=encode(credential))
            return self.status()

    def setup(self):
        with self.lock:
            if "credential" in self.record:
                raise ValueError
            self.pending.clear()
            self.native_state = None
            self.ticket = secrets.token_urlsafe(32)
            self.deadline = time.monotonic() + 120
            return {"url": self.origin + "/owner#" + self.ticket}

    def remove(self, identity):
        with self.lock:
            known = self.record["devices"].copy()
            del known[identity]
            self.save(devices=known)
            with self.devices.lock:
                self.devices.assistance_tokens.pop(identity, None)
                if viewer := self.viewers.pop(identity, None):
                    self.devices.forget_owner(viewer[0])
            for access, (device, _) in list(self.sessions.items()):
                if device == identity:
                    self.drop(access)

    def disconnect(self, access):
        with self.lock:
            if not self.active(access):
                return False
            self.remove(self.sessions[access][0])
            return True

    def drop(self, access):
        self.sessions.pop(access)
        self.desktop_checks.pop(access, None)

    def set_commands(self, identity, enabled):
        """Only the host can delegate command decisions to a remembered device."""
        with self.lock:
            devices = self.record["devices"].copy()
            device = devices[identity].copy()
            if enabled:
                device["commands"] = secrets.token_urlsafe(24)
            else:
                device.pop("commands", None)
            devices[identity] = device
            self.save(devices=devices)

    def command_grant(self, viewer):
        with self.lock:
            for identity, pair in self.viewers.items():
                if pair[0] == viewer:
                    return self.record["devices"][identity].get("commands")
            return None

    def set_desktop(self, identity, enabled, *, sign_in=None):
        """Only a local administrator can grant a remembered device desktop access."""
        with self.lock:
            devices = self.record["devices"].copy()
            device = devices[identity].copy()
            if sign_in is not None and (not enabled or not device.get("desktop")):
                raise PermissionError
            # A change of scope revokes outstanding challenges, leases and waits.
            device.pop("signIn", None)
            device.pop("sharedDisplay", None)
            if enabled:
                device["desktop"] = secrets.token_urlsafe(24)
                if sign_in:
                    # Older builds can rotate desktop grants without knowing this scope.
                    device["sharedDisplay"] = device["desktop"]
            else:
                device.pop("desktop", None)
            devices[identity] = device
            self.save(devices=devices)

    def allows_sign_in(self, access):
        with self.lock:
            grant = self.desktop_grant(access)
            return bool(
                grant
                and self.record["devices"][self.sessions[access][0]].get("sharedDisplay") == grant
            )

    def desktop_grant(self, access):
        # Bind to this exact device and generation, including after a revoke/regrant.
        with self.lock:
            if self.active(access):
                identity = self.sessions[access][0]
                return self.record["devices"][identity].get("desktop")
            return None

    def keeps_desktop(self, viewer, grant):
        """A chat token may renew. A removed device or replaced grant ends its wait."""
        with self.lock:
            return any(
                pair[0] == viewer
                and self.record["devices"].get(identity, {}).get("desktop") == grant
                for identity, pair in self.viewers.items()
            )

    def verify_desktop(self, access, args, *, duration, sign_in=False):
        """A resumed chat never proves user presence for a new desktop lease."""
        with self.lock:
            grant = self.desktop_grant(access)
            if not grant:
                raise PermissionError
            credentials = [AttestedCredentialData(decode(self.record["credential"]))]
            if args["action"] == "challenge":
                deadline = time.monotonic() + 60
                # Renew a nearly expired chat session before the user verifies
                # presence. An active lease must stay bound to its original token.
                if self.sessions[access][1] <= deadline + duration:
                    return None
                options, state = self.fido.authenticate_begin(
                    credentials, user_verification=UserVerificationRequirement.REQUIRED
                )
                self.desktop_checks[access] = (deadline, grant, state, sign_in)
                return {**dict(options), **({"signIn": True} if sign_in else {})}
            deadline, original, state, scope = self.desktop_checks.pop(access)
            if deadline <= time.monotonic() or original != grant or scope != sign_in:
                raise PermissionError
            response = AuthenticationResponse.from_dict(args["response"])
            if response.response.user_handle not in (None, bytes.fromhex(self.record["id"])):
                raise PermissionError
            self.fido.authenticate_complete(state, credentials, response)
            return grant

    def active(self, access):
        with self.lock:
            if access not in self.sessions:
                return None
            if self.sessions[access][1] <= time.monotonic():
                self.drop(access)
                return None
            identity = self.sessions[access][0]
            return self.viewers[identity][0], identity[:10].upper()

    def begin(self, args):
        now = time.monotonic()
        self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
        # Reserve capacity for remembered devices and local enrollment.
        mode = args["mode"]
        if mode in {"sign", "resume"} and sum(
            entry[1] == mode for entry in self.pending.values()
        ) >= (96 if mode == "sign" else 32):
            raise BlockingIOError("Sign-in busy")
        key = decode(args["key"])
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
        identity = hashlib.sha256(key).hexdigest()
        uv = UserVerificationRequirement.REQUIRED
        handle = bytes.fromhex(self.record["id"])
        state = None
        if mode == "create":
            if (
                not self.ticket
                or now >= self.deadline
                or not secrets.compare_digest(self.ticket, args["ticket"])
            ):
                raise ValueError
            self.ticket = ""
            options, state = self.fido.register_begin(
                PublicKeyCredentialUserEntity(
                    id=handle, name="Owner", display_name="Reflexio owner"
                ),
                resident_key_requirement=ResidentKeyRequirement.REQUIRED,
                user_verification=uv,
            )
        elif mode == "sign":
            if "credential" not in self.record:
                raise ValueError
            # Only offer the current host credential, even if the owner has
            # another passkey for this domain from an old or demo profile.
            options, state = self.fido.authenticate_begin(
                [AttestedCredentialData(decode(self.record["credential"]))], user_verification=uv
            )
        elif mode == "resume" and identity in self.record["devices"]:
            options = {}
        else:
            raise ValueError
        nonce = secrets.token_urlsafe(32)
        self.pending[nonce] = (now + 120, mode, key, identity, state)
        return {"nonce": nonce, **dict(options)}

    def finish(self, args, agent):
        expiry, mode, key, identity, state = self.pending.pop(args["nonce"])
        if expiry <= time.monotonic():
            raise ValueError
        signature = decode(args["signature"])
        if len(signature) != 64:
            raise ValueError
        public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
        public.verify(
            encode_dss_signature(
                int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big")
            ),
            ("Reflexio device v1 " + self.origin + " " + args["nonce"]).encode(),
            ec.ECDSA(hashes.SHA256()),
        )
        known = self.record["devices"].copy()
        changes = {}
        if mode == "create":
            if "credential" in self.record:
                raise ValueError
            credential = self.fido.register_complete(state, args["response"]).credential_data
            if credential is None:
                raise ValueError
            changes["credential"] = encode(credential)
        elif mode == "sign":
            response = AuthenticationResponse.from_dict(args["response"])
            if response.response.user_handle not in (None, bytes.fromhex(self.record["id"])):
                raise ValueError
            self.fido.authenticate_complete(
                state, [AttestedCredentialData(decode(self.record["credential"]))], response
            )
        elif identity not in known:
            raise ValueError
        if identity not in known and len(known) >= 32:
            raise ValueError
        name = next(
            (
                s
                for s in ("iPhone", "iPad", "Windows", "Android", "Macintosh", "Linux")
                if s in agent
            ),
            "Browser",
        )
        known[identity] = {**known.get(identity, {}), "name": name, "seen": int(time.time())}
        self.save(devices=known, **changes)
        for token, (_, deadline) in list(self.sessions.items()):
            if deadline <= time.monotonic():
                self.drop(token)
        if len(self.sessions) >= 96:
            self.drop(next(iter(self.sessions)))
        if identity not in self.viewers:
            self.viewers[identity] = self.devices.owner_session(
                computer=self.computer, browser=self.browser
            )
        _, connection = self.viewers[identity]
        with self.devices.lock:
            if saved := self.devices.assistance_tokens.pop(identity, None):
                self.devices.assistance_tokens[connection] = saved
        access = secrets.token_urlsafe(32)
        self.sessions[access] = (identity, time.monotonic() + 900)
        return dict(access=access, connection=connection)

    def exchange(self, path, args, agent):
        with self.lock:
            if path == "/owner/begin":
                return self.begin(args)
            return self.finish(args, agent)


def transport(folder: Path):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(folder / "cert.pem", folder / "key.pem", password=lambda: "")
    return context
