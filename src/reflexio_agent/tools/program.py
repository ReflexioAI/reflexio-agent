"""Run Python in an empty Docker sandbox. Only the host can dispatch tool requests."""

import json
import os
import selectors
import subprocess
import time

from reflexio_agent.tools.shell import sandbox

# This interpreter runs only inside the disposable container. Its entire output
# is untrusted, including anything written directly to the protocol stream.
RUNNER = """
import contextlib, json, sys

def send(**message):
    print(json.dumps(message, allow_nan=False), file=sys.__stdout__, flush=True)

def call(tool, **args):
    send(tool=tool, args=args)
    return json.loads(input())

try:
    request = json.loads(input())
    scope = dict(call=call, previous=request['previous'])
    with contextlib.redirect_stdout(sys.stderr):
        exec(request['code'], scope)
    send(result=scope['result'])
except Exception as error:
    send(error=type(error).__name__ + ': ' + str(error)[:300])
"""


def validate(code):
    if not isinstance(code, str) or not code.strip() or len(code) > 16000:
        raise ValueError("Provide 1–16000 characters of Python code.")


def encode(value):
    return json.dumps(value, allow_nan=False).encode() + b"\n"


def exchange(process, payload, check, deadline):
    """Bound both directions, including a guest that stops reading our replies."""
    pending = memoryview(encode(payload))
    line = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdin, selectors.EVENT_WRITE)
        while True:
            check()
            if time.monotonic() >= deadline:
                raise ValueError("Program timed out.")
            if not selector.select(0.1):
                continue
            if pending:
                pending = pending[os.write(process.stdin.fileno(), pending) :]
                if not pending:
                    selector.unregister(process.stdin)
                    selector.register(process.stdout, selectors.EVENT_READ)
                continue
            chunk = os.read(process.stdout.fileno(), 16384)
            if not chunk or len(line) + len(chunk) > 16384:
                raise ValueError("Program stopped or exceeded the 16 KiB response limit.")
            line.extend(chunk)
            if b"\n" in chunk:
                try:
                    message = json.loads(line)
                    if not isinstance(message, dict):
                        raise ValueError
                    encode(message)
                    return message
                except (ValueError, RecursionError) as exc:
                    raise ValueError("Invalid program response.") from exc


def drive(process, code, previous, check, execute):
    deadline = time.monotonic() + 25
    payload = {"code": code, "previous": previous}
    for index in range(17):
        message = exchange(process, payload, check, deadline)
        if message.keys() == {"result"}:
            return message["result"]
        if "error" in message:
            raise ValueError(str(message["error"])[:400])
        tool, args = message.get("tool"), message.get("args")
        if (
            tool == "run_tool"
            and isinstance(args, dict)
            and set(args) == {"name", "inputs"}
            and isinstance(args["inputs"], dict)
            and set(args["inputs"]) == {"argv"}
        ):
            args = {"name": args["name"], "argv": args["inputs"]["argv"]}
        if index == 16:
            raise ValueError("Program exceeded 16 tool calls.")
        if not isinstance(args, dict) or not (
            tool in ("read", "list_tools")
            # argv selects the standalone entry point. Never run workspace tools here.
            or (tool == "run_tool" and "argv" in args)
            or (tool == "vault" and args.get("op") in ("read", "list", "search"))
        ):
            raise ValueError(
                "Programs may only read components, list tools, run isolated tools or read notes."
            )
        payload = execute({"tool": tool, "args": args})["result"]
        if tool == "run_tool" and isinstance(payload, dict) and payload.get("returncode"):
            raise ValueError("Standalone tool failed")
        if isinstance(payload, dict) and "error" in payload:
            raise ValueError(str(payload["error"]))


def run(code, previous, check, execute):
    validate(code)
    check()
    with sandbox() as name:
        with subprocess.Popen(
            ["docker", "exec", "-i", name, "python", "-I", "-u", "-c", RUNNER],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as process:
            assert process.stdin and process.stdout
            os.set_blocking(process.stdin.fileno(), False)
            os.set_blocking(process.stdout.fileno(), False)
            try:
                return drive(process, code, previous, check, execute)
            finally:
                process.kill()
