"""Conversation-scoped processes owned by a single service or interactive CLI."""

import codecs
import errno
import hashlib
import json
import os
import re
import select
import signal
import subprocess
import sys
import termios
import threading
import time
from contextlib import ExitStack, contextmanager, suppress

import pyte

from reflexio_agent.tools import host
from reflexio_agent.tools.shell import kill_command

HISTORY = 65536
PAGE = 8192
DEADLINE = 900


def receipt(session, name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name):
        raise ValueError("Use a lowercase job id of 1–64 letters, digits, underscores or hyphens.")
    return session.path / f"terminal-{name}.json"


def saved(path, fingerprint=None):
    result = json.loads(path.read_text())
    if fingerprint and result["fingerprint"] != fingerprint:
        raise ValueError("Job id already used for another command.")
    result.pop("fingerprint")
    if result["status"] == "running":
        result["status"] = "unknown"
    return result


def stop_session(process):
    """The command owns a new POSIX session, including shell job-control groups."""
    kill_command(process)
    # A group can outlive both the session leader and its own leader. Check
    # session membership on a live member rather than relying on parent PIDs.
    try:
        pids = subprocess.check_output(
            ["/bin/ps", "-x", "-o", "pid="], timeout=2, stderr=subprocess.DEVNULL
        )
    except (OSError, subprocess.SubprocessError):
        return
    for pid in pids.split():
        if pid.isdigit():
            with suppress(ProcessLookupError, PermissionError):
                if os.getsid(int(pid)) == process.pid:
                    group = os.getpgid(int(pid))
                    if group > 1 and group != process.pid and os.getsid(int(pid)) == process.pid:
                        os.killpg(group, signal.SIGKILL)


