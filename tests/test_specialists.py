from threading import Barrier
from uuid import uuid4

import pytest

from reflexio_agent.components import apply, digest, propose, target, undo
from reflexio_agent.configuration import settings
from reflexio_agent.context import Catalog
from reflexio_agent.conversation_learning import InvalidLearningResponse, extract
from reflexio_agent.core import engine
from reflexio_agent.core.sessions import Session
from reflexio_agent.models import Requests
from reflexio_agent.subagents import library, plan
from reflexio_agent.tools.browser import Browser

pytestmark = pytest.mark.unit
A = dict(id="one", task="first", instructions="audit")
B = dict(A, id="two", task="second")
C = dict(A, id="three", after=["one", "two"])


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))

    def event(kind, data):
        return session.add("run", kind, data)

    requests = Requests(settings(), event, lambda: None, demo=True)
    return engine.Environment(session, event, requests, Browser([]), Catalog.load())


@pytest.mark.parametrize(
    "tasks",
    [
        [],
        [1],
        [A, A],
        [dict(A, after=["one"])],
        [C],
        [dict(A, name="test")],
        [dict(A, calls=True)],
        [dict(A, after="one")],
        [dict(A, calls=4)],
    ],
)
def test_reject(tasks, env):
    with pytest.raises(ValueError):
        plan.validate(tasks, env.catalog, 4)


@pytest.mark.evaluation
def test_parallel(env, monkeypatch):
    join = Barrier(2, timeout=5)
    original = Requests.ask

    def ask(self, messages, purpose):
        if messages[-1]["content"] in ("first", "second"):
            join.wait()
        return original(self, messages, purpose)

    monkeypatch.setattr(Requests, "ask", ask)
    env.requests.left = 4
    result = env.dispatch("delegate", {"tasks": [C, A, B]}, "source")["results"]
    assert "Offline demo: second" in result["three"]["reply"]
    assert env.requests.left == 1 and not list(env.scratch_root.iterdir())
    assert [e["data"]["remaining"] for e in env.session.events() if e["kind"] == "request"] == [
        3,
        2,
        1,
    ]
    with pytest.raises(ValueError):
        env.dispatch("delegate", dict(tasks=[A], name="test"), "")
    env.parallel = True
    with pytest.raises(ValueError):
        env.dispatch("browser", {}, "")


def test_failure(env):
    def run(child, job, inputs):
        if job["id"] == "one":
            raise AttributeError("failure")
        return "ok"

    result = plan.execute(plan.validate([A, B, C], env.catalog, 4), env.requests, env.event, run)
    assert result == {
        "one": {"error": "failure"},
        "two": {"reply": "ok"},
        "three": {"error": "Dependency failed"},
    }

    def stop(*args):
        raise InterruptedError()

    with pytest.raises(InterruptedError):
        plan.execute(plan.validate([A], env.catalog, 4), env.requests, env.event, stop)


def test_review_and_reuse(env, monkeypatch):
    env.requests.demo = False
    body = "Check consistency.\n## Specialist memory\nCompare totals."
    review = dict(id="one", quality="useful", name="editor", instructions=body)
    monkeypatch.setattr(env.requests, "ask", lambda *args: {"reviews": [review]})

    library.evaluate(env, {"one": A}, {"one": {"reply": "done"}})
    assert env.session.events()[-1]["data"]["quality"] == "useful"
    assert not target("subagents", "editor").exists()
    apply(propose("subagents", "editor", body, []))
    saved = dict(A, name="editor", instructions=body)
    library.evaluate(env, {"one": saved}, {"one": {"reply": "done"}})
    assert library.info("editor")["runs"][-1]["quality"] == "useful"
    library.remember("editor", "obsolete", "poor")
    assert len(library.info("editor")["runs"]) == 1
    revision = digest(body)
    library.manage("editor", revision, "retire")
    assert ("subagents", "editor") not in Catalog.load().entries
    library.manage("editor", revision, "restore")
    library.manage("editor", revision, "edit", "Proofread")
    assert Catalog.load().entries["subagents", "editor"] == "Proofread"
    for action, rev, text in [
        ("edit", revision, "bad"),
        ("edit", digest("Proofread"), " "),
        ("remove", digest("Proofread"), None),
    ]:
        with pytest.raises(ValueError):
            library.manage("editor", rev, action, text)
    review.clear()
    library.evaluate(env, {"one": A}, {"one": {"reply": "done"}})
    assert env.session.events()[-2]["kind"] == "learning_warning"
    assert env.session.events()[-1]["data"]["quality"] == "unrated"


