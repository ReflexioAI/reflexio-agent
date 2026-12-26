"""Exercise the evidence and publication contracts in an isolated agent home."""

import json
import time
from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest

from reflexio_agent.components import apply, digest, propose, revisions, save_memory, target
from reflexio_agent.context import Catalog, learning
from reflexio_agent.context.budget import CapacityError, allowance, check_request
from reflexio_agent.conversation_learning import extract
from reflexio_agent.core.sessions import Session
from reflexio_agent.learning_evidence import generations, review_pool
from reflexio_agent.models import Requests
from reflexio_agent.subagents import library

pytestmark = pytest.mark.evaluation

NAME = "garden-check"
SKILL = "---\nname: garden-check\ndescription: Garden inventory\n---\nCount packets.\n"
STEPS: list[dict] = [
    dict(code="result={'count': 2}", expect={"count": 2}),
    dict(code="result=previous", expect={"count": 2}),
]


@pytest.fixture(autouse=True)
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))


def install(kind, body):
    path = target(kind, NAME)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return path


def test_external_history_and_optimistic_writes():
    key = "memory", NAME
    path = install("memory", "first")
    first = Catalog.load().lineage[key]
    draft = propose(*key, "unexpected", ["user"])
    path.write_text("second")
    second = Catalog.load().lineage[key]
    path.write_text("first")
    third = Catalog.load().lineage[key]
    assert first["identity"] == second["identity"] == third["identity"]
    assert second["parent"] == first["revision"] != third["revision"]
    assert revisions.snapshot(second) == "second"
    with pytest.raises(ValueError, match="since proposal"):
        apply(draft)
    with (
        revisions.decision(key, first, "tuner", ["e1"]),
        pytest.raises(ValueError, match="revision"),
    ):
        save_memory(NAME, "unwanted", digest("first"))
    assert path.read_text() == "first"
    path.unlink()
    assert not Catalog.load().entries
    latest = revisions.history(*key)[-1]
    assert revisions.snapshot(latest) is None and latest["parent"] == third["revision"]
    path.symlink_to(path.parent / "missing")
    assert not Catalog.load().entries
    blob = revisions.directory() / "objects" / second["digest"]
    blob.write_text("tampered")
    with pytest.raises(ValueError, match="Damaged"):
        revisions.snapshot(second)
    blob.unlink()
    blob.symlink_to(path)
    with pytest.raises(ValueError, match="local"):
        revisions.snapshot(second)


def test_retired_during_review():
    install("subagents", "Count packets.")
    key = "subagents", NAME
    head = Catalog.load().lineage[key]
    library.manage(NAME, head["digest"], "retire")
    with revisions.decision(key, head, "tuner", []), pytest.raises(ValueError, match="retired"):
        revisions.check(*key, "Count packets.")


def chat():
    return Session(str(uuid4()))


def turn(session, text, use=None, *, status="complete", attachment=False) -> dict:
    run = str(uuid4())
    session.add(run, "started", {})
    event = session.add(run, "user", text)
    if attachment:
        session.add(run, "attachment", {})
    if use:
        kind, data = use
        event = session.add(run, kind, data, generations=generations(kind, data, Catalog.load()))
    session.add(run, "finished", status)
    return event


def review(session, req, auto=False):
    req.event = lambda k, d: session.add("review", k, d)
    with review_pool(session, session.events(), time.time()) as rows:
        return extract(
            rows,
            req,
            Catalog.load(),
            offline=True,
            commit=session.learning_commit,
            auto_session=session if auto else None,
        )


def test_manual_tune_after_locked_voice(monkeypatch):
    from reflexio_agent.core import engine

    path = install("memory", "I have two packets.")
    session = chat()
    quote = "Please fix garden-check. I have four packets."
    feedback = turn(session, quote)
    session.add("locked", "started", {"locked_voice": True})
    session.add("locked", "user", "Ambient speech about garden-check.")
    session.add("locked", "finished", "complete")

    after = "I have four packets."
    item = dict(kind="memory", name=NAME, sources=[feedback["id"]], quote=quote, body=after)
    ask = Mock(side_effect=[dict(changes=[item]), {"keep": [0]}])
    monkeypatch.setattr(Requests, "ask", ask)
    engine.run(session, "", tune=True, demo=True)
    assert "Ambient speech" not in str(ask.call_args_list)
    assert path.read_text() == after


