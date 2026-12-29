"""Access Markdown notes in the folder selected by the host user."""

import errno
import hashlib
import os
import stat
from contextlib import contextmanager, suppress
from pathlib import Path, PurePosixPath
from uuid import uuid4

from filelock import FileLock

from reflexio_agent.configuration import home, read_config
from reflexio_agent.configuration.setup import write_config
from reflexio_agent.configuration.storage import can_initialize_notes, internal

MAX_NOTE_BYTES = 256_000
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
UNSUPPORTED_MODE = {errno.ENOTSUP, errno.ENOSYS, errno.EPERM}
UNSUPPORTED_LINK = UNSUPPORTED_MODE | {errno.EXDEV}


def selected() -> Path | None:
    path = read_config().get("vault_path")
    return Path(path) if isinstance(path, str) and path else None


def automation_enabled(setting: str, root: Path | None = None) -> bool:
    config = read_config()
    path = config.get("vault_path")
    if not isinstance(path, str) or not path or (root is not None and path != str(root)):
        return False
    if setting == "topics" and "notes_topics" not in config:
        # Older profiles may already use the attachment or session-update workflow.
        return "notes_auto_capture" not in config and "notes_auto_update" not in config
    return config.get(f"notes_{setting}") is True


def auto_capture(root: Path | None = None) -> bool:
    return automation_enabled("auto_capture", root)


def set_automation(setting: str, enabled: bool, *, scope=None):
    with FileLock(internal(home(), "config.lock")):
        root = selected()
        if root is None:
            raise ValueError("Choose a notes folder first.")
        if scope is not None and (not scope or scope != folder_scope(root)):
            raise ValueError("The notes folder changed. Reopen Settings.")
        config = read_config()
        if setting == "auto_update":
            config.setdefault("notes_topics", automation_enabled("topics"))
        config[f"notes_{setting}"] = enabled
        write_config(config)


def folder_identity(root, info):
    return revision(f"{root}:{info.st_dev}:{info.st_ino}".encode())


def folder_scope(root):
    if not root:
        return ""
    try:
        info = root.lstat()
    except OSError:
        return ""
    return folder_identity(root, info) if stat.S_ISDIR(info.st_mode) else ""


# Preserve the exact effects of older independent choices until the owner
# chooses a different policy. Only suggestions can update accepted topics.
NOTE_MODES = {
    "manual": (False, False, False),
    "suggest": (True, False, False),
    "follow": (True, False, True),
    "attachments": (False, True, False),
    "sessions": (False, False, True),
    "capture": (False, True, True),
}


def note_mode(root):
    topics = automation_enabled("topics", root)
    flags = (topics, not topics and auto_capture(root), automation_enabled("auto_update", root))
    return next(name for name, values in NOTE_MODES.items() if values == flags)


def set_note_mode(scope, mode):
    if mode not in NOTE_MODES:
        raise ValueError("Choose how to save notes.")
    with FileLock(internal(home(), "config.lock")):
        root = selected()
        if not scope or folder_scope(root) != scope:
            raise ValueError("The notes folder changed. Reopen Settings.")
        config = read_config()
        config["notes_topics"], config["notes_auto_capture"], config["notes_auto_update"] = (
            NOTE_MODES[mode]
        )
        write_config(config)
        return root


def configure(
    action: str,
    path: str = "",
    *,
    exact_path: bool = False,
    initial: bool = False,
    include_files: bool = False,
    expected_scope: str | None = None,
    previous: dict | None = None,
) -> Path | None:
    workspace = home()
    default = workspace / "notes"
    with FileLock(internal(workspace, "config.lock")):
        config = read_config()
        if previous is not None and previous != config:
            raise ValueError("The notes folder changed. Check it again.")
        if config.get("vault_path") and not automation_enabled("topics"):
            config["notes_topics"] = False
        if action == "disconnect":
            # An explicit disconnect must survive a server restart.
            config["vault_path"] = ""
            config.pop("notes_auto_capture", None)
            config.pop("notes_auto_update", None)
            config.pop("notes_semantic", None)
            config.pop("notes_files", None)
            write_config(config)
            return None
        created = None
        if action == "create":
            root = default
            if initial and (
                "vault_path" in config
                or os.path.lexists(default)
                or not can_initialize_notes(workspace)
            ):
                return selected()
            root.mkdir(mode=0o700, exist_ok=not initial)
            created = root.lstat() if initial else None
        elif action == "connect":
            if not isinstance(path, str):
                path = ""
            candidate = Path(os.path.expanduser(path if exact_path else path.strip()))
            if not candidate.is_absolute():
                raise ValueError("Enter an absolute folder path.")
            try:
                root = candidate.resolve(strict=True)
            except RuntimeError as exc:
                raise ValueError("Could not open or save that notes folder.") from exc
        else:
            raise ValueError("Choose a notes folder action.")
        user_home = Path.home().resolve()
        # Filesystem identity also recognizes aliases on case-insensitive volumes.
        contains_home = any(
            root.samefile(parent)
            for directory_path in (user_home, workspace)
            for parent in (directory_path, *directory_path.parents)
        )
        inside_workspace = any(workspace.samefile(parent) for parent in root.parents)
        if contains_home or (
            inside_workspace
            and (default.is_symlink() or not default.is_dir() or not root.samefile(default))
        ):
            raise ValueError("Choose a dedicated folder for your notes.")
        with directory(root, expected=created) as fd:
            scope = folder_identity(root, os.fstat(fd))
        if expected_scope is not None and scope != expected_scope:
            raise ValueError("The selected folder changed. Check it again.")
        if config.get("vault_path") != str(root):
            config.pop("notes_auto_capture", None)
            config.pop("notes_auto_update", None)
            config.pop("notes_semantic", None)
            config.pop("notes_files", None)
            # Only a freshly created private folder or a choice made with the
            # file-access disclosure can widen access. Preserve prior limits.
            if created is not None or include_files:
                config["notes_files"] = scope
        config["vault_path"] = str(root)
        try:
            write_config(config)
        except OSError:
            if created is not None:
                # Only remove the empty folder this attempt created.
                with suppress(OSError):
                    if os.path.samestat(created, root.lstat()):
                        root.rmdir()
            raise
        return root


