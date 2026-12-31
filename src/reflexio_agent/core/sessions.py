import json
import logging
import os
import shutil
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import UUID, uuid4

from filelock import FileLock, Timeout

from reflexio_agent.configuration import home
from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.configuration.storage import internal
from reflexio_agent.core.attachments import ATTACHED, IMAGE_TYPES, MAX_IMAGE_BYTES, image_suffix
from reflexio_agent.tools.workspace import clear_scratch

TITLE_REVISION_FILE = "titles.changed"
# Files that coordinate a live run between processes. Their names are an on-disk protocol.
RUN_LOCK_FILE = "run.lock"
DRAFT_FILE = "partial.txt"
TITLE_FILE = "title.txt"
RUN_COMPLETE = "complete"
CORRECTION = "\n\nUser correction: "
# Older journals store the task envelope in a user event alongside imported data.
TASK_ENVELOPE = "Carry out this delegated task in your workspace. Report the result and evidence. "


def locked_voice_runs(events):
    """Keep ambient speech visible in chat but out of later work and learning."""
    return {
        e["run"]
        for e in events
        if e["kind"] == "started" and isinstance(e["data"], dict) and e["data"].get("locked_voice")
    }


def without_locked_voice(events):
    locked = locked_voice_runs(events)
    return [event for event in events if event["run"] not in locked] if locked else events


def conversation_role(event):
    """Keep corrections distinct in the journal and user-authored in conversation views."""
    return "user" if event["kind"] == "direction" else event["kind"]


def run_completed(event) -> bool:
    """Whether a journal event records a run that finished successfully."""
    return event["kind"] == "finished" and event["data"] == RUN_COMPLETE


def run_failed(event) -> bool:
    """Whether a journal event records a run that ended without completing."""
    return event["kind"] == "finished" and event["data"] != RUN_COMPLETE


def _run_lock(folder: Path, **options) -> FileLock:
    return FileLock(str(folder / RUN_LOCK_FILE), timeout=0, **options)


