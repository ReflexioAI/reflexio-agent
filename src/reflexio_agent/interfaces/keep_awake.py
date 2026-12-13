"""One idle-sleep assertion owned by the local Mac service."""

import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

MODES = ("off", "working", "always")
RETRY_SECONDS = 30


class KeepAwake:
    def __init__(self, root, working):
        self.path = root / "keep-awake"
        self.working = working
        self.lock = threading.Lock()
        self.child = None
        self.closed = False
        self.retry = 0.0
        self.mode = "off"
        try:
            mode = self.path.read_text().strip()
            if mode in MODES:
                self.mode = mode
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            logging.warning("Could not load Keep Mac awake. Defaulting to off.")

    def _stop(self):
        if self.child is not None:
            self.child.terminate()
            try:
                self.child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
            self.child = None

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()

    def refresh(self, mode=None):
        with self.lock:
            if self.closed:
                raise ValueError("Service stopping")
            if mode is not None:
                if mode not in MODES:
                    raise ValueError("Invalid sleep preference")
                with NamedTemporaryFile(dir=self.path.parent, delete_on_close=False) as out:
                    out.write(mode.encode())
                    out.close()
                    Path(out.name).replace(self.path)
                self.mode = mode
                self.retry = 0.0

            wanted = self.mode == "always" or (self.mode == "working" and self.working())
            if not wanted:
                self._stop()
                self.retry = 0.0
            else:
                if self.child is not None and self.child.poll() is not None:
                    self.child = None
                    logging.warning("Mac sleep prevention stopped unexpectedly.")
                if self.child is None and time.monotonic() >= self.retry:
                    self.retry = time.monotonic() + RETRY_SECONDS
                    try:
                        # No display or user activity assertion. The PID limits the
                        # assertion lifetime even if the service exits abruptly.
                        self.child = subprocess.Popen(
                            ["/usr/bin/caffeinate", "-i", "-s", "-w", str(os.getpid())],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            start_new_session=True,
                        )
                    except OSError:
                        logging.warning("Could not start Mac sleep prevention. Retrying.")
            return {
                "mode": self.mode,
                "active": self.child is not None,
                "failed": wanted and self.child is None,
            }
