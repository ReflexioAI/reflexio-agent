"""Display side of one authenticated Apple Screen Sharing connection (RFC 6143).

Only the host constructs protocol messages. The phone receives the usual image
and submits the usual bounded gestures. No clipboard, file or socket interface.
"""

import select
import socket
import struct
import threading
import time

from reflexio_agent.tools import visual

# Raw pixels stay on loopback. Use little-endian BGRX, no optional encodings
# except DesktopSize, which invalidates the coordinate system and ends control.
_FORMAT = struct.pack(">B3x4B3H3B3x", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)
_ENCODINGS = struct.pack(">BxHii", 2, 2, 0, -223)
_KEYS = {
    "return": 0xFF0D,
    "tab": 0xFF09,
    "backspace": 0xFF08,
    "escape": 0xFF1B,
    "left": 0xFF51,
    "up": 0xFF52,
    "right": 0xFF53,
    "down": 0xFF54,
}


def _input(command, width, height):
    kind = command["kind"]
    if kind in ("tap", "double", "scroll"):
        x, y = command["x"], command["y"]
        if not (0 <= x < 1 and 0 <= y < 1):
            raise ValueError
        mask, count = 1, 2 if kind == "double" else 1
        if kind == "scroll":
            delta = command["delta"]
            if type(delta) is not int or not 0 < abs(delta) <= 600:
                raise ValueError
            mask, count = (8 if delta > 0 else 16), (abs(delta) + 59) // 60
        position = int(x * width), int(y * height)
        # Move before pressing. Release every button in the same write.
        move = struct.pack(">BBHH", 5, 0, *position)
        return move + (struct.pack(">BBHH", 5, mask, *position) + move) * count
    if kind == "text":
        text = command["text"]
        if not isinstance(text, str) or len(text) > 10:
            raise ValueError
        visual.keyboard({"op": "type", "text": text})
        keys = [ord(c) if ord(c) <= 255 else 0x01000000 | ord(c) for c in text]
    else:
        if kind not in _KEYS:
            raise ValueError
        keys = [_KEYS[kind]]
    return b"".join(struct.pack(">BB2xI", 4, down, key) for key in keys for down in (1, 0))


class SharedDisplay:
    """One reader and one latest picture. Never wait for pixels under the lease lock."""

    def __init__(self, channel):
        self.socket = channel
        self._writer = threading.Lock()
        self._closed = threading.Event()
        self._frame: tuple[float, bytes] | None = None
        self.width = self.height = 0
        self._thread = threading.Thread(target=self._run, daemon=True, name="shared-display")
        self._thread.start()

    def close(self):
        self._closed.set()
        # Interrupt even an idle incremental request.
        try:
            self.socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.socket.close()
        self._frame = None

    def _send(self, packet):
        with self._writer:
            if self._closed.is_set():
                raise ConnectionError
            self.socket.sendall(packet)

    def _read(self, size):
        data = bytearray(size)
        view = memoryview(data)
        while view:
            count = self.socket.recv_into(view)
            if not count:
                raise ConnectionError
            view = view[count:]
        return data

    def _run(self):
        try:
            # The owner enforces the first-picture deadline while Apple wakes up.
            select.select([self.socket], [], [])
            self.width, self.height, name = struct.unpack(">HH16xI", self._read(24))
            size = self.width * self.height
            if not 0 < size <= 16_777_216 or name > 65536:
                raise ConnectionError
            self._read(name)
            self._send(_FORMAT + _ENCODINGS)
            canvas = bytearray(size * 4)
            full = struct.pack(">BBHHHH", 3, 0, 0, 0, self.width, self.height)
            incremental = struct.pack(">BBHHHH", 3, 1, 0, 0, self.width, self.height)
            self._send(full)
            while not self._closed.is_set():
                # Incremental reads can be silent indefinitely. Ask for a fresh
                # full picture on an idle display before old input targets expire.
                if self._frame is not None and not select.select([self.socket], [], [], 1.25)[0]:
                    self._send(full)
                self._update(canvas)
                if self._closed.wait(0.08):
                    return
                self._send(incremental if self._frame is not None else full)
        except (OSError, ValueError):
            pass
        finally:
            self.close()

    def _update(self, canvas):
        while True:
            if self._frame is None:
                select.select([self.socket], [], [])
            kind = self._read(1)[0]
            if kind == 0:
                break
            if kind == 3:  # Consume and discard ServerCutText. Never send ClientCutText.
                (length,) = struct.unpack(">3xI", self._read(7))
                if length > 1_048_576:
                    raise ConnectionError
                self._read(length)
            elif kind != 2:  # Bell
                raise ConnectionError
        (count,) = struct.unpack(">xH", self._read(3))
        if count > 8192:
            raise ConnectionError
        area = 0
        for _ in range(count):
            x, y, w, h, encoding = struct.unpack(">HHHHi", self._read(12))
            area += w * h
            if (
                encoding
                or not w
                or not h
                or x + w > self.width
                or y + h > self.height
                or area > self.width * self.height * 2
            ):
                raise ConnectionError
            pixels = self._read(w * h * 4)
            start = (y * self.width + x) * 4
            if w == self.width:
                canvas[start : start + len(pixels)] = pixels
            else:
                for row in range(h):
                    offset = start + row * self.width * 4
                    canvas[offset : offset + w * 4] = pixels[row * w * 4 : (row + 1) * w * 4]
        if count:
            if self._frame is None and area < self.width * self.height:
                raise ConnectionError
            self._frame = (time.monotonic(), bytes(canvas))

    def snapshot(self):
        frame = self._frame
        if self._closed.is_set() or (frame is not None and time.monotonic() - frame[0] > 3):
            raise ConnectionError
        return frame[1] if frame else None

    def perform(self, command):
        if self.snapshot() is None:
            raise InterruptedError
        self._send(_input(command, self.width, self.height))
