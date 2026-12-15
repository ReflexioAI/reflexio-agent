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
        self.prompt_until = 0.0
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
            self.code = ""
        if self.path.exists():
            return {"state": "paired", "online": self.online, "failure": self.failure}
        if not self.pilot.exists():
            return {"state": "unavailable"}
        if self.code and time.monotonic() >= self.deadline:
            self.code = ""
        if action == "cancel" and self.code:
            previous, self.code = self.code, ""
            self.relay("abort", previous)
        if action == "scan" and not self.code:
            if not self.identity.exists():
                return {"state": "idle", "error": "This Mac has no registered Watch."}
            identity = self.identity.read_bytes()
            invitation = self.relay("discover", hashlib.sha256(identity).hexdigest())
            if not invitation:
                return {"state": "waiting"}
            if not re.fullmatch("[0-9]{6}[0-9a-f]{192}", invitation):
                raise ValueError
            code = invitation[:6]
            self.peer = bytes.fromhex(invitation[6:70])
            signature = bytes.fromhex(invitation[70:])
            Ed25519PublicKey.from_public_bytes(identity).verify(
                signature, b"rx3:invite" + self.peer
            )
            private = X25519PrivateKey.generate()
            self.secret = derive(private, self.peer, code)
            self.match = f"{int(proof(self.secret, b'match')[:8], 16) % 1000000:06d}"
            self.offer = private.public_key().public_bytes_raw().hex()
            self.deadline = time.monotonic() + 300
            self.code = code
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
            if self.offer:
                self.relay("offer", self.code + ":" + self.offer)
                self.offer = ""
                return {"state": "verify", "match": self.match}
            answer = self.relay("check", self.code)
            if answer == "refresh":
                self.code = ""
                return {"state": "waiting"}
            if not answer:
                return {"state": "verify", "match": self.match}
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
            finally:
                temp.unlink(missing_ok=True)
            self.code = ""
            self.start()
            return {"state": "paired", "online": False}
        return {"state": "verify", "match": self.match}
