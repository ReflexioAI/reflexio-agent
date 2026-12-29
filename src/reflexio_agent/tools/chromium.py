"""Provision the browser revision required by the installed Playwright."""

import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING

BROWSER_AVAILABLE = find_spec("playwright") is not None
BROWSER_INSTALL = (
    "Browser automation isn't installed. On the host, run ./install.sh --browser "
    "in the Reflexio checkout and restart the service."
)

if TYPE_CHECKING or BROWSER_AVAILABLE:
    from playwright._impl._driver import compute_driver_executable
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import TimeoutError as FrameTimeout
else:

    class PlaywrightError(Exception):
        pass

    class FrameTimeout(PlaywrightError):
        pass

    def compute_driver_executable():
        raise ValueError(BROWSER_INSTALL)


def sync_playwright():
    if not BROWSER_AVAILABLE:
        raise ValueError(BROWSER_INSTALL)
    from playwright import sync_api

    return sync_api.sync_playwright()


def ensure_chromium(executable: str) -> str:
    path = Path(executable)
    # The executable may appear before extraction finishes. Playwright marks the
    # revision directory complete only after its companion files are in place.
    revision = next(
        (parent for parent in path.parents if parent.name.startswith("chromium-")), None
    )
    if path.is_file() and revision and (revision / "INSTALLATION_COMPLETE").is_file():
        return executable
    return install_engine("chromium", executable)


def prepare_engine(engine, *, check=None):
    """An MCP task tab has no parent Playwright instance to provision its binary."""
    with sync_playwright() as driver:
        executable = getattr(driver, engine).executable_path
    path = Path(executable)
    revision = next((p for p in path.parents if p.name.startswith(engine + "-")), None)
    if not path.is_file() or (revision and not (revision / "INSTALLATION_COMPLETE").is_file()):
        install_engine(engine, executable, check=check)


def install_engine(engine: str, executable: str, *, check=None) -> str:
    path = Path(executable)
    name = {"chromium": "Chromium", "firefox": "Firefox", "webkit": "WebKit"}[engine]
    print(
        f"Downloading {name} for reflexio agent. The first launch may take a few minutes.",
        file=sys.stderr,
        flush=True,
    )
    # Playwright locks its shared cache and selects the build for this host.
    try:
        args = [sys.executable, "-B", "-m", "playwright", "install", "--no-shell", engine]
        if check:
            from reflexio_agent.tools.shell import command

            check()
            if command(args, check=check, timeout=600, tail=True)["returncode"]:
                raise subprocess.SubprocessError
        else:
            subprocess.run(args, stdout=sys.stderr, check=True, timeout=600)
    except (subprocess.SubprocessError, OSError) as exc:
        raise RuntimeError(
            f"{name} download failed. Check your connection and disk space, then try again."
        ) from exc
    if not path.is_file():
        raise RuntimeError(f"{name} installation finished but its executable is missing.")
    return executable
