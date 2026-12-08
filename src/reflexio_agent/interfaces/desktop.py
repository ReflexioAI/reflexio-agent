import html
import shutil
import subprocess
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

from reflexio_agent.tools.chromium import ensure_chromium


def open_window(url):
    desktop = Path(__file__).resolve().parents[3] / "desktop"
    launcher = desktop / "node_modules" / "electron" / "cli.js"
    if shutil.which("node") and launcher.is_file() and (desktop / "main.cjs").is_file():
        subprocess.run(["node", str(launcher), str(desktop)], input=url, text=True, check=True)
        return

    with sync_playwright() as playwright:
        try:
            executable = ensure_chromium(playwright.chromium.executable_path)
        except RuntimeError as exc:
            raise SystemExit(str(exc)) from exc
    with tempfile.TemporaryDirectory(prefix="reflexio-desktop-") as profile:
        # Keep the private launch URL out of the process list.
        start = Path(profile) / "start.html"
        start.write_text(
            f'<meta http-equiv="refresh" content="0;url={html.escape(url, quote=True)}">'
        )
        try:
            subprocess.run(
                [
                    executable,
                    "--user-data-dir=" + profile,
                    "--app=" + start.as_uri(),
                    "--no-first-run",
                    "--disable-sync",
                ],
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            raise SystemExit(
                "Chromium could not open a desktop window. Check the browser error above, "
                "or use reflexio-agent --web."
            ) from exc
