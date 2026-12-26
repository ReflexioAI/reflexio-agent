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
    install_learned,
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
    return extract(
        session.events(), req, Catalog.load(), offline=True, auto_session=session if auto else None
    )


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
    assert (FLOW if kind == "workflows" else body) == json.loads(
        req.ask.call_args.args[0][1]["content"].split("\nCurrent catalog:\n")[1]
    )[f"{kind}/audit"]
    apply(draft["id"])
    assert managed(kind, "audit", digest(draft["body"]))
    undo(draft["id"])
    assert managed(kind, "audit", digest(body))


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


@pytest.mark.parametrize(
    "quote", ["Please remove audit from the library.", "Please delete audit now"]
)
def test_named_removal_is_reversible(session, quote):
    req, item = cycle(session, quote=quote)
    item["body"] = None
    (change,) = run(session, req)
    apply(change["proposal"])
    assert not target("tools", "audit").exists()
    undo(change["proposal"])
    assert target("tools", "audit").read_text() == SCRIPT


def test_user_installed_is_eligible_but_low_signal_skips(session):
    req, _ = cycle(session, quote="Thank you!")
    assert not run(session, req)
    session.add("another", "user", "Next time include hidden files")
    apply(propose("tools", "audit", "wc", []))
    session.add("second", "tool_used", dict(name="audit", revision=digest("wc")))
    session.add("second", "finished", "complete")
    session.add("f", "user", "Fix audit now")
    req.ask.return_value = {"changes": []}
    assert not run(session, req)
    assert req.ask.call_count == 1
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
    command.return_value["truncated"] = True
    assert not verify.activate(draft, env, events)
    del command.return_value["truncated"]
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
        "changes": [
            dict(
                kind=kind,
                name="sort-sum",
                body=body,
                quote=q[-12:] if kind == "skills" else None,
                sources=["e1"],
            )
        ]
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
    req, _ = cycle(session, quote="Please do not delete audit")
    assert not run(session, req)
    req.ask.assert_not_called()
    req, item = cycle(session, quote="I have not used audit lately.")
    item["body"] = None
    with pytest.raises(InvalidLearningResponse):
        run(session, req)
    assert not list(operation_learning.pending())


def test_update_requires_name_and_keeps_old_revision(session):
    apply(propose("tools", "count-files", SCRIPT, ["proof"], turn=1))
    evidence = {
        "r": {"data": {"operation": "hash"}, "kind": "tool_result"},
        "u": {"kind": "user", "data": "Please update Count Files to count lines."},
    }
    item = dict(
        kind="tools", name="Count Files", sources=["u", "r"], quote="count lines", body="wc -l"
    )
    repeats = {"r": {"prior": "old"}}
    catalog = Catalog.load()
    assert not operation_learning.stage(item, evidence, repeats, catalog)
    item["quote"] = evidence["u"]["data"]
    change = operation_learning.stage(item, evidence, repeats, catalog)
    assert change and json.loads(show(change["proposal"]))["base"] == digest(SCRIPT)
    assert target("tools", "count-files").read_text() == SCRIPT


def test_memory_deletion_needs_affirmative_request(session):
    save_memory("pets", "Two cats", None)
    session.add("r", "memory_used", dict(name="pets", revision=digest("Two cats")))
    session.add("r", "finished", "complete")
    user = session.add("f", "user", "Please do not forget my pets.")
    req = Mock(left=1)
    req.event = lambda k, d: session.add("job", k, d)
    item = dict(kind="memory", name="pets", body=None, sources=[user["id"]], quote="forget my pets")
    req.ask.return_value = {"changes": [item]}
    with pytest.raises(InvalidLearningResponse):
        run(session, req)
    assert target("memory", "pets").read_text() == "Two cats"
    assert not run(session, req)
    assert req.ask.call_count == 1
    confirm = session.add("g", "user", "Please forget my pets.")
    item.update(sources=[confirm["id"]], quote=confirm["data"])
    assert run(session, req, False)[0]["removed"]


