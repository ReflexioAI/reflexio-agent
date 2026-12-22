from threading import Event
from uuid import uuid4

import pytest

from reflexio_agent.core import session_notes as notes
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces.shared import send
from reflexio_agent.tools import vault

pytestmark = pytest.mark.unit


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    return Session(str(uuid4()))


def turn(session, *, attachment=None, complete=True):
    run = str(uuid4())
    session.add(run, "user", "Keep the revision schedule handy.")
    if attachment:
        session.add(run, "document_attachment", {"name": attachment})
    session.add(run, "assistant", "The review is on Friday.")
    session.add(run, "finished", "complete" if complete else "cancelled")


def test_summary_command_preserves_external_edits(workspace):
    host = Capabilities(vault_access=True)
    send(workspace, "/summarize", demo=True)
    assert "agent host" in workspace.events()[-1]["data"]
    send(workspace, "/summarize", demo=True, capabilities=host)
    assert "Choose a notes folder" in workspace.events()[-1]["data"]
    root = vault.configure("create")
    assert root is not None
    send(workspace, "/summarize", demo=True, capabilities=host)
    assert "Send a message" in workspace.events()[-1]["data"]
    turn(workspace)
    assert notes.linked_note(workspace, root) is None
    send(workspace, "/summarize", demo=True, capabilities=host)
    assert workspace.events()[-2]["data"] == "Saved the session note."
    linked = notes.linked_note(workspace, root)
    assert linked
    assert f"reflexio_session: {workspace.id}" in linked["content"]
    assert linked["body"] == "# Conversation summary\n\nThe review is on Friday.\n"
    file = root / linked["path"]
    file.write_text(linked["content"] + "\nPersonal context from Obsidian.\n")
    notes.save(workspace, root, "Schedule", "The review has moved to Monday.")
    notes.save(workspace, root, "Schedule", "The review has moved to Monday.")
    assert file.read_text().count("Summary update") == 1
    assert "Personal context from Obsidian." in file.read_text()
    file.write_text("# An unrelated file")
    with pytest.raises(ValueError, match="already in use"):
        notes.save(workspace, root, "Schedule", "Tuesday")
    with pytest.raises(ValueError, match="Markdown summary"):
        notes.save(workspace, root, None, "Tuesday")
    vault.configure("disconnect")
    with pytest.raises(ValueError, match="settings changed"):
        notes.save(workspace, root, "Schedule", "Tuesday")


def test_capture_only_reviews_new_completed_media_and_respects_existing_note(
    workspace, monkeypatch
):
    checked = []
    decision: dict = {"save": False}

    def ask(session, rows, media, *args, **kwargs):
        assert session == workspace
        assert kwargs["automatic"]
        assert any(row["kind"] == "assistant" for row in rows)
        checked.append(media[-1]["data"]["name"])
        return decision

    monkeypatch.setattr(notes, "ask_summary", ask)
    with pytest.raises(ValueError, match="Choose a notes folder"):
        vault.set_automation("auto_capture", True)
    root = vault.configure("create")
    assert not vault.auto_capture()
    vault.set_automation("auto_capture", True)
    turn(workspace)
    turn(workspace, attachment="unfinished.md", complete=False)
    notes.capture(workspace, root, 0, "", lambda: None)
    assert checked == []
    turn(workspace, attachment="transient.html")
    with monkeypatch.context() as m:
        m.setenv("REFLEXIO_PROVIDER", "kimi-code")
        notes.capture(workspace, root, 0, "", lambda: None)
        assert checked == []
    notes.capture(workspace, root, 0, "", lambda: None)
    notes.capture(workspace, root, 0, "", lambda: None)
    assert checked == ["transient.html"]
    assert notes.linked_note(workspace, root) is None
    decision.update(save=True, title="Friday review", content="Revisit the release schedule.")
    turn(workspace, attachment="schedule.md")
    notes.capture(workspace, root, 0, "", lambda: None)
    turn(workspace, attachment="later.csv")
    notes.capture(workspace, root, 0, "", lambda: None)
    assert checked == ["transient.html", "schedule.md"]
    note = notes.linked_note(workspace, root)
    assert note and "release schedule" in note["body"]
    vault.configure("disconnect")
    assert not vault.auto_capture()