@pytest.mark.evaluation
def test_automatic_lifecycle(env, monkeypatch):
    message = "I do this check every week"
    user = env.event("user", message)
    use = env.event("specialist_used", dict(name=None, revision=None, quality="useful"))
    env.event("finished", "complete")
    body = "Review totals.\n## Specialist memory\nCheck units."
    change: dict = dict(
        kind="subagents", name="auditor", body=body, sources=[user["id"], use["id"]], quote=message
    )
    monkeypatch.setattr(
        env.requests,
        "ask",
        lambda _, purpose: (
            {"keep": [0]} if purpose == "capability_review" else {"changes": [change]}
        ),
    )

    def learn(**kwargs):
        return extract(env.session.events(), env.requests, Catalog.load(), **kwargs)

    path = target("subagents", "auditor")
    (created,) = learn()
    assert path.read_text() == body
    assert created["subagent"] == "auditor"
    with pytest.raises(InvalidLearningResponse):
        learn()
    saved = env.event(
        "specialist_used", dict(name="auditor", revision=digest(body), quality="partial")
    )
    feedback = env.event("user", "Also check rounding")
    change.update(
        body=body + " Check rounding.",
        quote=feedback["data"],
        sources=[saved["id"], feedback["id"]],
    )
    with pytest.raises(InvalidLearningResponse):
        learn(turn_versions={})
    (updated,) = learn(offline=True)
    assert path.read_text().endswith("Check rounding.")
    assert not learn(offline=True)  # No use of the new revision yet.
    undo(updated["change"])
    assert path.read_text() == body
    with pytest.raises(InvalidLearningResponse):
        learn(turn_started=1)
    change.update(body="Lose prior lessons")
    with pytest.raises(InvalidLearningResponse):
        learn()
    library.remember("auditor", body, "partial")
    revoke = env.event("user", "Please delete auditor now")
    change.update(body=None, quote=revoke["data"], sources=[revoke["id"]])
    (removed,) = learn()
    assert removed["removed"] and not path.exists()
    undo(removed["change"])
    assert library.info("auditor")["runs"][0]["quality"] == "partial"
    assert path.read_text() == body
    undo(created["change"])
    assert not path.exists()


@pytest.mark.parametrize(
    "body,quote",
    [
        (None, "Delegate my weekly job"),
        ("", "Delegate my weekly job"),
        ("Do it", "Fake evidence"),
        ("Do it", "Delegate my weekly job"),
    ],
)
def test_reject_unsupported_changes(env, monkeypatch, body, quote):
    user = env.event("user", "Delegate my weekly job")
    item = dict(kind="subagents", name="week", body=body, quote=quote, sources=[user["id"]])
    monkeypatch.setattr(
        env.requests,
        "ask",
        lambda _, purpose: {"keep": [0]} if purpose == "capability_review" else {"changes": [item]},
    )
    with pytest.raises(InvalidLearningResponse):
        extract(env.session.events(), env.requests, env.catalog)
    assert not target("subagents", "week").exists()


def test_fresh_role_skips_evaluation(env, monkeypatch):
    env.requests.demo = False
    env.requests.left = 4
    monkeypatch.setattr(env.requests, "ask", lambda *a: pytest.fail("Unexpected disclosure"))
    jobs = {"a": dict(A, mode="fresh", instructions="Inspect.\n## Specialist memory\nLocal")}
    library.evaluate(env, jobs, {"a": {"reply": "OK"}})
    assert not any(r["kind"] == "specialist_used" for r in env.session.events())