@contextmanager
def directory(root: Path, parts: tuple[str, ...] = (), *, create=False, expected=None):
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
            if expected is not None and index == len(root.parts) - 2:
                if not os.path.samestat(expected, os.fstat(fd)):
                    raise ValueError("The notes folder changed. Reopen Files.")
        yield fd
    finally:
        os.close(fd)


def note_parts(path):
    if not isinstance(path, str):
        raise ValueError("Use a path relative to the notes folder.")
    parts = tuple(path.split("/"))
    if any(not part or part.startswith(".") or "\\" in part for part in parts):
        raise ValueError("Use a path within the notes folder without hidden folders or files.")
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


def apply_mode(fd, mode):
    try:
        os.fchmod(fd, stat.S_IMODE(mode) & 0o777)
    except OSError as exc:
        if exc.errno not in UNSUPPORTED_MODE:
            raise


@contextmanager
def write_exclusive(fd, name, content, mode):
    permissions = stat.S_IMODE(mode) & 0o777
    file = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, permissions, dir_fd=fd)
    with os.fdopen(file, "wb") as stream:
        identity = os.fstat(stream.fileno())
        try:
            stream.write(content)
            stream.flush()
            apply_mode(stream.fileno(), mode)
        except OSError:
            with suppress(FileNotFoundError):
                current = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if os.path.samestat(identity, current):
                    os.unlink(name, dir_fd=fd)
            raise
        yield stream.fileno()


@contextmanager
def stage_note(fd, content, mode):
    temporary = f".reflexio-{uuid4().hex}.tmp"
    with write_exclusive(fd, temporary, content, mode) as descriptor:
        try:
            yield temporary, descriptor
        finally:
            with suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=fd)


def publish_note(source, staged, fd, name, content, mode, *, descriptor=None):
    identity = os.fstat(descriptor) if descriptor is not None else None
    if identity is not None and not os.path.samestat(
        identity, os.stat(staged, dir_fd=source, follow_symlinks=False)
    ):
        raise OSError(errno.EAGAIN, "The staged note changed before publication.")
    try:
        os.link(staged, name, src_dir_fd=source, dst_dir_fd=fd, follow_symlinks=False)
    except OSError as exc:
        if exc.errno not in UNSUPPORTED_LINK:
            raise
        with write_exclusive(fd, name, content, mode):
            pass
        return False
    if identity is not None and not os.path.samestat(
        identity, os.stat(name, dir_fd=fd, follow_symlinks=False)
    ):
        raise OSError(errno.EAGAIN, "The published note changed. Read it again before editing.")
    return True


def write_note(fd, name, content, mode, *, check=None):
    with stage_note(fd, content, mode) as (staged, descriptor):
        if check:
            check()
        publish_note(fd, staged, fd, name, content, mode, descriptor=descriptor)


def move_revision(root, parents, fd, name, expected, replacement=None):
    try:
        trash = (".internal", "trash") if root == home() else (".trash",)
        return move_to_trash(root, trash, fd, name, expected, replacement)
    except OSError as exc:
        if exc.errno != errno.EXDEV or not parents:
            raise
        return move_to_trash(root, (*parents, ".trash"), fd, name, expected, replacement)


