"""Installed first-party pages and unprivileged, user-saved HTML documents."""

import hashlib
import json
import os
import re
import sys
from contextlib import suppress
from functools import cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from filelock import FileLock

from reflexio_agent.components.packages import available
from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal

BUILTINS = ("dashboard", "tasks", "notes", "settings")
SOURCE = Path(__file__).with_name("views")
LIMIT = 500_000


def directory():
    root = home() / "interfaces"
    if root.is_symlink():
        raise ValueError("Choose a local interfaces directory.")
    root.mkdir(exist_ok=True)
    return root


def _write(path: Path, data: bytes):
    file = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with file:
            file.write(data)
        Path(file.name).replace(path)
    except OSError:
        Path(file.name).unlink(missing_ok=True)
        raise


@cache
def _index(name):
    # A lean wheel carries only the release checksums. A source checkout and
    # a self-contained app can derive the same index from their factory files.
    index = SOURCE / "release.json"
    if index.is_file():
        release = json.loads(index.read_text())
        files = release.get(name) if isinstance(release, dict) else None
        if not isinstance(files, dict) or not all(
            re.fullmatch(r"[a-z]+\.(html|js|css)", filename)
            and isinstance(checksum, str)
            and re.fullmatch(r"[a-f0-9]{64}", checksum)
            for filename, checksum in files.items()
        ):
            raise ValueError("Invalid interface release index.")
        return files
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (SOURCE / name).iterdir()
        if p.suffix in {".js", ".html", ".css"} and p.is_file()
    }


def _verified(folder: Path, name: str):
    if folder.is_symlink():
        return None
    checksums = _index(name)
    if not {"view.js", "view.css", "page.html", "button.html"} <= checksums.keys():
        return None
    files = {}
    for filename, checksum in checksums.items():
        path = folder / filename
        if path.is_symlink() or not path.is_file():
            return None
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != checksum:
            return None
        files[filename] = data
    return files


def _install(root, name):
    folder = root / name
    if folder.is_symlink():
        raise ValueError("Cannot replace a linked directory.")
    sources = _verified(Path(os.environ.get("REFLEXIO_VIEW_SOURCE", SOURCE)) / name, name)
    if not sources:
        raise ValueError("Restore from the matching release with REFLEXIO_VIEW_SOURCE.")
    folder.mkdir(exist_ok=True)
    for filename, data in sources.items():
        target = folder / filename
        if target.exists() and not target.is_file():
            raise ValueError("Move the conflicting directory or special file before restoring.")
        if target.is_symlink() or not target.exists() or target.read_bytes() != data:
            _write(target, data)
    (root / f".{name}.removed").unlink(missing_ok=True)


def initialize():
    try:
        root = directory()
        with FileLock(str(root / ".lock")):
            for name in BUILTINS:
                try:
                    if (SOURCE / name).is_dir() and not _removed(name):
                        _install(root, name)
                except (OSError, ValueError):
                    print(f"Could not initialize optional page {name}.", file=sys.stderr)
    except (OSError, ValueError):
        print("Optional interfaces directory unavailable.", file=sys.stderr)


def _removed(name):
    return (home() / "interfaces" / f".{name}.removed").exists()


def _installed(name):
    # A missing or damaged page must never block chat, including during an update.
    with suppress(OSError, ValueError):
        if not _removed(name):
            return _verified(directory() / name, name)
    return None


def enabled(name):
    return bool(_installed(name))


def _custom(name):
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", name) or name in BUILTINS:
        raise ValueError("Use a unique lowercase name with letters, digits or hyphens.")
    return directory() / (name + ".html")


def _documents():
    with suppress(OSError, ValueError):
        yield from directory().glob("*.html")


def names():
    return [name for name in BUILTINS if enabled(name)] + sorted(
        p.stem
        for p in _documents()
        if not p.is_symlink()
        and p.is_file()
        and re.fullmatch(r"[a-z][a-z0-9-]{0,47}", p.stem)
        and p.stem not in BUILTINS
    )


def _access():
    path = internal(home(), "interface-access.json")
    if path.is_symlink():
        raise ValueError("Invalid interface access file.")
    with suppress(FileNotFoundError, ValueError):
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            return data
    return {}


def _revision(document):
    return hashlib.sha256(document.encode()).hexdigest()


def personal_names(*, host):
    with FileLock(str(directory() / ".lock")):
        grants = _access()
        return [n for n in names() if n not in BUILTINS and (host or _shared(n, grants))] + [
            "@" + n
            for n, _, revision in available("page")
            if host or grants.get("@" + n) == [revision, True]
        ]


