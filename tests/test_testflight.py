"""Rehearse the real release command with local Git and recorded Apple tool calls."""

import json
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("packaging/macos/testflight.py")


@pytest.fixture
def release(tmp_path, monkeypatch):
    source = tmp_path / "signing checkout"
    tools = tmp_path / "tools"
    tools.mkdir()
    (source / SCRIPT.parent).mkdir(parents=True)
    (source / "ios").mkdir()
    (source / "ios/owner.yml").touch()
    for path in (SCRIPT, SCRIPT.with_name("apple_version.py"), Path("pyproject.toml")):
        shutil.copy(ROOT / path, source / path)
    (source / ".gitignore").write_text("dist/\n__pycache__/\n")
    monkeypatch.chdir(source)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
    project = yaml.safe_load((ROOT / "ios/project.yml").read_text())
    properties = project["targets"]["Reflexio"]["info"]["properties"]
    declaration = {key: value for key, value in properties.items() if key.startswith("ITS")}
    monkeypatch.setenv("EXPORT_INFO", json.dumps(declaration))

    def git(*args):
        subprocess.run(["git", *args], check=True)

    git("init", "-q", "-b", "main")
    git("add", ".")
    git("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "test")
    git("remote", "add", "origin", ".")
    for name, command in {
        "xcodegen": """
assert sys.argv[1:] == ["generate", "--spec", "owner.yml"]
assert Path("owner.yml").is_file()
subprocess.run([sys.executable, "../packaging/macos/apple_version.py", "generate"], check=True)
""",
        "codesign": """
assert "--verify" in sys.argv and "--strict" in sys.argv
assert "J3P9VN3GLW.ai.reflexio.iphone" in sys.argv[-2]
assert "webcredentials:relay.reflexio.ai" in sys.argv[-2]
sys.exit(int("BAD_SIGNATURE" in os.environ))
""",
        "xcodebuild": """
import json

def option(name):
    return Path(sys.argv[sys.argv.index(name)+1])
app = option("-archivePath") / "Products/Applications/Reflexio.app"
if sys.argv[1] == "archive":
    assert "Release" in sys.argv and "generic/platform=iOS" in sys.argv
    assert "-allowProvisioningUpdates" not in sys.argv
    assert "-authenticationKeyPath" not in sys.argv
    app.mkdir(parents=True)
    config = dict(line.split(" = ") for line in Path("Version.xcconfig").read_text().splitlines())
    info = {
        "CFBundleIdentifier":os.getenv("TEST_BUNDLE", "ai.reflexio.iphone"),
        "DTPlatformName":"iphoneos",
        "NSHealthShareUsageDescription":os.getenv("HEALTH_READ", "Preview steps"),
        "CFBundleShortVersionString":config["MARKETING_VERSION"],
        "CFBundleVersion":config["CURRENT_PROJECT_VERSION"],
        "ReflexioRevision":config["REFLEXIO_REVISION"]
    }
    info.update(json.loads(os.environ["EXPORT_INFO"]))
    if "NO_HEALTH_UPDATE" not in os.environ:
        info["NSHealthUpdateUsageDescription"] = "Read only"
    (app/"Info.plist").write_bytes(plistlib.dumps(info))
    if "NO_MANIFEST" not in os.environ:
        (app/"PrivacyInfo.xcprivacy").touch()
    if "DIRTY" in os.environ:
        (option("-archivePath").parents[2]/"unexpected").touch()
else:
    assert sys.argv[1] == "-exportArchive" and "-allowProvisioningUpdates" in sys.argv
    assert (app/"Info.plist").is_file()
    if "CHECK_API_KEY" in os.environ:
        assert option("-authenticationKeyPath") == Path.home()/"team.p8"
        assert str(option("-authenticationKeyID")) == "ID"
        assert str(option("-authenticationKeyIssuerID")) == "ISSUER"
    else:
        assert "-authenticationKeyPath" not in sys.argv
    (Path.home()/"export.plist").write_bytes(option("-exportOptionsPlist").read_bytes())
    sys.exit(int("EXPORT_ERROR" in os.environ))
""",
    }.items():
        tool = tools / name
        tool.write_text(
            "#!/usr/bin/env python3\nimport os, sys, subprocess, plistlib\n"
            "from pathlib import Path\n" + command
        )
        tool.chmod(0o755)

    def run(*args, **env):
        return subprocess.run(
            [sys.executable, SCRIPT, *args],
            text=True,
            capture_output=True,
            env={**os.environ, **env},
        )

    return run


def test_internal_only_and_reservation(release, tmp_path):
    receipt = tmp_path / "Library/Application Support/Reflexio/distributed-ai.reflexio.iphone"
    export = tmp_path / "export.plist"
    local = release("0")
    assert local.returncode == 0, local.stderr
    assert not export.exists() and not receipt.exists()
    assert not Path("ios/Version.xcconfig").exists()
    failed = release("--upload", "0", EXPORT_ERROR="1")
    assert failed.returncode and "Upload finished" not in failed.stdout
    consumed = receipt.read_text()
    export.unlink()
    result = release("--upload", consumed)
    assert result.returncode == 0, result.stderr
    assert receipt.read_text() != consumed and receipt.read_text() in result.stdout
    assert plistlib.loads(export.read_bytes()) == {
        "method": "app-store-connect",
        "destination": "upload",
        "teamID": "J3P9VN3GLW",
        "signingStyle": "automatic",
        "testFlightInternalTestingOnly": True,
        "manageAppVersionAndBuildNumber": False,
    }


@pytest.mark.parametrize(
    ("previous", "env", "message"),
    [
        ("9999.99.99", {}, "Duplicate or older"),
        ("0", {"TEST_BUNDLE": "ai.reflexio.other"}, "device app"),
        ("0", {"BAD_SIGNATURE": "1"}, "codesign"),
        ("0", {"NO_MANIFEST": "1"}, "privacy manifest"),
        ("0", {"EXPORT_INFO": "{}"}, "export declaration"),
        ("0", {"EXPORT_INFO": '{"ITSAppUsesNonExemptEncryption": "false"}'}, "export declaration"),
        ("0", {"EXPORT_INFO": '{"ITSAppUsesNonExemptEncryption": 0}'}, "export declaration"),
        ("0", {"EXPORT_INFO": '{"ITSAppUsesNonExemptEncryption": true}'}, "export declaration"),
        (
            "0",
            {
                "EXPORT_INFO": json.dumps(
                    {
                        "ITSAppUsesNonExemptEncryption": False,
                        "ITSEncryptionExportComplianceCode": "ABC",
                    }
                )
            },
            "export declaration",
        ),
        ("0", {"NO_HEALTH_UPDATE": "1"}, "NSHealthUpdateUsageDescription"),
        ("0", {"HEALTH_READ": "  "}, "NSHealthShareUsageDescription"),
        ("0", {"DIRTY": "1"}, "clean checkout"),
    ],
)
def test_refuses_bad_builds(release, tmp_path, previous, env, message):
    result = release("--upload", previous, **env)
    assert result.returncode and message in result.stderr, result.stderr
    assert not (tmp_path / "export.plist").exists()
    assert not list(tmp_path.glob("Library/**/distributed-*"))


def test_refuses_unmerged_commit(release, tmp_path):
    subprocess.run(["git", "switch", "-qc", "work"], check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "--allow-empty",
            "-qm",
            "unmerged",
        ],
        check=True,
    )
    result = release("--upload", "0")
    assert result.returncode and "origin/main" in result.stderr
    assert not (tmp_path / "export.plist").exists()


def test_team_key_is_optional_and_only_passed_to_export(release, tmp_path):
    key = tmp_path / "team.p8"
    args = ("0", "--api-key", key, "ID", "ISSUER")
    assert "outside the checkout" in release("--upload", *args).stderr
    key.write_text("fixture only")
    assert "do not need" in release(*args).stderr
    Path("dist").mkdir(exist_ok=True)
    local = Path("dist/local.p8")
    local.touch()
    assert "outside the checkout" in release("--upload", "0", "--api-key", local, "I", "S").stderr
    assert not (tmp_path / "export.plist").exists()
    result = release("--upload", *args, CHECK_API_KEY="1")
    assert result.returncode == 0, result.stderr
    assert "fixture only" not in result.stdout + result.stderr
