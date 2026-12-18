import hashlib
import json
import os
import time
from argparse import Namespace
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from reflexio_agent.interfaces import remote

URL = "https://relay.example"


@pytest.fixture
def paired(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    path = tmp_path / "watch.json"
    device = remote.pair(path, URL)
    return path, device, AESGCM(bytes.fromhex(device["key"]))


def seal(cipher, text="Hello", age=0):
    nonce = os.urandom(12)
    data = json.dumps({"time": time.time() - age, "text": text}).encode()
    return nonce + cipher.encrypt(nonce, data, b"rx1:ask")


@pytest.mark.integration
def test_retry_and_removal(paired, monkeypatch):
    path, device, cipher = paired
    packet = seal(cipher)

    def send():
        reply = remote.answer(device, packet, demo=True)
        aad = b"rx1:reply" + hashlib.sha256(packet).digest()
        return json.loads(cipher.decrypt(reply[:12], reply[12:], aad))

    session = remote.Session(device["session"])
    with session.run_lock():
        assert "busy" in send()["error"]
    with monkeypatch.context() as patch:
        patch.setenv("REFLEXIO_PROVIDER", "invalid")
        assert "settings" in send()["error"]
    first = send()
    with session.run_lock():
        assert send() == first
    assert first["reply"] and send() == first
    assert [e["data"] for e in session.events() if e["kind"] == "user"] == ["Hello"]
    assert remote.pair(path, URL) == device
    (session.path / "deleted").touch()
    assert "unavailable" in send()["error"]
    device["session"] = str(uuid4())
    assert "removed" in send()["error"]


@pytest.mark.unit
def test_invalid_packets(paired):
    _, device, cipher = paired
    for packet in [b"", seal(cipher)[:-1], seal(cipher, " "), seal(cipher, age=400)]:
        assert not remote.answer(device, packet, demo=True)
    session = remote.Session(device["session"])
    session.add("test", "started", {})
    assert "error" in remote.respond(session, "test", "Hello", True)


@pytest.mark.unit
def test_command_and_polling(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    args = Namespace(device="../", relay=URL, revoke=False, demo=True)
    with pytest.raises(ValueError):
        remote.remote(args)
    args.device = "watch"
    args.relay = "http://relay.example"
    with pytest.raises(ValueError):
        remote.remote(args)
    args.relay = URL
    path = tmp_path / "remote/watch.json"
    calls = []
    waits = []

    def handle(req):
        calls.append(req.url.path)
        assert req.headers["authorization"].startswith("Bearer ")
        if len(calls) == 1:
            return httpx.Response(503)
        if len(calls) == 2:
            return httpx.Response(204)
        if len(calls) == 3:
            cipher = AESGCM(bytes.fromhex(json.loads(path.read_text())["key"]))
            return httpx.Response(200, stream=httpx.ByteStream(seal(cipher)))
        if len(calls) == 4:
            assert req.content and b"Hello" not in req.content
            return httpx.Response(204)
        if len(calls) == 6:
            assert not req.content
            return httpx.Response(204)
        path.unlink()
        return httpx.Response(200, stream=httpx.ByteStream(b"ignored"))

    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handle), **kw)
    )
    monkeypatch.setattr(remote, "time", SimpleNamespace(time=time.time, sleep=waits.append))
    remote.remote(args)
    assert waits == [2]
    assert calls == ["/v1/receive"] * 3 + ["/v1/reply", "/v1/receive", "/v1/reply"]
    remote.pair(path, URL)
    args.relay = "https://other.example"
    with pytest.raises(ValueError):
        remote.remote(args)
    args.revoke = True
    remote.remote(args)
    assert not path.exists()


@pytest.mark.integration
def test_remote_cli(tmp_path, monkeypatch, capsys):
    from reflexio_agent import cli

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    def invoke(*options):
        monkeypatch.setattr(cli.sys, "argv", ["reflexio-agent", "remote", "watch", *options])
        previous = os.umask(0o077)
        try:
            cli.agent_main()
        finally:
            os.umask(previous)

    listeners = []

    def interrupt(path, device, demo):
        listeners.append(device.copy())
        assert path.exists() and device["url"] == URL and demo
        raise KeyboardInterrupt

    monkeypatch.setattr(remote, "listen", interrupt)
    with pytest.raises(SystemExit, match="2"):
        invoke()
    assert "Specify --relay" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="2"):
        invoke("--relay", "http://relay.example")
    assert "HTTPS relay" in capsys.readouterr().err
    invoke("--relay", URL, "--demo")
    assert len(listeners) == 1
    assert "#rx1-" in capsys.readouterr().out
    invoke("--relay", URL, "--demo")
    assert len(listeners) == 2 and listeners[0] == listeners[1]
    assert "#rx1-" not in capsys.readouterr().out
    invoke("--revoke")
    assert not (tmp_path / "remote/watch.json").exists()


