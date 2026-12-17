"""Opt-in iPhone transport. Each tunnel serves only paired HTTP requests."""

import hashlib
import hmac
import json
import math
import secrets
import socket
import threading
import time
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
        return None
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
        def scheme(self):
            return "relay"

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
    access = devices.pair("relay")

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
        devices.unpair("relay", access)
        with lock:
            for pipe in streams.values():
                with suppress(OSError):
                    pipe.shutdown(socket.SHUT_RDWR)


class Relay:
    """One pending invitation or active phone, shared by the CLI and host UI."""

    def __init__(self, root, handler, devices):
        self.root = root
        self.handler = handler
        self.devices = devices
        self.lock = threading.Lock()
        self.socket = None
        self.code = ""
        self.deadline = 0.0

    def status(self):
        import segno

        with self.lock:
            if not self.socket:
                return {"state": "idle" if admission(self.root) else "unapproved"}
            if not self.code:
                return {"state": "connected"}
            remaining = math.ceil(self.deadline - time.monotonic())
            if remaining <= 0:
                self._close()
                return {"state": "idle"}
            return dict(
                state="waiting",
                code=self.code,
                seconds=remaining,
                qr=segno.make_qr("reflexio-relay:" + self.code).png_data_uri(scale=5),
            )

    def _close(self):
        if self.socket:
            self.socket.close()
            self.socket = None
            self.code = ""

    def stop(self):
        with self.lock:
            self._close()

    def start(self):
        with self.lock:
            if self.code and time.monotonic() >= self.deadline:
                self._close()
            if self.socket:
                raise ValueError("Relay already in use.")
            token = admission(self.root)
            if not token:
                raise PermissionError("Relay access requires an approved Mac.")
            code = secrets.token_urlsafe(16)
            route = hashlib.sha256(b"rx-phone:" + code.encode()).hexdigest()
            ws = None
            try:
                ws = connect(
                    f"wss://{HOST}/v2/host/{route}",
                    additional_headers={"Authorization": "Bearer " + token},
                    proxy=None,
                    compression=None,
                    max_size=65536,
                    close_timeout=2,
                )
                if ws.recv(timeout=10) != b"ready":
                    raise ValueError
            except (OSError, WebSocketException, ValueError):
                if ws:
                    ws.close()
                raise OSError(
                    "Relay unavailable. Check your connection and Mac approval."
                ) from None
            self.socket = ws
            self.code = code
            self.deadline = time.monotonic() + 300
            threading.Thread(target=self._run, args=(ws, code), daemon=True).start()
            return code

    def _run(self, ws, code):
        try:
            channel = Channel(ws, code.encode())
            with self.lock:
                if self.socket is not ws or time.monotonic() >= self.deadline:
                    return
                self.code = ""
            tunnel(channel, self.handler, self.devices)
        except (InvalidTag, ValueError, OSError, WebSocketException):
            pass
        finally:
            ws.close()
            with self.lock:
                if self.socket is ws:
                    self.socket = None
                    self.code = ""
