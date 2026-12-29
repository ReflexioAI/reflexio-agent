"""Local dictation for 16 kHz mono signed PCM16 recordings."""

import json
import platform
import re
import sys
from concurrent.futures import Future, wait
from functools import lru_cache
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Lock, Thread, local
from typing import Any

import numpy as np
import webrtcvad
from huggingface_hub import hf_hub_download, snapshot_download
from pywhispercpp.model import Model

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal

_lock = Lock()
_edit = Lock()
MAX_BYTES = 120 * 16000 * 2
WHISPER = {"base": "base-q5_1", "small": "small-q5_1", "turbo": "large-v3-turbo-q5_0"}
QWEN = {
    "0.6": "313d850181767edf09f00a9c289becca70e58cd0",
    "1.7": "78a389c776a5483b2d0d4ea5494e11012e0d6159",
}
DEFAULT = {"language": "auto", "model": "base", "cleanup": "clean", "words": []}


def _default_model():
    if (
        platform.system() == "Darwin"
        and platform.machine() == "arm64"
        and int(platform.mac_ver()[0].split(".")[0] or 0) >= 14
        and find_spec("mlx_audio")
    ):
        return "1.7"
    return "base"


def preferences():
    try:
        return json.loads(internal(home(), "dictation.json").read_text())
    except FileNotFoundError:
        return {**DEFAULT, "model": _default_model(), "words": []}


def configure(changes, *, previous=None):
    with _edit:
        state = preferences()
        if previous is not None and state["model"] != previous:
            raise ValueError("The speech model changed. Check it again.")
        if changes.keys() == {"learn"}:
            changes = {"words": [*state["words"], changes["learn"]]}
        state.update(changes)
        words = state["words"]
        if (
            state.keys() != DEFAULT.keys()
            or state["language"] not in ("auto", "en", "zh")
            or state["model"] not in (*WHISPER, *QWEN)
            or state["cleanup"] not in ("clean", "verbatim")
            or not isinstance(words, list)
            or len(words) > 64
            or not all(
                isinstance(w, str) and w.isprintable() and 0 < len(w.strip()) <= 48 for w in words
            )
        ):
            raise ValueError("Use up to 64 terms, each up to 48 characters.")
        if state["model"] in QWEN and not find_spec("mlx_audio"):
            raise ValueError("Install mlx-audio on the Mac host or choose Whisper.")
        state["words"] = list(dict.fromkeys(w.strip() for w in words))
        path = internal(home(), "dictation.json")
        with NamedTemporaryFile(dir=path.parent, delete=False) as f:
            f.write(json.dumps(state).encode())

        Path(f.name).replace(path)
        return state


def download_model(name, *, cached=False):
    if name in QWEN:
        return snapshot_download(
            f"mlx-community/Qwen3-ASR-{name}B-4bit",
            revision=QWEN[name],
            local_files_only=cached,
            token=False,
            allow_patterns=["*.json", "*.safetensors", "*.txt", "*.jinja"],
        )
    return hf_hub_download(
        "ggerganov/whisper.cpp",
        f"ggml-{WHISPER[name]}.bin",
        revision="5359861c739e955e79d9a303bcbc70fb988958b1",
        token=False,
        local_files_only=cached,
    )


_preparing = local()


@lru_cache(maxsize=2)
def _model(live=False, name="base") -> Any:
    path = download_model(name, cached=getattr(_preparing, "cached", False))
    if name in QWEN:
        return import_module("mlx_audio.stt").load(path)
    # Metal initialization can stall window capture during live speech.
    return Model(
        path,
        n_threads=4,
        print_progress=False,
        print_timestamps=False,
        context_params={"use_gpu": False} if live else None,
    )


def load_for_setup(name, check):
    from reflexio_agent.tools.shell import command

    # Isolate the hub client and its transfer workers in a cancellable process group.
    script = (
        "import sys; from reflexio_agent.interfaces.dictation import download_model; "
        "download_model(sys.argv[1])"
    )
    check()
    if command(
        [sys.executable, "-I", "-B", "-c", script, name], timeout=1800, check=check, tail=True
    )["returncode"]:
        raise ValueError(
            "Could not download the speech model. Check your connection and free space."
        )
    check("Loading the speech model")
    # Native initialization cannot be killed in-process. It can warm the local
    # cache, but has no authority to select a model or start another transfer.
    done = Future()
    stopped = Event()

    def warm():
        try:
            with _lock:
                if not stopped.is_set():
                    _preparing.cached = True
                    _model(False, name)
            done.set_result(None)
        except Exception as exc:
            done.set_exception(exc)

    Thread(target=warm, daemon=True).start()
    try:
        while not wait([done], timeout=0.2).done:
            check()
        done.result()
    finally:
        stopped.set()


