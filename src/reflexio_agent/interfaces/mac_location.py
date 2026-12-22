"""Build the in-process Core Location module for the Mac desktop."""

import subprocess
from pathlib import Path


def prepare(resources: Path):
    subprocess.run(
        [
            "/usr/bin/xcrun",
            "clang",
            "-fobjc-arc",
            "-bundle",
            "-undefined",
            "dynamic_lookup",
            "-framework",
            "CoreLocation",
            "-framework",
            "Foundation",
            "-mmacosx-version-min=14.0",
            Path(__file__).with_suffix(".m"),
            "-o",
            resources / "location.node",
        ],
        check=True,
        timeout=60,
    )
