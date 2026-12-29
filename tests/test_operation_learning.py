"""Replay the same interactions through extraction, consolidation and review."""

import json
from unittest.mock import Mock

import pytest

from reflexio_agent import operation_learning as ops
from reflexio_agent.components import apply, propose, show, target, undo
from reflexio_agent.context import Catalog
from reflexio_agent.conversation_learning import InvalidLearningResponse, extract

pytestmark = pytest.mark.evaluation


@pytest.fixture(autouse=True)
def local(monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    return tmp_path


USER = "Count files and check totals each week."
STEPS = [
    {"code": "result={'count': 2}", "expect": {"count": 2}},
    {"code": "result={'valid':previous['count']>0}", "expect": {"valid": True}},
]


def observation(i, script, run="now"):
    data = {"call": i, "result": {"returncode": 0}}
    ops.observe(
        "run_tool", {"name": "bash", "inputs": {"script": script}}, data["result"], data, {}, {}
    )
    return dict(id=i, run=run, kind="tool_result", data=data)


def sample():
    history = [
        observation("old1", "wc -l a.csv", "old"),
        observation("old2", "sort a.csv", "old"),
        dict(run="old", kind="finished", data="complete"),
    ]
    rows = [
        dict(id="u", kind="user", data=USER),
        observation("r1", "wc -l b.csv"),
        observation("r2", "sort b.csv"),
    ]
    examples = {"r1": {"script": "wc -l b.csv"}, "r2": {"script": "sort b.csv"}}
    return rows, ops.repeated(history, rows, examples)


def learn(*changes, keep=(0,), repeats=None, left=2):
    rows, matched = sample()
    req = Mock(left=left)
    req.ask.side_effect = [
        {"changes": []},
        {
            "changes": [
                {**c, "sources": ["u1" if i == "u" else i for i in c["sources"]]} for c in changes
            ]
        },
        {"keep": list(keep)},
    ]
    result = extract(rows, req, Catalog.load(), repeats=matched if repeats is None else repeats)
    return result, req


def candidate(**kw) -> dict:
    return dict(
        dict(kind="tools", name="count-files", sources=["u", "r1"], quote=USER, body="wc -l *.csv"),
        **kw,
    )


def test_repeat_gate_is_ordered_and_private():
    old = observation("a", "wc -l a.csv", "old")
    other = observation("b", "sort a.csv", "old")
    rows = [observation("c", "sort b.csv"), observation("d", "wc -l b.csv")]
    assert "a.csv" not in json.dumps(old)
    examples = {"c": dict(script="sort b.csv"), "d": dict(script="wc -l b.csv")}
    assert not ops.repeated([old, other], rows, examples)
    history = [old, other, dict(run="old", kind="finished", data="complete")]
    assert len(ops.repeated(history, rows, examples)) == 1
    assert len(ops.repeated(history, rows[::-1], examples)) == 2
    extra = observation("e", "sort b.csv")
    matches = ops.repeated(history, [*rows, extra], {**examples, "e": examples["c"]})
    assert list(matches) == ["d", "e"]
    assert not ops.repeated(history, rows, {})
    examples = {}
    for tool, args, value in [
        ("host_command", {}, {}),
        ("shell", {"script": "ls"}, {"returncode": 1}),
        ("run_code", {"code": "fail"}, {"error": "private"}),
        ("run_tool", {"name": "unrelated"}, {}),
        ("run_tool", {"name": []}, {}),
        ("run_tool", {"name": "python", "inputs": []}, {}),
        ("run_tool", {"name": "python", "argv": []}, {}),
    ]:
        ops.observe(tool, args, value, {}, examples, {})
    assert not examples
    ops.observe("run_code", {"code": "result=12"}, {"output": 12}, {"call": "a"}, examples, {})
    assert examples == {"a": {"code": "result=12"}}


def test_reuse_exact_script_before_asking_for_another_operation():
    path = target("tools", "count-csv")
    path.parent.mkdir(parents=True)
    path.write_text("wc -l b.csv\n")
    _, matched = sample()
    _, req = learn(repeats={"r1": matched["r1"]})
    assert [call.args[1] for call in req.ask.call_args_list] == ["extract"]
    assert path.read_text() == "wc -l b.csv\n"
    # A matching retrieval fingerprint alone cannot settle equivalence.
    for example in [{"script": "wc -l a.csv"}, {"code": "result = 1"}, {"tested": "temp"}]:
        assert not ops.covered({"r1": example}, Catalog.load())
    # A sequence can still justify a workflow, even with both tools installed.
    other = target("tools", "sort-csv")
    other.parent.mkdir()
    other.write_text("sort b.csv")
    assert not ops.covered(matched, Catalog.load())


def test_automatic_draft_review_reuse_and_undo():
    draft = candidate()
    (item,), req = learn(draft)
    assert [call.args[1] for call in req.ask.call_args_list] == [
        "extract",
        "operation_extract",
        "capability_review",
    ]
    path = target("tools", draft["name"])
    assert not path.exists()
    record = json.loads(show(item["proposal"]))
    assert record["evidence"] == ["u", "r1", "old1"]
    assert learn(candidate(name="duplicate"))[0] == []
    assert "pending/tools/count-files" in ops.context(Catalog.load(), "count files")
    apply(item["proposal"])
    assert not list(ops.pending())
    assert path.read_text() == draft["body"]
    assert learn(draft)[0] == []
    undo(item["proposal"])
    assert not list(ops.pending())
    assert not path.exists()


def test_review_selects_checked_workflow_over_single_operation():
    flow = candidate(name="verify-totals", kind="workflows", body=STEPS, sources=["u", "r1", "r2"])
    (result,), _ = learn(candidate(), flow, keep=[1])
    assert json.loads(show(result["proposal"]))["kind"] == "workflows"
    assert not learn(candidate(), keep=[])[0]
    assert not learn(candidate(), keep=[True])[0]
    assert not learn(candidate(), left=0)[0]
    assert len(learn(candidate(), flow, keep=[0, 1])[0]) == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(quote="unrelated text"),
        dict(sources=["u"]),
        dict(sources=["other", "r1"]),
        dict(body="if"),
        dict(body=2),
        dict(kind="workflows", body=STEPS),
        *[
            dict(kind="workflows", sources=["u", "r1", "r2"], body=body)
            for body in [
                ["instructions", "more"],
                STEPS[:1],
                STEPS[:1] * 2,
                [STEPS[0], dict(STEPS[1], code="(")],
            ]
        ],
    ],
)
def test_unverified_or_wrong_kind_rejected(kwargs):
    with pytest.raises(InvalidLearningResponse):
        learn(candidate(**kwargs))


