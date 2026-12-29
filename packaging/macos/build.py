"""Build a macOS preview or signed release with a relocatable, uv-managed Python."""

import argparse
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import apple_version
import delta
import installer
import release
import signing
from runtime import compact, protect_bytecode

from reflexio_agent.interfaces import desktop, mac_location

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


def build(volume, identity=None, credentials=None):
    metadata = apple_version.identity()
    version = metadata["CFBundleShortVersionString"]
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
                name="reflexio-agent",
                productName="Reflexio Agent",
                version=version,
                main="mac.cjs",
                revision=metadata["ReflexioRevision"],
                build=metadata["CFBundleVersion"],
            )
        )
    )
    for name in (
        "mac.cjs",
        "login.cjs",
        "updates.cjs",
        "update-command.cjs",
        "staging.cjs",
        "update-preload.cjs",
        "update.html",
        "host.py",
    ):
        shutil.copy2(HERE / name, app)
    installer.prepare(bundle, desktop.VERSION)
    (app / "assets").mkdir()
    for name in (
        "desktop_window.cjs",
        "desktop_preload.cjs",
        "companion_panel.cjs",
        "assets/app-icon.png",
        "assets/logo-dark.svg",
    ):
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
        # Keep the signed driver available for existing connections and offline upgrades.
        "--extra",
        "browser",
        "--no-emit-project",
        "--no-header",
        "--quiet",
        "-o",
        requirements,
    )
    # A native install on a new Mac otherwise selects MLX wheels requiring
    # that macOS version, even when an older compatible wheel exists.
    target = []
    if platform.machine() == "arm64":
        target = ["--python-platform", "aarch64-apple-darwin"]
    subprocess.run(
        [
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
            "--no-compile-bytecode",
            *target,
            "-r",
            requirements,
        ],
        env={**os.environ, "MACOSX_DEPLOYMENT_TARGET": "14.0"},
        check=True,
        cwd=ROOT,
    )
    if (site / "bin").exists():
        shutil.rmtree(site / "bin")
    agent = resources / "agent"
    compact(site, agent)
    shutil.copytree(ROOT / "src/reflexio_agent", agent / "reflexio_agent", ignore=ignore)
    run(
        "xcrun",
        "swiftc",
        "-target",
        "arm64-apple-macosx14.0",
        HERE / "profile_translation.swift",
        "-o",
        agent / "reflexio_agent/interfaces/profile-translation",
    )
    protect_bytecode(resources)
    info = bundle / "Contents/Info.plist"
    data = plistlib.loads(info.read_bytes())
    binary = bundle / "Contents/MacOS/Electron"
    binary.rename(binary.with_name("Reflexio Agent"))
    data.update(
        CFBundleExecutable="Reflexio Agent",
        **metadata,
        ElectronSquirrelPreventDowngrades=True,
        NSLocalNetworkUsageDescription="Connect your paired devices to Reflexio on this Mac.",
        NSMicrophoneUsageDescription="Dictate messages and tasks in Reflexio.",
    )
    info.write_bytes(plistlib.dumps(data))
    if identity:
        signing.sign_app(bundle, identity, signing.passkey_profile())
        signing.notarize(bundle, credentials)
        # Regenerating update assets from this signed app reuses its identity.
        apple_version.reserve(info, apple_version.installed_mac_build())
        release.prepare(bundle, ROOT / "dist")
    else:
        run("codesign", "--force", "--sign", "-", bundle)
        run("codesign", "--verify", "--strict", "--deep", bundle)
    (volume / "Applications").symlink_to("/Applications")
    suffix = version if identity else "preview"
    image = ROOT / f"dist/Reflexio-Agent-{platform.machine()}-{suffix}.dmg"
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
    if identity:
        signing.sign(image, identity)
        signing.notarize(image, credentials)
    run("hdiutil", "verify", image)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--identity", help="Developer ID Application identity or SHA-1")
    parser.add_argument("--keychain", type=Path, help="File keychain containing the notary profile")
    parser.add_argument("--profile", help="notarytool Keychain profile")
    parser.add_argument(
        "--previous-zip",
        type=Path,
        action="append",
        default=[],
        help="Prior signed update ZIP for the same architecture (repeatable)",
    )
    args = parser.parse_args()
    if args.previous_zip and not args.identity:
        parser.error("Patches require a signed release")
    archive = ROOT / f"dist/Reflexio-Agent-{platform.machine()}.zip"
    if any(path.resolve() == archive.resolve() for path in args.previous_zip):
        parser.error("Store prior ZIPs outside the output path")
    if bool(args.identity) != bool(args.profile):
        parser.error("Supply both --identity and --profile for a signed build")
    if args.keychain and not args.profile:
        parser.error("--keychain requires a signed build")
    credentials = signing.notary_credentials(args.profile, args.keychain) if args.profile else None
    (ROOT / "dist").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "dist") as folder:
        if args.identity:
            # Start with a clean runtime cache so Electron's pinned digest is checked.
            os.environ["REFLEXIO_HOME"] = str(Path(folder) / "runtime-cache")
        build(Path(folder) / "volume", args.identity, credentials)
    for previous in args.previous_zip:
        print("Update patch", delta.generate(previous, archive) or "skipped (no size benefit)")
