"""Workspace Notes page over the same Markdown files as the agent."""

import os
import re
import stat
from pathlib import Path
from uuid import UUID

from filelock import FileLock

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.tools import vault

TAG = re.compile(r"(?<!\S)#([\w/-]+)")
LINK = re.compile(
    r"^reflexio_session: ([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$", re.M
)


def split_note(path, text):
    header, boundary, body = text.partition("\n---\n")
    match = LINK.search(header)
    if boundary and header.startswith("---\n") and match:
        identity = match[1]
        if path == f"Reflexio Sessions/{identity}.md" and str(UUID(identity)) == identity:
            return header + boundary, body, identity
    return "", text, ""


def files(root, parts=()):
    with vault.directory(root, parts) as fd:
        with os.scandir(fd) as entries:
            names = sorted(e.name for e in entries if not e.name.startswith("."))
        for name in names:
            path = "/".join((*parts, name))
            try:
                vault.note_parts(path)
                path.encode()
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode) and len(parts) < 64:
                    yield from files(root, (*parts, name))
                elif vault.markdown(name) and stat.S_ISREG(info.st_mode):
                    content, _ = vault.read_note(fd, name)
                    yield path, content.decode(), info.st_mtime
            except (ValueError, OSError):
                continue


def favorite(scope, path):
    return internal(home(), "note-stars") / vault.revision((scope + "/" + path).encode())


def catalog(root, scope, query):
    items = []
    for path, text, modified in files(root):
        if query not in path.casefold() and query not in text.casefold():
            continue
        _, body, source = split_note(path, text.replace("\r\n", "\n"))
        title = Path(path).stem
        if source:
            title = body.lstrip().split("\n", 1)[0].lstrip("# ") or title
        items.append(
            dict(
                path=path,
                title=title[:180],
                preview=" ".join(body[:300].split())[:150],
                tags=sorted(set(TAG.findall(body)))[:100],
                modified=modified,
                starred=favorite(scope, path).is_file(),
            )
        )
    return {"scope": scope, "items": items}


def handle(args):
    root = vault.selected()
    op = args["op"]
    if not root:
        if op == "list":
            return {"items": []}
        raise ValueError("Choose a notes folder first.")
    info = root.stat()
    scope = vault.revision(f"{root}:{info.st_dev}:{info.st_ino}".encode())
    if op == "list":
        return catalog(root, scope, args.get("query", "").strip().casefold())
    if args.get("scope") != scope:
        raise ValueError("The notes folder changed. Reopen Notes.")
    path = args.get("path", "")
    if op == "create":
        return vault.execute(root, args)
    with FileLock(internal(home(), "config.lock")):
        if vault.selected() != root:
            raise ValueError("The notes folder changed. Reopen Notes.")
        current = vault.operate(root, {"op": "read", "path": path})
        text = current["content"]
        header, body, identity = split_note(path, text.replace("\r\n", "\n"))
        if op == "read":
            session = home() / "sessions" / identity
            source = (
                identity
                if identity and session.is_dir() and not (session / "deleted").exists()
                else ""
            )
            return {**current, "content": body, "source": source, "linked": bool(identity)}
        star = favorite(scope, path)
        if op == "star":
            star.parent.mkdir(exist_ok=True)
            if args["starred"]:
                star.touch()
            else:
                star.unlink(missing_ok=True)
            return {}
        if args.get("revision") != current["revision"]:
            raise ValueError("The note changed. Reopen it before editing.")
        if op == "update":
            content = header + args["content"]
            if "\r\n" in text:
                content = content.replace("\n", "\r\n")
            return vault.operate(root, {**args, "content": content})
        if op == "move" and not identity:
            target = args["target"]
            vault.operate(root, {"op": "create", "path": target, "content": text})
            if star.exists():
                star.replace(favorite(scope, target))
        elif op != "delete":
            raise ValueError("Choose a valid note action.")
        result = vault.operate(root, {**args, "op": "delete"})
        star.unlink(missing_ok=True)
        return result