def test_invalid_history(env):
    apply(propose("subagents", "audit", "Review", []))
    library.metadata("audit").write_text("{}")
    assert ("subagents", "audit") not in Catalog.load().entries


@pytest.mark.parametrize("batch", [False, True])
def test_internal_approval_binds_excerpts(env, monkeypatch, batch):
    from dataclasses import replace

    env.capabilities = replace(env.capabilities, chat_recall=True)
    env.judge.mode = "ask"
    old = Session(str(uuid4()))
    old.add("past", "started", {})
    old.add("past", "user", "Acorn retry limit is 365 days.")
    old.add("past", "finished", "complete")
    seen = []

    def approve(_, details, check):
        seen.append(details)
        (old.path / "archived").touch()

    env.browser.prompt = approve
    monkeypatch.setattr(engine, "invoke", lambda *a: pytest.fail("Sent unreviewed context"))
    job = dict(A, task="Review Acorn retry limit")
    result = env.execute({"tool": "delegate", "args": {"tasks": [job]} if batch else job})
    assert len(seen) == 1 and "365 days" in str(seen[0])
    assert "changed" in str(result)


def test_reinstall_retired_role(env):
    apply(propose("subagents", "audit", "Review", []))
    library.manage("audit", digest("Review"), "retire")
    apply(propose("subagents", "audit", None, []))
    assert not library.metadata("audit").exists()
    apply(propose("subagents", "audit", "Review again", []))
    assert Catalog.load().entries["subagents", "audit"] == "Review again"


@pytest.mark.evaluation
def test_handoff_scope_and_fresh_review(env, monkeypatch):
    from dataclasses import replace

    from reflexio_agent.context import handoff
    from reflexio_agent.subagents import continuity, specialists

    env.capabilities = replace(env.capabilities, chat_recall=True)
    env.catalog.entries["memory", "units"] = "Use metric units."
    env.catalog.entries["subagents", "auditor"] = "Inspect.\n## Specialist memory\nCheck signs."
    env.event("started", {})
    source = env.event("user", "Confirm Magnolia invoice amounts in euros.")
    env.event("finished", "complete")
    args = dict(name="auditor", task="Check Magnolia invoice")
    brief = handoff.background(env, dict(args, memory="units"), [])
    assert "Check signs" in brief.selected and "euros" in brief.document
    assert "metric units" in brief.document and source["id"] in brief.document
    fresh = handoff.background(env, dict(args, mode="fresh"), [])
    assert "Check signs" not in fresh.selected and not fresh.document
    for extra in [
        dict(mode="fresh", context="test"),
        dict(mode="resume"),
        dict(mode="invalid"),
        dict(context=1),
        dict(context="a" * 301),
    ]:
        with pytest.raises(ValueError):
            handoff.background(env, dict(args, **extra), [])
    env.catalog.entries["memory", "units"] = "A" * 5000
    with pytest.raises(ValueError, match="shorter"):
        handoff.context(env, dict(args, memory="units"))
    env.capabilities = replace(env.capabilities, companion=True)
    assert not handoff.context(env, args)
    with pytest.raises(ValueError, match="recall"):
        handoff.context(env, dict(args, context="Magnolia invoice"))
    with pytest.raises(ValueError, match="individual"):
        plan.validate([dict(A, agent="codex")], env.catalog, 4)
    monkeypatch.setattr(specialists, "find", lambda name: name == "claude")
    assert continuity.routing([], "hello", specialists) == ""
    for i in range(6):
        env.event("specialist_check", dict(agent="claude", seconds=i, after=i % 2, approvals=1))
    hint = continuity.routing(env.session.events(), "fix this repository", specialists)
    assert "claude passed in 4s" in hint and "claude failed in 5s" in hint and "in 1s" not in hint
