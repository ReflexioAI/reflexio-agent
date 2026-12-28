from unittest.mock import Mock
from uuid import uuid4

import pytest

from reflexio_agent.core import engine
from reflexio_agent.core.sessions import Session, pin_session, sidebar_sessions
from reflexio_agent.interfaces import shared

pytestmark = pytest.mark.integration


def test_reopen_after_interrupted_turn_and_tune_empty_history(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add("old", "started", {})
    shared.send(session, "/tune", demo=True)
    events = session.events()
    assert [(e["run"], e["data"]) for e in events if e["kind"] == "finished"] == [
        ("old", "Interrupted before completion"),
        (events[-1]["run"], "complete"),
    ]
    assert events[-2]["kind"] == "candidates" and events[-2]["data"] == []


def test_restart_reaps_scratch_for_idle_sessions_only(tmp_path, monkeypatch):
    from filelock import FileLock

    from reflexio_agent.core.sessions import reap_scratch

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    active, abandoned = (Session(str(uuid4())) for _ in range(2))
    for session in (active, abandoned):
        folder = session.path / "scratch" / "task"
        folder.mkdir(parents=True)
        (folder / "draft.txt").write_text("scratch")
    with FileLock(active.path / "run.lock"):
        reap_scratch()
    assert (active.path / "scratch" / "task" / "draft.txt").is_file()
    assert not (abandoned.path / "scratch").exists()


def test_plain_chat_continues_when_scratch_cleanup_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    monkeypatch.setattr(engine, "clear_scratch", Mock(side_effect=PermissionError))
    shared.send(session, "Hello", demo=True)
    assert any(event["kind"] == "assistant" for event in session.events())


def test_deleting_chat_reports_workspace_on_a_symlink(tmp_path, monkeypatch):
    from reflexio_agent.core.sessions import change_session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    external = tmp_path / "relocated"
    folder = external / session.id
    folder.mkdir(parents=True)
    (folder / "draft.txt").write_text("keep")
    (tmp_path / ".internal/workspaces").symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError, match="workspace to a local directory"):
        change_session(session.id, "delete")
    assert not (session.path / "deleted").exists()
    assert (folder / "draft.txt").is_file()


@pytest.mark.parametrize(
    ("error", "finished"),
    [
        (InterruptedError("cancelled"), "InterruptedError: cancelled"),
        (OSError("read only"), "complete"),
    ],
)
def test_extraction_interruption_and_failure(tmp_path, monkeypatch, error, finished):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    monkeypatch.setattr(engine, "extract", Mock(side_effect=error))
    engine.run(session, "hello", demo=True)
    events = session.events()
    assert events[-1]["data"] == finished
    assert any(e["kind"] == "assistant" for e in events)
    if isinstance(error, OSError) and not isinstance(error, InterruptedError):
        assert events[-2]["kind"] == "learning_error" and events[-2]["data"] == "OSError"


def test_stop_marks_current_run_and_next_turn_can_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    shared.stop(session)
    assert not list(session.path.glob("cancel-*"))

    def interrupted(env, task, context):
        shared.stop(session)
        return "incomplete answer"

    monkeypatch.setattr(engine, "invoke", interrupted)
    engine.run(session, "stop me", demo=True)
    assert session.events()[-1]["data"] == "InterruptedError: Run cancelled"
    assert not any(e["kind"] == "assistant" for e in session.events())