def test_no_repeats_no_program_learning():
    assert learn(candidate(), repeats={})[0] == []


def test_retain_exact_tested_connector_once():
    spec = {"lookup": {"endpoint": "https://example.org", "parameters": ["q"]}}
    examples = {}
    record = {"call": "r1"}
    ops.observe("build_tool", {"name": "lookup"}, {"data": 1}, record, examples, spec)
    history = [
        dict(run="old", id="old", kind="tool_result", data=record),
        dict(run="old", kind="finished", data="complete"),
    ]
    rows = [dict(id="r1", kind="tool_result", data=record)]
    assert not ops.repeated(history, rows, examples, {"lookup": {"parameters": ["changed"]}})
    repeats = ops.repeated(history, rows, examples, spec)
    assert learn(candidate(name="lookup", body="retain"), repeats=repeats)[0] == [
        {"retain": "lookup"}
    ]
    with pytest.raises(InvalidLearningResponse):
        learn(candidate(), repeats=repeats)
    history.append(dict(kind="retention_suggested", data="lookup"))
    assert not ops.repeated(history, rows, examples, spec)


def test_independent_namespaces_and_reviewer_failure(local):
    apply(propose("subagents", "count-files", "Check records", []))
    (draft,) = learn(candidate())[0]
    assert json.loads(show(draft["proposal"]))["kind"] == "tools"
    folder = local / ".internal/learning/candidates"
    (folder / "broken").write_text("{")
    assert len(list(ops.pending())) == 1
    requests = Mock(left=1)
    requests.ask.side_effect = RuntimeError
    assert ops.review([candidate()], requests, "", {}) == []
    requests.ask.side_effect = InterruptedError
    with pytest.raises(InterruptedError):
        ops.review([candidate()], requests, "", {})