class Session:
    # Optional in-process wake-up. Other processes still read the same files.
    on_change: Callable[[str], None] | None = None

    def changed(self, kind="draft"):
        if self.on_change:
            self.on_change(kind)

    def __init__(self, identity: str):
        self.id = str(UUID(identity))
        self.path = home() / "sessions" / self.id
        self.ensure_available()
        self.path.mkdir(parents=True, exist_ok=True)
        self.log = self.path / "events.jsonl"
        self.writer = FileLock(str(self.path / "writer.lock"))

    def ensure_available(self):
        if self.path.is_symlink() or (self.path / "deleted").exists():
            raise FileNotFoundError(self.id)

    @contextmanager
    def learning_commit(self):
        with self.writer:
            self.ensure_available()
            yield

    def events(self):
        with self.writer:
            self.ensure_available()
            if not self.log.exists():
                return []
            data = self.log.read_bytes()
            return [json.loads(line) for line in data.split(b"\n")[:-1]]

    def add(self, run: str, kind: str, data, *, generations=None):
        with self.writer:
            events = self.events()
            item = dict(
                schema=1,
                seq=len(events) + 1,
                id=str(uuid4()),
                run=run,
                kind=kind,
                data=data,
                time=time.time(),
            )
            if generations:
                item["generations"] = generations
            with self.log.open("ab+") as stream:
                stream.seek(0)
                existing = stream.read()
                stream.truncate(existing.rfind(b"\n") + 1)
                stream.write((json.dumps(item) + "\n").encode())
                stream.flush()
                os.fsync(stream.fileno())
            if kind == "assistant":
                # Readers must never see a completed answer alongside its draft.
                (self.path / DRAFT_FILE).unlink(missing_ok=True)
            self.changed(kind)
            return item

    def run_lock(self) -> FileLock:
        """Return the cross-process lock that admits one run at a time without waiting."""
        return _run_lock(self.path)

    def reserve_run(self) -> FileLock:
        """Hold the run lock for a run started on another thread; raise Timeout when busy."""
        lock = _run_lock(self.path, thread_local=False)
        lock.acquire()
        return lock

    def close_abandoned_runs(self, history):
        """Close interrupted runs in both the journal and the caller's current snapshot."""
        started = {e["run"] for e in history if e["kind"] == "started"}
        ended = {e["run"] for e in history if e["kind"] == "finished"}
        for abandoned in started - ended:
            history.append(self.add(abandoned, "finished", "Interrupted before completion"))

    def write_draft(self, text: str):
        """Publish the streaming reply so other processes can show it while the run continues."""
        temp = self.path / "partial.tmp"
        temp.write_text(text)
        os.replace(temp, self.path / DRAFT_FILE)
        self.changed()

    def draft(self) -> str | None:
        try:
            return (self.path / DRAFT_FILE).read_text()
        except FileNotFoundError:
            return None

    def clear_draft(self):
        (self.path / DRAFT_FILE).unlink(missing_ok=True)
        self.changed()

    def cancel_latest_run(self, expected: str | None = None):
        """A delayed Stop from another device must never cancel a newer turn."""
        with self.writer:
            for event in reversed(self.events()):
                if event["kind"] == "finished" and event["run"] == expected:
                    return
                if event["kind"] == "started":
                    if expected is None or event["run"] == expected:
                        (self.path / ("cancel-" + event["run"])).touch()
                    return

    def cancelled(self, run: str) -> bool:
        return (self.path / ("cancel-" + run)).exists()

    def has_title(self) -> bool:
        return (self.path / TITLE_FILE).exists()

    def title_lock(self) -> FileLock:
        """Return the lock that lets one worker name this conversation without waiting."""
        return FileLock(str(self.path / "title.lock"), timeout=0)

    def set_title(self, title: str):
        write_title(self.path, title)

    def artifact(self, data: bytes, suffix: str) -> Path:
        folder = self.path / "artifacts"
        folder.mkdir(exist_ok=True)
        path = folder / (uuid4().hex + suffix)
        path.write_bytes(data)
        return path

    def artifact_path(self, name: str) -> Path:
        path = Path(name)
        if path.name != name or path.suffix not in IMAGE_TYPES or UUID(path.stem).hex != path.stem:
            raise ValueError("Invalid attachment.")
        return self.path / "artifacts" / name

    def recent_attachment(self, history, user_runs: set[str]) -> bytes | None:
        for event in reversed(history):
            data = event["data"]
            if event["kind"] != "attachment" or event["run"] not in user_runs:
                continue
            if not isinstance(data, dict) or not isinstance(name := data.get("artifact"), str):
                continue
            try:
                path = self.artifact_path(name)
                if path.is_symlink() or not path.is_file():
                    continue
                with path.open("rb") as file:
                    image = file.read(MAX_IMAGE_BYTES + 1)
                if len(image) <= MAX_IMAGE_BYTES and image_suffix(image) == path.suffix:
                    return image
            except (OSError, ValueError):
                continue
        return None

    def original_document(self, metadata):
        name = metadata.get("original", "")
        path = Path(name)
        if not name:
            return None
        if (
            path.name != name
            or path.suffix not in {".pdf", ".docx"}
            or UUID(path.stem).hex != path.stem
        ):
            raise ValueError("Invalid document.")
        file = self.path / "artifacts" / name
        if file.is_symlink() or not file.is_file():
            return None
        return file

    def retry_document(self, event_id):
        rows = self.events()
        target = next((row for row in rows if row["id"] == event_id), None)
        if target is None:
            return {}
        return next(
            (
                row["data"]
                for row in rows
                if row["run"] == target["run"] and row["kind"] == "document_attachment"
            ),
            {},
        )

    def retry_branch(self, event_id):
        """Fork the conversation immediately before the selected user turn."""
        with self.writer:
            events = self.events()
            target = next(
                (
                    e
                    for e in events
                    if e["id"] == event_id and (e["kind"] == "assistant" or run_failed(e))
                ),
                None,
            )
            if target is None:
                raise ValueError("Retry target not found.")
            run = target["run"]
            turn = [e for e in events if e["run"] == run]
            if any(
                e["kind"] == "started"
                and isinstance(e["data"], dict)
                and e["data"].get("voice_task")
                for e in turn
            ):
                raise ValueError("Voice tasks require a fresh spoken instruction.")
            prompt = next((e["data"] for e in turn if e["kind"] == "user"), None)
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("Original prompt not found.")
            changes = [e["data"] for e in turn if e["kind"] == "direction"]
            if changes:
                # Keep the exact file section at the end for extraction and redaction.
                size = self.retry_document(event_id).get("section_size", 0)
                boundary = len(prompt) - size if 0 < size <= len(prompt) else len(prompt)
                if not size:
                    # Inline text attachments carry a tag instead of a byte count.
                    for section in ATTACHED.finditer(prompt):
                        if section.end() == len(prompt):
                            boundary = len(prompt[: section.start()].removesuffix("\n\n"))
                corrections = "".join(CORRECTION + text for text in changes)
                prompt = prompt[:boundary] + corrections + prompt[boundary:]

            image = next(
                (
                    self.artifact_path(e["data"]["artifact"]).read_bytes()
                    for e in turn
                    if e["kind"] == "attachment"
                ),
                None,
            )
            branch_id = str(uuid4())
            with TemporaryDirectory(dir=self.path.parent.parent) as tmp:
                branch = Path(tmp) / branch_id
                files = branch / "artifacts"
                files.mkdir(parents=True)
                with (branch / "events.jsonl").open("w", encoding="utf-8") as journal:
                    seq = 0
                    for event in events:
                        if event["run"] == run:
                            break
                        if event["kind"] in {"local_result", "specialist_check"}:
                            continue  # Keep local outputs and receipts in their original chat.
                        data = event["data"]
                        if event["kind"] == "document_attachment":
                            original = self.original_document(data)
                            if original:
                                shutil.copyfile(original, files / original.name)
                        if event["kind"] in {"attachment", "tool_result"} and isinstance(
                            data, dict
                        ):
                            result = data.get("result", data)
                            if isinstance(result, dict) and isinstance(result.get("artifact"), str):
                                source = self.artifact_path(result["artifact"])
                                if source.is_file():
                                    shutil.copyfile(source, files / source.name)
                        seq += 1
                        journal.write(json.dumps({**event, "seq": seq}) + "\n")
                branch.rename(self.path.parent / branch_id)
            return Session(branch_id), prompt, image