def test_manual_memory_tuning_tracks_result_and_isolates_invalid_target(session):
    for name in ("cats", "dogs"):
        save_memory(name, name, None)
    user = session.add("r", "user", "I have three cats and two dogs")
    req = Mock(left=3)
    req.event = lambda k, d: session.add("job", k, d)

    def respond(messages, purpose):
        if "memory/dogs" in messages[1]["content"]:
            return {"changes": [{"wrong": True}]}
        return {
            "changes": [
                dict(kind="memory", name="cats", body="Three cats.\r\nCalico", sources=[user["id"]])
            ]
        }

    req.ask.side_effect = respond
    assert run(session, req, False) == [dict(memory="cats", removed=False)]
    assert req.ask.call_count == 2
    req.ask.side_effect = None
    req.ask.return_value = {"changes": []}
    assert not run(session, req, False)
    assert req.ask.call_count == 3
    assert "memory/dogs" in req.ask.call_args.args[0][1]["content"]


def test_role_retrieval_and_revision_review(session):
    body = "Verify invoice totals."
    install_learned("subagents", "audit", body, ["use"], None, 1, None)
    user = session.add("r", "user", "Create a specialist to verify invoice totals")
    req = Mock(left=2)
    req.ask.return_value = {"changes": []}
    extract([user], req, Catalog.load())
    assert body in req.ask.call_args.args[0][1]["content"]
    use = session.add("r", "specialist_used", dict(name="audit", revision=digest(body)))
    session.add("r", "finished", "complete")
    correction = session.add("f", "user", "Next time verify rounding.")
    item = dict(
        kind="subagents",
        name="audit",
        body=body + " Verify rounding.",
        sources=[use["id"], correction["id"]],
        quote=correction["data"],
    )
    req.ask.side_effect = [{"changes": [item]}, {"keep": []}]
    with pytest.raises(InvalidLearningResponse):
        run(session, req)
    assert req.ask.call_args.args[1] == "capability_review"
    assert target("subagents", "audit").read_text() == body


def test_cannot_override_new_json_tool_during_replay(session):
    draft = propose("tools", "counter", SCRIPT, ["e"], turn=1)
    operation_learning.reusable.save("counter", {"counter": {"url": "example"}})
    with pytest.raises(ValueError, match="already exists"):
        apply(draft, verified=json.loads(show(draft)))
    assert not target("tools", "counter").exists()


def test_removal_drafts_are_pending(session):
    req, item = cycle(session, quote="Please remove audit from the library.")
    item["body"] = None
    run(session, req)
    evidence = {e["id"]: e for e in session.events()}
    assert not operation_learning.revise(item, evidence, SCRIPT)
    assert operation_learning.context(Catalog.load(), "audit")["pending/tools/audit"] == "Removal"
    assert len(list(operation_learning.pending())) == 1


@pytest.mark.parametrize("case", ["conflict", "invalid", "concurrent"])
def test_queued_jobs_refresh_cooldown_and_preserve_notices(session, monkeypatch, case):
    from reflexio_agent.core import engine

    learned()
    session.add("use", "started", {})
    session.add("use", "user", "Run audit")
    session.add("use", "tool_used", dict(name="audit", revision=digest(SCRIPT)))
    session.add("use", "finished", "complete")
    session.add("feedback", "started", {})
    session.add("feedback", "user", "Next time check all files.")
    session.add("feedback", "finished", "complete")
    session.set_title("Test")
    jobs = []
    calls = []

    def invoke(env, message, context):
        env.outcomes["test"] = "output"
        return "OK"

    def ask(self, messages, purpose, **kwargs):
        if purpose == "search_rewrite":
            return {"query": "audit"}
        if purpose == "tune":
            calls.append(messages)
        return {"changes": []}

    def simulate(*args, **kwargs):
        if kwargs.get("auto_session"):
            return extract(*args, **kwargs)
        if case == "concurrent":
            session.add(
                "manual",
                "tuning_checked",
                dict(kind="tools", name="audit", revision=digest(SCRIPT), through=6),
            )
        if case == "invalid":
            raise engine.InvalidProviderReply("Invalid JSON")
        return [{"proposal": "draft"}, {"memory": "fruit", "removed": False}]

    monkeypatch.setattr(engine, "invoke", invoke)
    monkeypatch.setattr(engine, "extract", simulate)
    # A previous background job can log a request after this turn reads history.
    append = session.add

    def interleave(run, kind, data, **kwargs):
        if kind == "started":
            append("feedback", "request", {"purpose": "extract"})
        return append(run, kind, data, **kwargs)

    monkeypatch.setattr(session, "add", interleave)
    monkeypatch.setattr(engine.Requests, "ask", ask)
    monkeypatch.setattr(verify, "activate", Mock(side_effect=ValueError))
    for text in ("First", "Later"):
        engine.run(
            session,
            text,
            secret="example",
            capabilities=engine.Capabilities(manage_tools=True),
            learning_worker=SimpleNamespace(submit=jobs.append),
            config=engine.settings({"provider": "openai", "base_url": "http://localhost:1234/v1"}),
        )
    assert len(jobs) == 2
    for job in jobs:
        job()
    assert len(calls) == (0 if case == "concurrent" else 1) and "Later" not in str(calls)
    for kind in (
        ("learning_error",)
        if case == "invalid"
        else ("memory_updated", "candidates", "learning_error")
    ):
        assert len([e for e in session.events() if e["kind"] == kind]) == 2


