import plistlib
import runpy
import subprocess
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
    assert entitlements == {node: jit, renderer: jit, utility: audio, bundle: audio}
    assert all("--timestamp" in cmd and "runtime" in cmd for cmd in commands[:-1])
    assert "--verify" in commands[-1]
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
