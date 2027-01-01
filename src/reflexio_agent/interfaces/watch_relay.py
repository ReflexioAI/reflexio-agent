"""An opt-in, outbound-only bridge for one paired voice client."""

import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import httpx
import yaml
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from filelock import Timeout

from reflexio_agent.configuration import home
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import run
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces.remote_speech import SpokenReply

MAX_VOICE_PACKET = 30 * 16000 * 2 + 40


def respond(
    session, identity, text, demo, worker=None, active=lambda: True, *, speech=None, digest=None
):
    def check():
        if not active():
            raise InterruptedError("Watch disconnected.")

    def events():
        return [row for row in session.events() if row["run"] == identity]

    # Completed requests remain readable while a later turn owns the run lock.
    created = False
    rows = events()
    if not rows:
        with session.run_lock():
            if not events():
                if isinstance(text, bytes):
                    from reflexio_agent.interfaces.dictation import transcribe

                    try:
                        text = transcribe(text).strip()
                    except Exception:
                        return {"error": "Transcription unavailable. Check dictation on the Mac."}
                    if not text or len(text) > 1500:
                        return {"error": "No clear message. Please speak again."}
                if not active():
                    return {"error": "Watch disconnected."}
                run(
                    session,
                    text,
                    demo=demo,
                    reservation=True,
                    request_id=identity,
                    capabilities=Capabilities(continuity_check=check),
                    learning_worker=worker,
                    title_worker=worker,
                )
                created = True
            rows = events()
    for row in rows:
        if row["kind"] == "assistant":
            result = {"reply": row["data"][:6000]}
            # A replay may read a cached clip, never evict a newer one or start
            # another paid synthesis after the listener has restarted.
            if speech and (created or speech.turn == digest):
                speech.offer(digest, result)
            return result
    if any(
        row["kind"] == "finished" and str(row["data"]).startswith(("NoKeychain:", "KeyringLocked"))
        for row in rows
    ):
        return {"error": "Unlock your Mac and check Keychain, then try again."}
    return {"error": "The turn did not complete. Check the conversation on your Mac."}


def answer(device, packet, demo=False, worker=None, speech=None, active=lambda: True):
    cipher = AESGCM(bytes.fromhex(device["key"]))
    digest = hashlib.sha256(packet).digest()
    try:
        raw = cipher.decrypt(packet[:12], packet[12:], b"rx1:ask")
        if raw.startswith(b"AUD1"):
            if len(raw) != 45 or abs(time.time() - int.from_bytes(raw[4:12], "big")) > 300:
                return b""
            folder = home() / "sessions" / device["session"]
            audio = b""
            if speech and folder.is_dir() and not (folder / "deleted").exists():
                audio = speech.fetch(raw[12:44], raw[44], active)
            nonce = os.urandom(12)
            return nonce + cipher.encrypt(nonce, audio, b"rx1:reply" + digest)
        if raw.startswith(b"PCM1"):
            if len(raw) < 12 + 8000 or len(raw) % 2 or len(packet) > MAX_VOICE_PACKET:
                raise ValueError
            sent = int.from_bytes(raw[4:12], "big")
            text = raw[12:]
        else:
            if len(packet) > 8192:
                raise ValueError
            request = json.loads(raw)
            text = request["text"]
            if not isinstance(text, str) or not text.strip() or len(text) > 1500:
                raise ValueError
            text.encode()
            sent = int(request["time"])
        if abs(time.time() - sent) > 300:
            raise ValueError
    except (InvalidTag, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return b""
    session = device["session"]
    if not (home() / "sessions" / session).is_dir():
        result = {"error": "This chat was removed. Pair again on your Mac."}
    else:
        try:
            result = respond(
                Session(session),
                str(UUID(bytes=digest[:16])),
                text,
                demo,
                worker,
                active,
                speech=speech if isinstance(text, bytes) else None,
                digest=digest,
            )
        except (ValueError, TypeError, AttributeError, yaml.YAMLError):
            result = {"error": "Check the provider settings on your Mac."}
        except Timeout:
            result = {"error": "The conversation is busy. Try again shortly.", "retry": "busy"}
        except FileNotFoundError:
            result = {"error": "The chat is unavailable."}
    nonce = os.urandom(12)
    body = json.dumps(result, ensure_ascii=False).encode()
    return nonce + cipher.encrypt(nonce, body, b"rx1:reply" + digest)


def listen(path, device, demo, stop=None, status_changed=None, restart=None):
    speech = SpokenReply()
    key = bytes.fromhex(device["key"])
    route = hashlib.sha256(b"rx1:route" + key).hexdigest()
    with (
        ThreadPoolExecutor(max_workers=1, thread_name_prefix="remote") as worker,
        httpx.Client(
            base_url=device["url"],
            headers={
                "Authorization": "Bearer " + route,
                **({"X-Admission": device["admission"]} if "admission" in device else {}),
            },
            timeout=26,
            trust_env=False,
        ) as client,
    ):

        def active():
            try:
                return (stop is None or not stop.is_set()) and json.loads(
                    path.read_text()
                ) == device
            except (OSError, ValueError):
                return False

        last_status = None

        def report(message):
            nonlocal last_status
            if last_status != message:
                last_status = message
                if status_changed:
                    status_changed(message)

        while active() and not (restart and restart()):
            try:
                with client.stream("POST", "/v1/receive") as response:
                    response.raise_for_status()
                    if response.status_code == 204:
                        report("Voice relay connected.")
                        continue
                    packet = next(response.iter_raw(chunk_size=MAX_VOICE_PACKET + 1), b"")
                # A revoke can arrive during the poll or the turn. Release the
                # waiting client without forwarding any content after revocation.
                reply = (
                    answer(device, packet, demo, worker, speech, active)
                    if active() and len(packet) <= MAX_VOICE_PACKET
                    else b""
                )
                with client.stream(
                    "POST",
                    "/v1/reply",
                    headers={"X-Request": hashlib.sha256(packet).hexdigest()},
                    content=reply if active() else b"",
                ) as response:
                    response.raise_for_status()
            except httpx.HTTPError as exc:
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else 0
                reason = {
                    403: "Pairing not approved. Check the relay admission fingerprint.",
                    409: "Another bridge is listening. Stop the duplicate listener.",
                    429: "Voice relay rate limit reached.",
                }.get(status, "Voice relay unavailable. Check the address and connection.")
                if status == 404 and exc.request.url.path == "/v1/reply":
                    report("Relay request expired or missing. Check the answer on your Mac.")
                else:
                    report(reason + " Continuing to poll.")
                time.sleep(2)
            else:
                report("Voice relay connected.")
