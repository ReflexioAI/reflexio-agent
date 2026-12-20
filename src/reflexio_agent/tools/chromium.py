"""Provision the browser revision required by the installed Playwright."""

import subprocess
import sys
from pathlib import Path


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


def prepare_engine(engine):
    """An MCP task tab has no parent Playwright instance to provision its binary."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as driver:
        executable = getattr(driver, engine).executable_path
    if not Path(executable).is_file():
        install_engine(engine, executable)


def install_engine(engine: str, executable: str) -> str:
    path = Path(executable)
    name = {"chromium": "Chromium", "firefox": "Firefox", "webkit": "WebKit"}[engine]
    print(
        f"Downloading {name} for reflexio agent. The first launch may take a few minutes.",
        file=sys.stderr,
        flush=True,
    )
    # Playwright locks its shared cache and selects the build for this host.
    try:
        subprocess.run(
            [sys.executable, "-m", "playwright", "install", "--no-shell", engine],
            stdout=sys.stderr,
            check=True,
            timeout=600,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise RuntimeError(
            f"{name} download failed. Check your connection and disk space, then try again."
        ) from exc
    if not path.is_file():
        raise RuntimeError(f"{name} installation finished but its executable is missing.")
    return executable
