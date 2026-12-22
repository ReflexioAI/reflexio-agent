import hashlib
import html
import os
import platform
import plistlib
import struct
import subprocess
import sys
import tempfile
import threading
import webbrowser
from contextlib import suppress
from pathlib import Path

import httpx
from filelock import FileLock

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.interfaces import mac_location

# SHA-256 digests published with the official Electron release assets.
VERSION = "45.7.0"
DIGESTS = {
    "darwin-arm64": "6ccded869a1211225ae94258a0988429fe02aedbdafd979e09fb91c9445a01b3",
    "darwin-x64": "1c1610dd4f2176690ad8b89a4db62f1beef155c05db372bd5c5c4493f5bc3091",
    "linux-arm64": "34f0aa414768e9703a00dc64fcd9e318ed4a65fa182e4ccac5e6b2e86c1121a8",
    "linux-x64": "12d485d751fd7b301898d7186704f8826e639d9d246be12edc7f3bb0090e768d",
}


def prepare_mac_bundle(bundle: Path):
    # Notification Center needs a signed bundle with its own identity.
    info = bundle / "Contents/Info.plist"
    metadata = plistlib.loads(info.read_bytes())
    metadata.update(
        CFBundleIdentifier="ai.reflexio.agent",
        CFBundleName="Reflexio Agent",
        CFBundleDisplayName="Reflexio Agent",
        CFBundleIconFile="reflexio.icns",
        NSLocationUsageDescription="Show a nearby city or answer a location request you approve.",
    )
    info.write_bytes(plistlib.dumps(metadata))
    # Source installs without the Mac SDK can still use chat.
    with suppress(OSError, subprocess.SubprocessError):
        mac_location.prepare(bundle / "Contents/Resources")
    png = (Path(__file__).parent / "assets/app-icon.png").read_bytes()
    # ic09 stores a 512px PNG.
    icon = b"icns" + struct.pack(">I", len(png) + 16) + b"ic09" + struct.pack(">I", len(png) + 8)
    (bundle / "Contents/Resources/reflexio.icns").write_bytes(icon + png)
    frameworks = bundle / "Contents/Frameworks"
    nested = [
        path
        for path in frameworks.rglob("*")
        if not path.is_symlink()
        and (
            (path.is_dir() and path.suffix in {".app", ".framework"})
            or (
                path.is_file()
                and (
                    path.suffix == ".dylib"
                    or path.parent.name == "Helpers"
                    or path.name == "ShipIt"
                )
            )
        )
    ]
    for target in [*sorted(nested, key=lambda path: -len(path.parts)), bundle]:
        subprocess.run(
            ["/usr/bin/codesign", "--force", "--sign", "-", str(target)],
            check=True,
        )


def electron_runtime() -> Path:
    arch = platform.machine().lower()
    arch = {"aarch64": "arm64", "x86_64": "x64"}.get(arch, arch)
    target = f"{sys.platform}-{arch}"
    if target not in DIGESTS:
        raise RuntimeError(f"Desktop is unavailable on {target}. Use reflexio-agent service start.")
    mac = sys.platform == "darwin"
    binary = Path("Reflexio Agent.app/Contents/MacOS/Electron" if mac else "electron")
    root = internal(home(), "runtimes")
    root.mkdir(exist_ok=True)
    release = root / f"electron-{VERSION}-{target}{'-reflexio-3' if mac else ''}"
    with FileLock(str(release) + ".lock"):
        if os.access(release / binary, os.X_OK):
            # A source checkout may have acquired the Mac SDK since first launch.
            if mac:
                bundle = release / binary.parents[2]
                resources = bundle / "Contents/Resources"
                if not (resources / "location.node").exists():
                    with suppress(OSError, subprocess.SubprocessError):
                        mac_location.prepare(resources)
                        subprocess.run(
                            ["/usr/bin/codesign", "--force", "--sign", "-", bundle], check=True
                        )
            return release / binary
        print("Preparing Reflexio Desktop for first use…", file=sys.stderr, flush=True)
        asset = f"electron-v{VERSION}-{target}.zip"
        url = f"https://github.com/electron/electron/releases/download/v{VERSION}/{asset}"
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            archive = Path(tmp) / asset
            digest = hashlib.sha256()
            with httpx.stream("GET", url, follow_redirects=True, timeout=90) as response:
                response.raise_for_status()
                with archive.open("wb") as file:
                    for chunk in response.iter_bytes():
                        file.write(chunk)
                        digest.update(chunk)
            if digest.hexdigest() != DIGESTS[target]:
                raise RuntimeError("Desktop download could not be verified. Please try again.")
            unpacked = Path(tmp) / "runtime"
            unpacked.mkdir()
            # Native extractors preserve the framework symlinks and executable modes.
            command = (
                ["/usr/bin/ditto", "-x", "-k", str(archive), str(unpacked)]
                if sys.platform == "darwin"
                else ["unzip", "-q", str(archive), "-d", str(unpacked)]
            )
            subprocess.run(command, check=True)
            if mac:
                bundle = unpacked / "Reflexio Agent.app"
                (unpacked / "Electron.app").rename(bundle)
                prepare_mac_bundle(bundle)
            if not os.access(unpacked / binary, os.X_OK):
                raise RuntimeError("Desktop download is missing the application executable.")
            unpacked.rename(release)
    return release / binary


def open_window(url):
    executable = None
    try:
        executable = electron_runtime()
        # Keep the private server URL out of the process list.
        subprocess.run(
            [executable, Path(__file__).with_name("desktop_window.cjs")],
            env={k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"},
            input=url,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        if sys.platform != "linux" or exc.cmd[0] != executable:
            raise SystemExit(
                "Could not start Reflexio Desktop. Try reflexio-agent service start."
            ) from exc
        # Some Linux distributions restrict user namespaces for downloaded binaries.
        # Use the system browser with its normal sandbox and keep the chat server alive.
        # Confined browsers (including Ubuntu's Firefox Snap) have a private /tmp.
        # The home interface grants access to non-hidden paths in the user's real home.
        with tempfile.TemporaryDirectory(prefix="Reflexio-", dir=Path.home()) as temp:
            start = Path(temp) / "reflexio.html"
            start.write_text(f'<meta http-equiv="refresh" content="0;url={html.escape(url)}">')
            print(
                "Electron could not open a window. Opening chat in your default browser. "
                "Press Ctrl+C here to quit.",
                file=sys.stderr,
                flush=True,
            )
            if not webbrowser.open(start.as_uri()):
                print(f"Open this private link to connect: {url}", file=sys.stderr, flush=True)
            try:
                threading.Event().wait()
            except KeyboardInterrupt:
                pass
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    except (OSError, subprocess.SubprocessError, httpx.HTTPError) as exc:
        raise SystemExit(
            f"Could not start Reflexio Desktop ({type(exc).__name__}). "
            "Try again or use reflexio-agent service start."
        ) from exc
