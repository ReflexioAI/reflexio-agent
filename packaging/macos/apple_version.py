"""Allocate one Apple build identity per packaging run or Xcode project generation."""

import fcntl
import plistlib
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def release_version():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    if not re.fullmatch(r"(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}", version):
        raise ValueError("Expected a stable major.minor.patch version")
    return version


def revision():
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def allocate(counter: Path):
    # Ten-second slots since 2025 UTC. Serialize rapid builds and clock rollback
    # across worktrees on the signing Mac. Apple's component limits are 4.2.2.
    counter.parent.mkdir(parents=True, exist_ok=True)
    with counter.open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        previous = int(stream.read() or "0")
        value = max(10000, (int(time.time()) - 1735689600) // 10, previous + 1)
        if value >= 100_000_000:
            raise ValueError("Apple build counter exhausted")
        stream.seek(0)
        stream.truncate()
        stream.write(str(value))
    return f"{value // 10000}.{value // 100 % 100}.{value % 100}"


def state_dir():
    return Path.home() / "Library/Application Support/Reflexio"


def identity():
    return {
        "CFBundleShortVersionString": release_version(),
        "ReflexioRevision": revision(),
        "CFBundleVersion": allocate(state_dir() / "apple-build"),
    }


def verify(plist: Path, previous: str):
    info = plistlib.loads(plist.read_bytes())
    if (
        info["CFBundleShortVersionString"] != release_version()
        or info["ReflexioRevision"] != revision()
    ):
        raise ValueError("Rebuild from the current release and commit")
    build = info["CFBundleVersion"]
    if not re.fullmatch(r"[1-9][0-9]{0,3}(?:\.(?:0|[1-9][0-9]?)){2}", build):
        raise ValueError("Invalid Apple build")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", previous):
        raise ValueError("Invalid previous build")
    baseline = (previous.split(".") + ["0", "0"])[:3]
    if tuple(map(int, build.split("."))) <= tuple(map(int, baseline)):
        raise ValueError("Duplicate or older Apple build")
    return build


def installed_mac_build(apps: Path = Path("/Applications")) -> str:
    installed = apps / "Reflexio Agent.app/Contents/Info.plist"
    if not installed.exists():
        return "0"
    info = plistlib.loads(installed.read_bytes())
    if info["CFBundleIdentifier"] != "ai.reflexio.agent":
        raise ValueError("Unexpected installed Mac app identifier")
    return info["CFBundleVersion"]


def reserve(plist: Path, previous: str):
    """Consume a build before handing it off, including across concurrent jobs."""
    bundle = plistlib.loads(plist.read_bytes())["CFBundleIdentifier"]
    if not re.fullmatch(r"[a-zA-Z0-9.-]+", bundle):
        raise ValueError("Invalid bundle identifier")
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f"distributed-{bundle}").open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        build = verify(plist, stream.read() or "0")
        verify(plist, previous)
        stream.seek(0)
        stream.truncate()
        stream.write(build)
    return build


if __name__ == "__main__":
    if sys.argv[1] == "generate":
        info = identity()
        (ROOT / "ios/Version.xcconfig").write_text(
            f"MARKETING_VERSION = {info['CFBundleShortVersionString']}\n"
            f"CURRENT_PROJECT_VERSION = {info['CFBundleVersion']}\n"
            f"REFLEXIO_REVISION = {info['ReflexioRevision']}\n"
        )
    else:
        print(reserve(Path(sys.argv[1]), sys.argv[2]))
