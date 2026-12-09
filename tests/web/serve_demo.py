"""Serve an isolated offline agent for the Playwright runner."""

import os
import signal
import sys
from tempfile import TemporaryDirectory

from reflexio_agent.interfaces.web import serve

if __name__ == "__main__":
    with TemporaryDirectory() as home:
        os.environ["REFLEXIO_HOME"] = home
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        serve(0, True, "")
