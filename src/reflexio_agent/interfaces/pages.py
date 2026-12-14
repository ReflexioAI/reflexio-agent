"""Installed first-party pages and unprivileged, user-saved HTML documents."""

import hashlib
import json
import os
import re
from functools import cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from filelock import FileLock

from reflexio_agent.configuration import home

BUILTINS = ("dashboard", "tasks", "settings")
SOURCE = Path(__file__).with_name("views")
LIMIT = 500_000


def directory():
    root = home() / "interfaces"
    if root.is_symlink():
        raise ValueError("Choose a local interfaces directory.")
    root.mkdir(exist_ok=True)
    return root


def _write(path: Path, data: bytes):
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(data)
    Path(file.name).replace(path)


@cache
def _index():
    # A lean wheel carries only the release checksums. A source checkout and
    # a self-contained app can derive the same index from their factory files.
    index = SOURCE / "release.json"
    if index.is_file():
        return json.loads(index.read_text())
    return {
        name: {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (SOURCE / name).iterdir()
            if p.suffix in {".js", ".html", ".css"}
        }
        for name in BUILTINS
    }


def _verified(folder: Path, name: str):
    if folder.is_symlink():
        return None
    files = {}
    for filename, checksum in _index()[name].items():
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
        if target.is_symlink() or not target.exists() or target.read_bytes() != data:
            _write(target, data)
    (root / f".{name}.removed").unlink(missing_ok=True)


def initialize():
    root = directory()
    with FileLock(str(root / ".lock")):
        for name in BUILTINS:
            if (SOURCE / name).is_dir() and not _removed(name):
                _install(root, name)


def _removed(name):
    return (home() / "interfaces" / f".{name}.removed").exists()


def enabled(name):
    return not _removed(name) and bool(_verified(directory() / name, name))


def _custom(name):
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", name) or name in BUILTINS:
        raise ValueError("Use a unique lowercase name with letters, digits or hyphens.")
    return directory() / (name + ".html")


def names():
    return [name for name in BUILTINS if enabled(name)] + sorted(
        p.stem
        for p in directory().glob("*.html")
        if not p.is_symlink()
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
                for filename in _index()[name]:
                    (folder / filename).unlink(missing_ok=True)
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
    root = directory()
    pages = {}
    with FileLock(str(root / ".lock")):
        for name in BUILTINS:
            if not _removed(name) and (files := _verified(root / name, name)):
                pages[name] = files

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
