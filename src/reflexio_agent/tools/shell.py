import json
import os
import selectors
import shutil
import signal
import subprocess
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from reflexio_agent.tools.workspace import restore, snapshot


def kill_command(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError) as exc:
        # macOS can report EPERM while the group leader is exiting.
        # Try the group first, since children can still be running after its leader exits.
        try:
            process.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            raise exc from None


def command(
    args: list[str],
    *,
    timeout: int,
    stdin: str | bytes | None = None,
    limit=65536,
    tail=False,
    cwd=None,
    env=None,
    check=None,
    on_line=None,
) -> dict[str, Any]:
    """Bound output and host wait time, including tools that spawn subprocesses."""
    output = bytearray()
    start = 0
    truncated = False
    error = ""
    with ExitStack() as stack:
        input_file = stack.enter_context(tempfile.TemporaryFile())
        if stdin is not None:
            encoded = stdin.encode() if isinstance(stdin, str) else stdin
            if len(encoded) > limit:
                raise ValueError("Task input exceeded 64 KiB")
            input_file.write(encoded)
            input_file.seek(0)
        # A regular file avoids blocking a pipe writer before the timeout starts.
        process = stack.enter_context(
            subprocess.Popen(
                args,
                stdin=input_file,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                cwd=cwd,
                env=env,
            )
        )
        assert process.stdout is not None
        deadline = time.monotonic() + timeout
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map() or (check and process.poll() is None):
                if check:
                    try:
                        check()
                    except Exception:
                        kill_command(process)
                        raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    error = "Command timed out"
                    break
                if not selector.get_map():
                    time.sleep(min(remaining, 0.1))
                    continue
                if not selector.select(min(remaining, 0.1)):
                    continue
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    selector.unregister(process.stdout)
                    continue
                output.extend(chunk)
                if on_line:
                    while (end := output.find(b"\n", start)) >= 0:
                        try:
                            on_line(output[start:end].decode(errors="replace"))
                        except Exception:
                            kill_command(process)
                            raise
                        start = end + 1
                if len(output) > limit:
                    if tail:
                        del output[:-limit]
                        truncated = True
                        continue
                    del output[limit:]
                    error = f"Output exceeded {limit // 1024} KiB"
                    break
        if error:
            kill_command(process)
        try:
            process.wait(timeout=max(0.01, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            kill_command(process)
            process.wait()
            error = "Command timed out"
        return {
            **({"truncated": True} if truncated else {}),
            "output": output.decode(errors="replace"),
            "returncode": -1 if error else process.returncode,
            "exception_info": error,
        }


@contextmanager
def sandbox(*, executable=False):
    name = "reflexio-" + uuid4().hex
    # Check the daemon before attempting creation. An offline daemon cannot confirm removal.
    try:
        subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            check=True,
            capture_output=True,
            timeout=10,
        )
    except FileNotFoundError as exc:
        raise ValueError("Install Docker on the agent host to run shell commands.") from exc
    except (subprocess.SubprocessError, OSError) as exc:
        raise ValueError(
            "Cannot reach Docker. Start Docker on the agent host and check daemon access."
        ) from exc
    try:
        subprocess.run(
            [
                "docker",
                "run",
                "--detach",
                "--pull=missing",
                "--name",
                name,
                "--log-driver=none",
                "--network=none",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--user=65534:65534",
                "--cpus=1",
                "--memory=256m",
                "--pids-limit=64",
                "--tmpfs=/tmp:size=32m,nr_inodes=2048",
                *(
                    ["--tmpfs=/tool:exec,size=9m,nr_inodes=4,uid=65534,gid=65534"]
                    if executable
                    else []
                ),
                "--tmpfs=/work:size=16m,nr_inodes=1024,uid=65534,gid=65534",
                "-w",
                "/work",
                "python:3.12-slim",
                "sleep",
                "90",
            ],
            check=True,
            capture_output=True,
            timeout=180,  # Allow the daemon to download the image on first use.
        )
        yield name
    except subprocess.CalledProcessError as exc:
        raise ValueError(
            "Docker could not start the task sandbox. Check the host daemon and "
            "that it can pull python:3.12-slim."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Docker timed out starting the task sandbox.") from exc
    finally:
        try:
            removed = subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError("Docker could not confirm sandbox cleanup") from exc
        if removed.returncode and b"No such container" not in removed.stderr:
            raise RuntimeError("Docker could not confirm sandbox cleanup")


def shell(workspace, script, *, check=None):
    backup = workspace.with_name(workspace.name + ".previous")
    if backup.exists():
        if workspace.exists():
            shutil.rmtree(backup)
        else:
            backup.rename(workspace)
    workspace.mkdir(exist_ok=True)
    initial = snapshot(workspace)
    helper = Path(__file__).with_name("workspace.py").read_text()
    with sandbox() as name:
        transfer = ["docker", "exec", "-i", name, "python", "-I", "-c", helper]
        imported = command(
            [*transfer, "load"], stdin=json.dumps(initial), timeout=10, limit=16 << 20
        )
        if imported["returncode"]:
            raise ValueError("Cannot load task workspace")
        result = command(
            ["docker", "exec", name, "timeout", "-k", "1", "25", "bash", "-c", script],
            timeout=28,
            check=check,
            tail=True,
        )
        if result["exception_info"] or result["returncode"] in (124, 137):
            return result
        exported = command([*transfer, "save"], timeout=10, limit=16 << 20)
        if exported["returncode"]:
            raise ValueError("Cannot save workspace within transfer limits")
        final = json.loads(exported["output"])
        if final == initial:
            return result
        with tempfile.TemporaryDirectory(dir=workspace.parent) as temp:
            stage = Path(temp) / "stage"
            stage.mkdir()
            restore(stage, final)
            for rel, value in final.items():
                if value is not None and initial.get(rel) == value:
                    (stage / rel).unlink()
                    os.link(workspace / rel, stage / rel, follow_symlinks=False)
            if snapshot(workspace) != initial:
                raise ValueError("Workspace changed during execution")
            workspace.rename(backup)
            try:
                stage.rename(workspace)
            except OSError:
                backup.rename(workspace)
                raise
            shutil.rmtree(backup)
        return result