def _snippet(message: str, folded: str, words: list[str]) -> str:
    """Return up to 180 characters of a message, starting shortly before the first match."""
    found = min((index for word in words if (index := folded.find(word)) >= 0), default=0)
    # casefold() can lengthen characters (ß becomes ss), so map the folded offset back.
    origin = [index for index, char in enumerate(message) for _ in char.casefold()]
    position = origin[found] if found < len(origin) else 0
    start = max(0, position - 60)
    text = message[start : start + 180]
    return ("…" if start else "") + text + ("…" if start + 180 < len(message) else "")


def sidebar_sessions(
    query: str = "", *, include_updated: bool = False, include_preview: bool = False
):
    needle = query.strip().casefold()
    # A chat matches when every word appears somewhere in its title or messages.
    words = list(dict.fromkeys(needle.split()))
    root = home()
    rows = []
    for folder in (root / "sessions").glob("*"):
        try:
            if str(UUID(folder.name)) != folder.name or folder.is_symlink() or not folder.is_dir():
                continue
        except ValueError:
            continue
        if (folder / "deleted").exists() or (not needle and (folder / "archived").exists()):
            continue
        try:
            title = (folder / TITLE_FILE).read_text(encoding="utf-8")
        except FileNotFoundError:
            title = None
        snippet = None
        first_message = None
        stopped = False
        # The preview is the user's opening message, never a setup error or other status event.
        opening = None
        found: set[str] = set()
        try:
            with (folder / "events.jsonl").open("rb") as journal:
                updated = os.fstat(journal.fileno()).st_mtime_ns
                for line in journal:
                    if not line.endswith(b"\n"):
                        break  # A turn may still be appending its last event.
                    event = json.loads(line)
                    kind, data = event["kind"], event["data"]
                    if kind == "started" and isinstance(data, dict):
                        data = data.get("command")
                    elif kind not in {
                        "user",
                        "direction",
                        "assistant",
                        "notice",
                    } and not run_failed(event):
                        continue
                    if not isinstance(data, str) or not (message := " ".join(data.split())):
                        continue
                    if run_failed(event):
                        stopped = True
                    elif first_message is None:
                        first_message = message[:100]
                    if opening is None and kind == "user":
                        opening = message[:100]
                    if needle:
                        folded = message.casefold()
                        hits = {word for word in words if word in folded}
                        if hits and snippet is None:
                            snippet = _snippet(message, folded, words)
                        found |= hits
                    if needle and snippet is not None and len(found) == len(words):
                        break
                    if not needle and (
                        opening is not None or (first_message and not include_preview)
                    ):
                        break
        except FileNotFoundError:
            continue
        if first_message is None and not stopped:
            continue
        title = title or first_message or "Conversation"
        if needle and not all(word in found or word in title.casefold() for word in words):
            continue
        rows.append(
            (
                updated,
                {
                    "id": folder.name,
                    "title": title,
                    **({"updated_ms": updated // 1_000_000} if include_updated else {}),
                    **({"snippet": snippet} if snippet else {}),
                    # Without a query, the opening message tells apart chats with similar titles.
                    **(
                        {"preview": opening}
                        if include_preview and not needle and opening and opening != title
                        else {}
                    ),
                    "pinned": (internal(root, "pins") / folder.name).is_file(),
                },
            )
        )
    return [row for _, row in sorted(rows, key=lambda pair: pair[0], reverse=True)]


def pin_session(identity, pinned):
    if not isinstance(identity, str) or not isinstance(pinned, bool):
        raise ValueError("Expected a session ID and pin state.")
    identity = str(UUID(identity))
    root = home()
    if not (root / "sessions" / identity).is_dir():
        raise FileNotFoundError(identity)
    marker = internal(root, "pins") / identity
    if pinned:
        marker.parent.mkdir(exist_ok=True)
        marker.touch()
    else:
        marker.unlink(missing_ok=True)


def write_title(folder, title):
    with NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8", delete=False) as tmp:
        tmp.write(title)
    Path(tmp.name).replace(folder / TITLE_FILE)
    internal(folder.parent.parent, TITLE_REVISION_FILE).touch()


def change_session(identity, action, title=None):
    if not isinstance(identity, str):
        raise ValueError("Expected a session ID.")
    if identity != str(UUID(identity)):
        raise ValueError("Expected a canonical session ID.")
    folder = home() / "sessions" / identity
    if folder.is_symlink() or not folder.is_dir():
        raise FileNotFoundError(identity)
    with _run_lock(folder), FileLock(str(folder / "writer.lock")):
        if action != "delete" and (folder / "deleted").exists():
            raise FileNotFoundError(identity)
        if action == "rename":
            if not isinstance(title, str) or not 1 <= len(title.strip()) <= 100:
                raise ValueError("Use a title between 1 and 100 characters.")
            write_title(folder, title.strip())
        elif action == "archive":
            (folder / "archived").touch()
            pin_session(identity, False)
        elif action == "unarchive":
            (folder / "archived").unlink(missing_ok=True)
        elif action == "delete":
            workspaces = internal(home(), "workspaces")
            items = (workspaces / identity, workspaces / (identity + ".previous"))
            if workspaces.is_symlink():
                if any(item.exists() or item.is_symlink() for item in items):
                    raise ValueError(
                        "Move the chat workspace to a local directory before deleting it."
                    )
                items = ()
            pin_session(identity, False)
            pending = folder / "delete-pending"
            pending.touch()
            PermissionRules(home()).forget_session(identity)
            (folder / "deleted").touch()
            for item in folder.iterdir():
                if item.name in {RUN_LOCK_FILE, "writer.lock", "deleted", "delete-pending"}:
                    continue
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item)
                else:
                    item.unlink()
            for item in items:
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item)
                else:
                    item.unlink(missing_ok=True)
            pending.unlink()
        else:
            raise ValueError("Unknown conversation action.")


def resume_deletions():
    for marker in (home() / "sessions").glob("*/delete-pending"):
        try:
            change_session(marker.parent.name, "delete")
        except (ValueError, OSError):
            logging.getLogger(__name__).warning("Could not finish deleting %s", marker.parent.name)


def reap_scratch():
    for scratch in (home() / "sessions").glob("*/scratch"):
        folder = scratch.parent
        try:
            if str(UUID(folder.name)) != folder.name or folder.resolve() != folder:
                continue
            with _run_lock(folder):
                clear_scratch(folder)
        except (Timeout, ValueError):
            continue
        except OSError:
            logging.getLogger(__name__).warning("Could not clean scratch files for %s", folder.name)