def test_review_scans_recent_sessions_and_skips_archived(workspace, monkeypatch):
    root = vault.configure("create")
    vault.set_automation("auto_capture", True)
    turn(workspace, attachment="release.md")
    archived = Session(str(uuid4()))
    turn(archived, attachment="archived.md")
    (archived.path / "archived").touch()
    stop = Event()
    visited = []

    def capture(session, folder, after, secret, check):
        check()
        assert folder == root
        assert after > 0
        visited.append(session.id)

    monkeypatch.setattr(notes, "capture", capture)
    monkeypatch.setattr(stop, "wait", lambda timeout: stop.set())
    notes.review_recent("", stop)
    assert visited == [workspace.id]


@pytest.mark.parametrize(("plan", "existing_note"), [(True, None), (False, "Original schedule.")])
def test_summary_provider_payload_uses_document_context_and_image(
    workspace, monkeypatch, plan, existing_note
):
    image = b"\x89PNG\r\n\x1a\n" + b"pixels"
    monkeypatch.setattr(workspace, "recent_attachment", lambda rows, runs: image)
    provider = "chatgpt" if plan else "openai"
    config = {"provider": provider, "base_url": "https://example.invalid", "calls": 5}
    monkeypatch.setattr(notes.chatgpt, "selected_account", lambda config: "account")
    monkeypatch.setattr(notes.chatgpt, "grant", lambda *args, **kwargs: (("issuer", "id"), "key"))
    monkeypatch.setattr(notes, "credential", lambda *args: "key")
    monkeypatch.setattr(notes, "credential_slot", lambda *args: "slot")
    rows = [{"kind": "user", "data": "The release schedule is attached.", "run": "turn"}]
    media = [{"kind": "attachment", "data": {"artifact": "image.png"}, "run": "turn"}]

    class Model:
        def __init__(self, config, event, check, *, secret, refresh, plan_identity):
            assert config["calls"] == 1 and secret == "key"
            assert (refresh() == "key") if plan else (plan_identity is None)

        def ask(self, messages, purpose):
            assert purpose == "session_note"
            assert '"save":false' in messages[0]["content"]
            text, image = messages[1]["content"]
            assert "release schedule is attached" in text["text"]
            if existing_note:
                assert existing_note in text["text"]
            assert image["image_url"]["url"].startswith("data:image/png;base64,")
            return {"save": True, "title": "Release", "content": "Keep the key out."}

        secret = "key"

    monkeypatch.setattr(notes, "Requests", Model)
    result = notes.ask_summary(
        workspace,
        rows,
        media,
        "",
        config,
        lambda: None,
        automatic=True,
        existing_note=existing_note,
    )
    assert result["content"] == "Keep the [redacted] out."
    with pytest.raises(ValueError, match="Provider changed"):
        notes.ask_summary(
            workspace, rows, [], ("https://elsewhere.invalid", "key"), config, lambda: None
        )


def test_capture_handles_settings_changes_and_invalid_verdict(workspace, monkeypatch):
    root = vault.configure("create")
    assert root is not None
    vault.set_automation("auto_capture", True)
    turn(workspace, attachment="reference.md")
    monkeypatch.setattr(notes, "ask_summary", lambda *args, **kwargs: {})
    with pytest.raises(ValueError, match="no note decision"):
        notes.capture(workspace, root, 0, "", lambda: None)
    assert not (workspace.path / "notes-reviewed").exists()

    def disable_during_review(*args, **kwargs):
        vault.set_automation("auto_capture", False)
        return {"save": True, "title": "Reference", "content": "A useful reference."}

    monkeypatch.setattr(notes, "ask_summary", disable_during_review)
    with pytest.raises(InterruptedError):
        notes.capture(workspace, root, 0, "", lambda: None)
    assert notes.linked_note(workspace, root) is None
    assert not (workspace.path / "notes-reviewed").exists()

    monkeypatch.setattr(notes, "ask_summary", lambda *args, **kwargs: {"save": False})
    vault.set_automation("auto_capture", True)
    (workspace.path / "archived").touch()
    notes.capture(workspace, root, 0, "", lambda: None)
    assert not (workspace.path / "notes-reviewed").exists()