@pytest.mark.parametrize(
    ("kind", "use", "body", "after"),
    [
        ("memory", "memory_used", "I have two packets.", "I have four packets."),
        ("skills", "skill_used", SKILL, SKILL.replace("packets.", "packets twice.")),
        ("skills", "rules_used", SKILL, SKILL.replace("packets.", "packets twice.")),
        ("subagents", "specialist_used", "Count packets.", "Count packets twice."),
        ("tools", "tool_used", "ls", "ls -a"),
        (
            "workflows",
            "workflow_used",
            json.dumps(STEPS),
            [{**step, "code": step["code"] + " # count"} for step in STEPS],
        ),
    ],
)
def test_cross_chat_revision(kind, use, body, after):
    path = install(kind, body)
    first, second, noise = chat(), chat(), chat()
    receipt = dict(name=NAME, revision=digest(body))
    ran = turn(first, "/garden-check", (use, [receipt] if use == "rules_used" else receipt))
    quote = "Please fix garden-check. Count packets twice. I have four packets."
    turn(noise, "Next time for another tool, count fruit.")
    turn(noise, "Fix garden-check secret", attachment=True)
    turn(noise, "Fix garden-check failed", status="cancelled")
    turn(noise, quote)
    feedback = turn(second, quote)
    ids = [feedback["id"]] if kind == "memory" else [ran["id"], feedback["id"]]
    item = dict(kind=kind, name=NAME, sources=ids, quote=quote, body=after)
    req = Mock(left=3)
    req.ask.side_effect = [dict(changes=[item]), {"keep": [0]}]
    result = review(second, req, True)
    assert result
    text = req.ask.call_args_list[0].args[0][1]["content"]
    assert text.count(quote) == 1 and not any(s in text for s in ("secret", "failed", "fruit"))
    if kind in {"tools", "workflows"}:
        assert result[0]["proposal"] and path.read_text() == body
    else:
        assert Catalog.load().lineage[kind, NAME]["sources"] == ids
        assert path.read_text() == after
    req.ask.reset_mock()
    assert not review(chat(), req)
    req.ask.assert_not_called()


def test_ineligible_or_disappearing_sources():
    a, b = chat(), chat()
    path = install("skills", SKILL)
    key = "skills", NAME
    receipt = dict(name=NAME, revision=digest(SKILL))
    used = turn(a, "Use garden-check", ("skill_used", receipt))
    quote = "Next time fix garden check and count twice."
    message = turn(b, quote)
    req = Mock(left=2)
    (a.path / "archived").touch()
    assert not review(b, req)
    (a.path / "archived").unlink()
    with review_pool(a, [], time.time()), pytest.raises(CapacityError, match="another review"):
        review(b, req)

    def respond(*_, **options):
        (a.path / "archived").touch()
        return dict(
            changes=[
                dict(
                    kind="skills",
                    name=NAME,
                    sources=[used["id"], message["id"]],
                    quote=quote,
                    body=SKILL + " twice",
                )
            ]
        )

    req.ask.side_effect = respond
    with pytest.raises(ValueError, match="Evidence no longer"):
        review(b, req)
    assert path.read_text() == SKILL
    (a.path / "archived").unlink()
    path.write_text(SKILL + " Step 2")
    Catalog.load()
    path.write_text(SKILL)
    assert Catalog.load().lineage[key]["revision"] != used["generations"][NAME]
    turn(b, quote)
    assert not review(b, req)
    req.ask.assert_called_once()


@pytest.mark.parametrize(
    "edits",
    [
        [],
        [1],
        [dict(old="x", new=None)],
        [dict(old="x", new="")],
        [dict(old="xx", new="")],
        [dict(old="xyz", new="")],
        [dict(old="ab", new="1"), dict(old="bc", new="2")],
    ],
)
def test_reject_bad_edits(edits):
    with pytest.raises(ValueError):
        learning.edits("abcxx", edits, ["abc"])


def test_edit_original_ranges_only():
    with pytest.raises(ValueError, match="removal"):
        learning.edits("abc", [dict(old="abc", new="")], ["abc"])
    assert learning.edits("abc", [dict(old="a", new="b"), dict(old="b", new="c")], ["abc"]) == "bcc"


@pytest.mark.parametrize("window", [4096, 8192, 32768, 131072])
def test_reasoning_and_input_share_the_configured_window(window):
    config: dict = dict(context_window=window, context_diagnostics=True)
    room, output = allowance(config, "tune")
    assert room + output + 256 == window
    assert allowance(config, "tune", True)[0] < room
    event = Mock()
    for key in ("max_tokens", "max_output_tokens", "max_completion_tokens"):
        payload = {key: window}
        check_request(config, [{"content": "test"}], "tune", payload, event)
        assert payload[key] == output
    with pytest.raises(CapacityError):
        check_request(config, [{"content": "私" * window}], "extract", {}, event)
    assert event.call_args.args[1]["deferred"] and "私" not in str(event.call_args)


