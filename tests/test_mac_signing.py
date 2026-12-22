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
    location = bundle / "Contents/Resources/Reflexio Location.app"
    location.mkdir(parents=True)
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
    assert set(targets[2:5]) == {utility, renderer, location}
    assert targets[5:] == [helper, bundle, bundle]
    jit = {"com.apple.security.cs.allow-jit": True}
    audio = {**jit, "com.apple.security.device.audio-input": True}
    assert entitlements.pop(location) == {"com.apple.security.personal-information.location": True}
    assert entitlements == {node: jit, renderer: jit, utility: audio, bundle: audio}
    assert all("--timestamp" in cmd and "runtime" in cmd for cmd in commands[:-1])
    assert "--verify" in commands[-1]
    profile = tmp_path / "profile"
    profile.write_bytes(b"profile")
    with pytest.raises(ValueError, match="certificate"):
        signing["sign_app"](bundle, "test", (profile, [b"old"]))
    signing["sign_app"](bundle, "test", (profile, [b"signer"]))
    assert (bundle / "Contents/embedded.provisionprofile").read_bytes() == b"profile"
    assert entitlements[utility] == audio
    assert entitlements[bundle]["com.apple.developer.associated-domains"] == [
        "webcredentials:relay.reflexio.ai"
    ]
    commands.clear()

    def reject(cmd, *, check):
        record(cmd, check=check)
        if "submit" in cmd:
            raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(subprocess, "run", reject)
    with pytest.raises(subprocess.CalledProcessError):
        signing["notarize"](bundle, "test")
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