def test_workflow_must_verify_every_distinct_cited_operation(session, monkeypatch):
    draft = propose("workflows", "audit", json.dumps(FLOW), ["a", "b", "c"], turn=1)
    events = [
        dict(
            kind="tool_result", id=c, data=dict(call=c, operation="same" if c != "c" else "tested")
        )
        for c in "abc"
    ]
    env = SimpleNamespace(
        examples={"a": {}, "b": {}, "c": {"tested": "counter"}}, outcomes={"a": "1", "b": "2"}
    )
    replay = Mock(return_value=True)
    monkeypatch.setattr(verify, "replay", replay)
    assert not verify.activate(draft, env, events)
    assert not verify.activate(draft, env, events[:2])
    replay.assert_not_called()


def test_mixed_fact_and_tool_instruction(session):
    fact = "I use TSV for inventory files."
    row = session.add("r", "user", fact + " Create a Bash tool to count them.")
    req = Mock(left=1)
    req.ask.return_value = {
        "changes": [
            dict(kind="memory", name="format", quote=fact, body="TSV", sources=["e1"]),
            dict(
                kind="memory",
                name="counter",
                quote="count them",
                body="count files",
                sources=["e1"],
            ),
        ]
    }
    assert extract([row], req, Catalog.load()) == [{"memory": "format", "removed": False}]
    assert not target("memory", "counter").exists()


def test_new_removal_can_supersede_a_pending_edit(session):
    req, item = cycle(session)
    (edit,) = run(session, req)
    user = session.add("f", "user", "Please remove audit now")
    item.update(body=None, quote=user["data"], sources=[item["sources"][0], user["id"]])
    (removal,) = run(session, req, False)
    apply(removal["proposal"])
    with pytest.raises(ValueError):
        apply(edit["proposal"])


def test_manual_skill_tuning_retains_learning_history(session):
    body = "---\nname: audit\ndescription: Check inventory\n---\nCheck labels."
    install_learned("skills", "audit", body, ["use"], None, 1, None)
    use = session.add("r", "skill_used", dict(name="audit", revision=digest(body)))
    session.add("r", "finished", "complete")
    feedback = session.add("n", "user", "Next time check counts too")
    req = Mock(left=2)
    revised = body + " Check counts too."
    req.ask.return_value = {
        "changes": [
            dict(
                kind="skills",
                name="audit",
                body=revised,
                quote=feedback["data"],
                sources=[use["id"], feedback["id"]],
            )
        ]
    }
    (change,) = run(session, req, False)
    assert managed("skills", "audit", digest(revised))
    undo(change["change"])
    assert managed("skills", "audit", digest(body))


