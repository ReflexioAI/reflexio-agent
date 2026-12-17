"""Opt-in iPhone transport. Each tunnel serves only paired HTTP requests."""

import hashlib
import hmac
import json
import secrets
import socket
import threading
from contextlib import suppress

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

HOST = "relay.reflexio.ai"
MAX_STREAMS = 12
UPLOAD_TIMEOUT = 35


def admission(root):
    try:
        pilot = json.loads((root / "remote/watch.json").read_text())
        key = bytes.fromhex(pilot["key"])
        if pilot["url"] != "https://" + HOST or len(key) != 32:
            raise ValueError
    except (OSError, KeyError, TypeError, ValueError):
        raise SystemExit(
            "Relay access requires an approved Mac. See the iPhone pairing guide."
        ) from None
    return hashlib.sha256(b"rx1:route" + key).hexdigest()


class Channel:
    def __init__(self, ws, code):
        self.ws = ws
        self.lock = threading.Lock()
        self.sent = self.received = 0
        hello = ws.recv(timeout=300)
        if not isinstance(hello, bytes) or len(hello) != 66:
            raise ValueError
        peer = hello[:34]
        if not hmac.compare_digest(hello[34:], hmac.digest(code, b"phone" + peer, "sha256")):
            raise ValueError
        self.host = f"127.0.0.1:{int.from_bytes(peer[:2])}"
        salt = secrets.token_bytes(32)
        ws.send(salt)
        self.outgoing = AESGCM(hmac.digest(code, b"out" + peer + salt, "sha256"))
        self.incoming = AESGCM(hmac.digest(code, b"in" + peer + salt, "sha256"))

    def send(self, stream, data):
        with self.lock:
            nonce = self.sent.to_bytes(12)
            self.sent += 1
            self.ws.send(self.outgoing.encrypt(nonce, stream + data, None))

    def read(self):
        packet = self.ws.recv()
        if not isinstance(packet, bytes):
            raise ValueError
        data = self.incoming.decrypt(self.received.to_bytes(12), packet, None)
        self.received += 1
        return data[:4], data[4:]


def tunnel(channel, handler, devices):
    class Paired(handler):
        def local(self):
            return False

        def allowed(self):
            return self.headers.get_all("Host") == [channel.host]

        def authenticated(self):
            return self.bearer() == access and super().authenticated()

        def pair_device(self, size):
            self.reply(403, {})

    streams = {}
    lock = threading.Lock()
    access = devices.pair("http")

    def serve(endpoint):
        with endpoint, suppress(OSError):
            endpoint.settimeout(30)
            Paired(endpoint, ("127.0.0.1", 0), None)

    def reply(stream, pipe):
        try:
            with pipe:
                while True:
                    try:
                        data = pipe.recv(32768)
                    except TimeoutError:
                        # The upload deadline also wakes this reader. A handler can
                        # still be generating a reply. EOF or disconnect ends it.
                        continue
                    if not data:
                        break
                    channel.send(stream, data)
        except (OSError, WebSocketException):
            pass
        finally:
            with lock:
                streams.pop(stream, None)
            with suppress(WebSocketException, OSError):
                channel.send(stream, b"")

    try:
        channel.send(bytes(4), access.encode())
        while True:
            stream, data = channel.read()
            number = int.from_bytes(stream)
            with lock:
                pipe = streams.get(stream)
                if not pipe:
                    if not data:
                        continue
                    if not number or len(streams) >= MAX_STREAMS:
                        raise ValueError
                    pipe, endpoint = socket.socketpair()
                    pipe.settimeout(UPLOAD_TIMEOUT)
                    streams[stream] = pipe
                    threading.Thread(target=serve, args=(endpoint,), daemon=True).start()
                    threading.Thread(target=reply, args=(stream, pipe), daemon=True).start()
            with suppress(OSError):
                if data:
                    pipe.sendall(data)
                else:
                    pipe.shutdown(socket.SHUT_RDWR)
    finally:
        devices.unpair("http", access)
        with lock:
            for pipe in streams.values():
                with suppress(OSError):
                    pipe.shutdown(socket.SHUT_RDWR)


def start(stack, root, handler, devices):
    token = admission(root)
    code = secrets.token_urlsafe(16)
    route = hashlib.sha256(b"rx-phone:" + code.encode()).hexdigest()
    try:
        ws = stack.enter_context(
            connect(
                f"wss://{HOST}/v2/host/{route}",
                additional_headers={"Authorization": "Bearer " + token},
                proxy=None,
                compression=None,
                max_size=65536,
                close_timeout=2,
            )
        )
        if ws.recv(timeout=10) != b"ready":
            raise ValueError
    except (OSError, WebSocketException, ValueError):
        raise SystemExit("Relay unavailable. Check your connection and Mac approval.") from None

    def run():
        try:
            tunnel(Channel(ws, code.encode()), handler, devices)
        except (InvalidTag, ValueError, OSError, WebSocketException):
            pass
        finally:
            ws.close()
            print("iPhone relay closed. Restart with --relay for a new code.", flush=True)

    print(f"iPhone relay pairing code (private, expires in 5 minutes): {code}", flush=True)
    threading.Thread(target=run, daemon=True).start()
