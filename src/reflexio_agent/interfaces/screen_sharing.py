"""A single authenticated connection to the local Apple Screen Sharing service.

The phone's isolated noVNC client owns the authentication exchange. Never
forward arbitrary RFB traffic or expose a socket address to the caller.
"""

import base64
import gzip
import select
import socket
import subprocess
import sys
import time
from pathlib import Path

from reflexio_agent.interfaces.shared_display import SharedDisplay
from reflexio_agent.tools import mac_control, visual

ASSETS = Path(__file__).parent / "assets" / "screen-sharing"
PROGRAM = (
    "/System/Library/CoreServices/RemoteManagement/"
    "screensharingd.bundle/Contents/MacOS/screensharingd"
)


def available():
    if sys.platform != "darwin":
        return False
    try:
        job = subprocess.run(
            ["/bin/launchctl", "print", "system/com.apple.screensharing"],
            capture_output=True,
            text=True,
            check=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    lines = {line.strip() for line in job.stdout.splitlines()}
    return f"program = {PROGRAM}" in lines and "service name = vnc-server" in lines


def viewer():
    script = gzip.decompress((ASSETS / "novnc.js.gz").read_bytes()).decode()
    return (
        (ASSETS / "signin.html")
        .read_text()
        .replace("/* noVNC */", script.replace("</script", r"<\/script"))
    )


class ServiceUnavailable(ConnectionError):
    """The local Screen Sharing job could not be verified."""


class SignIn:
    """Only RFB 3.8 with Apple account authentication (30). One attempt."""

    def __init__(self):
        # A cold screensharingd can spend ~10 seconds finding the console
        # helper. Share one budget across the offer, below the viewer's 20s.
        self.deadline = time.monotonic() + 14
        if not available():
            raise ServiceUnavailable
        self.socket = socket.create_connection(("127.0.0.1", 5900), timeout=4)
        self.submitted = False
        self.reply = b""
        self.accepted = False
        try:
            banner = self.read(12)
            if banner != b"RFB 003.889\n" or not available():
                raise ConnectionError
            self.socket.sendall(b"RFB 003.008\n")
            if 30 not in self.read(self.read(1)[0]):
                raise ConnectionError
            self.socket.sendall(b"\x1e")
            header = self.read(4)
            size = int.from_bytes(header[2:], "big")
            if not 0 < size <= 1024:
                raise ConnectionError
            self.length = size + 128
            offer = banner + b"\x01\x1e" + header + self.read(2 * size)
            self.offer = base64.b64encode(offer).decode()
            self.socket.settimeout(4)
        except Exception:
            self.socket.close()
            raise

    def read(self, size):
        data = bytearray()
        while len(data) < size:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            self.socket.settimeout(remaining)
            chunk = self.socket.recv(size - len(data))
            if not chunk:
                raise ConnectionError
            data.extend(chunk)
        return bytes(data)

    def submit(self, response):
        packet = base64.b64decode(response, validate=True)
        if self.submitted or len(packet) != self.length:
            raise ValueError
        self.submitted = True
        self.socket.sendall(packet)

    def poll(self):
        """Read a bounded result without blocking revocation or the host UI."""
        if self.accepted:
            return True
        if not select.select([self.socket], [], [], 0.05)[0]:
            return None
        chunk = self.socket.recv(4 - len(self.reply))
        if not chunk:
            raise ConnectionError
        self.reply += chunk
        if len(self.reply) < 4:
            return None
        if self.reply != bytes(4):
            return False
        # ClientInit requests a shared session. Keep this exact socket for ServerInit.
        self.socket.sendall(b"\x01")
        self.accepted = True
        return True

    def open_display(self):
        if not self.accepted:
            raise PermissionError
        self.socket.settimeout(1)
        return SharedDisplay(self.socket)

    def close(self):
        self.socket.close()


def lock_console():
    """Request the standard Lock Screen shortcut and check the actual result."""
    try:
        if mac_control.desktop_state() == "unlocked":
            q = mac_control.Mac().quartz
            for down in (True, False):
                event = q.CGEventCreateKeyboardEvent(None, visual.KEYS["q"], down)
                q.CGEventSetFlags(event, visual.MODIFIERS["command"] | visual.MODIFIERS["control"])
                q.CGEventPost(q.kCGSessionEventTap, event)
            for _ in range(20):
                if mac_control.desktop_state() != "unlocked":
                    break
                time.sleep(0.05)
        return mac_control.desktop_state() == "locked"
    except Exception:
        return False
