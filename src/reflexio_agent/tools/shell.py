import os
import selectors
import signal
import subprocess
import tempfile
import time
from contextlib import ExitStack
from typing import Any


def command(args: list[str], *, timeout: int, stdin: str | None = None) -> dict[str, Any]:
    """Bound output and host wait time, including tools that spawn subprocesses."""
    output = bytearray()
    error = ""
    with ExitStack() as stack:
        input_file = stack.enter_context(tempfile.TemporaryFile())
        if stdin is not None:
            encoded = stdin.encode()
            if len(encoded) > 65536:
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
            )
        )
        assert process.stdout is not None
        deadline = time.monotonic() + timeout
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    error = "Command timed out"
                    break
                if not selector.select(min(remaining, 0.1)):
                    continue
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    selector.unregister(process.stdout)
                    break
                output.extend(chunk)
                if len(output) > 65536:
                    del output[65536:]
                    error = "Output exceeded 64 KiB"
                    break
        if error:
            os.killpg(process.pid, signal.SIGKILL)
        try:
            process.wait(timeout=max(0.01, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            error = "Command timed out"
        return {
            "output": output.decode(errors="replace"),
            "returncode": -1 if error else process.returncode,
            "exception_info": error,
        }


def shell(workspace, script):
    # Only an agent-owned scratch directory is mounted into the ephemeral container.
    workspace.mkdir(exist_ok=True)
    workspace.chmod(0o777)
    return command(
        [
            "docker",
            "run",
            "--rm",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=65534:65534",
            "--cpus=1",
            "--memory=256m",
            "--pids-limit=64",
            "--tmpfs=/tmp:size=32m",
            "--mount",
            f"type=bind,src={workspace},dst=/work",
            "-w",
            "/work",
            "python:3.12-slim",
            "timeout",
            "25",
            "bash",
            "-c",
            script,
        ],
        timeout=30,
    )
