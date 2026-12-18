"""Isolated policy and runtime tests for revision-specific learning."""

import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from reflexio_agent import operation_learning
from reflexio_agent import verified_learning as verify
from reflexio_agent.components import (
    apply,
    digest,
    managed,
    propose,
    save_memory,
    show,
    target,
    undo,
)
from reflexio_agent.context import Catalog
from reflexio_agent.conversation_learning import InvalidLearningResponse, extract
from reflexio_agent.core.sessions import Session

pytestmark = pytest.mark.evaluation

FLOW = [
    dict(code="result={'items': sorted([3,1])}", expect={"items": [1, 3]}),
    dict(code="result={'total': sum(previous['items'])}", expect={"total": 4}),
]
SCRIPT = "find . -type f -name '*.csv' | wc -l"


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    return Session(str(uuid4()))


def learned(kind="tools", body=SCRIPT):
    return apply(propose(kind, "audit", body, ["proof"], turn=1))


def cycle(session, kind="tools", body=SCRIPT, quote="Next time check all files."):
    learned(kind, body)
    session.add("use", "user", "Run the audit")
    use = session.add("use", kind[:-1] + "_used", dict(name="audit", revision=digest(body)))
    session.add("use", "finished", "complete")
    user = session.add("feedback", "user", quote)
    requests = Mock(left=2)
    requests.event = lambda k, d: session.add("job", k, d)
    proposal: dict = dict(
        kind=kind, name="audit", sources=[use["id"], user["id"]], quote=quote, body="ls"
    )
    requests.ask.return_value = dict(changes=[proposal])
    return requests, proposal


def run(session, req, auto=True):
    return extract(session.events(), req, Catalog.load(), offline=True, automatic=auto)


@pytest.mark.parametrize("kind", ["tools", "workflows"])
def test_tune_only_current_revision(session, kind):
    body = SCRIPT if kind == "tools" else json.dumps(FLOW)
    req, item = cycle(session, kind, body)
    if kind == "workflows":
        item["body"] = [{**step, "code": step["code"] + " # verified"} for step in FLOW]
    (result,) = run(session, req)
    draft = json.loads(show(result["proposal"]))
    assert draft["base"] == digest(body)
    assert target(kind, "audit").read_text() == body
    assert not run(session, req) and not run(session, req, False)
    assert req.ask.call_count == 1
    assert req.ask.call_args.args[1] == "tune"
    assert (
        body
        == json.loads(req.ask.call_args.args[0][1]["content"].split("\nCurrent catalog:\n")[1])[
            f"{kind}/audit"
        ]
    )
    apply(draft["id"])
    assert managed(kind, "audit", digest(draft["body"]))
    undo(draft["id"])
    assert not managed(kind, "audit", digest(body))


def test_daily_checks_only_new_evidence(session):
    req, _ = cycle(session)
    req.ask.return_value = {"changes": []}
    assert not run(session, req)
    assert not run(session, req)
    assert req.ask.call_count == 1
    session.add("more", "user", "Next time include hidden files too")
    assert not run(session, req)
    assert not run(session, req, False)
    assert req.ask.call_count == 2
    assert "check all files" not in req.ask.call_args.args[0][1]["content"]


def test_memory_tuning(session):
    save_memory("pets", "Two cats", None)
    use = dict(name="pets", revision=digest("Two cats"))
    session.add("r", "memory_used", use)
    session.add("r", "finished", "complete")
    user = session.add("f", "user", "Wrong, I have three cats")
    req = Mock(left=1)
    req.ask.return_value = {
        "changes": [
            dict(
                kind="memory",
                name="pets",
                sources=[user["id"]],
                quote=user["data"],
                body="Three cats",
            )
        ]
    }
    assert run(session, req) == [dict(memory="pets", removed=False)]
    assert not managed("memory", "pets", use["revision"])
    assert not managed("memory", "other", None)