def move_to_trash(root, trash_path, fd, name, expected, replacement):
    # Keep the displaced inode so writes through another editor's open handle
    # remain recoverable even if they arrive after the move.
    destination = uuid4().hex
    recovery = "/".join((*trash_path, destination, name))
    with directory(root, trash_path, create=True) as trash:
        os.mkdir(destination, mode=0o700, dir_fd=trash)
        try:
            with directory(root, (*trash_path, destination)) as target:
                current, _ = read_note(fd, name)
                if revision(current) != expected:
                    raise ValueError("The note changed. Read it again before editing or deleting.")
                os.rename(name, name, src_dir_fd=fd, dst_dir_fd=target)
                try:
                    moved, mode = read_note(target, name)
                except (OSError, ValueError) as exc:
                    raise ValueError(f"Recover the moved note at {recovery}.") from exc
                try:
                    if revision(moved) != expected:
                        write_note(fd, name, moved, mode)
                        raise ValueError(
                            "The note changed. The newer version was restored. "
                            f"A recovery copy is at {recovery}."
                        )
                    if replacement is not None:
                        staged, descriptor, content = replacement
                        try:
                            apply_mode(descriptor, mode)
                            publish_note(fd, staged, fd, name, content, mode, descriptor=descriptor)
                        except OSError as exc:
                            with suppress(OSError):
                                if publish_note(target, name, fd, name, moved, mode):
                                    os.unlink(name, dir_fd=target)
                            raise ValueError(
                                f"Could not publish the edit. If the original is unavailable, "
                                f"recover it at {recovery}."
                            ) from exc
                except OSError as exc:
                    raise ValueError(
                        f"Could not finish the change. Recover the note at {recovery}."
                    ) from exc
        finally:
            # A successful move leaves a recoverable file here.
            with suppress(OSError):
                os.rmdir(destination, dir_fd=trash)
    return recovery


def execute(root: Path, args: dict, *, check=None) -> dict:
    if args["op"] == "search" and selected() == root:
        from reflexio_agent.tools.note_search import inspect_notes

        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Provide a search query.")
        return {"content": inspect_notes(root, lambda index, embed: index.search(query, embed))}
    with FileLock(internal(home(), "config.lock")):
        if selected() != root:
            raise ValueError("The notes folder changed. Start a new turn.")
        # The model reads these messages, so say what to do next instead of quoting errno text.
        try:
            result = operate(root, args, check=check)
            if args["op"] == "delete":
                from reflexio_agent.core import topic_notes

                topic_notes.detach(root, args["path"])
            return result
        except FileExistsError:
            raise FileExistsError(
                "A note already exists at that path. Read it, then use update to change it."
            ) from None
        except FileNotFoundError:
            raise FileNotFoundError(
                "No note or folder exists at that path. List the folder to check its name."
                if root.is_dir()
                else "The notes folder is missing. Choose it again in Settings → Files."
            ) from None
        except OSError as exc:
            if exc.errno not in (errno.ELOOP, errno.ENOTDIR):
                raise
            raise ValueError(
                "Use a regular note inside the notes folder. Links and files used as "
                "folders are not followed."
            ) from None


def operate(root: Path, args: dict, *, extension=".md", check=None) -> dict:
    op, path = args["op"], args.get("path", "")
    if op == "list":
        with directory(root, note_parts(path) if path != "" else ()) as fd:
            return list_entries(fd, args.get("offset", 0))
    if op not in {"read", "create", "update", "delete"}:
        raise ValueError("Choose list, read, create, update, or delete.")
    *parents, name = note_parts(path)
    if not name.lower().endswith(extension):
        raise ValueError("Choose a Markdown note ending in .md.")
    new = b""
    if op in {"create", "update"}:
        if not isinstance(args.get("content"), str):
            raise ValueError("Provide Markdown content as text.")
        new = args["content"].encode("utf-8")
        if len(new) > MAX_NOTE_BYTES:
            raise ValueError("The note exceeds the 256 KB limit.")
    if check:
        check()
    with directory(root, tuple(parents), create=op == "create") as fd:
        if op == "create":
            write_note(fd, name, new, 0o600, check=check)
            return {"created": path, "revision": revision(new)}
        previous, mode = read_note(fd, name)
        version = revision(previous)
        if op == "read":
            return {"path": path, "content": previous.decode("utf-8"), "revision": version}
        if args.get("revision") != version:
            raise ValueError("The note changed. Read it again before editing or deleting.")
        if op == "update":
            with stage_note(fd, new, mode) as (staged, descriptor):
                if check:
                    check()
                recovery = move_revision(
                    root, parents, fd, name, version, (staged, descriptor, new)
                )
            return {"updated": path, "revision": revision(new), "previous_version": recovery}
        if check:
            check()
        recovery = move_revision(root, parents, fd, name, version)
        return {"trashed": path, "destination": recovery}
