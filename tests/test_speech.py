import hashlib
import io
import tarfile
import wave
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from reflexio_agent.interfaces import speech

pytestmark = pytest.mark.unit


def test_download_verification_and_cached_install(tmp_path, monkeypatch):
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:bz2") as bundle:
        entry = tarfile.TarInfo(f"{speech.MODEL}/tokens.txt")
        entry.size = 3
        bundle.addfile(entry, io.BytesIO(b"abc"))
    data = archive.getvalue()
    response = Mock()
    response.iter_bytes.side_effect = lambda: iter([data])
    stream = Mock(return_value=nullcontext(response))
    monkeypatch.setattr(httpx, "stream", stream)
    with pytest.raises(ValueError, match="verification"):
        speech.model_files(tmp_path)
    assert not (tmp_path / speech.MODEL).exists()
    monkeypatch.setattr(speech, "ARCHIVE_SHA256", hashlib.sha256(data).hexdigest())
    folder = speech.model_files(tmp_path)
    assert (folder / "tokens.txt").read_bytes() == b"abc"
    assert speech.model_files(tmp_path) == folder and stream.call_count == 2


def test_preparation_only_loads_an_installed_idle_voice(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    load = Mock()
    monkeypatch.setattr(speech, "_load_voice", load)
    monkeypatch.setattr(speech, "model_files", Mock(side_effect=AssertionError("download")))
    speech.prepare_local()
    load.assert_not_called()
    folder = speech.internal(speech.home(), "voices") / speech.MODEL
    folder.mkdir(parents=True)
    with speech._lock:
        speech.prepare_local()
    load.assert_not_called()
    speech.prepare_local()
    load.assert_called_once_with(folder)


def test_first_reply_joins_voice_warmup(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from functools import cache
    from threading import Event

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = speech.internal(speech.home(), "voices") / speech.MODEL
    folder.mkdir(parents=True)
    warming, playback = Event(), Event()
    voice = Mock()
    voice.generate.return_value = SimpleNamespace(sample_rate=24000, samples=[0.1])
    local_voice = speech.local_voice

    @cache
    def load(path):
        assert path == folder
        warming.set()
        assert playback.wait(5)
        return voice, {"hello"}

    def join(root):
        playback.set()
        return local_voice(root)

    monkeypatch.setattr(speech, "_load_voice", load)
    monkeypatch.setattr(speech, "local_voice", join)
    with ThreadPoolExecutor(max_workers=1) as worker:
        prepared = worker.submit(speech.prepare_local)
        assert warming.wait(5)
        assert speech.synthesize("local", "Hello")[1] == "audio/wav"
        prepared.result()
    assert load.cache_info().misses == 1


def test_local_and_cloud_speech(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    voice = Mock()
    voice.generate.return_value = SimpleNamespace(sample_rate=24000, samples=[0.1, -0.1])
    monkeypatch.setattr(
        speech,
        "local_voice",
        lambda _: (
            voice,
            set(
                (
                    "hello answer code total count from to and one two three four five six "
                    "seven eight nine ten fourteen "
                    "hundred fifty thousand billion point zero minus plus"
                ).split()
            ),
        ),
    )
    assert speech._pronounce("twenty-one", {"twenty", "one"}, example=True) == "twenty one"
    with pytest.raises(ValueError, match="numbers"):
        speech.synthesize("local", "1/2", example=True)
    with pytest.raises(ValueError, match="spell this out"):
        speech.synthesize("local", "unknown", example=True)
    clip, mime = speech.synthesize("local", "hello", example=True)
    with wave.open(io.BytesIO(clip)) as audio:
        assert mime == "audio/wav" and audio.getnframes() == 2 and audio.getframerate() == 24000
    speech.synthesize("local", "Answer 114. Code 007. Total 1,250.65. Count 2000000000.")
    voice.generate.assert_called_with(
        "Answer one hundred fourteen. Code zero zero seven. "
        "Total one thousand two hundred fifty point six five. Count two billion.",
        sid=2,
        speed=0.96,
    )
    speech.synthesize("local", "From -3.5 to +.25 and −0.02.")
    voice.generate.assert_called_with(
        "From minus three point five to plus zero point two five and minus zero point zero two.",
        sid=2,
        speed=0.96,
    )
    speech.synthesize("local", "你有三份笔记。下午三点见。")
    voice.generate.assert_called_with("你有三份笔记。下午三点见。", sid=47, speed=0.96)
    voice.generate.return_value.samples = []
    with pytest.raises(ValueError, match="could not read"):
        speech.synthesize("local", "hello")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    with pytest.raises(ValueError, match="API_KEY"):
        speech.synthesize("elevenlabs", "hello")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-only")
    post = Mock(side_effect=[httpx.Response(401), httpx.Response(200, content=b"audio")])
    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(ValueError, match="401"):
        speech.synthesize("elevenlabs", "hello")
    assert speech.synthesize("elevenlabs", "hello") == (b"audio", "audio/mpeg")
    assert post.call_args.kwargs["json"]["text"] == "hello"
    assert post.call_args.kwargs["headers"]["xi-api-key"] == "test-only"
    with speech._lock, pytest.raises(BlockingIOError):
        speech.synthesize("local", "hello")
    for engine, text in [("unknown", "hello"), ("local", ""), ("local", "x" * 601)]:
        with pytest.raises(ValueError):
            speech.synthesize(engine, text)


def test_pronunciation_keeps_unknown_names_and_times():
    words = {"git", "hub", "at", "maya", "with", "is", "ready", "cafe", "in"}
    assert speech._pronounce("PDF is ready in GitHub with Maya", words) == (
        "P D F is ready in Git Hub with Maya"
    )
    assert speech._pronounce("café Reflexio", words) == "cafe reflex E O"
    assert speech._pronounce("Søren Æsir Straße", words) == "S o r e n A e s i r S t r a s s e"
    assert (
        speech._spoken_numbers("3:15 PM, 9:05 and 2:00")
        == "three fifteen PM, nine oh five and two o'clock"
    )
