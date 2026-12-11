"""Bounded workspace transfer used on the host and inside the sandbox."""

import base64
import json
import os
import shutil
import stat
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

SIZE = 8 * 1024 * 1024
COUNT = 512


@contextmanager
def disposable_workspace(source, scratch_root=None):
    if scratch_root is not None:
        if scratch_root.resolve() != scratch_root:
            raise ValueError("Disposable workspaces must use the local session directory")
        scratch_root.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="task-", dir=scratch_root) as scratch:
        path = Path(scratch) / "work"
        path.mkdir()
        if not source.exists():
            source = source.with_name(source.name + ".previous")
        if source.exists():
            restore(path, snapshot(source))
        yield path


def clear_scratch(session_folder):
    scratch = session_folder / "scratch"
    if scratch.is_symlink():
        scratch.unlink()
    elif scratch.is_dir():
        shutil.rmtree(scratch)


def snapshot(root):
    items = {}
    total = 0

    def fail(error):
        raise error

    paths = (
        Path(directory) / name
        for directory, dirs, files in os.walk(root, onerror=fail)
        for name in (*dirs, *files)
    )
    for path in paths:
        name = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if len(items) >= COUNT or len(name) > 1024:
            raise ValueError("Workspace entry limit exceeded")
        if stat.S_ISDIR(mode):
            items[name] = None
        elif stat.S_ISREG(mode):
            with path.open("rb") as f:
                data = f.read(SIZE - total + 1)
            total += len(data)
            if total > SIZE:
                raise ValueError("Workspace size limit exceeded")
            items[name] = [bool(mode & 0o111), base64.b64encode(data).decode()]
        else:
            raise ValueError("Workspace supports regular files and directories")
    return items


def restore(root, items):
    if not isinstance(items, dict) or len(items) > COUNT:
        raise ValueError("Invalid workspace")
    total = 0
    for name, value in items.items():
        path = Path(name)
        if not path.parts or path.is_absolute() or ".." in path.parts or len(name) > 1024:
            raise ValueError("Invalid workspace path")
        dest = root / path
        if value is None:
            dest.mkdir(parents=True, exist_ok=True)
        else:
            executable, encoded = value
            data = base64.b64decode(encoded, validate=True)
            total += len(data)
            if total > SIZE:
                raise ValueError("Workspace exceeds size limit")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as f:
                f.write(data)
            os.chmod(dest, 0o700 if executable else 0o600)


if __name__ == "__main__":
    if sys.argv[1] == "save":
        print(json.dumps(snapshot(Path.cwd())))
    else:
        restore(Path.cwd(), json.load(sys.stdin))
