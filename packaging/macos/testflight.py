"""Archive the passkey iPhone app on the signing Mac. Upload only on explicit request."""

import argparse
import plistlib
import subprocess
import tempfile
from pathlib import Path

import apple_version

ROOT = apple_version.ROOT
TEAM = "J3P9VN3GLW"
BUNDLE = "ai.reflexio.iphone"


def check_source(revision: str, upload: bool):
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        raise ValueError("Build from a clean checkout")
    if apple_version.revision() != revision:
        raise ValueError("Checkout changed during the build")
    if upload:
        remote = subprocess.check_output(
            ["git", "ls-remote", "--exit-code", "origin", "refs/heads/main"], cwd=ROOT, text=True
        )
        if remote.split()[0] != revision:
            raise ValueError("Upload only the current reviewed origin/main commit")


def verify(app: Path, previous: str):
    info = app / "Info.plist"
    metadata = plistlib.loads(info.read_bytes())
    if metadata["CFBundleIdentifier"] != BUNDLE or metadata["DTPlatformName"] != "iphoneos":
        raise ValueError("Expected the Reflexio iPhone device app")
    if (
        metadata.get("ITSAppUsesNonExemptEncryption") is not False
        or "ITSEncryptionExportComplianceCode" in metadata
    ):
        raise ValueError(
            "Check the iPhone export declaration in ios/project.yml. "
            "Expected ITSAppUsesNonExemptEncryption=false and no compliance code."
        )
    if not (app / "PrivacyInfo.xcprivacy").is_file():
        raise ValueError("Missing app privacy manifest")
    for key in ("NSHealthShareUsageDescription", "NSHealthUpdateUsageDescription"):
        purpose = metadata.get(key)
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError(f"Missing HealthKit purpose string in Info.plist: {key}")
    subprocess.run(
        [
            "codesign",
            "--verify",
            "--strict",
            "--deep",
            f'-R=anchor apple generic and identifier "{BUNDLE}" and '
            f'entitlement["application-identifier"] = "{TEAM}.{BUNDLE}" and '
            'entitlement["com.apple.developer.healthkit"] and '
            'entitlement["com.apple.developer.associated-domains"] = '
            '"webcredentials:relay.reflexio.ai"',
            app,
        ],
        check=True,
    )
    return apple_version.verify(info, previous)


def archive(revision: str, output: Path):
    # Generate from tracked files only. Keep the developer's Xcode project and build ID intact.
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "source"
        subprocess.run(["git", "clone", "-q", "--no-checkout", ROOT, source], check=True)
        subprocess.run(["git", "checkout", "-q", "--detach", revision], cwd=source, check=True)
        ios = source / "ios"
        subprocess.run(["xcodegen", "generate", "--spec", "owner.yml"], cwd=ios, check=True)
        subprocess.run(
            [
                "xcodebuild",
                "archive",
                "-quiet",
                "-scheme",
                "Reflexio",
                "-configuration",
                "Release",
                "-destination",
                "generic/platform=iOS",
                "-derivedDataPath",
                Path(tmp) / "build",
                "-archivePath",
                output,
                f"DEVELOPMENT_TEAM={TEAM}",
                "CODE_SIGN_STYLE=Automatic",
            ],
            cwd=ios,
            check=True,
        )


def distribute(previous: str, upload: bool, api_key: list[str] | None):
    authentication = []
    if api_key:
        if not upload:
            raise ValueError("Local archives do not need --api-key")
        path, key_id, issuer = api_key
        key = Path(path).resolve()
        if not key.is_file() or key.is_relative_to(ROOT):
            raise ValueError("Use a private key file outside the checkout")
        authentication = [
            "-authenticationKeyPath",
            key,
            "-authenticationKeyID",
            key_id,
            "-authenticationKeyIssuerID",
            issuer,
        ]
    revision = apple_version.revision()
    check_source(revision, upload)
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    output = Path(tempfile.mkdtemp(dir=dist, prefix="testflight-"))
    bundle = output / "Reflexio.xcarchive"
    archive(revision, bundle)
    app = bundle / "Products/Applications/Reflexio.app"
    build = verify(app, previous)
    print(f"Verified {BUNDLE} {apple_version.release_version()} ({build}) {revision}\n{bundle}")
    if not upload:
        print("Local archive only. No upload or distribution reservation.")
        return
    options = output / "ExportOptions.plist"
    options.write_bytes(
        plistlib.dumps(
            {
                "method": "app-store-connect",
                "destination": "upload",
                "teamID": TEAM,
                "signingStyle": "automatic",
                "testFlightInternalTestingOnly": True,
                "manageAppVersionAndBuildNumber": False,
            }
        )
    )
    check_source(revision, upload)
    apple_version.reserve(app / "Info.plist", previous)
    subprocess.run(
        [
            "xcodebuild",
            "-exportArchive",
            "-archivePath",
            bundle,
            "-exportOptionsPlist",
            options,
            "-exportPath",
            output / "export",
            "-allowProvisioningUpdates",
            *authentication,
        ],
        check=True,
    )
    print(
        f"Upload finished. Check processing and internal access for {build} in App Store Connect."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("previous", help="Last distributed iPhone build number, or 0 for the first")
    parser.add_argument("--upload", action="store_true", help="Upload to internal TestFlight")
    parser.add_argument(
        "--api-key",
        nargs=3,
        metavar=("PATH", "KEY_ID", "ISSUER_ID"),
        help="Use an App Store Connect team key for upload instead of the Xcode account",
    )
    args = parser.parse_args()
    try:
        distribute(args.previous, args.upload, args.api_key)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
