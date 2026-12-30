import json
import time
from email.utils import formatdate
from threading import Event
from uuid import uuid4

import httpx
import pytest

from reflexio_agent.components.access import ComponentAccess
from reflexio_agent.configuration import home, settings
from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.core import engine, jobs, session_notes, topic_notes
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import web
from reflexio_agent.models import Requests
from reflexio_agent.secrets import NoKeychain
from reflexio_agent.tools import tasks, vault

pytestmark = pytest.mark.unit


@pytest.fixture
def chat(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    run = str(uuid4())
    session.add(run, "started", {"components": {}})
    session.add(run, "user", "private content")
    session.add(run, "assistant", "reply")
    session.add(run, "finished", "complete")
    return session, run


def queue(chat, callback, lane="memory"):
    worker = jobs.Worker(lane, "key")
    worker.prepare(
        chat[0],
        chat[1],
        settings(),
        PermissionRules(home()).review_policy(),
        callback,
        learn=sorted(ComponentAccess.current().learn),
        calls=4,
        shared=False,
        tune=True,
    )
    return worker


def error(code, header=""):
    response = httpx.Response(
        code, headers={"Retry-After": header}, request=httpx.Request("GET", "https://example.org")
    )
    return httpx.HTTPStatusError("secret", request=response.request, response=response)


def test_provider_delays():
    for exc in [error(401), error(403), NoKeychain()]:
        assert jobs.retry(exc, 1) == ("credentials", 900)
    assert jobs.retry(error(400), 1) == ("failed", 0)
    for exc in [error(408), error(503, "bad"), httpx.ConnectError("offline")]:
        assert 3600 <= jobs.retry(exc, 22)[1] <= 3615
    assert jobs.retry(error(429, "480"), 0) == ("waiting", 480)
    for value in ("999999999", "Fri, 31 Dec 9999 23:59:59 GMT"):
        assert jobs.retry(error(429, value), 0) == ("waiting", 31536000)
    assert 490 < jobs.retry(error(429, formatdate(time.time() + 500, usegmt=True)), 0)[1] <= 500


def test_restart_between_stages(chat, monkeypatch):
    session, run = chat
    stages = []

    def first(job):
        with job.commit():
            session.add(run, "memory_updated", {"memory": "name"})
        job.advance(2)
        raise error(503)

    worker = queue(chat, first)
    # A later run reservation cannot prevent processing a completed turn.
    with session.run_lock():
        worker.scan()
    path, data = next(jobs.records())
    assert data["stage"] == "tune" and data["calls"] == 2
    assert "secret" not in path.read_text() and "private content" not in path.read_text()
    assert jobs.health() == {"waiting": 1}
    worker.scan()
    session.add(str(uuid4()), "user", "later")

    def extract(rows, requests, catalog, *, offline=False, commit, **kw):
        stages.append(offline)
        assert requests.left == 2
        assert all(r["data"] != "later" for r in rows)
        with commit():
            requests.event("tuning_checked", {})
        return []

    monkeypatch.setattr(engine, "extract", extract)
    jobs.Job(path, data).save(due=0)
    jobs.Worker("memory", "key").scan()
    assert stages == [True] and not path.exists()


def test_restart_extraction_and_title(chat, monkeypatch):
    session, run = chat
    queue(chat, None)
    queue(chat, None, "title")

    def title(self, conversation):
        assert conversation == [("user", "private content"), ("assistant", "reply")]
        return "My title"

    monkeypatch.setattr(Requests, "conversation_title", title)
    monkeypatch.setattr(Requests, "ask", lambda *_a, **_kw: {"changes": []})
    jobs.Worker("title", "key").scan()
    assert session.has_title()
    jobs.Worker("memory", "key").scan()
    assert not list(jobs.records())


def test_uncertain_never_replayed_and_revocation(chat, monkeypatch):
    def write(job):
        with job.commit():
            raise httpx.ReadTimeout("uncertain")

    worker = queue(chat, write)
    worker.scan()
    assert jobs.health() == {"uncertain": 1}
    path, data = next(jobs.records())
    jobs.Job(path, data).save(state="writing", due=0)
    worker.scan()
    worker.scan()
    assert jobs.health() == {"uncertain": 1}
    path.write_text("broken")
    worker.scan()
    assert jobs.health() == {"damaged": 1}
    worker = queue(chat, lambda _: pytest.fail("changed endpoint"))
    monkeypatch.setenv("REFLEXIO_BASE_URL", "http://127.0.0.1:8111/v1")
    worker.scan()
    assert not path.exists()
    queue(chat, None)
    (chat[0].path / "archived").touch()
    worker.scan()
    assert not path.exists()


def test_durable_notes_after_long_outage(chat, monkeypatch):
    root = vault.configure("create")
    vault.set_automation("topics", True)
    session, _ = chat
    run = str(uuid4())
    scope = topic_notes.review_scope(settings(), root)
    start = session.add(run, "started", {"topic_scope": scope})
    session.add(run, "user", "Plan our Japan trip.")
    end = session.add(run, "finished", "complete")
    jobs.queue_note(session, run, scope, start["time"])
    stop = Event()
    monkeypatch.setattr(stop, "wait", lambda _: stop.set())
    monkeypatch.setattr(session_notes, "ACTIVE_WINDOW", -5000)

    def fail(*args, **kw):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(session_notes, "ask_summary", fail)
    session_notes.review_recent("", stop)
    assert jobs.health() == {"waiting": 1}
    stop.clear()
    session_notes.review_recent("", stop)
    path, data = next(jobs.records())
    assert data["attempts"] == 1
    jobs.Job(path, data).save(due=0)
    monkeypatch.setattr(session_notes, "ask_summary", lambda *a, **k: {"save": False})
    stop.clear()
    session_notes.review_recent("", stop)
    assert topic_notes.read(session, root)["cursor"] == end["seq"]
    assert not path.exists()
    jobs.queue_note(session, run, scope, start["time"])
    assert not jobs.note_backlog(None)
    assert not path.exists()


def test_task_outage_before_action(chat, monkeypatch):
    def offline(*a, **k):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(Requests, "ask", offline)
    uid = tasks.sidebar("create", "Prepare inventory", fields={"owner": "reflexio"})["created"]
    tasks.work_once(lambda sid, t: web.perform_task(sid, t, "key"))
    path, store = tasks._state()
    record = store[uid]
    assert record["state"] == "Queued" and record["retries"] == 1
    tasks.work_once(lambda *_: pytest.fail("early retry"))
    record.update(retry_at="", retries=6)
    tasks._save(path, store)
    tasks.work_once(lambda *_: ("Retry", 120))
    assert tasks._state()[1][uid]["state"] == "Blocked"


def test_worker_lifecycle_and_damaged_record(chat, monkeypatch):
    ran = Event()
    worker = queue(chat, lambda job: ran.set())
    with worker:
        assert ran.wait(5)
    assert not list(jobs.records())
    queue(chat, None)
    path, data = next(jobs.records())
    for broken in [
        {},
        data | {"state": "unknown"},
        data | {"shared": "yes"},
        data | {"due": "bad"},
    ]:
        path.write_text(json.dumps(broken))
        assert jobs.health() == {"damaged": 1}
    worker.scan()

    def fail(*a, **kw):
        raise OSError()

    monkeypatch.setattr(jobs.Job, "save", fail)
    jobs.queue_note(chat[0], chat[1], "key", 0)
    assert not queue(chat, None).initial
    assert chat[0].events()[-1]["kind"] == "notice"


def test_interrupted_or_incomplete_turn(chat):
    def stop(job):
        with job.commit():
            raise InterruptedError()

    worker = queue(chat, stop)
    worker.scan()
    assert jobs.health() == {"uncertain": 1}
    session, _ = chat
    run = str(uuid4())
    session.add(run, "started", {})
    worker = queue((session, run), lambda job: pytest.fail("unfinished turn"))
    with session.run_lock():
        worker.scan()
    assert len(list(jobs.records())) == 2
    worker.scan()
    assert len(list(jobs.records())) == 1
    assert jobs.retry(ValueError(), 0) == ("failed", 0)


def test_no_retry_after_dispatch(chat, monkeypatch):
    count = 0

    def model(self, *a, **k):
        nonlocal count
        count += 1
        if count == 1:
            return {"tool": "missing", "args": {}}
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(Requests, "ask", model)
    state, _ = web.perform_task(str(uuid4()), {"title": "Example"}, "key")
    assert count >= 2 and state == "Blocked"


def test_automatic_note_interruption(chat, monkeypatch):
    session, run = chat
    root = vault.configure("create")
    scope = topic_notes.review_scope(settings(), root)
    jobs.queue_note(session, run, scope, 0)

    def crash(*a, before_apply, **kw):
        before_apply(4)
        raise OSError()

    monkeypatch.setattr(topic_notes, "review", crash)

    def process():
        session_notes.review_pending(jobs.note_backlog(scope)[session.id], root, "", lambda: None)

    with pytest.raises(OSError):
        process()
    process()
    assert jobs.health() == {"uncertain": 1}
    assert jobs.note_backlog(scope)[session.id] == []
    later = str(uuid4())
    session.add(later, "finished", "complete")
    jobs.queue_note(session, later, scope, 1)
    assert [j.data["run"] for j in jobs.note_backlog(scope)[session.id]] == [later]


def test_missing_account_is_retryable(chat, monkeypatch):
    monkeypatch.setattr(session_notes, "credential", lambda *_: "")
    queue(chat, None)
    jobs.Worker("memory", "").scan()
    assert jobs.health() == {"credentials": 1}


def test_composer_override_uses_saved_connection_on_restart(chat, monkeypatch):
    from reflexio_agent.configuration import setup
    from reflexio_agent.models import choices

    monkeypatch.setattr(setup, "credential", lambda *_: "saved")
    config = choices.connection("anthropic", settings())
    config.update(model="claude-opus-4-6", effort="high")
    worker = jobs.Worker("title", "")
    seen = []
    worker.prepare(
        chat[0],
        chat[1],
        config,
        PermissionRules(home()).review_policy(),
        lambda job: seen.append(job.connection()),
    )
    worker.scan()
    assert seen[0]["provider"] == "anthropic"
    worker.prepare(chat[0], chat[1], config, PermissionRules(home()).review_policy(), None)

    def title(self, conversation):
        seen.append(self.config)
        return "Recovered"

    monkeypatch.setattr(Requests, "conversation_title", title)
    jobs.Worker("title", "key").scan()
    assert settings()["provider"] == "openai"
    assert seen[1]["base_url"] == config["base_url"]
    assert seen[1]["model"] == config["model"] and seen[1]["effort"] == "high"


def test_task_credential_refresh_outage(chat, monkeypatch):
    def offline(*a, **k):
        raise httpx.ConnectError("offline")

    monkeypatch.setenv("REFLEXIO_PROVIDER", "chatgpt")
    monkeypatch.setattr(engine.chatgpt, "grant", offline)
    state, delay = web.perform_task(str(uuid4()), {"title": "Example"}, "")
    assert state == "Retry" and delay >= 60


@pytest.mark.parametrize("change_source", ["manual", "queued", "undo"])
def test_recovered_memory_respects_turn_order(chat, monkeypatch, change_source):
    from reflexio_agent.components import revisions, save_memory, target, undo

    session, _ = chat
    queue(chat, None)

    if change_source == "queued":
        with revisions.decision(("memory", "inventory"), None, "extractor", [], turn=1):
            save_memory("inventory", "Garden inventories are TSV.", None)
    else:
        save_memory("inventory", "Garden inventories are TSV.", None)

    if change_source == "undo":
        undo("memory/inventory")

    def stale(self, *a, **kw):
        return {
            "changes": [
                dict(
                    kind="memory",
                    name="inventory",
                    body="Garden inventories are CSV.",
                    sources=[session.events()[1]["id"]],
                )
            ]
        }

    monkeypatch.setattr(Requests, "ask", stale)
    jobs.Worker("memory", "key").scan()
    if change_source == "queued":
        assert target("memory", "inventory").read_text() == "Garden inventories are CSV."
        return
    if change_source == "undo":
        assert not target("memory", "inventory").exists()
    else:
        assert target("memory", "inventory").read_text() == "Garden inventories are TSV."
    assert not any(e["kind"] in ("memory_updated", "learning_error") for e in session.events())


def test_recurring_task_retry_does_not_shift_next_occurrence(chat):
    from datetime import date, timedelta

    today = date.today()
    start = str(today) + "T00:00"
    uid = tasks.sidebar(
        "create",
        "Routine",
        fields=dict(owner="reflexio", repeat="daily", due=str(today), start=start),
    )["created"]
    tasks.work_once(lambda *_: ("Retry", 900))
    path, store = tasks._state()
    assert store[uid]["start"] == start and store[uid]["retry_at"] > start
    store[uid].update(retry_at="", retries=6)
    tasks._save(path, store)
    tasks.work_once(lambda *_: ("Completed", "Verified"))
    item = tasks._state()[1][uid]
    assert item["start"] == str(today + timedelta(days=1)) + "T00:00"
    assert not item.get("retries") and not item.get("retry_at")


def test_review_lock_retries_only_tuning(chat, monkeypatch):
    from reflexio_agent import learning_evidence
    from reflexio_agent.context.budget import CapacityError

    session, _ = chat
    worker = queue(chat, None)
    seen = []

    def extract(*args, offline=False, **kwargs):
        seen.append(offline)
        return []

    monkeypatch.setattr(engine, "extract", extract)
    with learning_evidence.review_pool(session, session.events(), time.time()):
        worker.scan()
    path, data = next(jobs.records())
    assert data["stage"] == "tune" and data["state"] == "waiting"
    jobs.Job(path, data).save(due=0)
    jobs.Worker("memory", "key").scan()
    assert seen == [False, True] and not path.exists()
    assert jobs.retry(CapacityError("generation limit"), 0) == ("failed", 0)


def test_recovery_keeps_component_ceiling(chat, monkeypatch):
    allowed = frozenset({"skills"})
    worker = jobs.Worker("memory", "key")
    worker.prepare(
        chat[0],
        chat[1],
        settings(),
        PermissionRules(home()).review_policy(),
        None,
        learn=list(allowed),
        calls=4,
        shared=False,
        tune=False,
    )
    seen = []

    def capture(*args, access, **kwargs):
        seen.append(access.learn)
        return []

    monkeypatch.setattr(engine, "extract", capture)
    worker.scan()
    assert seen == [allowed]
    queue(chat, lambda job: pytest.fail("revoked learning"))
    monkeypatch.setattr(
        ComponentAccess, "current", classmethod(lambda cls: ComponentAccess(allowed, allowed))
    )
    worker.scan()
    assert not list(jobs.records())


def test_completed_note_job_can_receive_a_queued_correction(chat, monkeypatch):
    root = vault.configure("create")
    vault.set_automation("topics", True)
    session, _ = chat
    scope = topic_notes.review_scope(settings(), root)
    for i, city in enumerate(("Kyoto", "Osaka")):
        run = str(uuid4())
        start = session.add(run, "started", {"topic_scope": scope})
        session.add(run, "user", f"Add {city} to my trip.")
        session.add(run, "finished", "complete")
        jobs.queue_note(session, run, scope, start["time"])
        result = dict(save=True, target=i, category="project", title="Trip", content=city)
        monkeypatch.setattr(session_notes, "ask_summary", lambda *a, result=result, **kw: result)
        session_notes.review_pending(jobs.note_backlog(scope)[session.id], root, "", lambda: None)
        assert not jobs.note_backlog(scope)
    assert topic_notes.read(session, root)["pending"]["content"] == "Kyoto\n\nOsaka"


def test_restart_during_tune_cooldown(chat, monkeypatch):
    session, run = chat
    queue(chat, None)
    path, data = next(jobs.records())
    jobs.Job(path, data).save(stage="tune", due=0)
    attempt = session.add(run, "tuning_attempted", {"name": "inventory"})
    seen = []
    monkeypatch.setattr(engine, "resume_job", lambda *a: seen.append(True))
    jobs.Worker("memory", "key").scan()
    _, waiting = next(jobs.records())
    assert waiting["state"] == "waiting" and waiting["due"] == attempt["time"] + 61
    assert not seen
    monkeypatch.setattr(time, "time", lambda: waiting["due"] + 1)
    jobs.Worker("memory", "key").scan()
    assert seen == [True] and not path.exists()


def test_unindexed_memory_stops_for_review(chat, monkeypatch):
    from reflexio_agent.components import revisions, target, undo

    session, _ = chat
    change = dict(
        kind="memory",
        name="inventory",
        body="Private content.",
        sources=[session.events()[1]["id"]],
    )
    monkeypatch.setattr(Requests, "ask", lambda *a, **kw: {"changes": [change]})
    with monkeypatch.context() as failure:
        failure.setattr(revisions, "published", lambda *a, **kw: None)
        queue(chat, None).scan()
    assert jobs.health() == {"uncertain": 1}
    assert target("memory", "inventory").read_text() == change["body"]
    undo("memory/inventory")
    assert not target("memory", "inventory").exists()