def test_budgeted_discovery_hides_code_and_keeps_late_matches():
    from reflexio_agent.tools import reusable

    items = {
        ("tools", "count-files"): "# Count CSV files\nwc -l *.csv",
        ("workflows", "yearly-export"): json.dumps(STEPS),
    }
    temp = {"convert": {"parameters": ["from", "to"], "script": "private command"}}
    full = reusable.context(items, temp, "anything")
    assert "tools: count-files()" in full and "workflows: yearly-export()" in full
    assert "convert(from, to) (tested in chat)" in full
    assert "private" not in full and "previous" not in full and "wc -l" not in full
    items.update({("tools", f"item-{i}"): "# unrelated\npwd" for i in range(240)})
    assert (
        reusable.context(items, temp, "yearly exports", budget=90) == "workflows: yearly-export()"
    )
    assert reusable.context(items, temp, "CSV", budget=4) == ""
    assert reusable.discover(items, temp, "yearly-export")[0]["call"] == "workflow"
    assert "workflows/yearly-export" in ops.context(Catalog(items, {}), "export")


def test_small_or_invalid_operation_budget():
    assert learn(candidate(), left=1)[0] == []
    rows, repeated = sample()
    requests = Mock()
    requests.ask.return_value = {}
    valid = {r["id"]: r for r in rows}
    assert ops.extract(requests, valid, repeated, {}) == []
    requests.ask.side_effect = RuntimeError
    assert ops.extract(requests, valid, repeated, {}) == []
    requests.ask.side_effect = InterruptedError
    with pytest.raises(InterruptedError):
        ops.extract(requests, valid, repeated, {})


def test_executable_review_cannot_veto_a_separate_skill():
    rows, repeated = sample()
    role = dict(kind="subagents", name="auditor", body="Check totals", sources=["u"], quote=USER)
    skill = candidate(
        kind="skills", body="---\nname: count-files\ndescription: CSV\n---\nCount files"
    )
    req = Mock(left=3)
    req.ask.side_effect = [
        {"changes": [role, skill]},
        {"changes": [candidate(sources=["u1", "r1"])]},
        {"keep": [0]},
    ]
    saved, item = extract(rows, req, Catalog.load(), repeats=repeated)
    assert json.loads(show(item["proposal"]))["kind"] == "tools"
    assert saved["skill"] == "count-files"
    assert target("skills", "count-files").exists()
    assert not target("subagents", "auditor").exists()


def test_singular_kind_and_state_contract():
    (draft,), _ = learn(candidate(kind="tool", name="Count CSV Files"))
    assert json.loads(show(draft["proposal"]))["name"] == "count-csv-files"
    with pytest.raises(ValueError, match="Missing workflow result"):
        ops.validate_body("workflows", [dict(code="pass", expect={"x": True}), STEPS[1]])


def test_specialist_review_rejects_unsupported_role():
    row = {
        "id": "u",
        "kind": "user",
        "data": "Create specialist finance-editor for expense reviews.",
    }
    role = dict(
        kind="subagents",
        name="finance-editor",
        body="Review expenses.",
        sources=["u"],
        quote=row["data"],
    )
    request = Mock(left=1)
    request.ask.side_effect = [{"changes": [role]}, {"keep": []}]
    assert not extract([row], request, Catalog.load())
    assert not target("subagents", "finance-editor").exists()


def test_failed_apply_keeps_draft_pending():
    first = propose("tools", "check", "ls", [])
    second = propose("tools", "check", "pwd", [])
    apply(first)
    with pytest.raises(ValueError):
        apply(second)
    assert [item["id"] for item in ops.pending()] == [second]


def test_unsupported_role_does_not_block_repeated_command():
    rows, repeated = sample()
    req = Mock(left=3)
    req.ask.side_effect = [
        {"changes": [{"kind": "subagents", "name": "unrelated"}]},
        {"changes": [candidate(sources=["u1", "r1"])]},
        {"keep": [0]},
    ]
    (item,) = extract(rows, req, Catalog.load(), repeats=repeated)
    assert json.loads(show(item["proposal"]))["kind"] == "tools"


