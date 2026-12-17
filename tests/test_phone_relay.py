"""Exercise both ends of the phone transport against a disposable service."""

import hashlib
import hmac
import json
import os
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from reflexio_agent.interfaces import phone_relay

pytestmark = pytest.mark.integration

BROKER = """
import asyncio, sys
from cloud.apps.phone.broker import broker, serve
async def run():
    async with serve(broker({sys.argv[1]}), '127.0.0.1', 0, compression=None) as server:
        print(server.sockets[0].getsockname()[1],flush=True)
        await server.serve_forever()
asyncio.run(run())
"""
HOST = """
import sys
from uuid import uuid4
from reflexio_agent.interfaces import phone_relay,web
from reflexio_agent.tools import vault
original=phone_relay.connect
def connect(url, **kw):
    return original(url.replace('wss://relay.reflexio.ai',sys.argv[1]), **kw)
phone_relay.connect=connect
# Simulate a slow handler without a model download.
import time
phone_relay.UPLOAD_TIMEOUT=0.05
sessions=web.sessions
def delayed_sessions():
    time.sleep(0.2)
    return sessions()
web.sessions=delayed_sessions
vault.configure('create').joinpath('Sample.md').write_text('# Sample')
s=web.Session(str(uuid4()))
s.add('fixture','user','History')
web.serve(0, True, '', lan=False, relay=True, host_commands=True,
          on_ready=lambda url:print(url,flush=True))
"""


def test_relay_excludes_wifi(monkeypatch, capsys):
    from reflexio_agent.cli import agent_main

    args = ["service", "start", "--demo", "--relay", "--https", "cert", "key"]
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", *args])
    with pytest.raises(SystemExit):
        agent_main()
    assert "remove --relay" in capsys.readouterr().err


def test_configuration(tmp_path):
    with pytest.raises(SystemExit, match="approved"):
        phone_relay.admission(tmp_path)
    (tmp_path / "remote").mkdir()
    (tmp_path / "remote/watch.json").write_text('{"key":"00","url":"other"}')
    with pytest.raises(SystemExit, match="approved"):
        phone_relay.admission(tmp_path)


