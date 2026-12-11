import json
import stat
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from reflexio_agent.tools import shell, workspace

pytestmark = pytest.mark.integration


# Docker runs the standalone codec in isolated mode. The module form runs the same entry point.
@pytest.mark.parametrize("module", [False, True])
def test_workspace_transfer_preserves_bytes_and_executable_mode(tmp_path, module):
    source = tmp_path / "source"
    dest = tmp_path / "dest"
    source.mkdir()
    dest.mkdir()
    (source / "empty").mkdir()
    tool = source / "task"
    tool.write_bytes(b"binary\x00data")
    tool.chmod(0o700)
    codec = ["-m", workspace.__name__] if module else [str(Path(workspace.__file__).resolve())]
    saved = subprocess.check_output([sys.executable, "-I", *codec, "save"], cwd=source)
    subprocess.run([sys.executable, "-I", *codec, "load"], cwd=dest, input=saved, check=True)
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


def test_workspace_rejects_missing_roots_special_files_and_escaping_paths(tmp_path):
    with pytest.raises(FileNotFoundError):
        workspace.snapshot(tmp_path / "missing")
    (tmp_path / "link").symlink_to(tmp_path)
    with pytest.raises(ValueError, match="regular files and directories"):
        workspace.snapshot(tmp_path)
    dest = tmp_path / "dest"
    for name in ("", "/etc/passwd", "../outside", "a/../../outside", "x" * 1025):
        with pytest.raises(ValueError, match="Invalid workspace path"):
            workspace.restore(dest, {name: None})
    assert not dest.exists() and not (tmp_path / "outside").exists()
    with pytest.raises(ValueError, match="Invalid workspace"):
        workspace.restore(dest, [])


def test_workspace_restore_creates_empty_directories_and_private_files(tmp_path):
    workspace.restore(tmp_path, {"empty/nested": None, "notes/plain": [False, "aGk="]})
    assert (tmp_path / "empty" / "nested").is_dir()
    assert (tmp_path / "notes" / "plain").read_bytes() == b"hi"
    assert stat.S_IMODE((tmp_path / "notes" / "plain").stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        workspace.restore(tmp_path, {"notes/plain": [False, "aGk="]})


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


@pytest.mark.unit
@pytest.mark.parametrize(
    ("error", "message"),
    [
        (FileNotFoundError(), "Install Docker"),
        (subprocess.TimeoutExpired(["docker", "run"], 180), "timed out starting"),
    ],
)
def test_shell_reports_docker_launch_failure(tmp_path, monkeypatch, error, message):
    ok = subprocess.CompletedProcess([], 0, stderr=b"")
    run = Mock(side_effect=[error] if isinstance(error, FileNotFoundError) else [ok, error, ok])
    monkeypatch.setattr(shell.subprocess, "run", run)
    with pytest.raises(ValueError, match=message):
        shell.shell(tmp_path / "work", "true")
    if not isinstance(error, FileNotFoundError):
        assert run.call_args.args[0][:3] == ["docker", "rm", "-f"]


def test_kill_command_reraises_when_a_vanished_group_leader_keeps_running(monkeypatch):
    def missing_group(pid, _signal):
        raise ProcessLookupError("No such process")

    monkeypatch.setattr(shell.os, "killpg", missing_group)
    process = Mock(pid=12345)
    process.wait.side_effect = subprocess.TimeoutExpired(["sleep"], 0.1)
    with pytest.raises(ProcessLookupError):
        shell.kill_command(process)
    process.wait.assert_called_once_with(timeout=0.1)


def test_cancelled_command_kills_the_process_group(monkeypatch):
    processes = []
    popen = subprocess.Popen

    def start(*args, **kwargs):
        process = popen(*args, **kwargs)
        processes.append(process)
        return process

    def cancel():
        raise InterruptedError("cancelled")

    monkeypatch.setattr(shell.subprocess, "Popen", start)
    with pytest.raises(InterruptedError, match="cancelled"):
        shell.command(["sleep", "10"], timeout=5, check=cancel)
    (process,) = processes
    assert process.wait(timeout=2) == -9


def test_command_times_out_when_a_process_outlives_its_closed_output():
    # The process closes stdout and stderr, so only the exit wait can enforce the budget.
    result = shell.command(["sh", "-c", "exec >&- 2>&-; sleep 10"], timeout=1)
    assert result == {"output": "", "returncode": -1, "exception_info": "Command timed out"}


def fake_sandbox(monkeypatch, script_result, *, during_script=None, exported=None):
    """Fake the Docker CLI and the in-container codec around a real host workspace."""
    docker = Mock(return_value=subprocess.CompletedProcess([], 0, stderr=b""))
    monkeypatch.setattr(shell.subprocess, "run", docker)

    def run(args, **kwargs):
        if args[-1] == "load":
            return {"output": "", "returncode": 0, "exception_info": ""}
        if args[-1] == "save":
            return {"output": json.dumps(exported), "returncode": 0, "exception_info": ""}
        if during_script:
            during_script()
        return script_result

    sandbox = Mock(side_effect=run)
    monkeypatch.setattr(shell, "command", sandbox)
    return sandbox


@pytest.mark.parametrize("failure", [OSError("gone"), subprocess.TimeoutExpired(["docker"], 15)])
def test_cleanup_failure_is_reported(tmp_path, monkeypatch, failure):
    docker = Mock(
        side_effect=[
            subprocess.CompletedProcess([], 0),
            subprocess.CalledProcessError(125, ["docker", "run"]),
            failure,
        ]
    )
    monkeypatch.setattr(shell.subprocess, "run", docker)
    with pytest.raises(RuntimeError, match="could not confirm sandbox cleanup") as raised:
        shell.shell(tmp_path / "work", "true")
    assert raised.value.__cause__ is failure


@pytest.mark.parametrize(
    "result",
    [
        {"output": "", "returncode": 124, "exception_info": ""},
        {"output": "", "returncode": 137, "exception_info": ""},
        {"output": "partial", "returncode": -1, "exception_info": "Command timed out"},
    ],
)
def test_interrupted_script_returns_without_exporting_workspace(tmp_path, monkeypatch, result):
    work = tmp_path / "work"
    work.mkdir()
    (work / "note").write_text("kept")
    sandbox = fake_sandbox(monkeypatch, result)
    assert shell.shell(work, "sleep 60") is result
    assert [call.args[0][-1] for call in sandbox.call_args_list] == ["load", "sleep 60"]
    assert (work / "note").read_text() == "kept"


def test_host_edits_during_a_run_block_the_sandbox_result(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    (work / "note").write_text("before")
    exported = {"note": [False, "c2FuZGJveA=="]}  # "sandbox"
    fake_sandbox(
        monkeypatch,
        {"output": "", "returncode": 0, "exception_info": ""},
        during_script=lambda: (work / "note").write_text("host edit"),
        exported=exported,
    )
    with pytest.raises(ValueError, match="changed during execution"):
        shell.shell(work, "echo sandbox > note")
    assert (work / "note").read_text() == "host edit"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["work"]


def test_failed_swap_restores_the_original_workspace(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    (work / "note").write_text("before")
    fake_sandbox(
        monkeypatch,
        {"output": "", "returncode": 0, "exception_info": ""},
        exported={"note": [False, "YWZ0ZXI="]},  # "after"
    )
    rename = Path.rename

    def fail_stage(self, target):
        if self.name == "stage":
            raise OSError("cross-device rename")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail_stage)
    with pytest.raises(OSError, match="cross-device"):
        shell.shell(work, "echo after > note")
    assert (work / "note").read_text() == "before"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["work"]
