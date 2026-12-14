"""Build a local macOS preview with a relocatable, uv-managed Python."""

import json
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from reflexio_agent.interfaces import desktop, mac_location

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


def build(volume):
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    base = Path(sys.base_prefix)
    if sys.platform != "darwin" or not base.is_relative_to(
        Path(subprocess.check_output(["uv", "python", "dir"], text=True).strip()).resolve()
    ):
        raise SystemExit(
            "Build on macOS with uv run --managed-python --locked python packaging/macos/build.py"
        )
    bundle = volume / "Reflexio Agent.app"
    run("ditto", desktop.electron_runtime().parents[2], bundle)
    resources = bundle / "Contents/Resources"
    (resources / "default_app.asar").unlink(missing_ok=True)
    app = resources / "app"
    app.mkdir()
    (app / "package.json").write_text(
        json.dumps(
            dict(
                name="reflexio-agent", productName="Reflexio Agent", version=version, main="mac.cjs"
            )
        )
    )
    for name in ("mac.cjs", "updates.cjs", "host.py"):
        shutil.copy2(HERE / name, app)
    (app / "assets").mkdir()
    for name in ("desktop_window.cjs", "desktop_preload.cjs", "assets/app-icon.png"):
        shutil.copy2(Path(desktop.__file__).parent / name, app / name)
    mac_location.prepare(resources)
    runtime = resources / "python"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "site-packages", ".DS_Store")
    shutil.copytree(base, runtime, symlinks=True, ignore=ignore)
    site = runtime / f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages"
    requirements = volume.parent / "requirements.txt"
    run(
        "uv",
        "export",
        "--locked",
        "--no-dev",
        "--no-emit-project",
        "--no-header",
        "--quiet",
        "-o",
        requirements,
    )
    run(
        "uv",
        "pip",
        "install",
        "--python",
        sys.executable,
        "--target",
        site,
        "--link-mode",
        "copy",
        "--no-deps",
        "-r",
        requirements,
    )
    if (site / "bin").exists():
        shutil.rmtree(site / "bin")
    shutil.copytree(ROOT / "src/reflexio_agent", site / "reflexio_agent", ignore=ignore)
    info = bundle / "Contents/Info.plist"
    data = plistlib.loads(info.read_bytes())
    binary = bundle / "Contents/MacOS/Electron"
    binary.rename(binary.with_name("Reflexio Agent"))
    data.update(
        CFBundleExecutable="Reflexio Agent",
        CFBundleShortVersionString=version,
        CFBundleVersion=version,
        NSMicrophoneUsageDescription="Dictate messages and tasks in Reflexio.",
    )
    info.write_bytes(plistlib.dumps(data))
    run("codesign", "--force", "--sign", "-", bundle)
    run("codesign", "--verify", "--strict", "--deep", bundle)
    (volume / "Applications").symlink_to("/Applications")
    image = ROOT / f"dist/Reflexio-Agent-{platform.machine()}-preview.dmg"
    run(
        "hdiutil",
        "create",
        "-fs",
        "HFS+",
        "-volname",
        "Reflexio Agent",
        "-srcfolder",
        volume,
        "-format",
        "UDZO",
        "-ov",
        image,
    )
    run("hdiutil", "verify", image)


if __name__ == "__main__":
    (ROOT / "dist").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "dist") as folder:
        build(Path(folder) / "volume")
