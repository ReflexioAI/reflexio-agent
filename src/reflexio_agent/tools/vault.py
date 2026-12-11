"""Access Markdown notes in the folder selected by the host user."""

import hashlib
import os
import stat
from contextlib import contextmanager, suppress
from pathlib import Path, PurePosixPath
from uuid import uuid4

from filelock import FileLock

from reflexio_agent.configuration import home, read_config
from reflexio_agent.configuration.setup import write_config

MAX_NOTE_BYTES = 256_000
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def selected() -> Path | None:
    path = read_config().get("vault_path")
    return Path(path) if isinstance(path, str) and path else None


def configure(action: str, path: str = "") -> Path | None:
    workspace = home()
    with FileLock(str(workspace / "config.lock")):
        config = read_config()
        if action == "disconnect":
            config.pop("vault_path", None)
            write_config(config)
            return None
        if action == "create":
            root = workspace / "vault"
            root.mkdir(mode=0o700, exist_ok=True)
        elif action == "connect":
            candidate = Path(os.path.expanduser(path.strip())) if isinstance(path, str) else Path()
            if not candidate.is_absolute():
                raise ValueError("Enter an absolute folder path.")
            try:
                root = candidate.resolve(strict=True)
            except RuntimeError as exc:
                raise ValueError("Could not open or save that vault folder.") from exc
        else:
            raise ValueError("Choose a vault action.")
        user_home = Path.home().resolve()
        default = workspace / "vault"
        # Filesystem identity also recognizes aliases on case-insensitive volumes.
        contains_home = any(
            root.samefile(parent)
            for directory_path in (user_home, workspace)
            for parent in (directory_path, *directory_path.parents)
        )
        inside_workspace = any(workspace.samefile(parent) for parent in root.parents)
        if contains_home or (
            inside_workspace
            and (not default.is_dir() or default.is_symlink() or not root.samefile(default))
        ):
            raise ValueError("Choose a dedicated folder for your notes.")
        with directory(root):
            pass
        config["vault_path"] = str(root)
        write_config(config)
        return root


@contextmanager
def directory(root: Path, parts: tuple[str, ...] = (), *, create=False):
    """Open each directory relative to its parent, without following links."""
    fd = os.open(root.anchor, DIRECTORY)
    try:
        for index, part in enumerate((*root.parts[1:], *parts)):
            if create and index >= len(root.parts) - 1:
                with suppress(FileExistsError):
                    os.mkdir(part, mode=0o700, dir_fd=fd)
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def note_parts(path):
    if not isinstance(path, str):
        raise ValueError("Use a vault-relative path.")
    parts = tuple(path.split("/"))
    if any(not part or part.startswith(".") or "\\" in part for part in parts):
        raise ValueError("Use a vault-relative path without hidden folders or files.")
    return parts


def markdown(name: str) -> bool:
    return PurePosixPath(name).suffix.lower() == ".md"


def list_entries(fd, offset):
    if type(offset) is not int or offset < 0:
        raise ValueError("Offset must be a nonnegative integer.")
    with os.scandir(fd) as entries:
        visible = sorted(
            (entry.name, "folder" if entry.is_dir(follow_symlinks=False) else "note")
            for entry in entries
            if not entry.name.startswith(".")
            and (
                entry.is_dir(follow_symlinks=False)
                or (markdown(entry.name) and entry.is_file(follow_symlinks=False))
            )
        )
    limit = offset + 200
    return {
        "entries": [{"name": name, "type": kind} for name, kind in visible[offset:limit]],
        "next_offset": limit if limit < len(visible) else None,
    }


def read_note(fd, name):
    with os.fdopen(os.open(name, FILE, dir_fd=fd), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Choose a regular Markdown note.")
        content = stream.read(MAX_NOTE_BYTES + 1)
    if len(content) > MAX_NOTE_BYTES:
        raise ValueError("The note exceeds the 256 KB limit.")
    return content, info.st_mode


def revision(content):
    return hashlib.sha256(content).hexdigest()


def write_note(fd, name, content, mode, *, expected):
    temporary = f".reflexio-{uuid4().hex}.tmp"
    try:
        with os.fdopen(
            os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd), "wb"
        ) as stream:
            stream.write(content)
            os.fchmod(stream.fileno(), stat.S_IMODE(mode) & 0o777)
        if expected is None:
            os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
        else:
            current, _ = read_note(fd, name)
            if revision(current) != expected:
                raise ValueError("The note changed. Read it again before editing.")
            os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
    finally:
        with suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=fd)


def execute(root: Path, args: dict) -> dict:
    with FileLock(str(home() / "config.lock")):
        if selected() != root:
            raise ValueError("The vault selection changed. Start a new turn.")
        return operate(root, args)


def operate(root: Path, args: dict) -> dict:
    op, path = args["op"], args.get("path", "")
    if op == "list":
        with directory(root, note_parts(path) if path != "" else ()) as fd:
            return list_entries(fd, args.get("offset", 0))
    if op not in {"read", "create", "update", "delete"}:
        raise ValueError("Choose list, read, create, update, or delete.")
    *parents, name = note_parts(path)
    if not markdown(name):
        raise ValueError("Choose a Markdown note ending in .md.")
    new = b""
    if op in {"create", "update"}:
        if not isinstance(args.get("content"), str):
            raise ValueError("Provide Markdown content as text.")
        new = args["content"].encode("utf-8")
        if len(new) > MAX_NOTE_BYTES:
            raise ValueError("The note exceeds the 256 KB limit.")
    with directory(root, tuple(parents), create=op == "create") as fd:
        if op == "create":
            write_note(fd, name, new, 0o600, expected=None)
            return {"created": path, "revision": revision(new)}
        previous, mode = read_note(fd, name)
        version = revision(previous)
        if op == "read":
            return {"path": path, "content": previous.decode("utf-8"), "revision": version}
        if args.get("revision") != version:
            raise ValueError("The note changed. Read it again before editing or deleting.")
        if op == "update":
            write_note(fd, name, new, mode, expected=version)
            return {"updated": path, "revision": revision(new)}
        destination = uuid4().hex
        with directory(root, (".trash",), create=True) as trash:
            os.mkdir(destination, mode=0o700, dir_fd=trash)
            try:
                target = os.open(destination, DIRECTORY, dir_fd=trash)
                try:
                    current, _ = read_note(fd, name)
                    if revision(current) != version:
                        raise ValueError(
                            "The note changed. Read it again before editing or deleting."
                        )
                    os.rename(name, name, src_dir_fd=fd, dst_dir_fd=target)
                finally:
                    os.close(target)
            except (OSError, ValueError):
                with suppress(OSError):
                    os.rmdir(destination, dir_fd=trash)
                raise
        return {"trashed": path, "destination": f".trash/{destination}/{name}"}
