"""User-selected files. Only an explicit content search reads text while listing."""

import base64
import os
import stat
from pathlib import Path

from filelock import FileLock

from reflexio_agent.configuration import home, read_config
from reflexio_agent.configuration.setup import write_config
from reflexio_agent.configuration.storage import internal
from reflexio_agent.core import documents
from reflexio_agent.tools import vault

MEDIA = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
}
TEXT = {".txt", ".csv", ".tsv", ".markdown"}
SUPPORTED = (
    set(MEDIA)
    | TEXT
    | documents.BINARY_DOCUMENT_SUFFIXES
    | {".xlsx", ".pptx", ".odt", ".odp", ".ods", ".pages", ".numbers", ".rtf", ".heic"}
)
LIMIT = documents.MAX_DOCUMENT_BYTES
MAX_ENTRIES = 5000
SEARCH_BYTES = 16 * 1024 * 1024


def enabled(scope):
    return bool(scope and read_config().get("notes_files") == scope)


def configure(scope, allow):
    with FileLock(internal(home(), "config.lock")):
        root = vault.selected()
        if not scope or vault.folder_scope(root) != scope:
            raise ValueError("The notes folder changed. Reopen Settings.")
        config = read_config()
        if allow:
            config["notes_files"] = scope
        else:
            config.pop("notes_files", None)
        write_config(config)
        return root


def version(info):
    return vault.revision(
        str((info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)).encode()
    )


def catalog(fd, query, star, *, contents=False):
    items = []
    remaining = MAX_ENTRIES
    terms = query.casefold().split()
    budget = SEARCH_BYTES

    def walk(parent, prefix, depth):
        nonlocal remaining, budget
        with os.scandir(parent) as entries:
            for entry in entries:
                if remaining <= 0:
                    return
                remaining -= 1
                name = entry.name
                if (
                    name.startswith(".")
                    or "\\" in name
                    or os.fsencode(name).decode(errors="ignore") != name
                ):
                    continue
                path = prefix + name
                try:
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode) and depth < 24:
                        child = os.open(name, vault.DIRECTORY, dir_fd=parent)
                        try:
                            walk(child, path + "/", depth + 1)
                        finally:
                            os.close(child)
                        continue
                    ext = Path(name).suffix.lower()
                    if (
                        not stat.S_ISREG(info.st_mode)
                        or info.st_nlink != 1
                        or ext not in SUPPORTED
                        or (not contents and not all(t in path.casefold() for t in terms))
                    ):
                        continue
                    if contents:
                        if ext not in TEXT or not terms or info.st_size > LIMIT:
                            continue
                        if info.st_size > budget:
                            remaining = 0
                            return
                        with os.fdopen(os.open(name, vault.FILE, dir_fd=parent), "rb") as stream:
                            if version(os.fstat(stream.fileno())) != version(info):
                                continue
                            budget -= info.st_size
                            text = stream.read(info.st_size).decode("utf-8", "replace").casefold()
                            if version(os.fstat(stream.fileno())) != version(info):
                                continue
                        if not all(term in text for term in terms):
                            continue
                    items.append(
                        dict(
                            path=path,
                            title=name,
                            modified=info.st_mtime,
                            size=info.st_size,
                            revision=version(info),
                            mime=MEDIA.get(ext, ""),
                            starred=star(path).is_file(),
                        )
                    )
                except OSError:
                    continue

    walk(fd, "", 0)
    return {"items": items, "truncated": not remaining, "limit": LIMIT}


def handle(root, info, args, star, allowed):
    scope = vault.folder_identity(root, info)
    op = args["op"]

    def check():
        if (
            not allowed()
            or not enabled(scope)
            or vault.selected() != root
            or vault.folder_scope(root) != scope
        ):
            raise ValueError("File access changed. Reopen Files.")

    check()
    parts: tuple[str, ...] = (
        vault.note_parts(args["path"]) if op not in {"files", "contents"} else ()
    )
    with vault.directory(root, parts[:-1], expected=info) as fd:
        if not parts:
            result = catalog(fd, args.get("query", ""), star, contents=op == "contents")
            check()
            return result
        name = parts[-1]
        ext = Path(name).suffix.lower()
        if ext not in SUPPORTED:
            raise ValueError("Choose a supported document, image, video or audio file.")
        if op == "import":
            data = base64.b64decode(args["content"], validate=True)
            if not 0 < len(data) <= LIMIT:
                raise ValueError("Choose a non-empty file up to 10 MB.")
            with FileLock(internal(home(), "config.lock")):
                check()
                try:
                    vault.write_note(fd, name, data, 0o600)
                except FileExistsError as exc:
                    raise ValueError("A file with this name already exists.") from exc
            return {}
        with os.fdopen(os.open(name, vault.FILE, dir_fd=fd), "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or version(info) != args.get("revision")
            ):
                raise ValueError("The file changed. Refresh Files.")
            if op == "file_star":
                check()
                favorite = star(args["path"])
                favorite.parent.mkdir(exist_ok=True)
                if args["starred"]:
                    favorite.touch()
                else:
                    favorite.unlink(missing_ok=True)
                return {}
            data = stream.read(LIMIT + 1)
            if len(data) > LIMIT or version(os.fstat(stream.fileno())) != version(info):
                raise ValueError("File changed or exceeds the 10 MB preview limit.")
    text = ""
    if ext in TEXT:
        text = data[:32000].decode("utf-8", errors="replace")
    elif ext in documents.BINARY_DOCUMENT_SUFFIXES:
        try:
            text = documents.extract_text(data, ext)
        except ValueError:
            pass
    check()
    return {"content": base64.b64encode(data).decode(), "text": text}