def personal(name, *, host) -> dict:
    """Only the exact document the owner shared may leave the host."""
    with FileLock(str(directory() / ".lock")):
        grants = _access()
        if name.startswith("@"):
            for key, body, revision in available("page"):
                if name == "@" + key:
                    shared = grants.get(name) == [revision, True]
                    if not host and not shared:
                        raise ValueError("Interface unavailable.")
                    return dict(
                        document=body,
                        revision=revision,
                        shared=shared,
                        interactive=True,
                        package=True,
                    )
        document = custom(name)
        revision = _revision(document)
        shared = grants.get(name) == [revision, True]
        if not host and not shared:
            raise ValueError("Interface unavailable.")
        return dict(
            document=document,
            revision=revision,
            shared=shared,
            interactive=shared or grants.get(name) == [revision, False],
        )


def _shared(name, grants):
    with suppress(OSError, ValueError):
        if name in grants:
            return grants[name] == [_revision(custom(name)), True]
    return False


def change(action, name, document="", *, revision="", shared=False):
    root = directory()
    with FileLock(str(root / ".lock")):
        if name.startswith("@") and action == "share":
            if not any(
                key == name[1:] and current == revision for key, _, current in available("page")
            ):
                raise ValueError("Interface changed. Reopen it.")
            grants = _access()
            grants[name] = [revision, shared]
            _write(internal(home(), "interface-access.json"), json.dumps(grants).encode())
        elif name in BUILTINS:
            if action == "restore":
                _install(root, name)
            elif action == "remove":
                folder = root / name
                if folder.is_symlink():
                    raise ValueError("Cannot remove a linked directory.")
                _write(root / f".{name}.removed", b"")
                for filename in _index(name):
                    path = folder / filename
                    if path.is_symlink() or path.is_file():
                        path.unlink()
                if folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
            else:
                raise ValueError("Choose remove or restore.")
        else:
            path = _custom(name)
            grants = _access()
            data = document.encode()
            if action in {"save", "keep", "update"}:
                if not data.strip() or len(data) > LIMIT:
                    raise ValueError("Choose a nonempty HTML document up to 500 KB.")
                replacing = action == "update" or (action == "save" and revision)
                if not replacing and (path.exists() or path.is_symlink()):
                    raise ValueError("Choose a new name.")
            if action in {"update", "share"} or (action in {"save", "remove"} and revision):
                if revision != _revision(custom(name)):
                    raise ValueError("This interface changed. Reopen it before trying again.")
            if action == "share" and grants.get(name) not in ([revision, True], [revision, False]):
                raise ValueError("Preview and keep this interface before sharing.")
            previous = grants.copy()
            grants.pop(name, None)
            if action in {"save", "keep", "update"}:
                if action != "save":
                    grants[name] = [_revision(document), False]
            elif action == "remove":
                if path.is_symlink() or not path.is_file():
                    raise ValueError("Unavailable page.")
            elif action == "share":
                grants[name] = [revision, shared]
            else:
                raise ValueError("Unknown interface.")
            # Publish the digest grant first under the same lock. A mismatch
            # leaves the old document inert if the process stops between writes.
            access = internal(home(), "interface-access.json")
            if grants != previous:
                _write(access, json.dumps(grants).encode())
            try:
                if action == "remove":
                    path.unlink()
                elif action != "share":
                    _write(path, data)
            except OSError:
                if grants != previous:
                    _write(access, json.dumps(previous).encode())
                raise
    return names()


def custom(name):
    path = _custom(name)
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_nlink != 1
        or path.stat().st_size > LIMIT
    ):
        raise ValueError("Unavailable page.")
    return path.read_bytes().decode()


def render(template: bytes):
    """Never run edited profile files with the privileges of the host UI."""
    pages = {name: files for name in BUILTINS if (files := _installed(name))}

    def slot(match):
        name, part = match[1].decode().split(".")
        return pages.get(name, {}).get(part + ".html", b"")

    html = re.sub(rb"<!-- ([a-z]+\.[a-z]+) -->", slot, template)
    for key, tag, filename in (("scripts", "script", "view.js"), ("styles", "style", "view.css")):
        html = html.replace(
            ("<!-- view " + key + " -->").encode(),
            b"\n".join(
                b"<" + tag.encode() + b">\n" + files[filename] + b"</" + tag.encode() + b">"
                for files in pages.values()
            ),
        )
    return html