def test_review_respects_opt_out_and_continues_past_unavailable_sessions(workspace, monkeypatch):
    vault.configure("create")
    vault.set_automation("topics", False)
    stop = Event()
    monkeypatch.setattr(stop, "wait", lambda timeout: stop.set())
    turn(workspace, attachment="release.md")
    archived = Session(str(uuid4()))
    turn(archived, attachment="old.md")
    (archived.path / "archived").touch()
    stop.clear()
    monkeypatch.setattr(notes, "capture", lambda *args: pytest.fail("Reviewed before opt-in"))
    notes.review_recent("", stop)

    for error in (FileNotFoundError(), RuntimeError("provider offline"), InterruptedError()):
        stop.clear()
        vault.set_automation("auto_capture", True)

        def fail(*args, failure=error):
            raise failure

        monkeypatch.setattr(notes, "capture", fail)
        notes.review_recent("", stop)
        assert stop.is_set()


def test_summary_stops_without_saving_and_releases_run(workspace, monkeypatch):
    root = vault.configure("create")
    turn(workspace)
    workspace.add("orphan", "started", {"command": "/summarize"})

    def cancelled(session, rows, media, secret, config, check, *, demo):
        assert session.events()[-1]["data"] == {"command": "/summarize"}
        session.cancel_latest_run()
        check()

    monkeypatch.setattr(notes, "ask_summary", cancelled)
    send(workspace, "/summarize", capabilities=Capabilities(vault_access=True))
    assert workspace.events()[-1]["kind"] == "finished"
    assert workspace.events()[-1]["data"] == "Run cancelled"
    assert any(row["run"] == "orphan" and row["kind"] == "finished" for row in workspace.events())
    assert notes.linked_note(workspace, root) is None
    with workspace.run_lock():
        pass


def test_review_defers_busy_sessions_and_commits_when_a_new_turn_starts(workspace, monkeypatch):
    from filelock import Timeout

    root = vault.configure("create")
    vault.set_automation("auto_capture", True)
    turn(workspace, attachment="reference.md")
    reservations = []

    def review(session, rows, media, secret, config, check, *, automatic):
        reservations.append(session.reserve_run())
        check()
        return {"save": True, "title": "Reference", "content": "Keep the review schedule."}

    monkeypatch.setattr(notes, "ask_summary", review)
    active = workspace.reserve_run()
    try:
        with pytest.raises(Timeout):
            notes.capture(workspace, root, 0, "", lambda: None)
        assert not reservations
    finally:
        active.release()

    try:
        notes.capture(workspace, root, 0, "", lambda: None)
        assert notes.linked_note(workspace, root)
    finally:
        for reservation in reservations:
            reservation.release()