@pytest.mark.parametrize("base", [None, "ls"])
def test_operation_alias_cannot_rebase_after_external_edit(base):
    path = target("tools", "count-files")
    path.parent.mkdir(parents=True)
    if base:
        path.write_text(base)
    rows, repeated = sample()
    rows[0]["data"] = "Please update Count Files to count lines."
    req = Mock(left=3)
    catalog = Catalog.load()
    path.write_text("pwd")
    Catalog.load()
    if base:
        path.write_text(base)
    else:
        path.unlink()
    Catalog.load()
    req.ask.side_effect = [
        {"changes": []},
        {"changes": [candidate(name="Count Files", quote=rows[0]["data"], sources=["u1", "r1"])]},
        {"keep": [0]},
    ]
    with pytest.raises(InvalidLearningResponse):
        extract(rows, req, catalog, repeats=repeated)
    assert not list(ops.pending())


def test_extraction_workflow_update_must_preserve_checks():
    rows, repeats = sample()
    evidence = {r["id"]: r for r in rows}
    quote = "Update verify-totals."
    evidence["u"]["data"] = quote
    path = target("workflows", "verify-totals")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(STEPS))
    item = candidate(
        name="verify-totals",
        kind="workflows",
        body=[STEPS[0], {**STEPS[1], "expect": {"valid": False}}],
        sources=["u", "r1", "r2"],
        quote=quote,
    )
    with pytest.raises(ValueError, match="retain the existing workflow checks"):
        ops.stage(item, evidence, repeats, Catalog.load())
    assert not list(ops.pending())
    assert json.loads(path.read_text()) == STEPS


def test_extraction_reuses_equivalent_saved_queries(local):
    definition = {"endpoint": "https://example.org/search", "parameters": ["q", "count"]}
    spec = {"lookup": definition}
    folder = local / "tools"
    folder.mkdir()
    path = folder / "another.json"
    examples = {}
    record = {"call": "r1"}
    ops.observe("build_tool", {"name": "lookup"}, {"data": 1}, record, examples, spec)
    history = [
        dict(run="old", id="old", kind="tool_result", data=record),
        dict(run="old", kind="finished", data="complete"),
    ]
    rows = [dict(id="r1", kind="tool_result", data=record)]
    path.write_text(
        json.dumps({**definition, "parameters": ["count", "q"], "description": "Text search"})
    )
    assert not ops.repeated(history, rows, examples, spec)
    for update in (dict(endpoint="https://example.org/find"), dict(parameters=["q"])):
        path.write_text(json.dumps({**definition, **update}))
        assert ops.repeated(history, rows, examples, spec)


def test_procedure_alias_skipped_without_turning_it_into_a_standing_rule():
    from reflexio_agent.conversation_learning import _apply

    text = "---\nname: audit\ndescription: Check totals\n---\nCount eligible rows."
    apply(propose("skills", "audit", text, ["example"]))
    catalog = Catalog.load()
    alias = text.replace("name: audit", "name: totals")
    quote = "Always check totals."
    evidence = {"q": dict(kind="user", data=quote)}
    item = dict(kind="skills", name="totals", sources=["q"], quote=quote, body=alias)
    assert _apply(item, evidence, catalog.entries, catalog, False) is None
    assert not target("skills", "totals").exists()
    item["body"] = alias.replace("name: totals", "name: totals\nmetadata:\n  type: rule")
    assert _apply(item, evidence, catalog.entries, catalog, False)


@pytest.mark.parametrize("owner", ["tools", "workflows"])
def test_operation_prompt_only_offers_eligible_kinds(owner):
    rows, repeats = sample()
    requests = Mock()
    other = "workflows" if owner == "tools" else "tools"
    requests.ask.return_value = {"changes": [{"kind": other, "sources": ["r1"]}]}
    assert ops.extract(requests, {r["id"]: r for r in rows}, repeats, {}, {owner}) == []
    prompt = str(requests.ask.call_args.args[0])
    assert f"{owner} only" in prompt
    assert ("For workflows require" in prompt) == (owner == "workflows")
    assert ("For a tested tool" in prompt) == (owner == "tools")
