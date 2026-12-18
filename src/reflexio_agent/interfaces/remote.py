"""An opt-in, outbound-only bridge for one paired voice client."""

import hashlib
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import yaml
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from filelock import FileLock, Timeout

from reflexio_agent.configuration import home
from reflexio_agent.core.engine import run
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces.remote_speech import SpokenReply

MAX_VOICE_PACKET = 30 * 16000 * 2 + 40


def endpoint(value):
    url = httpx.URL(value)
    if (
        not url.host
        or url.userinfo
        or url.query
        or url.fragment
        or url.path != "/"
        or not (url.scheme == "https" or (url.scheme == "http" and url.host == "127.0.0.1"))
    ):
        raise ValueError("Choose an HTTPS relay origin.")
    return str(url).rstrip("/")


def pair(path: Path, address, *, show=True):
    with FileLock(str(path) + ".lock"):
        if path.exists():
            return json.loads(path.read_text())
        device = dict(url=endpoint(address), key=os.urandom(32).hex(), session=str(uuid4()))
        Session(device["session"])
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
            json.dump(device, file)
        if not show:
            return device
        print("Private setup text. Enter only in Reflexio on one device.", flush=True)
        print(device["url"] + "#rx1-" + device["key"], flush=True)
        return device


def respond(session, identity, text, demo, worker=None):
    def events():
        return [row for row in session.events() if row["run"] == identity]

    # Completed requests remain readable while a later turn owns the run lock.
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
                run(
                    session,
                    text,
                    demo=demo,
                    reservation=True,
                    request_id=identity,
                    learning_worker=worker,
                    title_worker=worker,
                )
            rows = events()
    for row in rows:
        if row["kind"] == "assistant":
            return {"reply": row["data"][:6000]}
    return {"error": "The turn did not complete. Check the conversation on your Mac."}


def answer(device, packet, demo=False, worker=None, speech=None):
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
                audio = speech.fetch(raw[12:44], raw[44])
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
            result = respond(Session(session), str(UUID(bytes=digest[:16])), text, demo, worker)
        except (ValueError, TypeError, AttributeError, yaml.YAMLError):
            result = {"error": "Check the provider settings on your Mac."}
        except Timeout:
            result = {"error": "The conversation is busy. Try again shortly."}
        except FileNotFoundError:
            result = {"error": "The chat is unavailable."}
    nonce = os.urandom(12)
    if speech and isinstance(text, bytes):
        speech.offer(digest, result)
    body = json.dumps(result, ensure_ascii=False).encode()
    return nonce + cipher.encrypt(nonce, body, b"rx1:reply" + digest)


def listen(path, device, demo, stop=None, status_changed=None):
    speech = SpokenReply()
    key = bytes.fromhex(device["key"])
    route = hashlib.sha256(b"rx1:route" + key).hexdigest()
    fingerprint = hashlib.sha256(route.encode("ascii")).hexdigest()
    print(f"Relay admission fingerprint: {fingerprint}", flush=True)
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
            except (FileNotFoundError, ValueError):
                return False

        print("Connecting to the voice relay. Press Ctrl-C to stop.", flush=True)
        last_status = None

        def report(message):
            nonlocal last_status
            if last_status != message:
                print(message, file=sys.stderr)
                last_status = message
                if status_changed:
                    status_changed(message)

        while active():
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
                    answer(device, packet, demo, worker, speech)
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


def remote(args):
    if not re.fullmatch("[a-z0-9-]{1,40}", args.device):
        raise ValueError("Choose a short device name using lowercase letters, digits or hyphens.")
    path = home() / "remote" / (args.device + ".json")
    path.parent.mkdir(exist_ok=True, mode=0o700)
    if args.revoke:
        with FileLock(str(path) + ".lock"):
            path.unlink(missing_ok=True)
            if args.device == "watch":
                path.with_suffix(".link").unlink(missing_ok=True)
                path.with_suffix(".prompted").unlink(missing_ok=True)
                path.with_suffix(".pub").unlink(missing_ok=True)
        print("Remote access removed. Work already accepted may finish.")
        return
    prepare = getattr(args, "prepare", False)
    if prepare and args.device != "watch":
        raise ValueError("Use --prepare only with remote watch.")
    with FileLock(str(path) + ".listener", timeout=0):
        device = pair(path, args.relay, show=not prepare)
        if endpoint(args.relay) != device["url"]:
            raise ValueError("This device uses a different relay. Revoke it before pairing again.")
        if prepare:
            route = hashlib.sha256(b"rx1:route" + bytes.fromhex(device["key"])).hexdigest()
            print("Relay admission fingerprint:", hashlib.sha256(route.encode()).hexdigest())
            return
        listen(path, device, args.demo)
