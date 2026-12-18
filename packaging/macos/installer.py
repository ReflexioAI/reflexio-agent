"""Use the pinned installer optimization only after checking the shipped framework."""

import plistlib
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
SUPPORTED = "45.7.0"


def prepare(bundle: Path, version: str) -> bool:
    # Electron does not expose this scheduler setting. Revalidate any upstream changes.
    if version != SUPPORTED:
        return False
    with TemporaryDirectory(dir=bundle.parent) as directory:
        work = Path(directory)
        contents = work / "Probe.app/Contents"
        probe = contents / "MacOS/Probe"
        probe.parent.mkdir(parents=True)
        (contents / "Info.plist").write_bytes(
            plistlib.dumps(
                {
                    "CFBundleIdentifier": "ai.reflexio.SchedulingProbe",
                    "CFBundleExecutable": "Probe",
                }
            )
        )
        addon = work / "installer.node"
        framework = bundle / "Contents/Frameworks"
        compiler = [
            "xcrun",
            "clang",
            "-fobjc-arc",
            "-framework",
            "Foundation",
            "-mmacosx-version-min=14.0",
        ]
        try:
            for target, source, flags in (
                (addon, "installer.m", ["-bundle"]),
                (probe, "installer_probe.m", []),
            ):
                subprocess.run(
                    [*compiler, *flags, HERE / source, "-o", target], check=True, timeout=60
                )
            subprocess.run([probe, framework, addon], check=True, timeout=15)
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"Keeping standard macOS installer scheduling ({exc})", file=sys.stderr)
            return False
        addon.replace(bundle / "Contents/Resources/app/installer.node")
    return True