@pytest.fixture
def gateway(tmp_path):
    (tmp_path / "remote").mkdir()
    (tmp_path / "remote/watch.json").write_text(
        json.dumps({"key": "ab" * 32, "url": "https://relay.reflexio.ai"})
    )
    fingerprint = hashlib.sha256(phone_relay.admission(tmp_path).encode()).hexdigest()
    with subprocess.Popen(
        [sys.executable, "-c", BROKER, fingerprint],
        cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            assert process.stdout is not None
            yield "ws://127.0.0.1:" + str(int(process.stdout.readline()))
        finally:
            process.terminate()


class Phone:
    def __init__(self, ws, code):
        self.ws = ws
        self.host = "127.0.0.1:12345"
        peer = (12345).to_bytes(2) + os.urandom(32)
        ws.send(peer + hmac.digest(code, b"phone" + peer, "sha256"))
        salt = ws.recv(timeout=5)
        self.tx = AESGCM(hmac.digest(code, b"in" + peer + salt, "sha256"))
        self.rx = AESGCM(hmac.digest(code, b"out" + peer + salt, "sha256"))
        self.sent = self.received = 0
        self.connection = ""
        stream, data = self.receive()
        assert stream == bytes(4)
        self.token = data.decode()

    def receive(self):
        data = self.rx.decrypt(self.received.to_bytes(12), self.ws.recv(timeout=10), None)
        self.received += 1
        return data[:4], data[4:]

    def send(self, stream, data):
        self.ws.send(self.tx.encrypt(self.sent.to_bytes(12), stream + data, None))
        self.sent += 1

    def request(self, path, body=None, status=200):
        stream = (self.sent + 1).to_bytes(4)
        payload = json.dumps(body) if body is not None else ""
        method = "POST" if payload else "GET"
        self.send(
            stream,
            (
                f"{method} {path} HTTP/1.0\r\nHost: {self.host}\r\nOrigin: http://{self.host}\r\n"
                f"Authorization: Bearer {self.token}\r\n"
                f"X-Reflexio-Connection: {self.connection}\r\n"
                f"Content-Type: application/json\r\nContent-Length: {len(payload)}\r\n\r\n{payload}"
            ).encode(),
        )
        buf = bytearray()
        while True:
            key, data = self.receive()
            assert key == stream
            if not data:
                break
            buf.extend(data)
        assert int(buf.split()[1]) == status
        return bytes(buf.partition(b"\r\n\r\n")[2])


def test_paired_permissions(gateway, tmp_path):
    for role in ("host", "phone"):
        with (
            connect(gateway + "/v2/" + role + "/" + "0" * 64, proxy=None) as denied,
            pytest.raises(ConnectionClosed),
        ):
            denied.recv(timeout=5)
    with subprocess.Popen(
        [sys.executable, "-c", HOST, gateway],
        env={**os.environ, "REFLEXIO_HOME": str(tmp_path)},
        stdout=subprocess.PIPE,
        text=True,
    ) as service:
        try:
            assert service.stdout is not None
            code = (
                next(line for line in service.stdout if "iPhone relay pairing code" in line)
                .split()[-1]
                .encode()
            )
            url, token = service.stdout.readline().strip().split("/#")
            route = hashlib.sha256(b"rx-phone:" + code).hexdigest()
            with connect(gateway + "/v2/phone/" + route, proxy=None) as client:
                phone = Phone(client, code)
                assert b"<html" in phone.request("/")
                phone.request("/service/stop", {}, 403)
                phone.request("/pair", {}, 403)
                phone.request("/devices", status=403)
                phone.request("/notes", {"op": "list"}, 403)
                state = json.loads(phone.request("/device-presence", {"id": "a" * 32}))
                phone.connection = state["connection"]
                assert not state["workspace"]
                with httpx.Client(
                    trust_env=False, headers={"Authorization": "Bearer " + token, "Origin": url}
                ) as admin:

                    def grant(enabled):
                        admin.post(
                            url + "/device-access", json={"code": state["code"], "enabled": enabled}
                        ).raise_for_status()

                    grant(True)
                    assert b"Sample.md" in phone.request("/notes", {"op": "list"})
                    phone.request("/tasks", {"action": "create", "title": "Transport test"})
                    assert b"Transport test" in phone.request("/tasks", {"action": "read"})
                    assert json.loads(phone.request("/sessions"))
                    phone.request("/device-access", {}, 403)
                    grant(False)
                    phone.request("/notes", {"op": "list"}, 403)
                phone.send((399).to_bytes(4), b"")
                phone.send((400).to_bytes(4), b"GET /")
                phone.send((400).to_bytes(4), b" HTTP/1.0")
                phone.send((400).to_bytes(4), b"")
                phone.send((401).to_bytes(4), b"GET /")
                client.send(b"tamper")
                with pytest.raises(ConnectionClosed):
                    while True:
                        client.recv(timeout=5)
        finally:
            service.terminate()


@pytest.mark.parametrize("message", [b"bad", bytes(66), "invalid"])
def test_no_pair_on_invalid_proof(message):
    socket = Mock()
    socket.recv.return_value = message
    with pytest.raises(ValueError):
        phone_relay.Channel(socket, b"secret")
    socket.send.assert_not_called()


def test_denial(gateway, tmp_path, monkeypatch):
    original = phone_relay.connect

    def denied(url, **kw):
        kw["additional_headers"] = {}
        return original(url.replace("wss://relay.reflexio.ai", gateway), **kw)

    monkeypatch.setattr(phone_relay, "connect", denied)
    with ExitStack() as stack, pytest.raises(SystemExit, match="Relay unavailable"):
        phone_relay.start(stack, tmp_path, None, None)
