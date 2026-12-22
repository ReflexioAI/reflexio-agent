"""Sign nested Mac runtimes inside out and staple Apple's notarization ticket."""

import os
import plistlib
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory


def sign(target: Path, identity: str, entitlements=None):
    args = ["/usr/bin/codesign", "--force", "--timestamp", "--options", "runtime"]
    if entitlements:
        args.extend(["--entitlements", str(entitlements)])
    subprocess.run([*args, "--sign", identity, target], check=True)


def passkey_profile():
    path = Path(
        os.environ.get(
            "REFLEXIO_MAC_PROFILE",
            Path.home() / "Library/Application Support/Reflexio/Signing/agent.provisionprofile",
        )
    )
    if not path.exists() and "REFLEXIO_MAC_PROFILE" not in os.environ:
        return None
    profile = plistlib.loads(subprocess.check_output(["security", "cms", "-D", "-i", str(path)]))
    ent = profile["Entitlements"]
    if (
        ent.get("com.apple.application-identifier") != "J3P9VN3GLW.ai.reflexio.agent"
        or ent.get("com.apple.developer.associated-domains") != "*"
        or profile["ExpirationDate"] <= datetime.now(UTC).replace(tzinfo=None)
        or profile.get("ProvisionedDevices")
        or not profile.get("ProvisionsAllDevices")
    ):
        raise ValueError("Expected the Reflexio Developer ID profile with Associated Domains")
    return path, profile["DeveloperCertificates"]


def sign_app(bundle: Path, identity: str, profile=None):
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
        # Hardened Core Location clients need this entitlement to request consent.
        location = Path(directory) / "location.plist"
        location.write_bytes(
            plistlib.dumps({"com.apple.security.personal-information.location": True})
        )
        grants = {
            bundle / "Contents/Frameworks/Electron Helper.app": audio,
            bundle / "Contents/Resources/Reflexio Location.app": location,
        }

        def nested(path):
            sign(path, identity, jit if path.name == "node" else None)

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(nested, binaries))
        for container in sorted(containers, key=lambda path: -len(path.parts)):
            helper = container.name.startswith("Electron Helper")
            entitlements = jit if helper else None
            sign(container, identity, grants.get(container, entitlements))
        if profile:
            source, certificates = profile
            shutil.copyfile(source, bundle / "Contents/embedded.provisionprofile")
            main = plistlib.loads(audio.read_bytes())
            main.update(
                {
                    "com.apple.application-identifier": "J3P9VN3GLW.ai.reflexio.agent",
                    "com.apple.developer.team-identifier": "J3P9VN3GLW",
                    "com.apple.developer.associated-domains": ["webcredentials:relay.reflexio.ai"],
                }
            )
            audio.write_bytes(plistlib.dumps(main))
        sign(bundle, identity, audio)
        if profile:
            prefix = Path(directory) / "signer-"
            subprocess.run(
                ["/usr/bin/codesign", "-d", f"--extract-certificates={prefix}", bundle],
                check=True,
            )
            if Path(f"{prefix}0").read_bytes() not in certificates:
                raise ValueError("Developer ID certificate is absent from the passkey profile")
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