def test_oversized_decisions_and_one_retry():
    req = Mock(config=dict(context_window=4096), left=2)
    rows = [dict(kind="user", id=str(uuid4()), data="Please fix the water amount")]
    body = "Water amount: five.\n" + ("每天散步和骑车。\n" * 900)
    prompt = "Review"
    key = "memory", "amount"
    req.ask.side_effect = [
        CapacityError("generation limit"),
        dict(changes=[dict(edits=[dict(old="five", new="six")], sources=["e1"])]),
    ]
    result = learning.tune(req, prompt, key, rows, body)
    assert result == [dict(body=body.replace("five", "six"), sources=[rows[0]["id"]])]
    first, retry = req.ask.call_args_list
    assert len(first.args[0][1]["content"]) > len(retry.args[0][1]["content"])
    req.ask.side_effect = None
    for item in (dict(body="all"), dict(body="all", edits=[])):
        req.ask.return_value = dict(changes=[item])
        with pytest.raises(ValueError):
            learning.tune(req, prompt, key, rows, body)
    for kind, text in (("memory", "x" * 20000), ("tools", body)):
        with pytest.raises(CapacityError):
            learning.tune(req, prompt, (kind, NAME), rows, text)
    req.ask.side_effect = CapacityError("generation limit")
    req.ask.reset_mock()
    with pytest.raises(CapacityError):
        learning.tune(req, prompt, key, rows, body)
    assert req.ask.call_count == 2
    req.ask.side_effect = [CapacityError("provider input limit"), {"changes": []}]
    entries = {key: body}
    assert learning.extract(req, prompt, rows, "preview", entries, "", ["prior"]) == []
    assert not entries
    with pytest.raises(CapacityError):
        learning.extract(req, prompt, rows, "", {}, "x" * 10000, [])
    req.ask.side_effect = CapacityError("refused")
    with pytest.raises(CapacityError):
        learning.extract(req, prompt, rows, "", {}, "", [])


def test_partial_review_never_consumes_unavailable_target():
    session = chat()
    install("memory", "x" * 23000)
    save_memory("cats", "two cats", None)
    turn(session, "I have three cats, fix garden-check.")
    req = Mock(left=3, config=dict(context_window=4096))
    req.ask.return_value = {"changes": []}
    assert not review(session, req)
    markers = [e["data"]["name"] for e in session.events() if e["kind"] == "tuning_checked"]
    assert markers == ["cats"]
    with pytest.raises(CapacityError):
        review(session, req)


@pytest.mark.parametrize("model", ["qwen3:4b", "qwen3.5:4b"])
def test_request_boundaries_and_finish_signals(monkeypatch, model):
    stream = Mock()
    monkeypatch.setattr(httpx, "stream", stream)
    event = Mock()
    config: dict = dict(
        context_window=4096,
        calls=8,
        base_url="http://127.0.0.1:11434/v1",
        model=model,
        otlp_endpoint="",
        provider="openai",
    )
    req = Requests(config, event, lambda: None, secret="test")
    messages = [dict(role="system", content="Only exact excerpts are shown.")]
    with pytest.raises(CapacityError):
        req.ask([dict(role="system", content="私" * 3000)], "tune")
    assert req.left == 8 and not stream.called

    def response(text, status=200):
        stream.return_value = nullcontext(
            httpx.Response(status, request=httpx.Request("POST", config["base_url"]), text=text)
        )

    response("maximum context length exceeded", 400)
    with pytest.raises(CapacityError, match="input limit"):
        req.ask(messages, "tune", shape="edits")
    for reason in ("length", "content_filter", "stop"):
        data = dict(
            choices=[dict(delta=dict(content='{"changes":[]}'), finish_reason=reason)],
            usage=dict(completion_tokens_details=dict(reasoning_tokens=100)),
        )
        response("data: " + json.dumps(data) + "\ndata: [DONE]\n")
        if reason == "stop":
            assert req.ask(messages, "tune", shape="edits") == dict(changes=[])
        else:
            with pytest.raises(CapacityError):
                req.ask(messages, "tune", shape="edits")
    payload = stream.call_args.kwargs["json"]
    assert payload["max_tokens"] == 1024 and payload["reasoning_effort"] == "none"
    assert "body" not in json.dumps(payload["response_format"])
    event.assert_any_call("usage", {"reasoning_tokens": 100})
    answer = dict(delta=dict(content='{"save":false}'), finish_reason="stop")
    response("data: " + json.dumps(dict(choices=[answer])) + "\ndata: [DONE]\n")
    assert req.ask(messages, "session_note") == {"save": False}
    assert stream.call_args.kwargs["json"]["reasoning_effort"] == "none"