@pytest.mark.parametrize("change", [True, False])
def test_late_automatic_review_cannot_supersede_manual_review(session, change):
    req, item = cycle(session)

    def complete_manual_review(*args):
        newer = session.add("other", "user", "Actually, don't make that change.")
        session.add(
            "manual",
            "tuning_checked",
            dict(kind="tools", name="audit", revision=digest(SCRIPT), through=newer["seq"]),
        )
        return {"changes": [item] if change else []}

    req.ask.side_effect = complete_manual_review
    assert not run(session, req)
    assert not list(operation_learning.pending())
    assert len([e for e in session.events() if e["kind"] == "tuning_checked"]) == 1
    assert not run(session, req, False)
    assert req.ask.call_count == 1


@pytest.mark.parametrize("length", [2000, 28000])
def test_tuning_keeps_correction_at_start_of_long_example(session, length):
    req, _ = cycle(session, quote="Next time check labels. " + "A" * length + " Example ends.")
    req.ask.return_value = {"changes": []}
    assert not run(session, req)
    content = req.ask.call_args.args[0][1]["content"]
    assert "Next time check labels." in content and "Example ends." in content


def test_direct_role_priority(session):
    for name in ("accountant", "reviewer"):
        install_learned("subagents", name, name + "-" * 7000, ["use"], None, 1, None)
    use = session.add("use", "specialist_used", {"name": "accountant"})
    user = session.add("r", "user", "Please update the reviewer specialist.")
    req = Mock(left=1)
    req.ask.return_value = {"changes": []}
    extract([use, user], req, Catalog.load())
    assert "subagents/reviewer" in req.ask.call_args.args[0][1]["content"]


def test_explicit_skill_and_tool_in_one_sentence(session):
    quote = "create a skill to review the totals"
    user = session.add("r", "user", "Create a tool to count rows and " + quote + ".")
    req = Mock(left=1)
    body = "---\nname: totals\ndescription: Review totals\n---\nReview the totals."
    req.ask.return_value = {
        "changes": [dict(kind="skills", name="totals", quote=quote, sources=["e1"], body=body)]
    }
    assert extract([user], req, Catalog.load())[0]["skill"] == "totals"


def test_manual_noop_published_before_second_target(session):
    for name in ("apples", "oranges"):
        save_memory(name, name, None)
    session.add("t", "user", "I like apples and oranges")
    req = Mock(left=3)
    req.event = lambda k, d: session.add("manual", k, d)
    seen = []

    def ask(*args):
        seen.append(sum(e["kind"] == "tuning_checked" for e in session.events()))
        return {"changes": []}

    req.ask.side_effect = ask
    assert not run(session, req, False)
    assert seen == [0, 1]


def test_substring_is_not_a_named_role(session):
    from reflexio_agent.subagents.library import names_role

    assert not names_role("You missed the creditor balances.", "editor")
    assert names_role("Ask the editor.", "editor")


def test_preserve_middle_feedback(session):
    req, _ = cycle(session, quote="a" * 25000 + " Wrong, the input is empty. " + "b" * 1200)
    req.config = {"context_window": 4096}
    req.ask.return_value = {"changes": []}
    assert not run(session, req)
    assert "Wrong, the input is empty." in req.ask.call_args.args[0][1]["content"]


def test_comma_inside_capability_and_fact(session):
    row = session.add(
        "r", "user", "Create a tool to sort rows, then export CSV. I live in Paris, France."
    )
    req = Mock(left=1)
    req.ask.return_value = {
        "changes": [
            dict(kind="memory", name="format", body="CSV", sources=["e1"], quote="then export CSV"),
            dict(
                kind="memory",
                name="home",
                body="Paris",
                sources=["e1"],
                quote="I live in Paris, France.",
            ),
        ]
    }
    assert extract([row], req, Catalog.load()) == [dict(memory="home", removed=False)]


def test_short_quote_cannot_hide_tool_request(session):
    row = session.add("r", "user", "Create a tool to sort rows, then export CSV.")
    req = Mock(left=1)
    req.ask.return_value = {
        "changes": [dict(kind="memory", name="rows", body="CSV", sources=["e1"], quote="Create a")]
    }
    with pytest.raises(InvalidLearningResponse):
        extract([row], req, Catalog.load())