@pytest.mark.unit
def test_admission_status_changes(paired, monkeypatch, capsys):
    path, device, _ = paired
    statuses = iter([403, 403, 429, 409, 204, 403, 200, 404])

    def handle(request):
        status = next(statuses)
        if status == 200:
            return httpx.Response(status, stream=httpx.ByteStream(b"invalid"))
        if status == 404:
            assert request.url.path == "/v1/reply"
        return httpx.Response(status)

    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handle), **kw)
    )
    waits = []

    def pause(seconds):
        waits.append(seconds)
        if len(waits) == 6:
            path.unlink()

    monkeypatch.setattr(remote, "time", SimpleNamespace(time=time.time, sleep=pause))
    remote.listen(path, device, True)
    errors = capsys.readouterr().err
    assert errors.count("not approved") == 2
    assert errors.count("rate limit") == 1
    assert "duplicate listener" in errors
    assert "expired or missing" in errors
    assert "relay unavailable" not in errors
    assert errors.count("relay connected") == 1
    assert device["key"] not in errors


@pytest.mark.integration
def test_audio_is_transcribed_once_and_bounded(paired, monkeypatch):
    from reflexio_agent.interfaces import dictation

    _, device, cipher = paired
    seen = []

    def transcribe(data):
        seen.append(data)
        return "Hello from the Watch"

    def recording(data, age=0):
        raw = b"PCM1" + int(time.time() - age).to_bytes(8, "big") + data
        nonce = os.urandom(12)
        return nonce + cipher.encrypt(nonce, raw, b"rx1:ask")

    def send(packet):
        reply = remote.answer(device, packet, demo=True)
        aad = b"rx1:reply" + hashlib.sha256(packet).digest()
        return json.loads(cipher.decrypt(reply[:12], reply[12:], aad))

    monkeypatch.setattr(dictation, "transcribe", transcribe)
    pcm = b"\x01\x02" * 480000
    for packet in [
        recording(pcm, 310),
        recording(pcm[:-1]),
        recording(pcm + b"00"),
        recording(b""),
    ]:
        assert not remote.answer(device, packet, demo=True)
    packet = recording(pcm)
    result = send(packet)
    assert "reply" in result and result == send(packet)
    assert seen == [pcm]
    monkeypatch.setattr(dictation, "transcribe", lambda _: "")
    assert "No clear message" in send(recording(pcm))["error"]

    def busy(_):
        raise BlockingIOError

    monkeypatch.setattr(dictation, "transcribe", busy)
    assert "Transcription unavailable" in send(recording(pcm))["error"]


@pytest.mark.integration
def test_watch_speech_is_lazy_encrypted_and_bound_to_one_reply(paired, monkeypatch):
    from reflexio_agent.interfaces import remote_speech

    _, device, cipher = paired
    sound = os.urandom(135000)
    rendered = []
    monkeypatch.delenv("REFLEXIO_WATCH_VOICE", raising=False)
    speech = remote_speech.SpokenReply()
    monkeypatch.setattr(
        remote_speech, "render", lambda engine, text: rendered.append((engine, text)) or sound
    )
    monkeypatch.setattr(remote, "respond", lambda *args: {"reply": "hello" * 100})

    def ask(raw):
        nonce = os.urandom(12)
        packet = nonce + cipher.encrypt(nonce, raw, b"rx1:ask")
        digest = hashlib.sha256(packet).digest()
        response = remote.answer(device, packet, speech=speech)
        assert len(response) <= 65536
        if not response:
            return digest, None
        return digest, cipher.decrypt(response[:12], response[12:], b"rx1:reply" + digest)

    stamp = int(time.time()).to_bytes(8, "big")
    turn, body = ask(b"PCM1" + stamp + bytes(8000))
    assert body is not None
    assert json.loads(body)["speech"] == "local" and not rendered
    fetch = b"AUD1" + stamp + turn
    assert ask(fetch)[1] is None
    assert ask(b"AUD1" + bytes(8) + turn + b"\0")[1] is None
    assert ask(b"AUD1" + stamp + bytes(33))[1] == b""
    assert ask(fetch + b"\1")[1] == b""
    assert not rendered
    pieces: list[bytes] = []
    for n in [0, 1, 2, 0]:
        _, piece = ask(fetch + bytes([n]))
        assert piece is not None
        pieces.append(piece)
    assert pieces[0] == pieces[3]
    assert all(piece[:37] == b"AUD1" + hashlib.sha256(sound).digest() + b"\3" for piece in pieces)
    assert b"".join(piece[37:] for piece in pieces[:3]) == sound
    assert rendered == [("local", ("hello" * 100)[:420])]
    assert ask(fetch + b"\3")[1] == b""
    ask(b"PCM1" + stamp + bytes(8002))
    assert ask(fetch + b"\0")[1] == b""


