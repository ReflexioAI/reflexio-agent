"""One Watch per host. The pilot credential never leaves the host for the Watch."""

import hashlib
import hmac
import json
import os
import re
import threading
import time
from pathlib import Path
from uuid import uuid4

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import remote


def derive(private, peer, code):
    public = private.public_key().public_bytes_raw()
    shared = private.exchange(X25519PublicKey.from_public_bytes(peer))
    return HKDF(hashes.SHA256(), 32, peer + public, b"rx2:" + code.encode()).derive(shared)


def proof(secret, label):
    return hmac.digest(secret, label, "sha256").hex()


class Watch:
    def __init__(self, root: Path, demo: bool):
        self.pilot = root / "remote/watch.json"
        self.identity = root / "remote/watch.pub"
        self.path = root / "remote/watch.link"
        self.demo = demo
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.code = ""
        self.match = ""
        self.pending = None
        self.prompt_until = 0.0
        self.next_probe = 0.0
        self.online = False
        self.failure = ""

    def start(self):
        if self.path.exists() and self.pilot.exists():
            try:
                device = json.loads(self.path.read_text())
                if device["admission"] != self.credential()[1]:
                    return
            except (KeyError, OSError, ValueError):
                return
            threading.Thread(target=self.bridge, args=(device,), daemon=True).start()

    def bridge(self, device):
        def status(message):
            if self.path.exists() and json.loads(self.path.read_text()) == device:
                self.online = message == "Voice relay connected."
                self.failure = "" if self.online else message

        remote.listen(self.path, device, self.demo, self.stop, status)

    def credential(self):
        pilot = json.loads(self.pilot.read_text())
        return remote.endpoint(pilot["url"]), hashlib.sha256(
            b"rx1:route" + bytes.fromhex(pilot["key"])
        ).hexdigest()

    def relay(self, action, data):
        url, token = self.credential()
        res = httpx.post(
            url + "/v1/pair/" + action,
            content=data.encode(),
            headers={"Authorization": "Bearer " + token},
            timeout=6,
            trust_env=False,
        )
        res.raise_for_status()
        return res.text

    def handle(self, action):
        with self.lock:
            try:
                return self.update(action)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    self.code = ""
                    return {
                        "state": "idle",
                        "error": "Pairing expired or canceled.",
                    }
                return {
                    "error": {
                        403: "This Mac isn’t approved for the private relay.",
                        429: "Wait ten seconds before trying again.",
                    }.get(exc.response.status_code, "Pairing interrupted. Try again.")
                }
            except InvalidSignature:
                self.code = ""
                return {"state": "idle", "error": "Couldn’t verify this Watch."}
            except (httpx.HTTPError, OSError, ValueError, KeyError):
                return {"error": "Couldn’t connect. Check the Mac and Watch connections and retry."}

    def update(self, action):
        if action == "disconnect":
            self.path.unlink(missing_ok=True)
            self.online = False
            self.failure = ""
        if not self.pilot.exists():
            return {"state": "unavailable"}
        if self.code and time.monotonic() >= self.deadline:
            self.code = ""
        if self.pending and time.monotonic() >= self.pending_deadline:
            self.pending = None
        if action in ("cancel", "disconnect"):
            attempts = [self.pending[0] if self.pending else "", self.code]
            self.pending, self.code = None, ""
            failure = None
            for code in filter(None, attempts):
                try:
                    self.relay("abort", code)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 404:
                        failure = exc
                except httpx.RequestError as exc:
                    failure = exc
            if failure:
                raise failure
        # A registered Watch may have forgotten its link while the Mac still
        # has it. Keep that link working until the Watch approves a replacement.
        if action == "probe":
            now = time.monotonic()
            if now < self.next_probe or not self.identity.exists():
                return {}
            self.next_probe = now + 4
            result = self.verify_status() if self.code and not self.pending else self.discover()
            if result.get("state") == "verify":
                return dict(result, prompt=True)
            if not self.path.exists():
                return {}
        if self.path.exists() and not (action == "scan" and (self.pending or self.code)):
            return {"state": "paired", "online": self.online, "failure": self.failure}
        if action == "scan" and (self.pending or not self.code):
            return self.discover()
        if not self.code:
            marker = self.pilot.with_suffix(".prompted")
            if action == "shown":
                marker.touch(mode=0o600)
            # Reserve one visible window under the host lock. A closed window
            # cannot suppress the first-run prompt permanently.
            if action == "present" and not marker.exists():
                now = time.monotonic()
                if now < self.prompt_until:
                    return {"state": "idle", "retry": self.prompt_until - now}
                self.prompt_until = now + 10
                return {"state": "idle", "prompt": True}
            return {"state": "idle"}
        if action == "scan":
            self.next_probe = time.monotonic() + 6
            answer = self.relay("check", self.code)
            if answer == "refresh":
                return self.discover()
            if not answer:
                return self.verify_status()
            if not hmac.compare_digest(self.peer.hex() + proof(self.secret, b"watch"), answer):
                raise InvalidSignature
            url, token = self.credential()
            session = str(uuid4())
            Session(session)
            device = dict(
                url=url, key=proof(self.secret, b"chat"), session=session, admission=token
            )
            temp = self.path.with_suffix(".tmp")
            with os.fdopen(os.open(temp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "w") as f:
                json.dump(device, f)
            try:
                self.relay("finish", self.code + ":" + proof(self.secret, b"mac"))
                os.replace(temp, self.path)
                self.online = False
                self.failure = ""
            finally:
                temp.unlink(missing_ok=True)
            self.code = ""
            self.start()
            return {"state": "paired", "online": False}
        return self.verify_status()

    def discover(self):
        # Keep the displayed match usable until the relay accepts its replacement.
        try:
            if not self.pending:
                if not self.identity.exists():
                    return {"state": "idle", "error": "This Mac has no registered Watch."}
                identity = self.identity.read_bytes()
                invitation = self.relay("discover", hashlib.sha256(identity).hexdigest())
                if not invitation:
                    return self.verify_status() if self.code else {"state": "waiting"}
                if not re.fullmatch("[0-9]{6}[0-9a-f]{192}", invitation):
                    raise ValueError
                code = invitation[:6]
                peer = bytes.fromhex(invitation[6:70])
                Ed25519PublicKey.from_public_bytes(identity).verify(
                    bytes.fromhex(invitation[70:]), b"rx3:invite" + peer
                )
                private = X25519PrivateKey.generate()
                secret = derive(private, peer, code)
                self.pending_deadline = time.monotonic() + 300
                self.pending = (code, peer, secret, private.public_key().public_bytes_raw().hex())
            code, peer, secret, offer = self.pending
            self.relay("offer", code + ":" + offer)
        except InvalidSignature:
            if self.code:
                return self.verify_status()
            raise
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (404, 409):
                self.pending = None
            if self.code and exc.response.status_code == 404:
                return self.verify_status()
            raise
        self.pending = None
        self.code, self.peer, self.secret = code, peer, secret
        self.match = f"{int(proof(secret, b'match')[:8], 16) % 1000000:06d}"
        self.deadline = self.pending_deadline
        return self.verify_status()

    def verify_status(self):
        return {"state": "verify", "match": self.match}
