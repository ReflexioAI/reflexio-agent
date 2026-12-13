import sys
import time
from unittest.mock import Mock
from uuid import uuid4

import pytest

from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import host, terminal

pytestmark = pytest.mark.integration


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    manager = terminal.Terminals()
    session = Session(str(uuid4()))
    prompt = Mock()

    def perform(action, job="demo", owner=session, pool=manager, check=lambda: None, **args):
        return pool.execute(owner, dict(action=action, job=job, **args), prompt, check, prompt)

    try:
        yield perform, prompt, session, manager
    finally:
        manager.close()


def test_verbose_host_completes_and_keeps_exit_status(tmp_path):
    marker = tmp_path / "after"
    command = [
        sys.executable,
        "-c",
        f"print('x'*9000,flush=True);open({str(marker)!r},'w').close();print('end')",
    ]
    result = host.execute({"commands": [command, ["false"]]}, Mock(), Mock(), Mock())
    assert marker.exists() and result[0]["output"].endswith("end\n")
    assert result[0]["truncated"] and result[0]["returncode"] == 0 and result[1]["returncode"] != 0


def test_paging_session_isolation_and_recovery(jobs):
    run, prompt, s, m = jobs
    command = [sys.executable, "-c", "print('字'*70000);print('end')"]
    run("start", command=command)
    result = run("wait", cursor=0)
    assert result["truncated"] and result["oldest"] > 0
    assert result["revision"] is None and run("read")["revision"] is not None
    assert result["output"] == "字" * terminal.PAGE
    assert run("read", cursor=result["cursor"])["output"] == "字" * terminal.PAGE
    assert run("start", command=command)["output"].endswith("end\n")
    assert run("list")[0]["status"] == "completed"
    other = Session(str(uuid4()))
    assert not run("list", owner=other)
    with pytest.raises(ValueError, match="Unknown"):
        run("close", owner=other)
    with pytest.raises(ValueError, match="another"):
        run("start", command=["true"])
    for action, args in [
        ("read", {"cursor": -1}),
        ("wait", {"seconds": 61}),
        ("invalid", {}),
        ("start", {"command": ["true"], "interactive": 1}),
        ("read", {"job": "../bad"}),
    ]:
        with pytest.raises(ValueError):
            run(action, **args)
    restarted = terminal.Terminals()
    assert run("start", command=command, pool=restarted)["returncode"] == 0
    assert "output" not in run("read", pool=restarted)
    assert run("list", pool=restarted)[0]["returncode"] == 0
    with pytest.raises(ValueError, match="interactive"):
        run("screen")
    prompt.assert_called_once()


def test_pty_input_and_consent(jobs):
    run, prompt, session, manager = jobs
    run(
        "start",
        command=[
            sys.executable,
            "-c",
            "import os;print(os.isatty(0),os.getenv('TERM'));print(input('color?').upper())",
        ],
        interactive=True,
    )
    for _ in range(200):
        if "color?" in run("read")["output"]:
            break
        time.sleep(0.01)
    assert "True xterm-256color" in run("screen")["output"]
    assert run("screen")["revision"] == run("read")["revision"]
    with pytest.raises(ValueError, match="revision"):
        run("send", text="missing")
    with pytest.raises(ValueError, match="Input changed"):
        run("send", text="stale", revision=0)
    with pytest.raises(ValueError, match="cursor"):
        run("send", text="never", cursor=-1)
    prompt.assert_called_once()
    prompt.side_effect = ValueError("declined")
    with pytest.raises(ValueError, match="declined"):
        run("send", text="never", revision=run("read")["revision"])
    prompt.side_effect = None
    with pytest.raises(ValueError, match="printable"):
        run("send", text="one\ntwo", revision=run("read")["revision"])
    run("send", text="jade", revision=run("read")["revision"])
    assert prompt.call_args.args[0]["input"] == "jade"
    result = run("wait")
    assert (
        result["returncode"] == 0 and "JADE" in result["output"] and "never" not in result["output"]
    )
    prompt.reset_mock()
    with pytest.raises(ValueError, match="unavailable"):
        run("send", text="again", revision=run("read")["revision"])
    prompt.assert_not_called()


def test_stop_wait_timeout_and_unknown(jobs, monkeypatch):
    run, _, s, m = jobs
    run("start", command=["sleep", "30"])
    assert run("wait", seconds=0)["status"] == "running"
    assert run("read", pool=terminal.Terminals())["status"] == "unknown"
    run("close")
    assert run("wait")["status"] == "interrupted"
    run("start", "other", command=["sleep", "30"])
    time.sleep(0.1)
    run("interrupt", "other")
    assert run("wait", "other")["returncode"] < 0

    def cancel():
        raise InterruptedError

    check = Mock()
    run("start", "cancel", command=["sleep", "30"], check=check)
    check.side_effect = cancel
    assert run("wait", "cancel")["status"] == "interrupted"
    monkeypatch.setattr(terminal, "DEADLINE", 0)
    run("start", "timeout", command=["sleep", "30"])
    assert run("wait", "timeout")["status"] == "timed_out"
    m.close()
    with pytest.raises(ValueError, match="shutting down"):
        run("start", "new", command=["true"])


def test_job_bound(jobs):
    run, _, s, m = jobs
    for i in range(16):
        run("start", str(i), command=["sleep", "30"])
    with pytest.raises(ValueError, match="capacity"):
        run("start", "full", command=["true"])
    run("close", "0")
    run("wait", "0")
    run("start", "next", command=["false"])
    assert run("wait", "next")["status"] == "failed"


