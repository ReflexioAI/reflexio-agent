"""Single-file tools run in a fresh offline container with no workspace attached."""

import os
from pathlib import Path

from reflexio_agent.components import target
from reflexio_agent.configuration import home
from reflexio_agent.tools.shell import command, sandbox
from reflexio_agent.tools.workspace import SIZE


def executable(name: str) -> Path:
    # The flat file and legacy <name>/tool.sh cannot occupy the same path.
    path = target("tools", name).parent
    if not path.is_file() or not path.stat().st_mode & 0o111:
        raise ValueError("Expected an executable tools/<name> file")
    if path.stat().st_size > SIZE:
        raise ValueError("Executable exceeds 8 MiB")
    return path


def names():
    for path in sorted((home() / "tools").glob("*")):
        try:
            executable(path.name)
        except (OSError, ValueError):
            continue
        yield path.name


def load(name):
    path = executable(name)
    with open(
        path, "rb", opener=lambda filename, flags: os.open(filename, flags | os.O_NOFOLLOW)
    ) as f:
        return f.read(SIZE + 1)


def run(name, argv, check=None):
    return execute(load(name), argv, check)


def execute(data, argv, check=None):
    if (
        not isinstance(argv, list)
        or len(argv) > 20
        or not all(isinstance(a, str) and len(a) <= 2000 and "\x00" not in a for a in argv)
    ):
        raise ValueError("Supply up to 20 short string arguments")
    with sandbox(executable=True) as container:
        result = command(
            [
                "docker",
                "exec",
                "-i",
                container,
                "sh",
                "-c",
                "cat > /tool/run && chmod 500 /tool/run",
            ],
            stdin=data,
            limit=SIZE,
            timeout=10,
            check=check,
        )
        if result["returncode"]:
            raise ValueError("Could not load executable")
        return command(
            ["docker", "exec", container, "timeout", "-k", "1", "20", "/tool/run", *argv],
            timeout=23,
            check=check,
        )
