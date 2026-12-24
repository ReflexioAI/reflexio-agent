import plistlib
import runpy
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "packaging/macos/signing.py"


@pytest.mark.unit
def test_signing_order_and_failure(tmp_path, monkeypatch):
    signing = runpy.run_path(str(SCRIPT))
    bundle = tmp_path / "App.app"
    helper = bundle / "Helper.app"
    helper.mkdir(parents=True)
    binary = helper / "module.so"
    binary.write_bytes(bytes.fromhex("cffaedfe"))
    (bundle / "link").symlink_to(binary)
    (bundle / "data").write_text("text")
    utility = bundle / "Contents/Frameworks/Electron Helper.app"
    renderer = utility.with_name("Electron Helper (Renderer).app")
    utility.mkdir(parents=True)
    renderer.mkdir()
    node = bundle / "node"
    node.write_bytes(binary.read_bytes())
    commands = []
    entitlements = {}

    def record(cmd, *, check):
        assert check
        commands.append(cmd)
        if "-d" in cmd:
            Path(cmd[2].split("=", 1)[1] + "0").write_bytes(b"signer")
        if "--entitlements" in cmd:
            path = Path(cmd[cmd.index("--entitlements") + 1])
            entitlements[cmd[-1]] = plistlib.loads(path.read_bytes())

    monkeypatch.setattr(subprocess, "run", record)
    signing["sign_app"](bundle, "test")
    targets = [cmd[-1] for cmd in commands]
    assert set(targets[:2]) == {binary, node}
    assert set(targets[2:4]) == {utility, renderer}
    assert targets[4:] == [helper, bundle, bundle]
    jit = {"com.apple.security.cs.allow-jit": True}
    audio = {**jit, "com.apple.security.device.audio-input": True}
    main = {**audio, "com.apple.security.personal-information.location": True}
    assert entitlements == {node: jit, renderer: jit, utility: audio, bundle: main}
    assert all("--timestamp" in cmd and "runtime" in cmd for cmd in commands[:-1])
    assert "--verify" in commands[-1]
    profile = tmp_path / "profile"
    profile.write_bytes(b"profile")
    with pytest.raises(ValueError, match="certificate"):
        signing["sign_app"](bundle, "test", (profile, [b"old"]))
    signing["sign_app"](bundle, "test", (profile, [b"signer"]))
    assert (bundle / "Contents/embedded.provisionprofile").read_bytes() == b"profile"
    assert entitlements[utility] == audio
    assert entitlements[bundle]["com.apple.security.personal-information.location"]
    assert entitlements[bundle]["com.apple.developer.associated-domains"] == [
        "webcredentials:relay.reflexio.ai"
    ]
    commands.clear()

    def reject(cmd, *, check, **kwargs):
        record(cmd, check=check)
        if "submit" in cmd:
            raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(subprocess, "run", reject)
    with pytest.raises(subprocess.CalledProcessError):
        signing["notarize"](bundle, signing["notary_credentials"]("test"))
    assert len(commands) == 2
    assert "--wait" in commands[-1]


@pytest.mark.unit
def test_mac_passkey_profile(tmp_path, monkeypatch):
    profile = runpy.run_path(str(SCRIPT))["passkey_profile"]
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("REFLEXIO_MAC_PROFILE", raising=False)
    assert profile() is None
    path = tmp_path / "profile"
    monkeypatch.setenv("REFLEXIO_MAC_PROFILE", str(path))
    data = {
        "Entitlements": {
            "com.apple.application-identifier": "J3P9VN3GLW.ai.reflexio.agent",
            "com.apple.developer.associated-domains": "*",
        },
        "ExpirationDate": datetime(2044, 1, 1),
        "ProvisionsAllDevices": True,
        "DeveloperCertificates": [b"signer"],
    }
    monkeypatch.setattr(subprocess, "check_output", lambda cmd: plistlib.dumps(data))
    assert profile() == (path, [b"signer"])
    data["ExpirationDate"] = datetime(2020, 1, 1)
    with pytest.raises(ValueError):
        profile()


@pytest.mark.unit
def test_file_keychain_used_for_preflight_app_and_installer(tmp_path, monkeypatch):
    signing = runpy.run_path(str(SCRIPT))
    keychain = tmp_path / "Release Credentials.keychain-db"
    keychain.touch()
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[1] == "notarytool":
            assert kwargs["stdin"] == subprocess.DEVNULL
            if cmd[2] == "history":
                assert kwargs["timeout"] and kwargs["stdout"] == subprocess.DEVNULL
        return subprocess.CompletedProcess(cmd, 0, b'{"status":"Accepted","id":"ticket"}')

    monkeypatch.setattr(subprocess, "run", run)
    assert signing["notary_credentials"]("default") == ["--keychain-profile", "default"]
    assert not calls
    auth = signing["notary_credentials"]("release", keychain)
    assert auth == ["--keychain-profile", "release", "--keychain", str(keychain)]
    assert calls.pop() == ["xcrun", "notarytool", "history", *auth]
    for target in (tmp_path / "App.app", tmp_path / "Installer.dmg"):
        signing["notarize"](target, auth)
        upload = target
        if target.suffix == ".app":
            archive = calls.pop(0)
            assert archive[:-1] == ["ditto", "-c", "-k", "--keepParent", target]
            upload = archive[-1]
        assert calls == [
            ["xcrun", "notarytool", "submit", upload, *auth, "--wait", "--output-format", "json"],
            ["xcrun", "stapler", "staple", target],
            ["xcrun", "stapler", "validate", target],
        ]
        calls.clear()


@pytest.mark.unit
def test_preflight_does_not_fall_back(tmp_path, monkeypatch):
    credentials = runpy.run_path(str(SCRIPT))["notary_credentials"]
    keychain = tmp_path / "release.keychain-db"
    with pytest.raises(SystemExit, match="missing"):
        credentials("release", keychain)
    keychain.touch()

    def unavailable(cmd, **kwargs):
        assert "--keychain" in cmd
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", unavailable)
    with pytest.raises(SystemExit, match="preflight failed"):
        credentials("release", keychain)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("response", "diagnostic"),
    [
        (b'{"status":"Invalid","id":"abc"}', "Invalid.*notarytool log abc"),
        (b'{"status":"In Progress"}', "In Progress.*notarytool history"),
        (b"{}", "notarytool history"),
        (b"", "notarytool history"),
    ],
)
def test_only_staple_after_acceptance(tmp_path, monkeypatch, response, diagnostic):
    signing = runpy.run_path(str(SCRIPT))

    def run(cmd, **kwargs):
        assert cmd[2] == "submit"
        return subprocess.CompletedProcess(cmd, 0, response)

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SystemExit, match=diagnostic):
        signing["notarize"](tmp_path / "Installer.dmg", signing["notary_credentials"]("release"))