def prepare(*, live=False):
    if _lock.acquire(blocking=False):
        try:
            name = preferences()["model"]
            _model(live and name in WHISPER, name)
        finally:
            _lock.release()


def speech(pcm, audio):
    if np.max(np.abs(audio)) < 0.001:
        return False
    # WebRTC may extend a single click over several frames. Require sustained
    # energy as well as speech classification.
    frame = 320
    if audio.size < 3 * frame:
        return False
    vad = webrtcvad.Vad(1)
    voiced = 0
    for start in range(0, audio.size - frame + 1, frame):
        if (
            vad.is_speech(pcm[start * 2 : (start + frame) * 2], 16000)
            and np.mean(audio[start : start + frame] ** 2) > 1e-7
        ):
            voiced += 1
            if voiced == 3:
                return True
    return False


def _spellings(text: str, words) -> str:
    """Restore known names without fuzzy replacements or changing the action."""
    forms = {}
    for term in words:
        if not re.fullmatch(r"[^\W\d_]+(?:[ '’-][^\W\d_]+){0,7}", term) or term.islower():
            continue
        # Split only at known boundaries. "Open AI" can match "OpenAI" but
        # "a part" must not become "apart". Leave competing spellings alone.
        parts = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", term).split()
        variants = [term, " ".join(parts), term.replace("’", "'"), term.replace("'", "’")]
        if term.isupper() and 2 <= len(term) <= 6:
            variants.append(" ".join(term))
        for variant in variants:
            key = variant.casefold()
            if forms.setdefault(key, term) != term:
                forms[key] = None
    if not forms:
        return text
    names = "|".join(re.escape(name) for name in sorted(forms, key=len, reverse=True))
    return re.sub(
        rf"(?<![\w@/.-])(?:{names})(?![\w@/-]|\.\w)",
        lambda m: forms.get(m[0].casefold()) or m[0],
        text,
        flags=re.I,
    )


def clean(text, words=()):
    # Only discard standalone leading hesitation and repeated function words.
    # Never guess which date, amount or action the speaker meant.
    value = re.sub(r"^(?:u[mh]+[, ]+)+", "", text, flags=re.I)
    value = re.sub(r"^(I|we|please|can you)[, ]+\1\b", r"\1", value, flags=re.I)
    # Strip only an exact restart. Never delete either side of a correction.
    return _spellings(value if value and value[0].isalpha() else text, words)


def transcribe(pcm, *, live=False, preview=False, hints=()):
    if not pcm or len(pcm) % 2 or len(pcm) > MAX_BYTES:
        raise ValueError("Invalid audio recording.")
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    audio /= 32768
    if not speech(pcm, audio):
        return ""
    # Endpoint detection and manual stop add variable amounts of dead air.
    # Keep soft onsets, final consonants and all pauses inside the utterance.
    audible = np.abs(audio) >= 0.001
    start = max(0, int(np.argmax(audible)) - 160 * 16)
    tail = max(0, int(np.argmax(audible[::-1])) - 200 * 16)
    audio = audio[start : len(audio) - tail]
    # First-use downloads can take minutes. Only speculative previews may be dropped.
    if not _lock.acquire(blocking=not preview):
        raise BlockingIOError("Another recording is being transcribed. Try again shortly.")
    try:
        options = preferences()
        name = options["model"]
        model = _model(live and name in WHISPER, name)
        words = list(dict.fromkeys([*options["words"], *hints]))[:64]
        language = options["language"]
        if name in QWEN:
            # Bias the decoder toward the spoken stop command, without rewriting
            # similar phrases in the transcript or changing ordinary dictation.
            hotwords = words
            if live and not preview and language != "zh":
                commands = ("End voice", "Stop voice", "Exit Companion")
                hotwords = list(dict.fromkeys([*words, *commands]))
            text = model.generate(
                audio, language=None if language == "auto" else language, hotwords=hotwords or None
            ).text.strip()
        else:
            prompt = ", ".join(words)[:420]
            segments = model.transcribe(audio, language=language, initial_prompt=prompt)
            text = " ".join(s.text.strip() for s in segments).strip()
        return clean(text, words) if options["cleanup"] == "clean" and not preview else text
    finally:
        _lock.release()