@pytest.mark.parametrize(
    "invalid",
    ["kind", "name", "quote", "sources", "remove", "edited", "unchanged", "shape", "budget"],
)
def test_bad_tuning_does_not_replace_current(session, invalid):
    req, item = cycle(session)
    if invalid == "edited":
        target("tools", "audit").write_text("manual")
        assert not run(session, req)
        assert not req.ask.called
        return
    if invalid == "unchanged":
        item["body"] = SCRIPT
        assert not run(session, req)
        return
    if invalid == "shape":
        req.ask.return_value = {"changes": "no"}
    elif invalid == "budget":
        req.left = 0
        assert not run(session, req)
        return
    elif invalid == "remove":
        item["body"] = None
    else:
        item[invalid] = "wrong"
    with pytest.raises(InvalidLearningResponse):
        run(session, req)
    assert target("tools", "audit").read_text() == SCRIPT


def test_named_removal_is_reversible(session):
    req, item = cycle(session, quote="Please remove audit from the library.")
    item["body"] = None
    (change,) = run(session, req)
    apply(change["proposal"])
    assert not target("tools", "audit").exists()
    undo(change["proposal"])
    assert target("tools", "audit").read_text() == SCRIPT


def test_protected_and_low_signal_skip(session):
    req, _ = cycle(session, quote="Thank you!")
    assert not run(session, req)
    session.add("another", "user", "Next time include hidden files")
    apply(propose("tools", "audit", "wc", []))
    session.add("second", "tool_used", dict(name="audit", revision=digest("wc")))
    session.add("second", "finished", "complete")
    session.add("f", "user", "Fix audit now")
    assert not run(session, req)
    assert not req.ask.called
    assert not managed("tools", "absent", digest("x"))


def test_double_check_revision_and_pending(session):
    req, item = cycle(session)
    run(session, req)
    evidence = {e["id"]: e for e in session.events()}
    assert not operation_learning.revise(item, evidence, SCRIPT)
    target("tools", "audit").write_text("manual")
    with pytest.raises(ValueError):
        operation_learning.revise(item, evidence, SCRIPT)


def test_replay_rechecks_before_install(session, monkeypatch):
    draft = propose("tools", "counter", SCRIPT, ["e"], turn=1)
    env = SimpleNamespace(
        session=session,
        requests=Mock(),
        workspace=session.path / "workspace",
        scratch_root=session.path / "scratch",
        examples={"c": {"script": SCRIPT}},
        outcomes={"c": verify.fingerprint("2")},
    )
    events = [dict(kind="tool_result", id="e", data=dict(call="c"))]
    assert not verify.activate(draft, env, [])
    command = Mock(return_value=dict(returncode=0, output="3"))
    monkeypatch.setattr(verify, "shell", command)
    assert not verify.activate(draft, env, events)
    command.side_effect = ValueError
    assert not verify.activate(draft, env, events)
    command.side_effect = InterruptedError
    with pytest.raises(InterruptedError):
        verify.activate(draft, env, events)
    command.side_effect = None
    command.return_value["output"] = "2"
    saved = verify.activate(draft, env, events)
    assert saved and saved["installed"]
    assert not verify.activate(draft, env, events)
    with pytest.raises(ValueError):
        apply(draft, verified={})


def test_only_closed_steps_and_read_only_commands(session, monkeypatch):
    env = SimpleNamespace(
        requests=Mock(),
        examples={"a": {"code": "one"}, "b": {"code": "two"}},
        outcomes={
            c: verify.fingerprint(step["expect"]) for c, step in zip("ab", FLOW, strict=True)
        },
    )
    item = dict(kind="workflows", body=json.dumps(FLOW))
    assert not verify.replay(item, env, ["a"])
    run = Mock(side_effect=[step["expect"] for step in FLOW])
    monkeypatch.setattr(verify.program, "run", run)
    assert verify.replay(item, env, ["a", "b"])
    assert run.call_args.args[1] == FLOW[0]["expect"]
    run.side_effect = [{"items": []}]
    assert not verify.replay(item, env, ["a", "b"])
    env.examples["a"] = {"script": "ls"}
    assert not verify.replay(item, env, ["a", "b"])
    assert not verify.pure_step('result=call("read")')
    for body in ("ls; rm x", "find . -delete", "head > x", "ls\nwc", "wc -l"):
        assert not verify.replay(dict(kind="tools", body=body), env, ["a"])


