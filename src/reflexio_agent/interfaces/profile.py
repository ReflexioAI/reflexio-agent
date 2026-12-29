"""Project current memory revisions onto Profile. Only presentation choices live here."""

import base64
import hashlib
import json
import subprocess
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4

from filelock import FileLock

from reflexio_agent.components import _replace_text, digest, revisions, save_memory, target, undo
from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.context import Catalog
from reflexio_agent.interfaces.locales import catalogs
from reflexio_agent.memory import parts

NAME = "display-name"
_TRANSLATOR = Path(__file__).with_name("profile-translation")
_translating = Lock()


def translations(records, language: str) -> dict:
    """Translate only existing profile strings, using installed Mac language pairs."""
    if language not in catalogs() or not _TRANSLATOR.is_file():
        return {}
    texts = {}
    for item in records:
        if item["visible"]:
            for text in (item["section"], item["text"]):
                if text and len(text) <= 4000 and len(texts) < 100:
                    texts[text] = None
    if not texts or not _translating.acquire(blocking=False):
        return {}
    try:
        result = subprocess.run(
            [_TRANSLATOR, language],
            input=json.dumps(list(texts)).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=True,
        )
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    finally:
        _translating.release()


class Conflict(ValueError):
    """Another client or a learning pass changed what was on screen."""


def _appearance():
    path = internal(home(), "profile-view.json")
    if path.exists():
        return json.loads(path.read_text())
    return {"avatar": "", "hidden": [], "shown": []}


def _source_sessions(head):
    # IDs come from the journal, never from model output. Don't reopen deleted chats.
    for identity in head.get("journals", []):
        folder = home() / "sessions" / str(UUID(identity))
        if (folder / "events.jsonl").is_file() and not (folder / "deleted").exists():
            yield identity


def _badge():
    path = target("memory", NAME)
    name = path.read_text().strip() if path.is_file() else ""
    return dict(
        name=name[:100],
        avatar=_appearance()["avatar"],
        seed=hashlib.sha256(str(home()).encode()).hexdigest()[:8],
    )


def read(*, badge=False) -> dict:
    if badge:
        return _badge()
    prefs = _appearance()
    catalog = Catalog.load(("memory",))
    head = catalog.lineage.get(("memory", NAME), {})
    records = []
    for key, body in catalog.entries.items():
        _, name = key
        if name == NAME:
            continue
        revision = catalog.lineage[key]
        # The heading and the text are part of the same portable Markdown revision.
        section, text = parts(body)
        visible = name not in prefs["hidden"] and bool(section or name in prefs["shown"])
        records.append(
            dict(
                key=name,
                section=section,
                text=text if visible or len(text) <= 180 else text[:179] + "…",
                revision=revision["revision"],
                sessions=list(_source_sessions(revision)) if visible else [],
                visible=visible,
            )
        )
    return dict(
        name=catalog.entries.get(("memory", NAME), "").strip()[:100],
        revision=head.get("revision", "absent"),
        sessions=list(_source_sessions(head)),
        avatar=prefs["avatar"],
        photoRevision=digest(prefs["avatar"]),
        seed=hashlib.sha256(str(home()).encode()).hexdigest()[:8],
        records=records,
        localTranslation=_TRANSLATOR.is_file(),
    )


def _write(key, revision, authorize, body=None, *, reverse=False):
    if not isinstance(key, str) or not isinstance(revision, str) or not revision:
        raise ValueError("Expected a memory and revision.")
    path = target("memory", key)
    previous = path.read_text() if path.is_file() else None
    if revision == "absent" and previous is not None:
        raise Conflict()
    if body is not None and not 0 < len(body) <= 50000:
        raise ValueError("Invalid memory length")
    try:
        if reverse:
            undo("memory/" + key, generation=revision, authorize=authorize)
        else:
            return save_memory(
                key, body, digest(previous), generation=revision, authorize=authorize
            )
    except ValueError as exc:
        raise Conflict() from exc


def _photo(value):
    prefix = "data:image/png;base64,"
    if (
        not isinstance(value, str)
        or len(value) > 180000
        or value
        and (
            not value.startswith(prefix)
            or not base64.b64decode(value[len(prefix) :], validate=True).startswith(
                b"\x89PNG\r\n\x1a\n"
            )
        )
    ):
        raise ValueError("Invalid avatar image.")
    return value


def _text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("Invalid profile text.")
    return value.strip()


def update(args, *, authorize=lambda: None) -> dict:
    with FileLock(internal(home(), "profile-view.json.lock")):
        authorize()
        action = args.get("action")
        prefs = _appearance()
        key = args.get("key")
        rev = args.get("revision")
        receipt = None
        if action == "identity":
            photo = _photo(args.get("avatar", prefs["avatar"]))
            if "avatar" in args and args.get("photoRevision") != digest(prefs["avatar"]):
                raise Conflict()
            if "name" in args:
                name = _text(args["name"], 100)
                if "\n" in name or "\r" in name:
                    raise ValueError("Expected a single name.")
                if head := _write(NAME, rev, authorize, name or None):
                    receipt = dict(key=NAME, revision=head["revision"])
            prefs["avatar"] = photo
        elif action in ("show", "hide"):
            if not isinstance(key, str) or key == NAME or not rev:
                raise Conflict()
            with FileLock(internal(home(), "changes.lock")):
                authorize()
                path = target("memory", key)
                if (
                    not path.is_file()
                    or revisions.observe("memory", key, path.read_text()).get("revision") != rev
                ):
                    raise Conflict()
                for choice, enabled in (("hidden", action == "hide"), ("shown", action == "show")):
                    keys = set(prefs[choice])
                    (keys.add if enabled else keys.discard)(key)
                    prefs[choice] = sorted(keys)
        elif action == "undo":
            _write(key, rev, authorize, reverse=True)
        elif action in ("add", "edit", "forget"):
            if action == "add":
                key, rev = "personal-" + uuid4().hex[:12], "absent"
            body = None
            if action != "forget":
                section = _text(args.get("section", ""), 60)
                text = _text(args.get("text"), 50000)
                if not text or "\n" in section or "\r" in section or key == NAME:
                    raise ValueError("Invalid personal memory.")
                body = f"# {section}\n\n{text}" if section else text
            if head := _write(key, rev, authorize, body):
                receipt = dict(key=key, revision=head["revision"])
        else:
            raise ValueError("Unknown profile action.")
        if prefs != _appearance():
            _replace_text(internal(home(), "profile-view.json"), json.dumps(prefs))
        return dict(**read(), undo=receipt)