@pytest.mark.parametrize("redirect", [False, True])
def test_descendant_is_stopped(jobs, tmp_path, redirect):
    run, _, _, _ = jobs
    marker = tmp_path / "escaped"
    child = f"import time;time.sleep(.5);open({str(marker)!r},'w').close()"
    stream = "subprocess.DEVNULL" if redirect else "None"
    parent = (
        "import subprocess,sys;"
        f"subprocess.Popen([sys.executable,'-c',{child!r}],"
        f"stdout={stream},stderr={stream});print('end')"
    )
    run("start", command=[sys.executable, "-c", parent])
    result = run("wait")
    assert result["returncode"] == 0 and result["output"] == "end\n"
    time.sleep(0.7)
    assert not marker.exists()


def test_terminal_ends_during_input_approval(jobs):
    run, prompt, _, _ = jobs
    run("start", command=["sleep", "10"], interactive=True)

    def approval(details, check):
        run("close")
        check()

    prompt.side_effect = approval
    for _ in range(100):
        if next(iter(jobs[3].jobs.values())).input_fd is not None:
            break
        time.sleep(0.01)
    with pytest.raises(ValueError, match="unavailable"):
        run("send", text="test", revision=run("read")["revision"])
    assert run("wait")["status"] == "interrupted"


def test_owner_termination_cleans_up_running_job(tmp_path):
    import json
    import os
    import subprocess

    script = """
import os,sys,time
from uuid import uuid4
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools.terminal import Terminals
with Terminals().managed() as manager:
    session = Session(str(uuid4()))
    def run(action, **kwargs):
        return manager.execute(session,dict(action=action,job='pause',**kwargs),
                               lambda *_:None,lambda:None,None)
    child = "import os,time;print(os.getpid());time.sleep(30)"
    run("start",command=[sys.executable,"-u","-c",child])
    for _ in range(200):
        if output:=run("read")["output"]:
            print(output,flush=True)
            break
        time.sleep(.01)
    else:
        raise RuntimeError('No output')
    time.sleep(30)
"""
    with subprocess.Popen(
        [sys.executable, "-c", script],
        env={**os.environ, "REFLEXIO_HOME": str(tmp_path)},
        text=True,
        stdout=subprocess.PIPE,
    ) as owner:
        assert owner.stdout
        child = int(owner.stdout.readline())
        owner.terminate()
        owner.wait(timeout=5)
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)
    path = next(tmp_path.glob("sessions/*/terminal-pause.json"))
    assert json.loads(path.read_text())["status"] == "interrupted"


def test_interrupt_foreground_shell_program(jobs):
    run, _, _, _ = jobs
    run("start", command=["bash", "--noprofile", "--norc", "-i"], interactive=True)

    def wait_for(text, count=1):
        for _ in range(300):
            if run("read")["output"].count(text) >= count:
                return
            time.sleep(0.01)
        pytest.fail(run("read")["output"])

    wait_for("bash-")
    run("send", text="echo STARTED; sleep 20", revision=run("read")["revision"])
    wait_for("STARTED\r\n")
    time.sleep(0.1)
    run("interrupt")
    wait_for("bash-", 2)
    run("send", text="exit 0", revision=run("read")["revision"])
    assert run("wait", seconds=3)["returncode"] == 0


def test_stop_cleans_up_separate_job_control_group(jobs, tmp_path):
    run, _, _, _ = jobs
    marker = tmp_path / "late"
    child = f"import time;print('ready',flush=True);time.sleep(1);open({str(marker)!r},'w').close()"
    parent = (
        "import subprocess,sys,time;"
        f"subprocess.Popen([sys.executable,'-c',{child!r}],process_group=0);time.sleep(20)"
    )
    run("start", command=[sys.executable, "-c", parent])
    for _ in range(300):
        if "ready" in run("read")["output"]:
            break
        time.sleep(0.01)
    assert "ready" in run("read")["output"]
    run("close")
    assert run("wait")["status"] == "interrupted"
    time.sleep(1.1)
    assert not marker.exists()


def test_receipt_survives_removed_directory(jobs, tmp_path):
    run, prompt, _, _ = jobs
    cwd = tmp_path / "temporary"
    cwd.mkdir()
    args = {"command": ["true"], "cwd": str(cwd)}
    run("start", **args)
    assert run("wait")["returncode"] == 0
    cwd.rmdir()
    assert run("start", **args, pool=terminal.Terminals())["returncode"] == 0
    prompt.assert_called_once()


@pytest.mark.parametrize("output", [True, False])
def test_intervening_input_invalidates_approval(jobs, output):
    run, prompt, _, _ = jobs
    run("start", command=["cat"], interactive=True)
    for _ in range(100):
        if next(iter(jobs[3].jobs.values())).input_fd is not None:
            break
        time.sleep(0.01)

    def answer_directly(*_):
        prompt.side_effect = None
        if output:
            next(iter(jobs[3].jobs.values())).append("Next question?")
        else:
            run("send", text="manual", revision=run("read")["revision"])

    prompt.side_effect = answer_directly
    with pytest.raises(ValueError, match="Input changed"):
        run("send", text="stale", revision=run("read")["revision"])
    run("close")
    assert "stale" not in run("wait")["output"]