def test_missing_key_finishes_turn_and_clears_partial(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_PROVIDER", "openai")
    monkeypatch.setattr(engine, "credential", Mock(return_value=""))
    session = Session(str(uuid4()))
    (session.path / "partial.txt").write_text("old draft")
    engine.run(session, "hello")
    assert "Set the provider key" in session.events()[-1]["data"]
    assert not (session.path / "partial.txt").exists()


def test_sidebar_handles_partial_journal_and_search(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add("first", "user", "")
    session.add("first", "assistant", "Answer with extra  whitespace")
    with session.log.open("ab") as stream:
        stream.write(b'{"partial"')
    (session.path.parent / "other-directory").mkdir()
    (session.path.parent / str(uuid4())).touch()
    assert sidebar_sessions("missing") == []
    assert sidebar_sessions("extra") == [
        {
            "id": session.id,
            "title": "Answer with extra whitespace",
            "snippet": "Answer with extra whitespace",
            "pinned": False,
        }
    ]
    with pytest.raises(ValueError, match="pin state"):
        pin_session(session.id, "yes")
    pin_session(session.id, True)
    assert sidebar_sessions()[0]["pinned"]
    pin_session(session.id, False)
    assert not sidebar_sessions()[0]["pinned"]


@pytest.mark.parametrize(("command", "offline"), [("/extract", False), ("/tune", True)])
def test_learning_command_reports_progress_before_reviewing_history(
    tmp_path, monkeypatch, command, offline
):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add("prior", "started", {})
    user = session.add("prior", "user", "I prefer spicy tofu soup.")
    session.add("prior", "finished", "complete")

    def review(history, requests, catalog, *, offline, access, commit, on_write_error):
        assert commit == session.learning_commit
        assert session.events()[-1]["data"]["command"] == command
        assert any(e["id"] == user["id"] and e["data"] == user["data"] for e in history)
        assert offline is (command == "/tune")
        return [{"skill": "soup", "removed": False, "change": "example-id"}]

    spy = Mock(side_effect=review)
    monkeypatch.setattr(engine, "extract", spy)
    shared.send(session, command, demo=True)
    assert spy.call_args.kwargs["offline"] is offline
    assert callable(spy.call_args.kwargs["on_write_error"])
    assert session.events()[-2]["kind"] == "skill_updated"
    assert session.events()[-2]["data"]["change"] == "example-id"
    assert session.events()[-1]["data"] == "complete"


def test_delete_removes_transcript_and_attachments(tmp_path, monkeypatch):
    from filelock import FileLock, Timeout

    from reflexio_agent.core.sessions import change_session, resume_deletions

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add("1", "user", "My conversation")
    artifact = session.artifact(b"image", ".png")
    workspace = tmp_path / ".internal/workspaces" / session.id
    workspace.mkdir(parents=True)
    (workspace / "draft.txt").write_text("draft")
    backup = workspace.with_suffix(".previous")
    backup.mkdir()
    with FileLock(session.path / "run.lock"), pytest.raises(Timeout):
        change_session(session.id, "delete")
    with monkeypatch.context() as patch:
        patch.setattr("shutil.rmtree", Mock(side_effect=PermissionError))
        with pytest.raises(PermissionError):
            change_session(session.id, "delete")
    resume_deletions()
    assert not artifact.exists() and not session.log.exists()
    assert not workspace.exists() and not backup.exists()
    assert not sidebar_sessions("conversation") and not shared.sessions()
    with pytest.raises(FileNotFoundError):
        Session(session.id)

    external = tmp_path / "external"
    external.mkdir()
    protected = external / "notes.txt"
    protected.write_text("keep")
    alias = session.path.parent / str(uuid4())
    alias.symlink_to(external, target_is_directory=True)
    with pytest.raises(FileNotFoundError):
        change_session(alias.name, "delete")
    assert protected.read_text() == "keep"
    assert not sidebar_sessions() and not shared.sessions()


def test_deferred_learning_releases_conversation_and_isolates_turns(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    entered, release = Event(), Event()
    evidence = []

    def extract(
        events,
        requests,
        catalog,
        *,
        access,
        commit,
        prior_turns,
        repeats,
        on_write_error,
        turn_versions,
        turn_started,
    ):
        evidence.append([e["data"] for e in events if e["kind"] == "user"])
        entered.set()
        assert release.wait(5)
        with commit():
            return []

    monkeypatch.setattr(engine, "extract", extract)
    with ThreadPoolExecutor(max_workers=1) as worker:
        shared.send(session, "First", demo=True, learning_worker=worker)
        try:
            assert entered.wait(5)
            shared.send(session, "Second", demo=True, learning_worker=worker)
            assert [e["data"] for e in session.events() if e["kind"] == "finished"] == [
                "complete",
                "complete",
            ]
        finally:
            release.set()
    assert evidence == [["First"], ["Second"]]


def test_deleted_conversation_cannot_commit_deferred_learning(tmp_path, monkeypatch):
    from reflexio_agent.core.sessions import change_session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    worker = Mock()
    shared.send(session, "Remember this", demo=True, learning_worker=worker)
    change_session(session.id, "delete")
    worker.submit.call_args.args[0]()
    with pytest.raises(FileNotFoundError), session.learning_commit():
        pytest.fail("commit after deletion")
    assert not session.log.exists()


def test_worker_shutdown_keeps_successful_reply_and_logs_reason(tmp_path, monkeypatch, caplog):
    import logging

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    worker = Mock()
    worker.submit.side_effect = RuntimeError("sensitive payload")
    with caplog.at_level(logging.INFO, logger="reflexio_agent.conversation_learning"):
        shared.send(session, "private message", demo=True, learning_worker=worker)
    events = session.events()
    assert [e["data"] for e in events if e["kind"] == "finished"] == ["complete"]
    assert events[-1]["kind"] == "learning_error"
    assert "shutting down" in caplog.text and session.id in caplog.text
    assert "private message" not in caplog.text and "sensitive payload" not in caplog.text


@pytest.mark.parametrize("failed", [False, True])
def test_retry_branch_keeps_prior_artifacts_and_reuses_selected_image(
    tmp_path, monkeypatch, failed
):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    source = Session(str(uuid4()))
    earlier = source.artifact(b"earlier screenshot", ".png")
    chosen = source.artifact(b"selected photo", ".jpg")
    source.add("first", "user", "Open the page")
    source.add("first", "tool_result", {"result": {"artifact": earlier.name}})
    source.add("first", "assistant", "Opened")
    history = source.events()
    source.add("second", "user", "Describe this")
    source.add("second", "attachment", {"artifact": chosen.name})
    target = (
        source.add("second", "finished", "KeyError")
        if failed
        else source.add("second", "assistant", "First description")
    )
    branch, prompt, image = source.retry_branch(target["id"])
    assert prompt == "Describe this" and image == chosen.read_bytes()
    assert branch.events() == history
    assert (branch.path / "artifacts" / earlier.name).read_bytes() == earlier.read_bytes()
    assert not (branch.path / "artifacts" / chosen.name).exists()


def test_retry_rejects_missing_reply_prompt_or_invalid_image(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    source = Session(str(uuid4()))
    with pytest.raises(ValueError, match="Retry target not found"):
        source.retry_branch(str(uuid4()))
    complete = source.add("old", "finished", "complete")
    with pytest.raises(ValueError, match="Retry target not found"):
        source.retry_branch(complete["id"])
    orphan = source.add("old", "assistant", "Orphaned reply")
    with pytest.raises(ValueError, match="Original prompt not found"):
        source.retry_branch(orphan["id"])
    source.add("turn", "user", "Describe this")
    source.add("turn", "attachment", {"artifact": "../photo.jpg"})
    reply = source.add("turn", "assistant", "Description")
    with pytest.raises(ValueError, match="Invalid attachment"):
        source.retry_branch(reply["id"])
    assert [p.name for p in source.path.parent.iterdir()] == [source.id]


def test_recents_omit_empty_sessions_until_they_have_content(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    first, second = Session(str(uuid4())), Session(str(uuid4()))
    second.add("run", "started", {})
    second.add("run", "user", "  ")
    assert not sidebar_sessions(include_updated=True)
    assert not sidebar_sessions("new chat")
    first.add("run", "user", "New chat")
    assert sidebar_sessions() == [{"id": first.id, "title": "New chat", "pinned": False}]
    second.add("run", "notice", "No entries.")
    assert {row["id"] for row in sidebar_sessions()} == {first.id, second.id}


def test_retry_omits_local_result_and_keeps_sequence(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    source = Session(str(uuid4()))
    source.add("one", "user", "Local lookup")
    source.add("one", "local_result", uuid4().hex)
    source.add("one", "assistant", "Delivered")
    source.add("two", "user", "Next")
    reply = source.add("two", "assistant", "Reply")
    branch, _, _ = source.retry_branch(reply["id"])
    branch.add("retry", "user", "Next")
    assert [e["seq"] for e in branch.events()] == [1, 2, 3]
    assert not any(e["kind"] == "local_result" for e in branch.events())