def test_queued_review_observes_newer_decision_without_future_messages():
    install("skills", SKILL)
    one, two = chat(), chat()
    turn(one, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(two, "Next time fix garden-check for larger packets.")
    before = two.events()
    cutoff = time.time()
    req = Mock(left=3)
    req.ask.return_value = {"changes": []}
    assert not review(two, req)
    turn(two, "Next time fix garden-check again.")
    for session, events in [(two, before), (one, one.events())]:
        with review_pool(session, events, cutoff) as rows:
            assert not extract(rows, req, Catalog.load(), offline=True)
    req.ask.assert_called_once()
    assert not review(one, req)
    assert req.ask.call_count == 2


@pytest.mark.parametrize("replacement", [{"count": True}, {"count": 1}, {"other": 2}])
def test_tuner_cannot_weaken_workflow(replacement):
    body = json.dumps(STEPS)
    session = chat()
    install("workflows", body)
    used = turn(
        session, "Run file check", ("workflow_used", dict(name=NAME, revision=digest(body)))
    )
    quote = "Please fix garden-check formatting."
    feedback = turn(session, quote)
    item = dict(
        kind="workflows",
        name=NAME,
        quote=quote,
        sources=[used["id"], feedback["id"]],
        body=[STEPS[0], {**STEPS[1], "expect": replacement}],
    )
    req = Mock(left=2)
    req.ask.return_value = {"changes": [item]}
    with pytest.raises(ValueError, match="no valid changes"):
        review(session, req)
    assert not any(e["kind"] == "tuning_checked" for e in session.events())
    assert target("workflows", NAME).read_text() == body


def test_only_visible_sources_can_authorize_an_edit():
    session = chat()
    install("memory", "Garden packets are blue.")
    first = turn(session, "Please fix garden-check to green.")
    for i in range(11):
        turn(session, f"Now fix garden-check to red, v{i}. " + ("其他" * 180))
    req = Mock(left=2, config=dict(context_window=4096))
    req.ask.return_value = {
        "changes": [
            dict(
                kind="memory", name=NAME, sources=[first["id"]], quote=first["data"], body="Green."
            )
        ]
    }
    with pytest.raises(ValueError, match="Invalid tuning"):
        review(session, req)
    visible = req.ask.call_args.args[0][-1]["content"]
    assert "red, v10" in visible and "green" not in visible


def test_auxiliary_schema_and_early_stop(monkeypatch):
    from reflexio_agent.models import _learning_format

    for shape, field in [
        (None, "body"),
        ("edits", "edits"),
        ("steps", "expect"),
        ("review", "keep"),
    ]:
        assert field in json.dumps(_learning_format(shape))
    messages = [dict(role="system", content="review")]
    req = Requests(
        dict(
            context_window=4096,
            provider="anthropic",
            base_url="http://example.test",
            otlp_endpoint="",
            model="claude-sonnet-4",
            calls=2,
        ),
        Mock(),
        lambda: None,
        secret="test",
    )
    data = 'data: {"type":"message_delta","delta":{"stop_reason":"max_tokens"}}\n'
    response = httpx.Response(200, request=httpx.Request("POST", "http://example.test"), text=data)
    monkeypatch.setattr(httpx, "stream", Mock(return_value=nullcontext(response)))
    with pytest.raises(CapacityError, match="generation limit"):
        req.ask(messages, "tune")


def test_pre_catalog_proposal_and_restored_draft():
    from reflexio_agent import operation_learning

    path = install("tools", "ls")
    first = propose("tools", NAME, "ls -a", ["source"])
    for text in ("pwd", "ls"):
        path.write_text(text)
        Catalog.load()
    with pytest.raises(ValueError, match="since proposal"):
        apply(first)
    draft = operation_learning._replacement("tools", NAME, "ls -a", ["source"], digest("ls"))
    assert draft and draft["proposal"] != first
    assert apply(draft["proposal"])["body"] == "ls -a"


def test_history_damage_is_isolated_and_undo_survives_write_failure(monkeypatch):
    from reflexio_agent.components import install_learned_skill, undo

    path = install("skills", SKILL)
    save_memory("fruit", "Apples", None)
    Catalog.load()
    original = revisions.observe

    def fail_post_commit(kind, name, body, **options):
        if body != SKILL:
            raise OSError("disk unavailable")
        return original(kind, name, body, **options)

    with monkeypatch.context() as patch:
        patch.setattr(revisions, "observe", fail_post_commit)
        change = install_learned_skill(
            NAME, SKILL + "Check labels.", ["proof"], digest(SKILL), None, None
        )
    assert change and "Check labels" in path.read_text()
    undo(change)
    assert path.read_text() == SKILL
    (revisions.directory() / "skills" / (NAME + ".json")).write_text("[{}]")
    assert Catalog.load().entries == {("memory", "fruit"): "Apples"}


def test_withdrawal_after_explicit_removal_and_oversized_original():
    s = chat()
    path = install("skills", SKILL)
    req = Mock(left=2)
    turn(s, "Use garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(s, "Please remove garden-check.")
    turn(s, "Cancel that, leave it as it is.")
    assert not review(s, req, True)
    assert path.read_text() == SKILL
    large = SKILL + "x" * 50000
    path.write_text(large)
    Catalog.load()
    turn(s, "Use garden-check", ("skill_used", dict(name=NAME, revision=digest(large))))
    turn(s, "Please fix garden-check.")
    with pytest.raises(CapacityError, match="undo"):
        review(s, req)
    req.ask.assert_not_called()


@pytest.mark.parametrize("kind", ["skills", "subagents"])
def test_archived_evidence_never_resent(kind):
    a, b = chat(), chat()
    body = SKILL if kind == "skills" else "Check invoices."
    install(kind, body)
    used = turn(
        a,
        "Use garden-check",
        (
            "skill_used" if kind == "skills" else "specialist_used",
            dict(name=NAME, revision=digest(body)),
        ),
    )
    quote = "Please fix garden-check. Check labels twice."
    feedback = turn(b, quote)

    def archive(*_, **options):
        (a.path / "archived").touch()
        if kind == "skills":
            raise CapacityError("provider input limit")
        return dict(
            changes=[
                dict(
                    kind=kind,
                    name=NAME,
                    quote=quote,
                    sources=[used["id"], feedback["id"]],
                    body=body + " Check twice.",
                )
            ]
        )

    req = Mock(left=2)
    req.ask.side_effect = archive
    with pytest.raises(ValueError, match="Invalid tuning"):
        review(b, req)
    req.ask.assert_called_once()


def test_cursor_after_enabling_recall_and_cross_chat_correction(monkeypatch):
    a, b = chat(), chat()
    install("skills", SKILL)
    turn(a, "Use garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(a, "Next time fix garden-check.")
    req = Mock(left=3)
    req.event = lambda k, d: a.add("review", k, d)
    req.ask.return_value = {"changes": []}
    extract(a.events(), req, Catalog.load(), offline=True)
    review(a, req)
    req.ask.assert_called_once()
    turn(b, "Next time fix garden-check for cold climates.")
    review(a, req)
    assert req.ask.call_count == 2
    now = time.time() + 86500
    monkeypatch.setattr(time, "time", lambda: now)
    turn(b, "Please fix garden-check again, also for dry climates.")
    review(a, req, True)
    assert req.ask.call_count == 3


def test_withdraw_while_provider_is_answering():
    first, second = chat(), chat()
    path = install("skills", SKILL)
    used = turn(first, "Use garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    row = turn(second, "Please remove garden-check.")
    req = Mock(left=2)

    def reply(*args, **kwargs):
        turn(second, "Cancel that, leave it as it is.")
        return dict(
            changes=[
                dict(
                    kind="skills",
                    name=NAME,
                    sources=[used["id"], row["id"]],
                    quote=row["data"],
                    body=None,
                )
            ]
        )

    req.ask.side_effect = reply
    assert not review(first, req, True)
    assert path.read_text() == SKILL
    assert not review(first, req)
    req.ask.assert_called_once()


def test_review_result_outlives_history_tail():
    a, b = chat(), chat()
    install("skills", SKILL)
    turn(a, "Read garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(a, "Please fix garden-check for cold weather.")
    turn(b, "Hello")
    req = Mock(left=3)
    req.ask.return_value = {"changes": []}
    review(b, req)
    for _ in range(6):
        b.add("more", "assistant", "x" * 47000)
    review(a, req)
    with review_pool(a, a.events(), time.time(), shared=False) as rows:
        assert not extract(rows, req, Catalog.load(), offline=True)
    req.ask.assert_called_once()


def test_local_and_remote_use_same_eligibility_and_raw_boundary():
    a, b = chat(), chat()
    install("skills", SKILL)
    turn(a, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(a, "Please remove garden-check.", status="cancelled")
    turn(b, "Please remove garden-check.", status="cancelled")
    req = Mock(left=2)
    req.ask.return_value = {"changes": []}
    assert not review(a, req) and not review(b, req)
    req.ask.assert_not_called()
    turn(a, "Count the packets twice please.")
    turn(a, "Secret text", attachment=True)
    turn(a, "Remove garden-check", status="cancelled")
    review(a, req)
    req.ask.assert_called_once()
    text = req.ask.call_args.args[0][1]["content"]
    assert "packets twice" in text and "Secret text" not in text and "remove" not in text.lower()
    turn(b, "Please fix garden-check, check the dates too.")
    review(b, req)
    assert req.ask.call_count == 2


def test_triggering_chat_can_revoke_another_chats_removal():
    first, second, trigger = chat(), chat(), chat()
    path = install("skills", SKILL)
    used = turn(first, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    row = turn(second, "Please remove garden-check.")
    turn(trigger, "Hello")
    req = Mock(left=2)

    def reply(*args, **kwargs):
        turn(trigger, "Do not remove garden-check.")
        return dict(
            changes=[
                dict(
                    kind="skills",
                    name=NAME,
                    sources=[used["id"], row["id"]],
                    quote=row["data"],
                    body=None,
                )
            ]
        )

    req.ask.side_effect = reply
    assert not review(trigger, req, True)
    assert path.read_text() == SKILL
    assert not review(trigger, req)
    req.ask.assert_called_once()


def test_omitted_feedback_remains_eligible_after_context_increases():
    session = chat()
    install("memory", "Garden packets are blue.")
    first = turn(session, "Please fix garden-check, count the seeds too.")
    for i in range(6):
        turn(session, f"Now fix garden-check label, v{i}. " + ("其他" * 200))
    req = Mock(left=2, config=dict(context_window=4096))
    req.ask.return_value = {"changes": []}
    review(session, req)
    assert first["data"] not in req.ask.call_args.args[0][1]["content"]
    req.config["context_window"] = 128000
    review(session, req)
    assert req.ask.call_count == 2
    assert first["data"] in req.ask.call_args.args[0][1]["content"]
    review(session, req)
    assert req.ask.call_count == 2


@pytest.mark.parametrize("base", [None, "I prefer green."])
def test_extraction_binds_canonical_name_and_absence(base):
    path = target("memory", "garden-color")
    if base:
        save_memory("garden-color", base, None)
    event = chat().add("run", "user", "I prefer blue for my garden color.")
    req = Mock(left=2)

    def respond(*args, **kwargs):
        save_memory("garden-color", "I prefer red.", digest(base))
        save_memory("garden-color", base, digest("I prefer red."))
        return dict(
            changes=[
                dict(
                    kind="memory",
                    name="Garden Color",
                    sources=[event["id"]],
                    quote=event["data"],
                    body="I prefer blue.",
                )
            ]
        )

    req.ask.side_effect = respond
    with pytest.raises(ValueError, match="no valid changes"):
        extract([event], req, Catalog.load())
    assert (path.read_text() if path.exists() else None) == base
    req.ask.side_effect = None
    req.ask.return_value = dict(
        changes=[
            dict(
                kind="memory",
                name="Garden Color",
                sources=[event["id"]],
                quote=event["data"],
                body="I prefer blue.",
            )
        ]
    )
    assert extract([event], req, Catalog.load())
    current = Catalog.load().lineage["memory", "garden-color"]
    assert current["origin"] == "extractor" and current["sources"] == [event["id"]]


def test_creation_proposal_expires_on_create_and_remove():
    from reflexio_agent import operation_learning
    from reflexio_agent.components import undo

    old = propose("tools", NAME, "ls", ["source"])
    new = propose("tools", NAME, "pwd", ["source"])
    apply(new)
    undo(new)
    with pytest.raises(ValueError, match="since proposal"):
        apply(old)
    assert not list(operation_learning.pending(Catalog.load().lineage))
    assert apply(propose("tools", NAME, "ls", ["source"]))["body"] == "ls"


def test_partial_feedback_and_selection_limit_do_not_hide_unseen_text():
    s = chat()
    install("skills", SKILL)
    turn(s, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    req = Mock(left=2, config=dict(context_window=4096))
    req.ask.return_value = {"changes": []}
    turn(s, "Please fix garden-check " + "a" * 2500 + " use bigger pots " + "b" * 2500)
    review(s, req)
    review(s, req)
    assert req.ask.call_count == 1 and "bigger pots" not in str(req.ask.call_args_list)
    req.config["context_window"] = 128000
    review(s, req)
    assert req.ask.call_count == 2 and "bigger pots" in str(req.ask.call_args_list)
    for i in range(14):
        turn(s, f"Please fix garden-check on weekday {i}!")
    review(s, req)
    assert "weekday 0!" not in str(req.ask.call_args)
    review(s, req)
    assert "weekday 0!" in str(req.ask.call_args)
    review(s, req)
    assert req.ask.call_count == 4


def test_inflight_withdrawal_and_retry_branch():
    s, trigger = chat(), chat()
    install("skills", SKILL)
    turn(s, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(s, "Please remove garden-check.")
    s.add("why", "started", {})
    s.add("why", "user", "Why?")
    answer = s.add("why", "assistant", "Sure")
    s.add("why", "finished", "complete")
    branch, *_ = s.retry_branch(answer["id"])
    turn(trigger, "Hello")
    req = Mock(left=2)
    req.ask.return_value = {"changes": []}
    s.add("cancel", "started", {})
    s.add("cancel", "user", "Cancel that, leave it as it is.")
    review(trigger, req, True)
    s.add("cancel", "finished", "complete")
    turn(branch, "Why?")
    review(branch, req)
    assert "remove garden-check" not in str(req.ask.call_args_list)


def test_current_recall_permission_and_delegated_data(tmp_path):
    from reflexio_agent.core.sessions import TASK_ENVELOPE

    s, other = chat(), chat()
    path = install("skills", SKILL)
    use = turn(s, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(other, TASK_ENVELOPE + "Next time fix garden-check, use bigger pots.")
    req = Mock(left=2)
    review(s, req)
    req.ask.assert_not_called()
    row = turn(other, "Remove garden-check.")
    config = tmp_path / "config.yaml"
    config.write_text("chat_recall: false\n")
    review(s, req)
    req.ask.assert_not_called()
    config.unlink()

    def revoke(*args, **kwargs):
        config.write_text("chat_recall: false\n")
        return {
            "changes": [
                dict(
                    kind="skills",
                    name=NAME,
                    body=None,
                    quote=row["data"],
                    sources=[use["id"], row["id"]],
                )
            ]
        }

    req.ask.side_effect = revoke
    assert not review(s, req)
    req.ask.assert_called_once()
    assert path.read_text() == SKILL


def test_late_usage_cannot_mask_unseen_cancellation():
    session = chat()
    install("skills", SKILL)
    turn(session, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    row = turn(session, "Please remove garden-check.")
    before = session.events()
    cutoff = time.time()
    turn(session, "Cancel that.")
    late = session.add(row["run"], "usage", {})
    req = Mock(left=2)
    with review_pool(session, before + [late], cutoff) as rows:
        assert not extract(rows, req, Catalog.load(), offline=True, auto_session=session)
    req.ask.assert_not_called()


def test_new_chat_can_withdraw_request_in_flight():
    session = chat()
    path = install("skills", SKILL)
    use = turn(session, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    row = turn(session, "Please remove garden-check.")
    req = Mock(left=2)

    def respond(*args, **kwargs):
        turn(chat(), "Do not remove garden-check.")
        return {
            "changes": [
                dict(
                    kind="skills",
                    name=NAME,
                    body=None,
                    quote=row["data"],
                    sources=[use["id"], row["id"]],
                )
            ]
        }

    req.ask.side_effect = respond
    assert not review(session, req)
    assert path.read_text() == SKILL
    req.ask.assert_called_once()


def test_older_feedback_includes_later_correction_as_context_only():
    session = chat()
    install("memory", "I have two cats.")
    turn(
        session,
        "Check my pets",
        ("memory_used", dict(name=NAME, revision=digest("I have two cats."))),
    )
    turn(session, "I have three cats.")
    turn(session, "Actually I still have two cats.")
    req = Mock(left=2)
    req.ask.return_value = {"changes": []}
    review(session, req, True)
    turn(session, "Thanks!")
    review(session, req)
    assert req.ask.call_count == 2
    data = json.loads(req.ask.call_args.args[0][1]["content"].split("\n")[0])
    assert data[-3]["data"] == "I have three cats."
    assert data[-2] == {"kind": "reviewed", "data": "Actually I still have two cats."}


def test_need_complete_original_for_removal():
    session = chat()
    body = SKILL + "More lines of checks.\n" * 850
    install("skills", body)
    turn(session, "Use garden-check", ("skill_used", dict(name=NAME, revision=digest(body))))
    turn(session, "Remove garden-check.")
    req = Mock(left=2, config=dict(context_window=4096))
    req.ask.return_value = {"changes": []}
    with pytest.raises(CapacityError, match="removal"):
        review(session, req)
    req.ask.assert_not_called()
    req.config["context_window"] = 128000
    review(session, req)
    req.ask.assert_called_once()


def test_withdrawal_only_cancels_named_request():
    session = chat()
    install("skills", SKILL)
    turn(session, "Use garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(session, "Next time count garden-check packets twice.")
    turn(session, "Do not remove audit. Instead fix garden-check to check expiry dates.")
    req = Mock(left=2)
    req.ask.return_value = {"changes": []}
    review(session, req)
    prompt = req.ask.call_args.args[0][1]["content"]
    assert "packets twice" in prompt and "expiry dates" in prompt


@pytest.mark.parametrize(
    "text", ["Do not remove it.", "Don’t delete that.", "Do not remove it after all."]
)
def test_same_chat_withdrawal_without_a_name(text):
    session = chat()
    install("skills", SKILL)
    turn(session, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(session, "Please remove garden-check.")
    turn(session, text)
    req = Mock(left=2)
    assert not review(session, req)
    req.ask.assert_not_called()


def test_unfinished_named_withdrawal_in_another_chat():
    session, other = chat(), chat()
    install("skills", SKILL)
    turn(session, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(session, "Please remove garden-check.")
    other.add("open", "started", {})
    other.add("open", "user", "Do not remove garden-check.")
    req = Mock(left=2)
    assert not review(session, req)
    req.ask.assert_not_called()


def test_remove_a_step_is_an_edit_even_after_large_tool_outputs():
    session = chat()
    body = SKILL + "More lines of checks.\n" * 850
    install("skills", body)
    turn(session, "Use garden-check", ("skill_used", dict(name=NAME, revision=digest(body))))
    row = turn(session, "Please remove the duplicate count step in garden-check.")
    for _ in range(6):
        session.add(row["run"], "tool_result", "x" * 48000)
    req = Mock(left=2, config=dict(context_window=4096))
    req.ask.return_value = {"changes": []}
    review(session, req)
    req.ask.assert_called_once()
    assert req.ask.call_args.kwargs["shape"] == "edits"


@pytest.mark.parametrize(
    "message",
    [
        "Never mind about audit.",
        "Cancel the request to remove audit.",
        "Do not remove the tool garden-check.",
    ],
)
def test_unrelated_withdrawal_keeps_same_chat_feedback(message):
    session = chat()
    install("skills", SKILL)
    turn(session, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    turn(session, "Next time check garden-check dates.")
    turn(session, message)
    req = Mock(left=2)
    req.ask.return_value = {"changes": []}
    review(session, req)
    assert "garden-check dates" in req.ask.call_args.args[0][1]["content"]


def test_pre_upgrade_draft_after_observed_deletion(tmp_path):
    from reflexio_agent import operation_learning
    from reflexio_agent.components import undo

    old = propose("tools", NAME, "ls", ["source"])
    path = tmp_path / ".internal" / "learning" / "candidates" / old
    record = json.loads(path.read_text())
    del record["base_revision"]
    path.write_text(json.dumps(record))
    assert list(operation_learning.pending(Catalog.load().lineage))
    other = propose("tools", NAME, "pwd", ["source"])
    apply(other)
    undo(other)
    with pytest.raises(ValueError, match="since proposal"):
        apply(old)
    assert not list(operation_learning.pending(Catalog.load().lineage))


@pytest.mark.parametrize("filler", ["花园", "👍", 'a"\n', "x"])
def test_budget_for_long_corrections_in_small_context(filler):
    from reflexio_agent.context.budget import tokens

    session = chat()
    install("skills", SKILL)
    turn(session, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    correction = " 下次 garden-check 请检查日期。 "
    turn(session, filler * 3000 + correction + filler * 3000)
    req = Mock(left=2, config=dict(context_window=4096))
    req.ask.return_value = {"changes": []}
    review(session, req)
    req.ask.assert_called_once()
    payload = req.ask.call_args.args[0]
    excerpt = json.loads(payload[1]["content"].split("\n")[0])[-1]["data"]
    assert correction in excerpt
    assert tokens(learning.encode(excerpt)) <= learning.limit(req, "tune") // 3
    check_request(req.config, payload, "tune", {}, req.event)
    review(session, req)
    req.ask.assert_called_once()


@pytest.mark.parametrize(
    "reason", ["max_tokens", "model_context_window_exceeded", "max_output_tokens"]
)
def test_interrupted_extraction_retries_once_at_lower_budget(reason, monkeypatch):
    req = Requests(
        dict(
            context_window=4096,
            provider="anthropic",
            base_url="http://example.test",
            otlp_endpoint="",
            model="claude-sonnet-4",
            calls=3,
        ),
        Mock(),
        lambda: None,
        secret="test",
    )
    stop = (
        {"type": "response.incomplete", "response": {"incomplete_details": {"reason": reason}}}
        if reason == "max_output_tokens"
        else {"type": "message_delta", "delta": {"stop_reason": reason}}
    )

    def stream(*args, **kwargs):
        return nullcontext(
            httpx.Response(
                200,
                request=httpx.Request("POST", "http://example.test"),
                text="data: " + json.dumps(stop) + "\n",
            )
        )

    send = Mock(side_effect=stream)
    monkeypatch.setattr(httpx, "stream", send)
    with pytest.raises(CapacityError, match="generation limit|provider input limit"):
        learning.extract(
            req, "Review", [{"kind": "user", "id": "e1", "data": "My pets"}], "", {}, "", []
        )
    assert send.call_count == 2
    assert "single strongest change" in str(send.call_args.kwargs["json"])


def test_review_index_failure_preserves_notice_and_undo(monkeypatch):
    from reflexio_agent import learning_evidence
    from reflexio_agent.components import undo

    session = chat()
    path = install("skills", SKILL)
    use = turn(session, "Run garden-check", ("skill_used", dict(name=NAME, revision=digest(SKILL))))
    feedback = turn(session, "Please fix garden-check. Check dates.")
    change = dict(
        kind="skills",
        name=NAME,
        sources=[use["id"], feedback["id"]],
        quote=feedback["data"],
        body=SKILL + "Check dates.\n",
    )
    req = Mock(left=2)
    req.ask.return_value = {"changes": [change]}
    monkeypatch.setattr(
        learning_evidence, "_replace_text", Mock(side_effect=OSError("index unavailable"))
    )
    (result,) = review(session, req)
    assert session.events()[-1]["kind"] == "learning_warning"
    assert path.read_text() == change["body"]
    undo(result["change"])
    assert path.read_text() == SKILL


def test_dashboard_explicit_deletion_with_corrupt_history():
    from reflexio_agent.interfaces.dashboard import delete

    path = install("skills", SKILL)
    Catalog.load()
    index = revisions.directory() / "skills" / (NAME + ".json")
    index.write_text("[{}]")
    result = delete("skills", ["installed/" + NAME])
    assert not path.exists() and not result["skipped"]
    assert index.read_text() == "[{}]"
