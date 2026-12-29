from uuid import uuid4

import pytest
from filelock import Timeout

from reflexio_agent.core.sessions import Session, run_completed, run_failed, sidebar_sessions

pytestmark = pytest.mark.unit


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    return Session(str(uuid4()))


def test_run_lock_admits_one_run_across_threads(session):
    reservation = session.reserve_run()
    try:
        with pytest.raises(Timeout), session.run_lock():
            pass
        with pytest.raises(Timeout):
            session.reserve_run()
    finally:
        reservation.release()
    with session.run_lock():
        assert (session.path / "run.lock").exists()


def test_draft_is_published_read_and_cleared(session):
    assert session.draft() is None
    session.write_draft("Hello")
    session.write_draft("Hello there")
    assert (session.path / "partial.txt").read_text() == "Hello there"
    assert session.draft() == "Hello there"
    assert not (session.path / "partial.tmp").exists()
    session.add("first", "assistant", "Hello there!")
    assert session.draft() is None
    session.write_draft("Next")
    session.clear_draft()
    session.clear_draft()
    assert session.draft() is None


def test_cancel_targets_latest_started_run(session):
    session.cancel_latest_run()
    assert not list(session.path.glob("cancel-*"))
    session.add("first", "started", {})
    session.add("second", "started", {})
    session.cancel_latest_run("first")
    assert not session.cancelled("second")
    session.cancel_latest_run()
    assert session.cancelled("second")
    assert not session.cancelled("first")
    assert (session.path / "cancel-second").exists()


def test_cancelled_setup_is_not_a_conversation_title(session):
    session.add("first", "started", {})
    session.add("first", "finished", "InterruptedError: Run cancelled")
    session.cancel_latest_run("first")
    assert not session.cancelled("first")
    assert sidebar_sessions()[0]["title"] == "Conversation"
    session.add("second", "user", "Check this message")
    assert sidebar_sessions()[0]["title"] == "Check this message"


def test_abandoned_runs_are_closed_once(session):
    session.add("done", "started", {})
    session.add("done", "finished", "complete")
    session.add("lost", "started", {})
    session.close_abandoned_runs(session.events())
    session.close_abandoned_runs(session.events())
    finished = [(e["run"], e["data"]) for e in session.events() if e["kind"] == "finished"]
    assert finished == [("done", "complete"), ("lost", "Interrupted before completion")]


def test_run_outcomes():
    assert run_completed({"kind": "finished", "data": "complete"})
    assert not run_failed({"kind": "finished", "data": "complete"})
    assert run_failed({"kind": "finished", "data": "InterruptedError: Run cancelled"})
    assert not run_completed({"kind": "finished", "data": "ValueError"})
    assert not run_failed({"kind": "assistant", "data": "complete"})
    assert not run_completed({"kind": "assistant", "data": "complete"})


def test_title_is_set_once_under_its_lock(session):
    assert not session.has_title()
    with session.title_lock():
        with pytest.raises(Timeout), session.title_lock():
            pass
        session.set_title("Trip plan")
    assert session.has_title()
    assert (session.path / "title.txt").read_text() == "Trip plan"
    assert (session.path.parent.parent / ".internal/state/titles.changed").exists()
