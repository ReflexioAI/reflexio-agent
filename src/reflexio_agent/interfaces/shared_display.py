"""Display side of one authenticated Apple Screen Sharing connection (RFC 6143).

Only the host constructs protocol messages. The phone receives the usual image
and submits the usual bounded gestures. No clipboard, file or socket interface.
"""

import importlib
import os
import select
import socket
import struct
import subprocess
import sys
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


def _screens():
    """Apple uses display origins in points but backing sizes in pixels."""
    if sys.platform != "darwin":
        return []
    q = importlib.import_module("Quartz")
    error, displays, count = q.CGGetActiveDisplayList(32, None, None)
    if error or count < 2:
        return []
    screens = []
    for display in displays:
        origin = q.CGDisplayBounds(display).origin
        mode = q.CGDisplayCopyDisplayMode(display)
        if not mode:
            return []
        screens.append(
            (
                int(origin.x),
                int(origin.y),
                q.CGDisplayModeGetPixelWidth(mode),
                q.CGDisplayModeGetPixelHeight(mode),
            )
        )
    return screens


def _layout(width, height):
    # Only exclude gaps if the entire local arrangement matches ServerInit.
    # Otherwise the shared session may have its own virtual display.
    screens = _screens()
    if screens and all(w > 0 and h > 0 for _, _, w, h in screens):
        left = min(x for x, _, _, _ in screens)
        top = min(y for _, y, _, _ in screens)
        if (
            max(x + w for x, _, w, _ in screens) - left == width
            and max(y + h for _, y, _, h in screens) - top == height
        ):
            return [(x - left, y - top, w, h) for x, y, w, h in screens]
    return [(0, 0, width, height)]


