"""Policy changes must earn promotion through the actual controller search interface."""

import json
from pathlib import Path

import pytest

from reflexio_metarsi.controller import Controller, run_term
from reflexio_metarsi.demo import demo_tasks
from reflexio_metarsi.evaluation import Evaluator
from reflexio_metarsi.models import (
    Attempt,
    Decision,
    Harness,
    HarnessProposal,
    Policies,
    PolicyProposal,
    Settings,
    State,
    digest,
)
from reflexio_metarsi.provider import Budget, Provider
from reflexio_metarsi.store import Store


class TrialEvaluator(Evaluator):
    """Controlled task outcome: a specified harness skill changes correctness."""

    def evaluate(self, harness, provider, split):
        provider.budget.reserve()
        success = "good" in harness.skills
        return (
            Attempt(
                task_id="mean",
                harness_id=digest(harness),
                split=split,
                passed=2 if success else 1,
                total=2,
                calls=1,
                evidence=(),
                trajectory={},
            ),
        )


def test_scheduler_policy_promotes_only_if_it_builds_a_better_successor(
    tmp_path: Path, monkeypatch
):
    def propose(self, role, instruction, context, schema):
        self.budget.reserve()
        if role == "rewrite_scheduler":
            return PolicyProposal(instruction="better", reason="Try harness before stopping")
        if role == "scheduler":
            return Decision(
                action="harness" if instruction == "better" else "stop", reason="fixture"
            )
        return HarnessProposal(harness=Harness(skills=("good",)), reason="fixture")

    monkeypatch.setattr(Provider, "propose", propose)
    settings = Settings(pilot_calls=16, pilot_steps=1, agent_steps=2)
    provider = Provider(settings, Budget(60))
    store = Store(tmp_path)
    controller = Controller(TrialEvaluator(demo_tasks(), settings), provider, store)
    state = State(policies=Policies(scheduler="stop"))
    candidate = controller.rewrite(state, controller.signal(state), "scheduler")
    assert candidate.policies.scheduler == "better"
    assert (
        candidate.harness == state.harness
    )  # Only the policy is installed, not its pilot successor.
    assert provider.budget.used <= 60
    events = [json.loads(line) for line in store.ledger.read_text().splitlines()]
    assert any(
        e["kind"] == "policy_gate" and e.get("surface") == "scheduler" and e["accepted"]
        for e in events
    )
    # The same candidate policy yields no extra gain on an already-capable agent.
    capable = State(harness=Harness(skills=("good",)), policies=Policies(scheduler="stop"))
    assert controller.rewrite(capable, controller.signal(capable), "scheduler") == capable


def test_sealed_regression_rolls_back_data_and_policies_too(tmp_path: Path, monkeypatch):
    settings = Settings(steps=1, calls=30, agent_steps=2)
    initial = State(policies=Policies(scheduler="original"))
    changed = State(harness=Harness(skills=("good",)), policies=Policies(scheduler="changed"))

    class RegressingEvaluator(TrialEvaluator):
        def evaluate(self, harness, provider, split):
            result = super().evaluate(harness, provider, split)
            if split == "sealed":
                return (result[0].model_copy(update={"passed": 0 if harness.skills else 1}),)
            return result

    monkeypatch.setattr(Controller, "search", lambda *args, **kwargs: changed)
    monkeypatch.setattr(Controller, "rewrite", lambda self, state, signal, surface: state)
    result = run_term(
        RegressingEvaluator(demo_tasks(), settings),
        settings,
        Store(tmp_path),
        "adaptive",
        initial=initial,
    )
    assert not result["accepted"] and result["released_score"] == 0.5
    assert State.model_validate_json((tmp_path / "released-state.json").read_text()) == initial


def test_resume_partial_step_keeps_spent_calls_and_initial_state(tmp_path: Path, monkeypatch):
    settings = Settings(steps=1, calls=30, agent_steps=2)
    evaluator = TrialEvaluator(demo_tasks(), settings)
    store = Store(tmp_path)

    def interrupt(self, *args, **kwargs):
        self.provider.budget.reserve()
        raise KeyboardInterrupt

    monkeypatch.setattr(Controller, "search", interrupt)
    with pytest.raises(KeyboardInterrupt):
        run_term(evaluator, settings, store, "fixed")
    assert Store(tmp_path).used == 1
    monkeypatch.setattr(Controller, "search", lambda self, state, **kwargs: state)
    result = run_term(evaluator, settings, Store(tmp_path), "fixed", resume=True)
    assert result["calls"] == 3  # One discarded request and both final evaluations.
    assert not result["accepted"]


def test_interrupted_sealed_evaluation_cannot_be_replayed(tmp_path: Path):
    class InterruptingEvaluator(TrialEvaluator):
        def evaluate(self, harness, provider, split):
            provider.budget.reserve()
            raise KeyboardInterrupt

    settings = Settings(calls=30, agent_steps=2)
    with pytest.raises(KeyboardInterrupt):
        run_term(InterruptingEvaluator(demo_tasks(), settings), settings, Store(tmp_path), "frozen")
    with pytest.raises(ValueError, match="Sealed evaluation already started"):
        run_term(
            TrialEvaluator(demo_tasks(), settings), settings, Store(tmp_path), "frozen", resume=True
        )
