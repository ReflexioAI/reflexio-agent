"""App-owned paths under the user's profile. Only named legacy entries may move."""

import fcntl
import re
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from filelock import FileLock

_STATE = """
appearance chatgpt-host chrome-paired credentials.changed first-desktop-launch
github-star-seen keep-awake last-agent.url note-stars notifications.json paired-tasks
permissions.json pins profile-view.json service.url share-network task-state.json titles.changed
"""
_LOCKS = """
accounts changes chatgpt-auth chatgpt-host config notifications permissions.json
personal profile-view.json reminders service task-worker tasks
"""
_PATHS = {
    **{name: f"state/{name}" for name in _STATE.split()},
    **{f"{name}.lock": f"locks/{name}.lock" for name in _LOCKS.split()},
    **{name: name for name in ("history", "learning", "workspaces", "runtimes")},
    "voices": "voices",
    ".trash": "trash",
    "usage.sqlite3": "state/usage.sqlite3",
    "memory-search.sqlite3": "indexes/memory-search.sqlite3",
}
_LEGACY_EXCLUDED = {
    "interface-access.json",
    "browser-mode",
    "owner-relay",
    "owner.json",
    "dictation.json",
    "task-suggestions.json",
    "suggest-new-chats",
    "task-hours.json",
    "calendar-accounts.json",
    "calendar-sync.lock",
    "mail-accounts.json",
    "mail-accounts.lock",
}
_PATHS.update({name: f"state/{name}" for name in _LEGACY_EXCLUDED})
for _db in ("usage.sqlite3", "memory-search.sqlite3"):
    for _suffix in ("-shm", "-wal", "-journal"):
        _PATHS[_db + _suffix] = _PATHS[_db] + _suffix


def _directory(path: Path):
    if path.is_symlink():
        raise SystemExit(f"Reflexio needs a local directory at {path}. Move the link aside.")
    if not path.is_dir():
        path.mkdir(mode=0o700, exist_ok=True)


class LegacyBusy(SystemExit):
    """An older process owns the profile."""


@lru_cache(maxsize=32)
def prepare(root: Path):
    """Serialize first access across processes. Interrupted renames resume on startup."""
    base = root / ".internal"
    _directory(base)
    _directory(base / "locks")
    with FileLock(base / "locks/layout.lock"), ExitStack() as held:
        moves = {}
        for source in root.iterdir():
            if source.name in _LEGACY_EXCLUDED:
                continue
            relative = _PATHS.get(source.name)
            if re.fullmatch(r"service-[a-z0-9_]{8}\.log", source.name):
                relative = "logs/" + source.name
            if relative is None:
                continue
            target = base / relative
            _directory(target.parent)
            if source.is_symlink() or target.is_symlink() or target.exists():
                raise SystemExit(
                    f"Cannot move {source} to {target}. Resolve the conflict and retry."
                )
            if source.suffix == ".lock":
                try:
                    lock = held.enter_context(source.open("rb"))
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise LegacyBusy(
                        "Stop the older Reflexio service and close other clients before upgrading."
                    ) from exc
            moves[source] = target
        for source, target in moves.items():
            source.rename(target)
        # Before automatic suggestions, disconnect removed every vault preference.
        # Remember fresh profiles before setup creates an otherwise ambiguous config.
        if not (root / "config.yaml").exists():
            _directory(base / "state")
            (base / "state" / "notes-default-eligible").touch(exist_ok=True)


def can_initialize_notes(root: Path) -> bool:
    return (root / ".internal/state/notes-default-eligible").is_file()


def internal(root: Path, name: str) -> Path:
    """Resolve a known private entry and create only its parent."""
    prepare(root)
    path = root / ".internal" / _PATHS[name]
    _directory(path.parent)
    return path
