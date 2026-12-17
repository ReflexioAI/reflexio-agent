"""Sign nested Mac runtimes inside out and staple Apple's notarization ticket."""

import plistlib
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory


def sign(target: Path, identity: str, entitlements=None):
    args = ["/usr/bin/codesign", "--force", "--timestamp", "--options", "runtime"]
    if entitlements:
        args.extend(["--entitlements", str(entitlements)])
    subprocess.run([*args, "--sign", identity, target], check=True)


def sign_app(bundle: Path, identity: str):
    binaries = []
    containers = []
    for path in bundle.rglob("*"):
        if path.is_symlink():
            continue
        if path.is_dir():
            if path.suffix in {".app", ".framework"}:
                containers.append(path)
            continue
        if not path.is_file() or path.parent.name == "MacOS":
            continue
        with path.open("rb") as stream:
            magic = stream.read(4).hex()
        if magic in {"cffaedfe", "cafebabe", "cafebabf", "cefaedfe"}:
            binaries.append(path)

    with TemporaryDirectory() as directory:
        jit = Path(directory) / "jit.plist"
        runtime = {"com.apple.security.cs.allow-jit": True}
        jit.write_bytes(plistlib.dumps(runtime))
        # The main app requests consent. Chromium captures audio in its utility helper.
        audio = Path(directory) / "audio.plist"
        audio.write_bytes(
            plistlib.dumps({**runtime, "com.apple.security.device.audio-input": True})
        )
        utility = bundle / "Contents/Frameworks/Electron Helper.app"

        def nested(path):
            sign(path, identity, jit if path.name == "node" else None)

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(nested, binaries))
        for container in sorted(containers, key=lambda path: -len(path.parts)):
            helper = container.name.startswith("Electron Helper")
            entitlements = jit if helper else None
            sign(container, identity, audio if container == utility else entitlements)
        sign(bundle, identity, audio)
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", bundle], check=True)


def notarize(target: Path, profile: str):
    with TemporaryDirectory() as directory:
        upload = target
        if target.suffix == ".app":
            upload = Path(directory) / "Reflexio.zip"
            subprocess.run(["ditto", "-c", "-k", "--keepParent", target, upload], check=True)
        subprocess.run(
            ["xcrun", "notarytool", "submit", upload, "--keychain-profile", profile, "--wait"],
            check=True,
        )
    subprocess.run(["xcrun", "stapler", "staple", target], check=True)
    subprocess.run(["xcrun", "stapler", "validate", target], check=True)
