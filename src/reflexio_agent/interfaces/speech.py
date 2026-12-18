"""Generate short read-aloud clips on the agent host."""

import hashlib
import io
import os
import re
import tarfile
import wave
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import httpx
import numpy as np
from filelock import FileLock

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal

MODEL = "kokoro-int8-multi-lang-v1_0"
ARCHIVE_SHA256 = "72c347230107ef8a31098ec4d468a605244beef5f1ed00db97efa13518800653"
_lock = Lock()


def model_files(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    folder = root / MODEL
    with FileLock(root / "download.lock"):
        if not folder.exists():
            with TemporaryDirectory(dir=root) as tmp:
                archive = Path(tmp) / "model.tar.bz2"
                url = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{MODEL}.tar.bz2"
                digest = hashlib.sha256()
                with (
                    httpx.stream("GET", url, follow_redirects=True, timeout=60) as response,
                    archive.open("wb") as out,
                ):
                    response.raise_for_status()
                    for chunk in response.iter_bytes():
                        digest.update(chunk)
                        out.write(chunk)
                if digest.hexdigest() != ARCHIVE_SHA256:
                    raise ValueError("Voice download failed verification. Retry Read aloud.")
                with tarfile.open(archive) as bundle:
                    bundle.extractall(tmp, filter="data")
                (Path(tmp) / MODEL).rename(folder)
    return folder


@cache
def local_voice(root: Path):
    import sherpa_onnx as sherpa

    folder = model_files(root)
    model = sherpa.OfflineTtsKokoroModelConfig(
        model=str(folder / "model.int8.onnx"),
        voices=str(folder / "voices.bin"),
        tokens=str(folder / "tokens.txt"),
        data_dir=str(folder / "espeak-ng-data"),
        lexicon=",".join(str(folder / f"lexicon-{lang}.txt") for lang in ("us-en", "zh")),
    )
    return sherpa.OfflineTts(
        sherpa.OfflineTtsConfig(model=sherpa.OfflineTtsModelConfig(kokoro=model, num_threads=2))
    )


def _spoken_numbers(text: str) -> str:
    # The bundled Kokoro lexicon silently drops tokens like "114".
    small = (
        "zero one two three four five six seven eight nine ten eleven twelve "
        "thirteen fourteen fifteen sixteen seventeen eighteen nineteen"
    ).split()
    tens = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()

    def cardinal(n: int) -> str:
        if n < 20:
            return small[n]
        if n < 100:
            return tens[n // 10] + (" " + small[n % 10] if n % 10 else "")
        scale, name = 100, "hundred"
        for power, unit in ((1000, "thousand"), (10**6, "million"), (10**9, "billion")):
            if n < power:
                break
            scale, name = power, unit
        head, tail = divmod(n, scale)
        return cardinal(head) + " " + name + (" " + cardinal(tail) if tail else "")

    def expand(match: re.Match[str]) -> str:
        sign = match["sign"]
        value = match["number"].replace(",", "")
        whole, _, fraction = value.partition(".")
        whole = whole or "0"
        if len(whole) > 12 or whole.startswith("0"):
            words = " ".join(small[int(d)] for d in whole)
        else:
            words = cardinal(int(whole))
        if fraction:
            words += " point " + " ".join(small[int(d)] for d in fraction)
        return ("minus " if sign in ("-", "−") else "plus " if sign else "") + words

    return re.sub(
        r"(?P<sign>(?<!\w)[+−-])?(?P<number>[0-9]+(?:,[0-9]{3}\b)*(?:\.[0-9]+)?|\.[0-9]+)",
        expand,
        text,
    )


def synthesize(engine, text):
    if not isinstance(text, str) or not text.strip() or len(text) > 600:
        raise ValueError("Choose a passage of up to 600 characters.")
    if engine not in ("local", "elevenlabs"):
        raise ValueError("Unknown speech engine.")
    if not _lock.acquire(blocking=False):
        raise BlockingIOError("Speech is busy. Try again shortly.")
    try:
        if engine == "elevenlabs":
            key = os.getenv("ELEVENLABS_API_KEY")
            if not key:
                raise ValueError("Set ELEVENLABS_API_KEY on the agent host to use this voice.")
            voice = os.getenv("ELEVENLABS_VOICE_ID") or "JBFqnCBsd6RMkjVDRZzb"
            response = httpx.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
                headers={"xi-api-key": key},
                json={"text": text, "model_id": "eleven_multilingual_v2"},
                timeout=60,
            )
            if not response.is_success:
                raise ValueError(f"ElevenLabs returned HTTP {response.status_code}.")
            return response.content, "audio/mpeg"

        audio = local_voice(internal(home(), "voices")).generate(_spoken_numbers(text), sid=3)
        if not len(audio.samples):
            raise ValueError("The local voice could not read this passage.")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setparams((1, 2, audio.sample_rate, 0, "NONE", ""))
            wav.writeframes((np.clip(audio.samples, -1, 1) * 32767).astype("<i2").tobytes())
        return buf.getvalue(), "audio/wav"
    finally:
        _lock.release()
