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
    commands = []

    def record(cmd, *, check):
        assert check
        commands.append(cmd)

    monkeypatch.setattr(subprocess, "run", record)
    signing["sign_app"](bundle, "test")
    assert [cmd[-1] for cmd in commands] == [binary, helper, bundle, bundle]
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
