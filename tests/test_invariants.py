import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from reflexio_metarsi.controller import distill, model_context
from reflexio_metarsi.demo import demo_tasks
from reflexio_metarsi.evaluation import finite_float, improves, same_json
from reflexio_metarsi.models import (
    Attempt,
    DataProposal,
    Harness,
    HarnessProposal,
    PolicyProposal,
    Signal,
    State,
    Task,
    digest,
)
from reflexio_metarsi.provider import Budget, BudgetExceeded
from reflexio_metarsi.runtime import command
from reflexio_metarsi.store import Store


def attempt(passed: int, *, task: str = "a", split: str = "probe") -> Attempt:
    return Attempt.model_validate(
        {
            "task_id": task,
            "harness_id": digest(Harness()),
            "split": split,
            "passed": passed,
            "total": 2,
            "calls": 2,
            "trajectory": {},
            "evidence": [
                {"id": "success", "passed": True, "task_id": task, "input": [2, 4], "actual": 3},
                {"id": "failure", "passed": False, "task_id": task, "input": [], "actual": None},
            ],
        }
    )


@pytest.mark.parametrize(
    "schema,payload",
    [
        (HarnessProposal, {"harness": {}, "reason": "x", "evaluator": "always pass"}),
        (HarnessProposal, {"harness": {"tools": ["host_shell"]}, "reason": "x"}),
        (PolicyProposal, {"instruction": "x", "reason": "x", "calls": 999}),
    ],
)
def test_write_surfaces_reject_protected_fields(schema, payload):
    with pytest.raises(ValidationError):
        schema.model_validate(payload)


def test_data_requires_current_successful_probe_evidence():
    state = State()
    signal = Signal(state_id=digest(state), attempts=(attempt(1),))
    result = distill(state, signal, DataProposal(evidence_ids=("success",), lesson="A hypothesis"))
    assert result.examples[0].output == 3
    assert result.examples[0].evidence_id == "success"
    for identity in ("failure", "fabricated"):
        with pytest.raises(ValueError, match="successful probe"):
            distill(state, signal, DataProposal(evidence_ids=(identity,), lesson="x"))
    with pytest.raises(ValueError, match="Stale"):
        distill(result, signal, DataProposal(evidence_ids=("success",), lesson="x"))


@pytest.mark.parametrize("split", ["selection", "sealed"])
def test_selection_and_sealed_evidence_never_enter_model_context(split):
    state = State()
    signal = Signal(state_id=digest(state), attempts=(attempt(1, split=split),))
    with pytest.raises(ValueError, match="probe evidence"):
        model_context(state, signal)
    with pytest.raises(ValueError, match="successful probe"):
        distill(state, signal, DataProposal(evidence_ids=("success",), lesson="x"))


def test_promotion_rejects_ties_and_per_task_regressions():
    before = (attempt(1, task="a"), attempt(1, task="b"))
    assert not improves(before, before)
    assert improves(before, (attempt(2, task="a"), attempt(1, task="b")))
    assert not improves(before, (attempt(2, task="a"), attempt(0, task="b")))
    with pytest.raises(ValueError, match="matched"):
        improves(before, (attempt(2, task="other"),))


def test_nested_budgets_charge_parent_and_stop_before_a_request():
    charges = []
    root = Budget(3, on_reserve=charges.append)
    first = Budget(2, parent=root)
    first.reserve()
    first.reserve()
    with pytest.raises(BudgetExceeded):
        first.reserve()
    second = Budget(2, parent=root)
    second.reserve()
    with pytest.raises(BudgetExceeded):
        second.reserve()
    assert root.used == 3 and second.used == 1 and charges == [1, 2, 3]


def test_input_splits_must_be_disjoint():
    data = demo_tasks()[0].model_dump(mode="json")
    data["sealed"] = data["probe"]
    with pytest.raises(ValidationError, match="disjoint"):
        Task.model_validate(data)


@pytest.mark.parametrize(
    "actual,expected,equal",
    [
        (True, 1, False),
        ([True], [1], False),
        ({"x": True}, {"x": 1}, False),
        (1.0, 1, True),
        ([1, 2], [1, 2, 3], False),
    ],
)
def test_grading_uses_json_types(actual, expected, equal):
    assert same_json(actual, expected) is equal


def test_ledger_detects_modified_events_and_checkpoint_forks(tmp_path: Path):
    store = Store(tmp_path)
    store.event("request", used=1)
    store.checkpoint({"state": "boundary"})
    store.event("request", used=2)
    reloaded = Store(tmp_path)
    assert reloaded.load()["state"] == "boundary"
    assert reloaded.used == 2  # Partial-step requests survive resumption.
    lines = store.ledger.read_text().splitlines()
    item = json.loads(lines[0])
    item["used"] = 0
    lines[0] = json.dumps(item)
    store.ledger.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match="integrity"):
        Store(tmp_path)


def test_artifacts_have_resolvable_parents_and_detect_corruption(tmp_path: Path):
    store = Store(tmp_path)
    parent = store.artifact("state", {"version": 1})
    child = store.artifact("state", {"version": 2}, (parent,))
    assert json.loads((tmp_path / "artifacts" / f"{child}.json").read_text())["parents"] == [parent]
    with pytest.raises(ValueError, match="parent"):
        store.artifact("state", {}, ("missing",))
    (tmp_path / "artifacts" / f"{parent}.json").write_text("{}")
    with pytest.raises(ValueError, match="integrity"):
        store.artifact("state", {"version": 1})


def test_command_timeout_and_output_limit():
    result = command(["python", "-c", "import time; time.sleep(5)"], timeout=1)
    assert result["returncode"] == -1 and "timed out" in result["exception_info"]
    result = command(["python", "-c", "print('a' * 200000)"], timeout=5)
    assert result["returncode"] == -1 and len(result["output"]) <= 65536


def test_grading_rejects_exponent_overflow():
    with pytest.raises(ValueError, match="Non-finite"):
        finite_float("1e999")
