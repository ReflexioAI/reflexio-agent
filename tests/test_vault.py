import errno
import os

import pytest

from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.configuration.setup import write_config
from reflexio_agent.context import prompt
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.tools import vault

pytestmark = pytest.mark.integration


def test_default_vault_and_note_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    assert vault.selected() is None
    root = vault.configure("create")
    assert root == tmp_path / "agent" / "notes"
    assert root is not None and root.is_dir()
    assert vault.configure("create") == root
    assert vault.selected() == root
    path = "Projects/Plan.md"
    first = vault.execute(root, {"op": "create", "path": path, "content": "# Plan\n"})
    assert vault.execute(root, {"op": "list"}) == {
        "entries": [{"name": "Projects", "type": "folder"}],
        "next_offset": None,
    }
    assert vault.execute(root, {"op": "list", "path": "Projects"})["entries"] == [
        {"name": "Plan.md", "type": "note"}
    ]
    assert vault.execute(root, {"op": "read", "path": path}) == {
        "path": path,
        "content": "# Plan\n",
        "revision": first["revision"],
    }
    with pytest.raises(FileExistsError, match="^A note already exists at that path"):
        vault.execute(root, {"op": "create", "path": path, "content": "Overwrite"})
    with pytest.raises(FileNotFoundError, match="^No note or folder exists at that path"):
        vault.execute(root, {"op": "read", "path": "Projects/Missing.md"})
    with pytest.raises(FileNotFoundError, match="^No note or folder exists at that path"):
        vault.execute(root, {"op": "list", "path": "Missing"})
    note = root / path
    note.write_text("# Edited in Obsidian\n", encoding="utf-8")
    for op in ("update", "delete"):
        with pytest.raises(ValueError, match="note changed"):
            vault.execute(
                root, {"op": op, "path": path, "content": "Stale", "revision": first["revision"]}
            )
    latest = vault.execute(root, {"op": "read", "path": path})
    change = vault.execute(
        root, {"op": "update", "path": path, "content": "Updated", "revision": latest["revision"]}
    )
    assert note.read_text(encoding="utf-8") == "Updated"
    assert (root / change["previous_version"]).read_text(
        encoding="utf-8"
    ) == "# Edited in Obsidian\n"
    removed = vault.execute(root, {"op": "delete", "path": path, "revision": change["revision"]})
    assert not note.exists()
    assert (root / removed["destination"]).read_text(encoding="utf-8") == "Updated"
    assert vault.configure("disconnect") is None
    assert vault.selected() is None
    with pytest.raises(ValueError, match="notes folder changed"):
        vault.execute(root, {"op": "list"})
    assert (root / removed["destination"]).is_file()


