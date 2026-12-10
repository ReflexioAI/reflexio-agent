import json
import stat
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from reflexio_agent.tools import shell, workspace

pytestmark = pytest.mark.integration


def test_workspace_transfer_preserves_bytes_and_executable_mode(tmp_path):
    source = tmp_path / "source"
    dest = tmp_path / "dest"
    source.mkdir()
    dest.mkdir()
    (source / "empty").mkdir()
    tool = source / "task"
    tool.write_bytes(b"binary\x00data")
    tool.chmod(0o700)
    # Docker invokes this standalone codec in isolated mode.
    codec = str(Path(workspace.__file__).resolve())
    saved = subprocess.check_output([sys.executable, "-I", codec, "save"], cwd=source)
    subprocess.run([sys.executable, "-I", codec, "load"], cwd=dest, input=saved, check=True)
    assert (dest / "empty").is_dir()
    assert (dest / "task").read_bytes() == tool.read_bytes()
    assert stat.S_IMODE((dest / "task").stat().st_mode) == 0o700
    assert workspace.snapshot(dest) == json.loads(saved)


def test_workspace_snapshot_and_restore_limits(tmp_path, monkeypatch):
    (tmp_path / "first").write_bytes(b"abc")
    monkeypatch.setattr(workspace, "SIZE", 2)
    with pytest.raises(ValueError, match="size limit"):
        workspace.snapshot(tmp_path)
    with pytest.raises(ValueError, match="size limit"):
        workspace.restore(tmp_path, {"second": [False, "YWJj"]})
    monkeypatch.setattr(workspace, "COUNT", 0)
    with pytest.raises(ValueError, match="entry limit"):
        workspace.snapshot(tmp_path)
    with pytest.raises(ValueError, match="Invalid workspace"):
        workspace.restore(tmp_path, {"one": None})


def test_command_enforces_input_output_and_time_budgets():
    with pytest.raises(ValueError, match="input exceeded"):
        shell.command(["cat"], stdin="abcdef", limit=3, timeout=1)
    result = shell.command(["printf", "abcdef"], limit=3, timeout=5)
    assert result["returncode"] == -1
    assert result["output"] == "abc" and "exceeded" in result["exception_info"]
    result = shell.command(["sleep", "10"], timeout=0)
    assert result["returncode"] == -1 and "timed out" in result["exception_info"]


def test_output_limit_survives_cleanup_after_command_exits(monkeypatch):
    processes = []
    popen = subprocess.Popen

    def start(*args, **kwargs):
        process = popen(*args, **kwargs)
        processes.append(process)
        return process

    def kill_exited_group(pid, _signal):
        (process,) = processes
        assert pid == process.pid
        assert process.wait(timeout=2) == 0
        raise PermissionError("Operation not permitted")

    monkeypatch.setattr(shell.subprocess, "Popen", start)
    monkeypatch.setattr(shell.os, "killpg", kill_exited_group)
    result = shell.command(["printf", "abcdef"], limit=3, timeout=5)
    assert result["returncode"] == -1
    assert result["output"] == "abc" and "exceeded" in result["exception_info"]


@pytest.mark.parametrize("source_exists", [False, True])
def test_shell_recovers_backup_before_a_transfer_error(tmp_path, monkeypatch, source_exists):
    current = tmp_path / "work"
    backup = tmp_path / "work.previous"
    backup.mkdir()
    (backup / "note").write_text("previous")
    if source_exists:
        current.mkdir()
        (current / "note").write_text("current")
    docker = Mock(return_value=subprocess.CompletedProcess([], 0, stderr=b""))
    monkeypatch.setattr(shell.subprocess, "run", docker)
    monkeypatch.setattr(shell, "command", Mock(return_value={"returncode": 1}))
    with pytest.raises(ValueError, match="Cannot load task workspace"):
        shell.shell(current, "true")
    assert not backup.exists()
    assert (current / "note").read_text() == ("current" if source_exists else "previous")
    assert docker.call_args.args[0][:3] == ["docker", "rm", "-f"]


def test_unreachable_docker_reports_setup_error_before_creating_a_sandbox(tmp_path, monkeypatch):
    docker = Mock(side_effect=subprocess.CalledProcessError(1, ["docker", "version"]))
    monkeypatch.setattr(shell.subprocess, "run", docker)
    with pytest.raises(ValueError, match="Cannot reach Docker"):
        shell.shell(tmp_path / "work", "true")
    assert [call.args[0][:2] for call in docker.call_args_list] == [["docker", "version"]]


def test_unconfirmed_cleanup_still_stops_the_run(tmp_path, monkeypatch):
    docker = Mock(
        side_effect=[
            subprocess.CompletedProcess([], 0),
            subprocess.CalledProcessError(125, ["docker", "run"]),
            subprocess.CompletedProcess([], 1, stderr=b"daemon unavailable"),
        ]
    )
    monkeypatch.setattr(shell.subprocess, "run", docker)
    with pytest.raises(RuntimeError, match="could not confirm sandbox cleanup"):
        shell.shell(tmp_path / "work", "true")
    assert docker.call_args.args[0][:3] == ["docker", "rm", "-f"]
