"""Authenticate a discovered desktop endpoint before releasing a chat credential."""

import json
import secrets
import time

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from spake2 import SPAKE2_A, SPAKE2_B
from spake2.spake2 import SPAKEError

CLIENT_ID = b"Reflexio desktop pairing v1"


def seal_access(address: str, code: str, message: str, access: str):
    exchange = SPAKE2_B(code.encode(), idA=CLIENT_ID, idB=address.encode())
    reply = exchange.start()
    nonce = secrets.token_bytes(12)
    try:
        key = exchange.finish(bytes.fromhex(message))
    except SPAKEError as exc:
        raise ValueError("Invalid pairing message") from exc
    sealed = AESGCM(key).encrypt(nonce, access.encode(), address.encode())
    return {"reply": reply.hex(), "sealed": (nonce + sealed).hex()}


def pair_desktop(address: str, code: str):
    exchange = SPAKE2_A(code.encode(), idA=CLIENT_ID, idB=address.encode())
    with httpx.Client(trust_env=False, timeout=3) as client:
        with client.stream(
            "POST",
            address + "/pair",
            headers={"Origin": address.removesuffix(":80")},
            json={"message": exchange.start().hex()},
        ) as response:
            response.raise_for_status()
            raw = next(response.iter_raw(chunk_size=513), b"")
            if len(raw) > 512:
                raise ValueError("Invalid pairing response")
    data = json.loads(raw)
    sealed = bytes.fromhex(data["sealed"])
    try:
        key = exchange.finish(bytes.fromhex(data["reply"]))
        return AESGCM(key).decrypt(sealed[:12], sealed[12:], address.encode()).decode("ascii")
    except (InvalidTag, SPAKEError) as exc:
        raise ValueError("Could not verify host") from exc


class Invitations:
    """Short-lived QR credentials. The server holds pairing_lock across each operation."""

    def __init__(self):
        self.pending: dict[str, tuple[str, float]] = {}

    def issue(self, origin: str):
        now = time.monotonic()
        if origin not in self.pending or self.pending[origin][1] <= now:
            match = f"{secrets.randbelow(1000000):06d}"
            self.pending[origin] = (match + "." + secrets.token_urlsafe(24), now + 300)
        return self.pending[origin][0]

    def consume(self, origin: str, value: object):
        current = self.pending.get(origin)
        if (
            not current
            or time.monotonic() >= current[1]
            or not isinstance(value, str)
            or not secrets.compare_digest(value.encode(), current[0].encode())
        ):
            return False
        del self.pending[origin]
        return True

    def clear(self):
        self.pending.clear()
