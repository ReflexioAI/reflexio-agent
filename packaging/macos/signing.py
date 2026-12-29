"""Sign nested Mac runtimes inside out and staple Apple's notarization ticket."""

import json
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
        utility = bundle / "Contents/Frameworks/Electron Helper.app"

        def nested(path):
            sign(path, identity, jit if path.name == "node" else None)

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(nested, binaries))
        for container in sorted(containers, key=lambda path: -len(path.parts)):
            helper = container.name.startswith("Electron Helper")
            entitlements = jit if helper else None
            sign(container, identity, audio if container == utility else entitlements)
        main = plistlib.loads(audio.read_bytes())
        main["com.apple.security.personal-information.location"] = True
        if profile:
            source, certificates = profile
            shutil.copyfile(source, bundle / "Contents/embedded.provisionprofile")
            main.update(
                {
                    "com.apple.application-identifier": "J3P9VN3GLW.ai.reflexio.agent",
                    "com.apple.developer.team-identifier": "J3P9VN3GLW",
                    "com.apple.developer.associated-domains": ["webcredentials:relay.reflexio.ai"],
                }
            )
        app = Path(directory) / "app.plist"
        app.write_bytes(plistlib.dumps(main))
        sign(bundle, identity, app)
        if profile:
            prefix = Path(directory) / "signer-"
            subprocess.run(
                ["/usr/bin/codesign", "-d", f"--extract-certificates={prefix}", bundle],
                check=True,
            )
            if Path(f"{prefix}0").read_bytes() not in certificates:
                raise ValueError("Developer ID certificate is absent from the passkey profile")
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", bundle], check=True)


def notary_credentials(profile: str, keychain: Path | None = None) -> list[str]:
    args = ["--keychain-profile", profile]
    if keychain is None:
        return args
    if not keychain.is_file():
        raise SystemExit(f"Notary keychain file missing: {keychain}")
    args.extend(["--keychain", str(keychain)])
    # Check access before building. History contains unrelated release metadata.
    try:
        subprocess.run(
            ["xcrun", "notarytool", "history", *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            timeout=60,
            check=True,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise SystemExit(
            "Apple notarization preflight failed. Check network access and the "
            "selected profile and keychain with notarytool history."
        ) from error
    return args


def notarize(target: Path, credentials: list[str]):
    with TemporaryDirectory() as directory:
        upload = target
        if target.suffix == ".app":
            upload = Path(directory) / "Reflexio.zip"
            subprocess.run(["ditto", "-c", "-k", "--keepParent", target, upload], check=True)
        result = subprocess.run(
            [
                "xcrun",
                "notarytool",
                "submit",
                upload,
                *credentials,
                "--wait",
                "--output-format",
                "json",
            ],
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
        )
        try:
            receipt = json.loads(result.stdout)
        except ValueError as error:
            raise SystemExit(
                "Invalid Apple notarization response. Check notarytool history."
            ) from error
        status = receipt.get("status") if isinstance(receipt, dict) else None
        submission = receipt.get("id") if isinstance(receipt, dict) else None
        if status != "Accepted":
            lookup = f"log {submission}" if submission else "history"
            raise SystemExit(
                f"Apple notarization of {target.name} returned {status or 'unknown status'}. "
                f"Check notarytool {lookup}."
            )
        print(f"Apple accepted {target.name} ({submission or 'unknown ID'})", flush=True)
    subprocess.run(["xcrun", "stapler", "staple", target], check=True)
    subprocess.run(["xcrun", "stapler", "validate", target], check=True)
