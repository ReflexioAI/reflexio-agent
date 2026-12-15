"""On-demand read-aloud for the last recorded turn on one encrypted link."""

import hashlib
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

# Leave room for the content digest, count, nonce and authentication tag.
PART = 64_000
MAX_PARTS = 6
# Leave room in the Watch deadline for relay transport and decoding.
_renderers = ThreadPoolExecutor(max_workers=1, thread_name_prefix="watch-speech")


def render(engine: str, text: str) -> bytes:
    from reflexio_agent.interfaces.speech import synthesize

    data, mime = synthesize(engine, text)
    if mime != "audio/wav" or not Path("/usr/bin/afconvert").is_file():
        return data
    # Keep the original and compressed audio in a private temporary directory.
    with TemporaryDirectory() as folder:
        source = Path(folder) / "reply.wav"
        output = source.with_suffix(".m4a")
        source.write_bytes(data)
        subprocess.run(
            ["/usr/bin/afconvert", "-f", "m4af", "-d", "aac", "-b", "32000", source, output],
            check=True,
            timeout=8,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return output.read_bytes()


class SpokenReply:
    """One listener owns this cache. Only the host can choose a speech provider."""

    def __init__(self):
        self.engine = os.getenv("REFLEXIO_WATCH_VOICE", "local")
        self.turn = b""
        self.text = ""
        self.parts = None
        self.expires = 0

    def offer(self, turn: bytes, result: dict):
        if self.engine not in ("local", "elevenlabs") or not result.get("reply"):
            return
        if turn != self.turn:
            self.turn = turn
            self.text = result["reply"][:420]
            self.expires = time.monotonic() + 300
            self.parts = None
        result["speech"] = self.engine

    def fetch(self, turn: bytes, index: int) -> bytes:
        if turn != self.turn or time.monotonic() >= self.expires or index >= MAX_PARTS:
            return b""
        if self.parts is None:
            if index != 0:
                return b""
            # Remember failures too. Delivery retries must not repeat paid synthesis.
            self.parts = []
            job = _renderers.submit(render, self.engine, self.text)
            try:
                data = job.result(timeout=25)
            except Exception:
                job.cancel()
                return b""
            if 0 < len(data) <= MAX_PARTS * PART:
                count = (len(data) + PART - 1) // PART
                header = b"AUD1" + hashlib.sha256(data).digest() + bytes([count])
                self.parts = [header + data[i : i + PART] for i in range(0, len(data), PART)]
        return self.parts[index] if index < len(self.parts) else b""
