"""One standard record per file, with the same safe updates and recovery as Notes."""

import os
from pathlib import Path
from typing import Any

import vobject
from filelock import FileLock

from reflexio_agent.configuration import home
from reflexio_agent.configuration.permissions import COLLECTIONS
from reflexio_agent.configuration.storage import internal
from reflexio_agent.tools import vault

LIMIT = 8192


def identity(source, text):
    if COLLECTIONS[source] == ".md":
        return None
    try:
        card: Any
        uid: Any
        (card,) = vobject.readComponents(text, transform=False)
        if source == "contacts":
            if card.name != "VCARD" or not card.fn.value:
                raise ValueError
        else:
            kind = "vevent" if source == "calendar" else "vtodo"
            (entry,) = card.contents[kind]
            if card.name != "VCALENDAR" or set(card.contents) & (
                {"vevent", "vtodo", "vjournal"} - {kind}
            ):
                raise ValueError
            card = entry
        (uid,) = card.contents["uid"]
        if not uid.value.strip():
            raise ValueError
        return uid.value
    except Exception:
        raise ValueError("Provide one calendar event, task or contact with a UID.") from None


def prepare(source, op, args):
    suffix = COLLECTIONS[source]
    name = args.get("id")
    if op == "read" and name is None:
        offset = args.get("offset", 0)
        if type(offset) is not int or offset < 0 or args.keys() - {"op", "source", "offset"}:
            raise ValueError("List files with an optional nonnegative offset.")
        return {"op": "list", "offset": offset}
    if (
        not isinstance(name, str)
        or len(name) > 160
        or not name.lower().endswith(suffix)
        or len(vault.note_parts(name)) != 1
        or not name.isprintable()
    ):
        raise ValueError(f"Choose one filename ending in {suffix}.")
    fields = {"op", "source", "id"}
    record = {"op": op, "path": f"{source}/{name}"}
    if op in ("update", "delete"):
        fields.add("revision")
        record["revision"] = args.get("revision")
    if op in ("create", "update"):
        fields.add("text")
        text = args.get("text")
        if (
            not isinstance(text, str)
            or not text.strip()
            or len(text.encode()) > LIMIT
            or "\0" in text
        ):
            raise ValueError("Provide up to 8 KiB of text.")
        identity(source, text)
        record["content"] = text
    if fields != args.keys():
        raise ValueError(
            "Use id, full text for writes and the last revision for edits or deletion."
        )
    return record


def execute(source, record):
    root = home() / "personal"
    suffix = COLLECTIONS[source]
    with (
        FileLock(internal(home(), "personal.lock")),
        vault.directory(home(), ("personal", source), create=True) as fd,
    ):
        if record["op"] == "list":
            with os.scandir(fd) as files:
                names = sorted(
                    item.name
                    for item in files
                    if item.is_file(follow_symlinks=False)
                    and not item.name.startswith(".")
                    and item.name.lower().endswith(suffix)
                )
            start = record["offset"]
            end = start + 25
            return {"ids": names[start:end], "next_offset": end if end < len(names) else None}
        if record["op"] == "update" and suffix != ".md":
            current, _ = vault.read_note(fd, Path(record["path"]).name)
            if identity(source, current.decode()) != identity(source, record["content"]):
                raise ValueError("Keep the same UID when editing a record.")
        result = vault.operate(root, record, extension=suffix)
        if len(result.get("content", "").encode()) > LIMIT:
            raise ValueError("The record exceeds 8 KiB. Ask for a smaller summary.")
        return result
