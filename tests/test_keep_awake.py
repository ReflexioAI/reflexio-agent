import os
import subprocess
from unittest.mock import Mock

import pytest

from reflexio_agent.interfaces import keep_awake
from reflexio_agent.tools.terminal import Terminals

pytestmark = pytest.mark.unit


def test_modes_persist_and_release_after_last_job(tmp_path, monkeypatch):
    child = Mock()
    child.poll.return_value = None
    start = Mock(return_value=child)
    monkeypatch.setattr(keep_awake.subprocess, "Popen", start)
    jobs = Terminals()
    working = set()
    control = keep_awake.KeepAwake(tmp_path, lambda: bool(working) or jobs.working())
    assert control.refresh() == dict(mode="off", active=False, failed=False)
    assert not control.refresh("working")["active"]
    start.assert_not_called()
    working.update(["chat", "task"])
    assert control.refresh()["active"]
    assert start.call_args.args[0] == ["/usr/bin/caffeinate", "-i", "-s", "-w", str(os.getpid())]
    working.remove("chat")
    control.refresh()
    working.clear()
    job = Mock()
    job.done.is_set.return_value = False
    jobs.jobs[("one", "job")] = job
    assert control.refresh()["active"]
    start.assert_called_once()
    job.done.is_set.return_value = True
    assert not control.refresh()["active"]
    child.terminate.assert_called_once()
    assert control.refresh("always")["active"]
    control.close()
    with pytest.raises(ValueError):
        control.refresh("always")
    restored = keep_awake.KeepAwake(tmp_path, lambda: False)
    assert restored.refresh()["active"]
    assert not restored.refresh("off")["active"]
    assert (tmp_path / "keep-awake").read_text() == "off"
    assert child.wait.call_count == 3
    with pytest.raises(ValueError):
        restored.refresh("unknown")


def test_failed_helper_retry_and_shutdown(tmp_path, monkeypatch):
    clock = Mock(return_value=100)
    monkeypatch.setattr(keep_awake, "time", Mock(monotonic=clock))
    child = Mock()
    child.poll.return_value = 1
    child.wait.side_effect = [subprocess.TimeoutExpired("caffeinate", 1), -9]
    start = Mock(side_effect=[OSError(), child, child])
    monkeypatch.setattr(keep_awake.subprocess, "Popen", start)
    control = keep_awake.KeepAwake(tmp_path, lambda: False)
    assert control.refresh("always")["failed"]
    assert control.refresh()["failed"]
    start.assert_called_once()
    clock.return_value += keep_awake.RETRY_SECONDS
    assert control.refresh()["active"]
    assert control.refresh()["failed"]
    clock.return_value += keep_awake.RETRY_SECONDS
    assert control.refresh()["active"]
    control.close()
    child.kill.assert_called_once()


def test_corrupt_preference_is_off_and_save_failure_preserves_mode(tmp_path):
    path = tmp_path / "keep-awake"
    for invalid in (b"unexpected", b"\xff"):
        path.write_bytes(invalid)
        control = keep_awake.KeepAwake(tmp_path, lambda: False)
        assert control.refresh()["mode"] == "off"
    path.unlink()
    path.mkdir()
    with pytest.raises(OSError):
        control.refresh("always")
    assert control.refresh()["mode"] == "off"
