"""Authenticate a discovered desktop endpoint before releasing a chat credential."""

import json
import secrets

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