def _hold_display():
    # Screen Sharing wakes the display on sign-in but stops sending updates
    # if it goes idle again. Never synthesize activity or change lock settings.
    if sys.platform == "darwin":
        return subprocess.Popen(
            ["/usr/bin/caffeinate", "-d", "-t", "300", "-w", str(os.getpid())],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _input(command, width, height, layout):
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
        if not any(a <= position[0] < a + w and b <= position[1] < b + h for a, b, w, h in layout):
            raise ValueError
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
        self._refresh = threading.Event()
        self._viewing = threading.Event()
        self._viewing.set()
        self._frame: tuple[float, bytes] | None = None
        self.partial = False
        self.width = self.height = 0
        self._thread = threading.Thread(target=self._run, daemon=True, name="shared-display")
        self._thread.start()

    def set_paused(self, paused):
        if paused:
            self._viewing.clear()
            self._refresh.set()
        else:
            self._viewing.set()

    def close(self):
        self._closed.set()
        self._viewing.set()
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
            # A full refresh can stall between fragments as the Mac wakes.
            # Allow the picture freshness window without extending input writes.
            remaining = self._started + 3 - time.monotonic()
            if remaining <= 0 or not select.select([self.socket], [], [], remaining)[0]:
                raise TimeoutError
            count = self.socket.recv_into(view)
            if not count:
                raise ConnectionError
            view = view[count:]
        return data

    def _run(self):
        assertion = None
        try:
            # The owner enforces the first-picture deadline while Apple wakes up.
            select.select([self.socket], [], [])
            self._started = time.monotonic()
            self.width, self.height, name = struct.unpack(">HH16xI", self._read(24))
            size = self.width * self.height
            if not 0 < size <= 16_777_216 or name > 65536:
                raise ConnectionError
            self._read(name)
            assertion = _hold_display()
            self._send(_FORMAT + _ENCODINGS)
            canvas = bytearray(size * 4)
            # Apple may split the initial image across several updates. Count
            # coverage, not rectangle area: parts can overlap or arrive twice.
            self.layout = _layout(self.width, self.height)

            def missing_pixels():
                covered = bytearray(b"\x01") * size
                for x, y, w, h in self.layout:
                    for row in range(y, y + h):
                        first = row * self.width + x
                        covered[first : first + w] = bytes(w)
                return covered

            covered = missing_pixels()
            full = struct.pack(">BBHHHH", 3, 0, 0, 0, self.width, self.height)
            incremental = struct.pack(">BBHHHH", 3, 1, 0, 0, self.width, self.height)
            self._send(full)
            while not self._closed.is_set():
                if self._refresh.is_set():
                    self._refresh.clear()
                    self._frame = None
                    self.partial = False
                    if assertion is not None:
                        assertion.terminate()
                        assertion.wait()
                        assertion = None
                    self._viewing.wait()
                    if self._closed.is_set():
                        break
                    # Discard any reply buffered during suspension. Even a full
                    # buffered update predates the viewer's return.
                    while select.select([self.socket], [], [], 0)[0]:
                        self._update(canvas, None)
                    assertion = _hold_display()
                    covered = missing_pixels()
                    self._send(full)
                # Incremental reads can be silent indefinitely. Ask for a fresh
                # full picture on an idle display before old input targets expire.
                if not covered and (frame := self._frame) is not None:
                    wait = max(0, frame[0] + 1.25 - time.monotonic())
                    del frame
                    if not select.select([self.socket], [], [], wait)[0]:
                        if self._refresh.is_set():
                            continue
                        # Apple can split even an idle full refresh across replies.
                        covered = missing_pixels()
                        self._send(full)
                changed = self._update(canvas, covered)
                if self._refresh.is_set():
                    continue
                if covered:
                    missing = covered.find(b"\0")
                    if missing >= 0:
                        if not select.select([self.socket], [], [], 0.35)[0]:
                            row = missing // self.width
                            self._send(
                                struct.pack(">BBHHHH", 3, 0, 0, row, self.width, self.height - row)
                            )
                        continue
                    covered.clear()
                    self.partial = False
                if changed:
                    pixels = bytes(canvas)
                    if time.monotonic() - self._started >= 3:
                        raise TimeoutError
                    if not self._refresh.is_set():
                        self._frame = (self._started, pixels)
                    del pixels
                if not select.select([self.socket], [], [], 0.08)[0] and self._viewing.is_set():
                    self._send(incremental)
        except (OSError, ValueError):
            pass
        finally:
            self.close()
            if assertion is not None:
                assertion.terminate()
                assertion.wait()

    def _update(self, canvas, covered):
        while True:
            if covered is None and not select.select([self.socket], [], [], 0)[0]:
                return False
            # Bell and clipboard messages before the first pixels have their
            # own budgets. A split picture keeps its original deadline.
            if not self.partial:
                # The owner bounds the wait for a new picture. Start the
                # assembly deadline on the first byte, including idle redraws.
                if covered is not None:
                    while not select.select([self.socket], [], [], 0.25)[0]:
                        if self._refresh.is_set():
                            return False
                self._started = time.monotonic()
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
            if covered:
                # A valid rectangle can stall before the rest of this update arrives.
                self.partial = True
            pixels = self._read(w * h * 4)
            start = (y * self.width + x) * 4
            if covered:
                mark = b"\x01" * w
                for row in range(y, y + h):
                    first = row * self.width + x
                    covered[first : first + w] = mark
            if w == self.width:
                canvas[start : start + len(pixels)] = pixels
            else:
                for row in range(h):
                    offset = start + row * self.width * 4
                    canvas[offset : offset + w * 4] = pixels[row * w * 4 : (row + 1) * w * 4]
        return count > 0

    def snapshot(self):
        frame = self._frame
        if self._closed.is_set():
            raise ConnectionError
        # A replacement may still be assembling when the old picture expires.
        if frame is not None and time.monotonic() - frame[0] > 3:
            return None
        return frame

    def perform(self, command):
        if self.snapshot() is None:
            raise InterruptedError
        self._send(_input(command, self.width, self.height, self.layout))