def test_saved_notes_folder_remains_readable_without_the_old_default(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    original = tmp_path / "vault"
    original.mkdir()
    (original / "Welcome.md").write_text("My existing note", encoding="utf-8")
    write_config({"vault_path": str(original)})
    assert vault.selected() == original
    assert vault.execute(original, {"op": "read", "path": "Welcome.md"})["content"] == (
        "My existing note"
    )
    assert not (tmp_path / "notes").exists()

    vault.configure("disconnect")
    with pytest.raises(ValueError, match="dedicated"):
        vault.configure("connect", str(original))
    assert vault.configure("create") == tmp_path / "notes"
    assert (original / "Welcome.md").read_text(encoding="utf-8") == "My existing note"


def test_vault_excludes_hidden_files_and_external_links(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = tmp_path / "existing"
    root.mkdir()
    exterior = tmp_path / "Outside.md"
    exterior.write_text("Outside", encoding="utf-8")
    (root / "folder-link").symlink_to(tmp_path, target_is_directory=True)
    (root / "file-link.md").symlink_to(exterior)
    (root / ".obsidian").mkdir()
    (root / ".obsidian" / "settings.md").touch()
    os.link(exterior, root / "hard-link.md")
    os.mkfifo(root / "fifo.md")
    (root / "media.png").touch()
    assert vault.configure("connect", str(root)) == root
    assert vault.execute(root, {"op": "list"})["entries"] == [
        {"name": "hard-link.md", "type": "note"}
    ]
    for name in ("../Outside.md", str(exterior), ".obsidian/settings.md", "media.png"):
        with pytest.raises(ValueError):
            vault.execute(root, {"op": "read", "path": name})
    for name in ("folder-link/Outside.md", "file-link.md"):
        with pytest.raises(ValueError, match="Links and files used as folders"):
            vault.execute(root, {"op": "read", "path": name})
    for name in ("hard-link.md", "fifo.md"):
        with pytest.raises(ValueError, match="regular Markdown"):
            vault.execute(root, {"op": "read", "path": name})
    with pytest.raises(ValueError, match="Links and files used as folders"):
        vault.execute(root, {"op": "create", "path": "folder-link/New.md", "content": "Denied"})
    assert exterior.read_text(encoding="utf-8") == "Outside"
    assert not (tmp_path / "New.md").exists()


def test_vault_rejects_app_storage_and_replaced_vault_root(tmp_path, monkeypatch):
    home = tmp_path / "agent"
    monkeypatch.setenv("REFLEXIO_HOME", str(home))
    with pytest.raises(ValueError, match="dedicated"):
        vault.configure("connect", str(tmp_path))
    internal = home / "skills"
    internal.mkdir()
    with pytest.raises(ValueError, match="dedicated"):
        vault.configure("connect", str(internal))
    alias = home.with_name(home.name.upper())
    if alias.exists():
        with pytest.raises(ValueError, match="dedicated"):
            vault.configure("connect", str(alias))
    with pytest.raises(ValueError, match="absolute"):
        vault.configure("connect", "relative")
    with pytest.raises(ValueError, match="action"):
        vault.configure("invalid")
    root = vault.configure("create")
    assert root is not None
    root.rmdir()
    target = tmp_path / "outside"
    target.mkdir()
    root.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="Links and files used as folders"):
        vault.execute(root, {"op": "list"})
    with pytest.raises(ValueError, match="dedicated"):
        vault.configure("create")


def test_rejects_oversized_notes_and_bad_tool_arguments(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    for args in (
        {"op": "unknown"},
        {"op": "list", "offset": -1},
        {"op": "read", "path": 4},
        {"op": "create", "path": "Note.md"},
        {"op": "create", "path": "Note.md", "content": "é" * 130_000},
    ):
        with pytest.raises(ValueError):
            vault.execute(root, args)
    (root / "Note.md").write_bytes(b"a" * (vault.MAX_NOTE_BYTES + 1))
    with pytest.raises(ValueError, match="256 KB"):
        vault.execute(root, {"op": "read", "path": "Note.md"})


@pytest.mark.parametrize("allowed", [True, False])
def test_agent_can_read_vault_only_when_enabled(tmp_path, monkeypatch, allowed):
    from uuid import uuid4

    from reflexio_agent.core.engine import run
    from reflexio_agent.core.sessions import Session
    from reflexio_agent.models import Requests

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    (root / "Note.md").write_text("private note text", encoding="utf-8")
    session = Session(str(uuid4()))
    seen = []

    def ask(self, messages, purpose, **kwargs):
        if purpose != "chat":
            return {"changes": []}
        seen.append(str(messages))
        assert ("selected in Settings → Files" in seen[-1]) == allowed
        assert ("search Notes first" in seen[-1]) == allowed
        if len(seen) == 1:
            return {"tool": "vault", "args": {"op": "read", "path": "Note.md"}}
        if allowed:
            assert "private note text" in seen[-1]
        else:
            assert "Unknown tool" in seen[-1]
        return {"reply": "Finished."}

    monkeypatch.setattr(Requests, "ask", ask)
    run(
        session,
        "Read the note in my vault.",
        demo=True,
        capabilities=Capabilities(vault_access=allowed),
    )
    assert len(seen) == 2
    assert any(e["kind"] == "assistant" and e["data"] == "Finished." for e in session.events())
    assert "private note text" not in session.log.read_text(encoding="utf-8")


@pytest.mark.evaluation
@pytest.mark.parametrize("access", ["online", "offline", "read"])
def test_saved_plan_and_live_checks_use_separate_sources(tmp_path, monkeypatch, access):
    from uuid import uuid4

    from reflexio_agent.core.engine import run
    from reflexio_agent.core.sessions import Session
    from reflexio_agent.models import Requests

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    write_config({"vault_path": str(root), "notes_semantic": False})
    (root / "Trip.md").write_text("# Flight\nJFK, Terminal 8. Booking code PRIVATE123.")
    session = Session(str(uuid4()))
    if access == "read":
        PermissionRules(tmp_path / "agent").set_review_mode("read")
    caps = Capabilities(
        vault_access=True, chat_recall=True, browser_prompt=bool if access != "offline" else None
    )
    captured = []

    def ask(self, messages, purpose, **kwargs):
        if purpose != "chat":
            return {"changes": []}
        assert ("official public site via" in messages[0]["content"]) == (access == "online")
        captured.append(messages[-1]["content"])
        if len(captured) == 1:
            return {"tool": "search_chats", "args": {"query": "flight"}}
        if len(captured) == 2:
            return {"tool": "vault", "args": {"op": "search", "query": "flight itinerary"}}
        return {"reply": "Your saved plan lists Terminal 8."}

    monkeypatch.setattr(Requests, "ask", ask)
    run(session, "Show my flight tomorrow and what to prepare.", demo=True, capabilities=caps)
    assert len(captured) == 3
    assert "No chat matches" in captured[1] and "search Notes" in captured[1]
    assert "Terminal 8" in captured[2] and "Saved Notes" in captured[2]
    from reflexio_agent.context.compact import Results

    # A small model may see only a preview and the end of the observation.
    compact, refs, _ = Results().project(
        [{"content": '{"tool":"vault"}'}, {"content": captured[2]}], [1], 0, 100
    )
    assert refs and "Saved Notes" in compact[1]["content"]
    for view in (captured[2], compact[1]["content"]):
        assert ("if allowed use browser now" in view) == (access == "online")
        assert ("Public details only" in view) == (access == "online")
    assert "PRIVATE123" not in session.log.read_text()


def test_small_model_can_compare_two_saved_plans():
    from reflexio_agent.context.builder import Background, Builder
    from reflexio_agent.context.compact import encode

    caps = Capabilities(
        vault_access=True,
        local_results=True,
        host_prompt=bool,
        html_preview=True,
        task_access=True,
        chat_recall=True,
        browser_prompt=bool,
    )
    builder = Builder({"context_window": 4096}, Background.assignment("", None))
    system = prompt.build_system_prompt([], caps, references=builder.results.items)
    assert "ref=delivery" in system and "delivery" in builder.results.items
    assert "ref=recall" in system and "search_chats" in builder.results.items["recall"]
    assert "ref=coding" in system and "delegate" in builder.results.items["coding"]
    evidence = [
        {"path": name, "passage": text, "revision": "a" * 64}
        for name, text in (
            ("Old.md", "Past event. " * 14),
            ("Plan.md", "Upcoming event. " * 10),
        )
    ]
    observed = {"result": {"content": evidence}, "source": prompt.note_evidence(public_lookup=True)}
    builder.indices.append(4)
    payload, _ = builder.build(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": "Background for the current task:"},
            {"role": "user", "content": "What should I prepare for my trip tomorrow?"},
            {
                "role": "assistant",
                "content": '{"tool":"vault","args":{"op":"search","query":"trip"}}',
            },
            {"role": "user", "content": "Tool observation: " + encode([observed])},
        ]
    )
    assert "Past event" in payload[-1]["content"] and "Upcoming event" in payload[-1]["content"]


def test_compact_note_lookup_respects_available_sources(monkeypatch):
    caps = Capabilities(
        vault_access=True,
        html_preview=True,
        phone_time="2026-12-29T12:00",
        phone_city=lambda *_: "",
    )
    origins = {"https://example.org"}
    refs = {}
    compact = prompt.build_system_prompt(origins, caps, references=refs)
    assert "ref=settings" in compact and "/settings setup notes" in refs["settings"]
    assert "search Notes first" in compact
    assert "Only location is available" in compact
    assert "booking codes" in compact
    assert prompt.can_browse(origins, caps)
    monkeypatch.setattr(prompt, "BROWSER_AVAILABLE", False)
    assert not prompt.can_browse(origins, caps)
    assert "search Notes first" not in prompt.build_system_prompt([], Capabilities())


@pytest.mark.parametrize("op", ["update", "delete"])
def test_preserve_a_note_changed_while_preparing_a_mutation(tmp_path, monkeypatch, op):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    note = root / "Note.md"
    note.write_text("Original", encoding="utf-8")
    observed = vault.execute(root, {"op": "read", "path": note.name})
    read_note = vault.read_note

    def edit_after_read(fd, name):
        snapshot = read_note(fd, name)
        note.write_text("Edited outside Reflexio", encoding="utf-8")
        return snapshot

    monkeypatch.setattr(vault, "read_note", edit_after_read)
    with pytest.raises(ValueError, match="note changed"):
        vault.execute(
            root, {"op": op, "path": note.name, "content": "Edit", "revision": observed["revision"]}
        )
    assert note.read_text(encoding="utf-8") == "Edited outside Reflexio"
    if op == "delete":
        assert list((root / ".trash").iterdir()) == []


@pytest.mark.parametrize("op", ["update", "delete"])
def test_preserve_an_external_edit_at_the_moment_of_rename(tmp_path, monkeypatch, op):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    note = root / "Note.md"
    note.write_text("Original", encoding="utf-8")
    observed = vault.execute(root, {"op": "read", "path": note.name})
    rename = os.rename

    def edit_before_rename(source, destination, **kwargs):
        note.write_text("Newer version", encoding="utf-8")
        rename(source, destination, **kwargs)

    monkeypatch.setattr(os, "rename", edit_before_rename)
    with pytest.raises(ValueError, match="newer version was restored"):
        vault.execute(
            root, {"op": op, "path": note.name, "content": "Edit", "revision": observed["revision"]}
        )
    assert note.read_text(encoding="utf-8") == "Newer version"
    (backup,) = (root / ".trash").glob("*/Note.md")
    assert backup.read_text(encoding="utf-8") == "Newer version"


def test_create_without_hard_link_support(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None

    def unsupported(*args, **kwargs):
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr(os, "link", unsupported)
    operation = {"op": "create", "path": "Note.md", "content": "Original"}
    vault.execute(root, operation)
    with pytest.raises(FileExistsError):
        vault.execute(root, {**operation, "content": "Replacement"})
    assert (root / "Note.md").read_text(encoding="utf-8") == "Original"
    assert [p.name for p in root.iterdir()] == ["Note.md"]


def test_update_preserves_file_permissions_and_recovers_from_publish_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    note = root / "Note.md"
    note.write_text("Original", encoding="utf-8")
    note.chmod(0o644)
    current = vault.execute(root, {"op": "read", "path": note.name})
    update = {
        "op": "update",
        "path": note.name,
        "content": "Edited",
        "revision": current["revision"],
    }
    publish = vault.publish_note

    def fail_edit(source, staged, fd, name, content, mode, **kwargs):
        if content == b"Edited":
            raise OSError(errno.ENOSPC, "No space left on device")
        return publish(source, staged, fd, name, content, mode, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(vault, "publish_note", fail_edit)
        with pytest.raises(ValueError, match="Could not publish"):
            vault.execute(root, update)
        assert note.read_text(encoding="utf-8") == "Original"

    previous_umask = os.umask(0o077)
    try:
        vault.execute(root, update)
    finally:
        os.umask(previous_umask)
    assert note.read_text(encoding="utf-8") == "Edited"
    assert note.stat().st_mode & 0o777 == 0o644


def test_update_uses_a_recovery_folder_on_the_notes_own_volume(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    path = "Mounted/Note.md"
    current = vault.execute(root, {"op": "create", "path": path, "content": "Original"})
    rename = os.rename
    moves = []

    def reject_cross_device(source, destination, **kwargs):
        moves.append(source)
        if len(moves) == 1:
            raise OSError(errno.EXDEV, "Cross-device link")
        rename(source, destination, **kwargs)

    monkeypatch.setattr(os, "rename", reject_cross_device)
    result = vault.execute(
        root, {"op": "update", "path": path, "content": "Edited", "revision": current["revision"]}
    )
    recovery = result["previous_version"]
    assert recovery.startswith("Mounted/.trash/")
    assert (root / recovery).read_text(encoding="utf-8") == "Original"
    assert (root / path).read_text(encoding="utf-8") == "Edited"


def test_update_preserves_a_concurrent_permission_change(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    note = root / "Note.md"
    note.write_text("Original", encoding="utf-8")
    note.chmod(0o644)
    current = vault.execute(root, {"op": "read", "path": note.name})
    rename = os.rename

    def restrict_before_rename(source, destination, **kwargs):
        note.chmod(0o600)
        rename(source, destination, **kwargs)

    monkeypatch.setattr(os, "rename", restrict_before_rename)
    vault.execute(
        root,
        {"op": "update", "path": note.name, "content": "Edit", "revision": current["revision"]},
    )
    assert note.stat().st_mode & 0o777 == 0o600


def test_reject_replaced_staging_entry_and_restore_the_note(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    note = root / "Note.md"
    note.write_text("Original", encoding="utf-8")
    current = vault.execute(root, {"op": "read", "path": note.name})
    rename = os.rename

    def replace_staged(source, destination, **kwargs):
        (staged,) = root.glob(".reflexio-*.tmp")
        staged.unlink()
        staged.symlink_to(tmp_path / "other")
        rename(source, destination, **kwargs)

    monkeypatch.setattr(os, "rename", replace_staged)
    with pytest.raises(ValueError, match="Could not publish"):
        vault.execute(
            root,
            {"op": "update", "path": note.name, "content": "Edit", "revision": current["revision"]},
        )
    assert note.read_text(encoding="utf-8") == "Original"
    assert not note.is_symlink()


def test_does_not_report_success_when_stage_is_replaced_during_link(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    note = root / "Note.md"
    note.write_text("Original", encoding="utf-8")
    current = vault.execute(root, {"op": "read", "path": note.name})
    link = os.link

    def link_concurrent_replacement(source, destination, **kwargs):
        if source.startswith(".reflexio-"):
            staged = root / source
            staged.unlink()
            staged.symlink_to(tmp_path / "other")
        link(source, destination, **kwargs)

    monkeypatch.setattr(os, "link", link_concurrent_replacement)
    with pytest.raises(ValueError, match="Could not publish"):
        vault.execute(
            root,
            {"op": "update", "path": note.name, "content": "Edit", "revision": current["revision"]},
        )
    (backup,) = (root / ".trash").glob("*/Note.md")
    assert backup.read_text(encoding="utf-8") == "Original"


@pytest.mark.integration
def test_links_and_missing_folders_explain_the_next_step(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path / "agent"))
    root = vault.configure("create")
    assert root is not None
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "Secret.md").write_text("private")
    (root / "Link.md").symlink_to(outside / "Secret.md")
    (root / "Linked").symlink_to(outside, target_is_directory=True)
    (root / "Plain.md").write_text("note")
    for operation in (
        {"op": "read", "path": "Link.md"},
        {"op": "read", "path": "Linked/Secret.md"},
        {"op": "list", "path": "Linked"},
        {"op": "create", "path": "Linked/New.md", "content": "x"},
        {"op": "read", "path": "Plain.md/Inner.md"},
    ):
        with pytest.raises(ValueError, match="^Use a regular note inside the notes folder"):
            vault.execute(root, operation)
    assert [p.name for p in outside.iterdir()] == ["Secret.md"]
    (root / "Link.md").unlink()
    (root / "Linked").unlink()
    (root / "Plain.md").unlink()
    root.rmdir()
    with pytest.raises(FileNotFoundError, match="^The notes folder is missing"):
        vault.execute(root, {"op": "list"})