def test_direction_is_not_a_memory(session):
    req = Mock(left=1)
    u = session.add("r", "user", "Next time count twice")
    req.ask.return_value = {
        "changes": [
            dict(kind="memory", name="data", body="CSV\nNext time count twice", sources=[u["id"]])
        ]
    }
    with pytest.raises(InvalidLearningResponse):
        extract([u], req, Catalog.load())


def test_reviewer_cannot_override_failed_checkpoint(session, monkeypatch):
    # The model copied "checked" from an example while the actual result contained only items.
    bad = [{**FLOW[0], "expect": {"checked": True}}, FLOW[1]]
    env = SimpleNamespace(
        requests=Mock(),
        examples={"a": {"code": "one"}, "b": {"code": "two"}},
        outcomes={"a": verify.fingerprint(FLOW[0]["expect"])},
    )
    monkeypatch.setattr(verify.program, "run", Mock(return_value=FLOW[0]["expect"]))
    assert not verify.replay(dict(kind="workflows", body=json.dumps(bad)), env, ["a", "b"])


@pytest.mark.parametrize("kind", ["skills", "memory"])
@pytest.mark.parametrize(
    "q",
    [
        "Remember this as a checked workflow called sort-sum.",
        "I want a reusable Bash tool named sort-sum.",
    ],
)
def test_operation_request_cannot_become_text(session, kind, q):
    row = session.add("r", "user", q)
    req = Mock(left=1)
    body = "---\nname: sort-sum\ndescription: Sort numbers\n---\nRun a workflow."
    req.ask.return_value = {
        "changes": [dict(kind=kind, name="sort-sum", body=body, quote=q, sources=["e1"])]
    }
    with pytest.raises(InvalidLearningResponse):
        extract([row], req, Catalog.load())
    assert not target(kind, "sort-sum").exists()


def test_skill_can_reference_a_tool(session):
    q = "Create a skill that uses the count-csv tool to check the inventory."
    row = session.add("r", "user", q)
    req = Mock(left=1)
    body = "---\nname: audit\ndescription: Check inventory\n---\nUse the count-csv tool."
    req.ask.return_value = {
        "changes": [dict(kind="skills", name="audit", body=body, quote=q, sources=["e1"])]
    }
    (result,) = extract([row], req, Catalog.load())
    assert result["skill"] == "audit"


def test_no_unrelated_evidence_or_inactivity_removal(session):
    req, item = cycle(session, quote="Please do not delete audit")
    item["body"] = None
    with pytest.raises(InvalidLearningResponse):
        run(session, req)
    assert not list(operation_learning.pending())


def test_update_requires_name_and_keeps_old_revision(session):
    learned()
    evidence = {
        "r": {"data": {"operation": "hash"}, "kind": "tool_result"},
        "u": {"kind": "user", "data": "Please update audit to count lines."},
    }
    item = dict(kind="tools", name="audit", sources=["u", "r"], quote="count lines", body="wc -l")
    repeats = {"r": {"prior": "old"}}
    catalog = Catalog.load()
    assert not operation_learning.stage(item, evidence, repeats, catalog)
    item["quote"] = evidence["u"]["data"]
    change = operation_learning.stage(item, evidence, repeats, catalog)
    assert change and json.loads(show(change["proposal"]))["base"] == digest(SCRIPT)
    assert target("tools", "audit").read_text() == SCRIPT