@pytest.mark.unit
def test_speech_engine_opt_in_and_fallback(monkeypatch):
    from reflexio_agent.interfaces import remote_speech

    monkeypatch.setenv("REFLEXIO_WATCH_VOICE", "system")
    result = {"reply": "hello"}
    remote_speech.SpokenReply().offer(b"id", result)
    assert "speech" not in result
    monkeypatch.setenv("REFLEXIO_WATCH_VOICE", "elevenlabs")
    speech = remote_speech.SpokenReply()
    calls = []

    def fail(engine, text):
        calls.append(engine)
        raise TimeoutError

    monkeypatch.setattr(remote_speech, "render", fail)
    for _ in range(2):
        speech.offer(b"id", result)
        assert speech.fetch(b"id", 0) == b""
    assert calls == ["elevenlabs"]
    monkeypatch.setattr(remote_speech, "render", lambda *_: bytes(384001))
    speech.offer(b"next", result)
    assert not speech.fetch(b"next", 0)
    speech.expires = 0
    assert not speech.fetch(b"next", 0)


@pytest.mark.unit
def test_watch_compresses_wav_and_preserves_mp3(monkeypatch):
    from pathlib import Path

    from reflexio_agent.interfaces import remote_speech, speech

    monkeypatch.setattr(speech, "synthesize", lambda *_: (b"mp3", "audio/mpeg"))
    assert remote_speech.render("elevenlabs", "hello") == b"mp3"
    monkeypatch.setattr(speech, "synthesize", lambda *_: (b"pcm", "audio/wav"))
    monkeypatch.setattr(Path, "is_file", lambda _: True)
    paths = []

    def convert(args, **kwargs):
        source, output = args[-2:]
        assert source.read_bytes() == b"pcm"
        output.write_bytes(b"aac")
        paths.append(output)

    monkeypatch.setattr(remote_speech.subprocess, "run", convert)
    assert remote_speech.render("local", "hello") == b"aac"
    assert not paths[0].exists()


@pytest.mark.unit
def test_voice_poll_releases_listener_and_does_not_resubmit(monkeypatch):
    from concurrent.futures import Future

    from reflexio_agent.interfaces import remote_speech

    monkeypatch.setenv("REFLEXIO_WATCH_VOICE", "local")
    jobs = []

    def submit(*args):
        job = Future()
        jobs.append(job)
        return job

    monkeypatch.setattr(remote_speech._renderers, "submit", submit)
    monkeypatch.setattr(remote_speech, "wait", lambda *a, **kw: SimpleNamespace(done=set()))
    speech = remote_speech.SpokenReply()
    speech.offer(b"a", {"reply": "first"})
    assert speech.fetch(b"a", 0) == speech.fetch(b"a", 0) == b"WAIT"
    assert len(jobs) == 1
    speech.offer(b"b", {"reply": "second"})
    assert jobs[0].cancelled()
    assert speech.fetch(b"b", 0) == b"WAIT"
    speech.deadline = 0
    assert speech.fetch(b"b", 0) == b""
    assert jobs[1].cancelled()


@pytest.mark.unit
def test_speech_job_checks_deadline_without_polling(monkeypatch):
    from reflexio_agent.interfaces import remote_speech

    timeline = iter([12, 8, 11])
    monkeypatch.setattr(remote_speech, "time", SimpleNamespace(monotonic=lambda: next(timeline)))
    calls = []
    monkeypatch.setattr(remote_speech, "render", lambda *args: calls.append(args) or b"late")
    assert not remote_speech._render_before(10, "elevenlabs", "queued")
    assert not remote_speech._render_before(10, "elevenlabs", "slow")
    assert calls == [("elevenlabs", "slow")]