class Job:
    def __init__(self, session, name, details, env, fingerprint, check):
        self.session = session
        self.path = receipt(session, name)
        self.details = details
        self.env = env
        self.check = check
        self.fingerprint = fingerprint
        self.state: dict = dict(
            job=name,
            executable=os.path.basename(details["commands"][0][0]),
            status="running",
            interactive=details["interactive"],
        )
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.buffer = ""
        self.cursor = 0
        self.input_fd = None
        self.prompt_revision = 0
        self.stop = threading.Event()
        self.interrupt = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def persist(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(self.state, fingerprint=self.fingerprint)))
        tmp.replace(self.path)

    def start(self):
        # Reserve before spawn, including across independent CLI and service processes.
        with self.session.writer:
            self.session.ensure_available()
            if self.path.exists():
                raise ValueError("Job already reserved. Read its status.")
            self.persist()
        self.thread.start()

    def run(self):
        status, code = "failed", None
        try:
            with ExitStack() as stack:
                argv = self.details["commands"][0]
                stdin, stdout = subprocess.DEVNULL, subprocess.PIPE
                master = slave = -1
                interactive = self.state["interactive"]
                if interactive:
                    self.env["TERM"] = "xterm-256color"
                    master, slave = os.openpty()
                    stack.callback(os.close, master)
                    termios.tcsetwinsize(slave, (24, 80))
                    stdin = stdout = slave
                    # Establish a controlling terminal outside the threaded parent.
                    argv = [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        "-c",
                        "import fcntl,os,sys,termios;fcntl.ioctl(0,termios.TIOCSCTTY,0);"
                        "os.execv(sys.argv[1],sys.argv[1:])",
                        *argv,
                    ]
                try:
                    process = subprocess.Popen(
                        argv,
                        cwd=self.details["cwd"],
                        env=self.env,
                        stdin=stdin,
                        stdout=stdout,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
                finally:
                    if interactive:
                        os.close(slave)
                with process:
                    try:
                        if interactive:
                            fd = master
                            with self.lock:
                                self.input_fd = fd
                        else:
                            assert process.stdout
                            fd = process.stdout.fileno()
                        os.set_blocking(fd, False)
                        status = self.drain(process, fd)
                    finally:
                        with self.lock:
                            self.input_fd = None
                        # Descendants may outlive the leader after redirecting their output.
                        stop_session(process)
                        code = process.wait()
        except OSError as exc:
            self.append(str(exc))
        finally:
            with self.lock:
                self.state.update(status=status, returncode=code)
                with suppress(OSError), self.session.writer:
                    self.session.ensure_available()
                    self.persist()
            self.done.set()

    def append(self, text):
        with self.lock:
            self.buffer = (self.buffer + text)[-HISTORY:]
            self.cursor += len(text)
            if text:
                self.prompt_revision += 1

    def drain(self, process, fd):
        deadline = time.monotonic() + DEADLINE
        decoder = codecs.getincrementaldecoder("utf8")("replace")
        poller = select.poll()
        poller.register(fd, select.POLLIN)
        eof = False
        # A descendant can keep the pipe open after the command exits. Drain
        # already buffered bytes, bounding even a continuously writing child.
        remaining = 1 << 20
        while True:
            exited = process.poll() is not None
            if exited and (eof or not remaining or not poller.poll(0)):
                self.append(decoder.decode(b"", final=True))
                return "completed" if process.returncode == 0 else "failed"
            try:
                self.check()
                self.session.ensure_available()
            except OSError:
                return "interrupted"
            if time.monotonic() >= deadline:
                return "timed_out"
            if self.stop.is_set():
                return "interrupted"
            if self.interrupt.is_set() and not exited:
                # Ctrl-C follows terminal job control, including foreground groups
                # created by an interactive shell. Pipes have no terminal driver.
                if self.state["interactive"]:
                    os.write(fd, b"\x03")
                else:
                    os.killpg(process.pid, signal.SIGINT)
                self.interrupt.clear()
            if eof:
                time.sleep(0.05)
            elif poller.poll(50):
                try:
                    chunk = os.read(fd, min(65536, remaining))
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    chunk = b""
                eof = not chunk
                if exited:
                    remaining -= len(chunk)
                self.append(decoder.decode(chunk))

    def read(self, cursor=None, limit=PAGE):
        with self.lock:
            oldest = self.cursor - len(self.buffer)
            tail = cursor is None
            if cursor is None:
                cursor = max(0, self.cursor - limit)
            if type(cursor) is not int or not 0 <= cursor <= self.cursor:
                raise ValueError("Invalid output cursor")
            start = max(cursor, oldest)
            text = self.buffer[start - oldest : start - oldest + limit]
            return {
                **self.state,
                "output": text,
                "cursor": start + len(text),
                "oldest": oldest,
                "latest": self.cursor,
                "revision": self.prompt_revision
                if tail or (text and start + len(text) == self.cursor)
                else None,
                "truncated": cursor < oldest or tail and start > 0,
            }

    def screen(self):
        if not self.state["interactive"]:
            raise ValueError("Only interactive jobs have a screen.")
        frame = pyte.Screen(80, 24)
        with self.lock:
            text, status = self.buffer, self.state.copy()
            revision, cursor = self.prompt_revision, self.cursor
        # Replay a bounded snapshot. Incomplete history may lack earlier cursor movements.
        pyte.Stream(frame).feed(text)
        return {
            **status,
            "output": "\n".join(line.rstrip() for line in frame.display).rstrip(),
            "source": "screen",
            "revision": revision,
            "truncated": cursor > len(text),
        }

    def check_input(self, revision):
        if revision != self.prompt_revision:
            raise ValueError(
                "Input changed. Check the new prompt, clear your draft and enter a new answer."
            )
        if self.input_fd is None or self.stop.is_set():
            raise ValueError("Interactive terminal unavailable.")

    def send(self, text, revision):
        data = text.encode() + b"\n"
        with self.lock:
            self.check_input(revision)
            assert self.input_fd is not None
            try:
                written = os.write(self.input_fd, data)
            except OSError as exc:
                raise ValueError("Terminal input unavailable.") from exc
            self.prompt_revision += 1
            if written != len(data):
                raise ValueError("Partial input. Inspect output before continuing.")


class Terminals:
    def __init__(self):
        self.jobs: dict[tuple[str, str], Job] = {}
        self.lock = threading.Lock()
        self.closed = False

    @contextmanager
    def managed(self):
        # SIGTERM normally skips Python cleanup and strands detached process groups.
        def terminate(signum, frame):
            raise SystemExit(128 + signum)

        with ExitStack() as stack:
            if threading.current_thread() is threading.main_thread():
                previous = signal.signal(signal.SIGTERM, terminate)
                stack.callback(signal.signal, signal.SIGTERM, previous)
            stack.callback(self.close)
            yield self

    def close(self):
        with self.lock:
            self.closed = True
            for job in self.jobs.values():
                job.stop.set()
        for job in self.jobs.values():
            job.thread.join()

    def running_sessions(self) -> set[str]:
        with self.lock:
            return {sid for (sid, _), job in self.jobs.items() if not job.done.is_set()}

    def working(self):
        return bool(self.running_sessions())

    def snapshots(self, session):
        with self.lock:
            return [
                job.read(limit=2048)
                for (identity, _), job in self.jobs.items()
                if identity == session.id
            ]

    def execute(self, session, args, approve, check, manual):
        action = args["action"]
        if "cursor" in args and action not in {"read", "wait"}:
            raise ValueError("Only read and wait accept a cursor.")
        if action == "list":
            rows = {row["job"]: row for row in self.snapshots(session)}
            with session.writer:
                files = sorted(
                    session.path.glob("terminal-*.json"),
                    key=lambda path: path.stat().st_mtime,
                    reverse=True,
                )
                for path in files[:16]:
                    record = saved(path)
                    rows.setdefault(record["job"], record)
            return [{k: v for k, v in row.items() if k != "output"} for row in rows.values()]
        name = args["job"]
        path = receipt(session, name)
        key = (session.id, name)
        if action == "start":
            request = {
                "commands": [args["command"]],
                **({"cwd": args["cwd"]} if "cwd" in args else {}),
            }
            interactive = args.get("interactive", False)
            if type(interactive) is not bool:
                raise ValueError("interactive must be boolean")
            fingerprint = hashlib.sha256(json.dumps([request, interactive]).encode()).hexdigest()
            if path.exists():
                with session.writer:
                    previous = saved(path, fingerprint)
                with self.lock:
                    return self.jobs[key].read() if key in self.jobs else previous
            details, env = host.prepare(request)
            details.update(interactive=interactive, job=name, seconds=DEADLINE)
            approve(details, check)
            check()
            with self.lock:
                if self.closed:
                    raise ValueError("Service shutting down")
                if len(self.jobs) >= 16:
                    expired = next((k for k, j in self.jobs.items() if j.done.is_set()), None)
                    if expired is None:
                        raise ValueError("Terminal capacity reached")
                    del self.jobs[expired]
                job = Job(session, name, details, env, fingerprint, check)
                job.start()
                self.jobs[key] = job
                return job.read()
        with self.lock:
            job = self.jobs.get(key)
        if not job:
            if action in ("read", "wait") and path.exists():
                with session.writer:
                    return saved(path)
            raise ValueError("Unknown terminal job")
        if action == "screen":
            return job.screen()
        if action == "wait":
            seconds = args.get("seconds", 10)
            if type(seconds) is not int or not 0 <= seconds <= 60:
                raise ValueError("Wait between 0 and 60 seconds")
            end = time.monotonic() + seconds
            while time.monotonic() < end and not job.done.wait(0.1):
                check()
        elif action in ("interrupt", "close"):
            (job.stop if action == "close" else job.interrupt).set()
            job.done.wait(0.2)
        elif action == "send":
            text = args["text"]
            if not isinstance(text, str) or not text.isprintable() or len(text.encode()) > 512:
                raise ValueError("Enter one printable line of at most 512 bytes.")

            revision = args.get("revision")
            if type(revision) is not int:
                raise ValueError("Read the current prompt and supply its revision with send.")

            def pending():
                check()
                job.check_input(revision)

            pending()
            manual({**job.details, "input": text}, pending)
            pending()
            job.send(text, revision)
        elif action != "read":
            raise ValueError("Unknown terminal operation")
        return job.read(args.get("cursor"))
