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

from reflexio_agent.configuration import home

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


def change(action, name, document=""):
    root = directory()
    with FileLock(str(root / ".lock")):
        if name in BUILTINS:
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
        elif action == "save":
            path = _custom(name)
            data = document.encode()
            if not data.strip() or len(data) > LIMIT or path.exists() or path.is_symlink():
                raise ValueError("Choose a new name and a nonempty HTML document up to 500 KB.")
            _write(path, data)
        elif action == "remove":
            path = _custom(name)
            if path.is_symlink() or not path.is_file():
                raise ValueError("Unavailable page.")
            path.unlink()
        else:
            raise ValueError("Unknown interface.")
    return names()


def custom(name):
    path = _custom(name)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("Unavailable page.")
    return path.read_text()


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
