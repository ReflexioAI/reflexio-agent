"""Transcribe short, mono 16 kHz PCM recordings on this machine."""

from functools import cache
from threading import Lock

import numpy as np
from huggingface_hub import hf_hub_download
from pywhispercpp.model import Model

_lock = Lock()
MAX_BYTES = 120 * 16000 * 2


@cache
def _model():
    path = hf_hub_download(
        "ggerganov/whisper.cpp",
        "ggml-base-q5_1.bin",
        revision="5359861c739e955e79d9a303bcbc70fb988958b1",
        token=False,
    )
    return Model(path, n_threads=4, print_progress=False, print_timestamps=False)


def transcribe(pcm):
    if not pcm or len(pcm) % 2 or len(pcm) > MAX_BYTES:
        raise ValueError("Invalid audio recording.")
    if not _lock.acquire(blocking=False):
        raise BlockingIOError("Another recording is being transcribed. Try again shortly.")
    try:
        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        audio /= 32768
        if np.max(np.abs(audio)) < 0.001:
            return ""
        return " ".join(s.text.strip() for s in _model().transcribe(audio)).strip()
    finally:
        _lock.release()
