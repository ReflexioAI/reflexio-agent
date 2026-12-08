"""Find or provision the Chromium revision required by the installed Playwright."""

import subprocess
import sys
from pathlib import Path


def ensure_chromium(executable: str) -> str:
    path = Path(executable)
    if path.is_file():
        return executable
    print(
        "Downloading Chromium for Reflexio. The first launch may take a few minutes.",
        file=sys.stderr,
        flush=True,
    )
    # Playwright locks its shared cache and selects the build for this host.
    try:
        subprocess.run(
            [sys.executable, "-m", "playwright", "install", "--no-shell", "chromium"],
            stdout=sys.stderr,
            check=True,
            timeout=600,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise RuntimeError(
            "Chromium download failed. Check your connection and disk space, then try again."
        ) from exc
    if not path.is_file():
        raise RuntimeError("Chromium installation finished but its executable is missing.")
    return executable