def test_full_feedback_span_and_tool_name_survive_truncation(session):
    text = (
        "prefix: "
        + "a" * 500
        + " audit the empty rows. "
        + "b" * 25000
        + " fix the input. "
        + "c" * 1200
    )
    req, _ = cycle(session, quote=text)
    req.ask.return_value = {"changes": []}
    assert not run(session, req)
    content = req.ask.call_args.args[0][1]["content"]
    assert "fix the input." in content and "audit the empty rows." in content


@pytest.mark.parametrize("text", ["a" * 746 + " fixture " + "b" * 25000, "This is an auditorium."])
def test_no_feedback_from_split_words(session, text):
    req, _ = cycle(session, quote=text)
    assert not run(session, req)
    req.ask.assert_not_called()


@pytest.mark.parametrize(
    "outcome",
    [
        "ok",
        "edit",
        "restore",
        "withdraw",
        "qualified",
        "invalid",
        "object",
        "wrong_revision",
        "unchanged",
    ],
)
def test_generated_description_tuning(session, outcome):
    from reflexio_agent.tools import reusable

    path = reusable.tool_path("sample-house")
    path.parent.mkdir()
    endpoint = "https://example.org/private-route"
    spec = {"endpoint": endpoint, "parameters": ["place", "night"], "description": "Places"}
    original = json.dumps(spec)
    path.write_text(original)
    sibling = reusable.tool_path("sample-trip")
    sibling.write_text(json.dumps({**spec, "parameters": ["place", "day"]}))
    session.add("use", "user", "Find a room")
    use = session.add(
        "use", "tool_used", dict(name=path.stem, revision=digest(original), source="generated")
    )
    session.add("use", "finished", "complete")
    quote = "Next time the description should say overnight lodging."
    correction = session.add("feedback", "user", quote)
    if outcome == "withdraw":
        session.add("feedback", "user", "Never mind.")
    if outcome == "qualified":
        session.add("feedback", "user", "Do not change tool sample-house.")
    if outcome == "wrong_revision":
        path.write_text(json.dumps({**spec, "description": "Manual edit"}))
    req = Mock(left=2)
    req.event = lambda k, d: session.add("job", k, d)

    def answer(messages, *args, **kwargs):
        context = messages[-1]["content"]
        assert "private-route" not in context and "sample-trip" in context
        if outcome == "restore":
            reusable.remove(path.stem, "saved", {})
            path.write_text(original)
        if outcome == "edit":
            path.write_text(json.dumps({**spec, "description": "Manual edit"}))
        return {
            "changes": [
                dict(
                    kind="generated",
                    name=path.stem,
                    quote=quote,
                    sources=[use["id"], correction["id"]],
                    body={"invalid": "bad\nline", "object": original, "unchanged": "Places"}.get(
                        outcome, "Overnight lodging"
                    ),
                )
            ]
        }

    req.ask.side_effect = answer
    if outcome in ("edit", "restore", "invalid", "object"):
        with pytest.raises(InvalidLearningResponse):
            run(session, req)
    elif outcome == "ok":
        (installed,) = run(session, req)
        assert installed["installed"] == path.stem
        assert json.loads(path.read_text()) == {**spec, "description": "Overnight lodging"}
        assert reusable.discover({}, {}, "lodging")[0]["name"] == "sample"
        assert not run(session, req)
        undo(installed["proposal"])
        assert not run(session, req)
        assert req.ask.call_count == 1
    else:
        assert not run(session, req)
        assert req.ask.call_count == int(outcome == "unchanged")
    if outcome in ("wrong_revision", "edit"):
        assert json.loads(path.read_text())["description"] == "Manual edit"
    else:
        assert path.read_text() == original


def test_generated_revisions_do_not_change_authority(session):
    from reflexio_agent.tools import reusable

    original = json.dumps(dict(parameters=["q"], endpoint="https://example.org"))
    path = reusable.tool_path("demo")
    path.parent.mkdir()
    path.write_text(original)
    for body in (None, original.replace("example", "other"), original.replace('"q"', '"other"')):
        with pytest.raises(ValueError):
            apply(propose("generated", "demo", body, []))
        assert path.read_text() == original
