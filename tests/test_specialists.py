from threading import Barrier
from uuid import uuid4

import pytest

from reflexio_agent.components import apply, digest, propose, target
from reflexio_agent.configuration import settings
from reflexio_agent.context import Catalog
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

    def evaluate(job):
        return library.evaluate(env, {"one": job}, {"one": {"reply": "done"}}, "source")

    proposal = evaluate(A)
    assert proposal == evaluate(A) and not target("subagents", "editor").exists()
    apply(proposal["editor"])
    env.catalog = Catalog.load()
    saved = dict(A, name="editor", instructions=body)
    assert evaluate(A) == {}
    assert evaluate(saved) == {}
    review.update(name="other")
    assert evaluate(A) == {}
    assert evaluate(saved) == {}
    review.update(name="editor", instructions=body + " Check units.")
    change = evaluate(saved)
    assert library.info("editor")["runs"][-1]["quality"] == "useful"
    apply(change["editor"])
    library.remember("editor", body, "poor")
    assert len(library.info("editor")["runs"]) == 3
    revision = digest(review["instructions"])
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
    review.update(name="../bad")
    assert evaluate(A) == {}
    review.clear()
    assert evaluate(A) == {}
    assert env.session.events()[-1]["kind"] == "learning_warning"


def test_invalid_history(env):
    apply_id = library.suggest(A, dict(name="audit", instructions="Review"), "source", env.catalog)
    apply(apply_id)
    library.metadata("audit").write_text("{}")
    assert ("subagents", "audit") not in Catalog.load().entries


def test_reinstall_retired_role(env):
    apply(propose("subagents", "audit", "Review", []))
    library.manage("audit", digest("Review"), "retire")
    apply(propose("subagents", "audit", None, []))
    assert not library.metadata("audit").exists()
    apply(propose("subagents", "audit", "Review again", []))
    assert Catalog.load().entries["subagents", "audit"] == "Review again"
