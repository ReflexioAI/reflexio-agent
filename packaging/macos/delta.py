"""Generate one optional patch per prior signed ZIP. No unpacking or recompression."""

import hashlib
import mmap
import plistlib
import re
import struct
from pathlib import Path
from zipfile import ZipFile

# A two-byte marker occurs about once per 16 KiB of compressed data. After an
# insertion, boundaries line up again at the next marker. Cap pathological gaps.
MARKER = re.compile(rb"\x00[\x00-\x03]")
LITERAL = 0xFFFFFFFF


def blocks(data):
    start = 0
    while start < len(data):
        limit = min(start + 65536, len(data))
        match = MARKER.search(data, start + 4096, limit)
        end = match.end() if match else limit
        yield start, end, hashlib.sha256(data[start:end]).digest()
        start = end


def generate(previous: Path, archive: Path):
    with ZipFile(previous) as old:
        info = plistlib.loads(old.read("Reflexio Agent.app/Contents/Info.plist"))
        version = info["CFBundleShortVersionString"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Expected a stable base version")
    patch = archive.with_suffix(f".from-{version}.rxd")
    with (
        previous.open("rb") as source,
        mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as old_data,
    ):
        if len(old_data) >= LITERAL:
            raise ValueError("Base archive too large")
        offsets = {digest: start for start, _, digest in blocks(old_data)}
    with (
        archive.open("rb") as target,
        mmap.mmap(target.fileno(), 0, access=mmap.ACCESS_READ) as data,
        patch.open("wb") as output,
    ):
        output.write(b"RXD1")
        # Coalesce adjacent copies and literals to minimize filesystem operations.
        pending = None

        def emit(start, end, offset):
            output.write(struct.pack(">II", offset, end - start))
            if offset == LITERAL:
                output.write(data[start:end])

        for start, end, digest in blocks(data):
            offset = offsets.get(digest, LITERAL)
            if pending:
                first, last, base = pending
                expected = LITERAL if base == LITERAL else base + last - first
                if expected == offset and end - first <= 1024 * 1024:
                    pending = first, end, base
                    continue
                emit(*pending)
            pending = start, end, offset
        if pending:
            emit(*pending)
    if patch.stat().st_size >= archive.stat().st_size:
        patch.unlink()
        return None
    return patch