def test_summary_can_be_stopped_while_waiting_to_save(workspace, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from filelock import FileLock, Timeout

    root = vault.configure("create")
    turn(workspace)
    waiting = Event()
    path = str(notes.home() / ".internal/locks/config.lock")
    lock = FileLock(path)
    worker_lock = FileLock(path)
    acquire = worker_lock.acquire

    def observe_contention(*args, **kwargs):
        try:
            return acquire(*args, **kwargs)
        except Timeout:
            waiting.set()
            raise

    monkeypatch.setattr(worker_lock, "acquire", observe_contention)
    monkeypatch.setattr(notes, "FileLock", lambda path: worker_lock)
    monkeypatch.setattr(
        notes, "ask_summary", lambda *args, **kwargs: {"title": "Test", "content": "Summary"}
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        with lock:
            run = pool.submit(notes.summarize, workspace, "", {})
            assert waiting.wait(timeout=3)
            pool.submit(workspace.cancel_latest_run).result(timeout=3)
        run.result(timeout=3)
    assert workspace.events()[-1]["data"] == "Run cancelled"
    assert notes.linked_note(workspace, root) is None


def test_review_refreshes_followups_after_idle_check(workspace, monkeypatch):
    from contextlib import contextmanager

    root = vault.configure("create")
    vault.set_automation("auto_capture", True)
    turn(workspace, attachment="release.md")

    @contextmanager
    def finish_before_probe():
        workspace.add("followup", "user", "Reuse this checklist for future releases.")
        workspace.add("followup", "finished", "complete")
        yield

    def review(session, rows, media, *args, **kwargs):
        assert rows[-1]["data"] == "Reuse this checklist for future releases."
        return {"save": False}

    monkeypatch.setattr(workspace, "run_lock", finish_before_probe)
    monkeypatch.setattr(notes, "ask_summary", review)
    notes.capture(workspace, root, 0, "", lambda: None)


def test_summary_explains_keychain_denial(workspace, monkeypatch):
    from keyring.errors import KeyringLocked

    root = vault.configure("create")
    turn(workspace)

    def denied(**kwargs):
        raise KeyringLocked("private")

    monkeypatch.setattr(notes.chatgpt, "grant", denied)
    notes.summarize(workspace, "", {"provider": "chatgpt"})
    assert workspace.events()[-1]["data"].startswith("NoKeychain: Keychain access was denied")
    assert notes.linked_note(workspace, root) is None


def test_failed_summary_provider_request_leaves_no_note(workspace, monkeypatch):
    root = vault.configure("create")
    turn(workspace)

    def offline(*args, **kwargs):
        raise OSError("provider unavailable")

    monkeypatch.setattr(notes, "ask_summary", offline)
    notes.summarize(workspace, "", {})
    assert workspace.events()[-1]["data"] == "Could not save the session note."
    assert notes.linked_note(workspace, root) is None
    with workspace.run_lock():
        pass


def test_followups_update_only_existing_notes_and_preserve_manual_edits(workspace, monkeypatch):
    root = vault.configure("create")
    assert root is not None
    initial = workspace.add("initial", "user", "Review Friday release checklist")
    workspace.add(initial["run"], "finished", "complete")
    notes.save(workspace, root, "Release checklist", "Review is on Friday.")
    path = root / notes.note_path(workspace)
    path.write_text(path.read_text() + "\nReminder from Obsidian: contact the reviewer.\n")
    workspace.add("followup", "user", "The reviewer moved the release review to Monday.")
    workspace.add("followup", "assistant", "The new review date is Monday.")
    workspace.add("followup", "finished", "complete")

    reviewed_turns = []

    def review(session, rows, media, secret, config, check, *, automatic, existing_note):
        check()
        assert session == workspace and automatic and not media
        assert "contact the reviewer" in existing_note
        reviewed_turns.append(rows[-1]["run"])
        if rows[-1]["run"] == "acknowledgement":
            return {"save": False}
        return {
            "save": True,
            "title": "Release checklist",
            "content": "The Monday review replaces the Friday date.",
        }

    monkeypatch.setattr(notes, "ask_summary", review)
    vault.set_automation("auto_capture", True)
    notes.capture(workspace, root, 0, "", lambda: None)
    assert not reviewed_turns
    vault.set_automation("auto_capture", False)
    vault.set_automation("topics", False)
    vault.set_automation("auto_update", True)

    unlinked = Session(str(uuid4()))
    turn(unlinked, attachment="reference.pdf")
    notes.capture(unlinked, root, 0, "", lambda: None)
    assert notes.linked_note(unlinked, root) is None

    notes.capture(workspace, root, 0, "", lambda: None)
    workspace.add("acknowledgement", "user", "Thanks!")
    workspace.add("acknowledgement", "finished", "complete")
    notes.capture(workspace, root, 0, "", lambda: None)
    notes.capture(workspace, root, 0, "", lambda: None)
    assert reviewed_turns == ["followup", "acknowledgement"]
    assert path.read_text().count("## Summary update") == 1
    assert "The Monday review replaces the Friday date." in path.read_text()
    assert "Reminder from Obsidian: contact the reviewer." in path.read_text()


@pytest.mark.parametrize("save", [True, False])
def test_automatic_update_retries_after_note_edited_during_review(workspace, monkeypatch, save):
    root = vault.configure("create")
    assert root is not None
    vault.set_automation("topics", False)
    vault.set_automation("auto_update", True)
    notes.save(workspace, root, "Schedule", "Friday review.")
    turn(workspace)
    path = root / notes.note_path(workspace)

    def edit_then_return(*args, **kwargs):
        path.write_text(path.read_text() + "\nHandwritten edit.\n")
        return {"save": save, "title": "Schedule", "content": "Moved to Monday."}

    monkeypatch.setattr(notes, "ask_summary", edit_then_return)
    with pytest.raises(ValueError, match="linked note changed"):
        notes.capture(workspace, root, 0, "", lambda: None)
    assert not (workspace.path / "notes-updated").exists()
    assert "Handwritten edit." in path.read_text()
    assert "Moved to Monday." not in path.read_text()

    monkeypatch.setattr(
        notes,
        "ask_summary",
        lambda *args, **kwargs: {"save": True, "title": "Schedule", "content": "Moved to Monday."},
    )
    notes.capture(workspace, root, 0, "", lambda: None)
    assert "Handwritten edit." in path.read_text()
    assert "Moved to Monday." in path.read_text()


def test_capture_does_not_mark_unreviewed_followups_as_covered(workspace, monkeypatch):
    root = vault.configure("create")
    vault.set_automation("auto_capture", True)
    vault.set_automation("topics", False)
    vault.set_automation("auto_update", True)
    for index in range(6):
        workspace.add(str(index), "user", f"Message {index}.")
        if index in {0, 2}:
            workspace.add(str(index), "document_attachment", {"name": "report.pdf"})
        workspace.add(str(index), "assistant", f"Response {index}.")
        workspace.add(str(index), "finished", "complete")
    reviewed = []

    def review(session, rows, media, *args, existing_note=None, **kwargs):
        reviewed.append({row["run"] for row in rows})
        if existing_note is None:
            return {"save": True, "title": "Report", "content": "Initial summary."}
        return {"save": False}

    monkeypatch.setattr(notes, "ask_summary", review)
    notes.capture(workspace, root, 0, "", lambda: None)
    notes.capture(workspace, root, 0, "", lambda: None)
    assert "1" in set.union(*reviewed)
    assert "1" in reviewed[-1]


def test_update_cursor_retains_attachments_beyond_the_model_batch(workspace, monkeypatch):
    root = vault.configure("create")
    vault.set_automation("topics", False)
    vault.set_automation("auto_update", True)
    notes.save(workspace, root, "Report", "Initial notes.")
    for name in ("one.pdf", "two.docx", "three.pdf"):
        turn(workspace, attachment=name)
    batches = []

    def review(session, rows, media, *args, **kwargs):
        batches.append([row["data"]["name"] for row in media])
        return {"save": False}

    monkeypatch.setattr(notes, "ask_summary", review)
    for _ in range(3):
        notes.capture(workspace, root, 0, "", lambda: None)
    assert batches == [["one.pdf", "two.docx"], ["three.pdf"]]


def test_initial_note_leaves_unseen_media_for_update(workspace, monkeypatch):
    root = vault.configure("create")
    vault.set_automation("auto_capture", True)
    vault.set_automation("topics", False)
    vault.set_automation("auto_update", True)
    for name in ("first.pdf", "second.docx", "third.pdf"):
        turn(workspace, attachment=name)
    batches = []

    def review(session, rows, media, *args, existing_note=None, **kwargs):
        batches.append([row["data"]["name"] for row in media])
        return {"save": existing_note is None, "title": "Reports", "content": "Initial note."}

    monkeypatch.setattr(notes, "ask_summary", review)
    for _ in range(3):
        notes.capture(workspace, root, 0, "", lambda: None)
    assert batches == [["first.pdf", "second.docx"], ["third.pdf"]]


def test_automatic_summary_budgets_document_separately_from_prompt(workspace, monkeypatch):
    from reflexio_agent.core.documents import MAX_DOCUMENT_TEXT, document_section

    excerpt = "A" * (MAX_DOCUMENT_TEXT - 20) + "Final deadline"
    section = document_section("long.pdf", excerpt)
    rows = [{"kind": "user", "run": "turn", "data": "Explain this report " * 1000 + section}]
    media = [
        {
            "kind": "document_attachment",
            "run": "turn",
            "data": {"name": "long.pdf", "section_size": len(section)},
        }
    ]

    class Model:
        secret = ""

        def __init__(self, *args, **kwargs):
            pass

        def ask(self, messages, purpose):
            import json

            text = json.loads(messages[1]["content"])["conversation"][0]["text"]
            assert text.endswith(section)
            assert "Final deadline" in text
            assert len(text) == len(section) + 3000
            return {"save": False}

    monkeypatch.setattr(notes, "Requests", Model)
    config = {"provider": "openai", "base_url": "https://example.invalid"}
    assert notes.ask_summary(
        workspace, rows, media, "fixture-key", config, lambda: None, automatic=True
    ) == {"save": False}


def test_initial_capture_includes_nearby_decisions_before_each_attachment(workspace):
    turn(workspace, attachment="skipped.pdf")
    reviewed = workspace.events()[-1]["seq"]
    for run in ("old", "project", "cancelled", "rule", "board", "budget", "agreement"):
        workspace.add(run, "user", run)
        if run in {"board", "agreement"}:
            workspace.add(run, "document_attachment", {"name": f"{run}.pdf"})
        workspace.add(run, "assistant", "Confirmed.")
        workspace.add(run, "finished", "cancelled" if run == "cancelled" else "complete")

    inputs = notes.review_inputs(workspace.events(), 0, reviewed, False)
    assert inputs is not None
    context, media, cursor = inputs
    assert [row["data"] for row in context if row["kind"] == "user"] == [
        "project",
        "rule",
        "board",
        "budget",
        "agreement",
    ]
    assert [row["run"] for row in media] == ["board", "agreement"]
    assert cursor == media[-1]["seq"]


def test_corrected_turn_keeps_document_for_retry_and_notes(workspace, monkeypatch):
    import json
    from unittest.mock import Mock

    from reflexio_agent.core.documents import document_section, split_document_turn

    section = document_section("schedule.md", "Original agenda")
    workspace.add("a", "user", "Meet Monday" + section)
    details = {"name": "schedule.md", "section_size": len(section)}
    workspace.add("a", "document_attachment", details)
    workspace.add("a", "direction", "Actually Tuesday")
    workspace.add("a", "direction", "At noon")
    workspace.add("a", "assistant", "Agreed")
    workspace.add("a", "finished", "complete")
    events = workspace.events()
    _, text, _ = workspace.retry_branch(events[-2]["id"])
    question, source = split_document_turn(text, details)
    assert source == section
    assert (
        question == "Meet Monday\n\nUser correction: Actually Tuesday\n\nUser correction: At noon"
    )

    model = Mock(secret="")
    model.ask.return_value = {}
    monkeypatch.setattr(notes, "single_request", lambda *_: model)
    for updating in (False, True):
        inputs = notes.review_inputs(events, 0, 0, updating)
        assert inputs is not None
        context, media, _ = inputs
        for rows in (events, context):
            notes.ask_summary(workspace, rows, media, "", {}, lambda: None)
            conversation = json.loads(model.ask.call_args.args[0][1]["content"])["conversation"]
            assert conversation[1:3] == [
                {"role": "user", "text": "Actually Tuesday"},
                {"role": "user", "text": "At noon"},
            ]
