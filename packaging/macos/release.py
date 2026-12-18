"""Prepare the native Electron updater assets from a signed, stapled Mac app."""

import json
import platform
import plistlib
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import apple_version


def prepare(bundle: Path, output: Path):
    info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
    version = info["CFBundleShortVersionString"]
    if not re.fullmatch(r"(0|[1-9]\d*)(\.(0|[1-9]\d*)){2}", version):
        raise ValueError("Expected a stable major.minor.patch version")
    arch = platform.machine()
    subprocess.run(
        ["lipo", "-verify_arch", arch, bundle / "Contents/MacOS" / info["CFBundleExecutable"]],
        check=True,
    )
    subprocess.run(
        [
            "codesign",
            "--verify",
            "--strict",
            "--deep",
            "-R=anchor apple generic and "
            "certificate leaf[field.1.2.840.113635.100.6.1.13] exists and "
            'identifier "ai.reflexio.agent" and '
            'entitlement["com.apple.security.device.audio-input"]',
            bundle,
        ],
        check=True,
    )
    subprocess.run(["xcrun", "stapler", "validate", bundle], check=True)
    apple_version.reserve(bundle / "Contents/Info.plist", "0")
    output.mkdir(exist_ok=True)
    base = f"Reflexio-Agent-{arch}"
    archive = output / f"{base}.zip"
    subprocess.run(["ditto", "-c", "-k", "--keepParent", bundle, archive], check=True)
    update = {
        "version": version,
        "name": version,
        "pub_date": datetime.now(UTC).isoformat(timespec="seconds"),
        "notes": f"Reflexio Agent {version}",
        "url": f"https://github.com/ReflexioAI/reflexio-agent/releases/download/v{version}/{archive.name}",
    }
    feed = {"currentRelease": version, "releases": [{"version": version, "updateTo": update}]}
    (output / f"{base}.json").write_text(json.dumps(feed, indent=2) + "\n")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve(), Path("dist"))
