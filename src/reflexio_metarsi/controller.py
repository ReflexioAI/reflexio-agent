"""Three improvement levels; deterministic code owns validation and promotion."""

from typing import Any, Literal

from pydantic import ValidationError

from .evaluation import Evaluator, improves, score
from .models import (
    DataProposal,
    Decision,
    Example,
    HarnessProposal,
    PolicyProposal,
    Settings,
    Signal,
    State,
    digest,
)
from .provider import Budget, BudgetExceeded, Provider
from .store import Store, write_json


def distill(state: State, signal: Signal, proposal: DataProposal) -> State:
    if signal.state_id != digest(state):
        raise ValueError("Stale learning signal")
    evidence = {e["id"]: e for a in signal.attempts if a.split == "probe" for e in a.evidence}
    examples = {e.evidence_id: e for e in state.examples}
    for identity in proposal.evidence_ids:
        item = evidence.get(identity)
        if item is None or not item["passed"]:
            raise ValueError("Data records must cite successful probe executions")
        examples[identity] = Example(
            evidence_id=identity,
            task_id=item["task_id"],
            input=item["input"],
            output=item["actual"],
            lesson=proposal.lesson,
        )
    return State(
        harness=state.harness, policies=state.policies, examples=tuple(examples.values())[-24:]
    )


def model_context(state: State, signal: Signal) -> dict:
    if signal.state_id != digest(state) or any(a.split != "probe" for a in signal.attempts):
        raise ValueError("Model context requires fresh probe evidence only")
    return {"state": state.model_dump(mode="json"), "signal": signal.model_dump(mode="json")}


def snapshot(store: Store, state: State) -> str:
    return store.artifact("state", state.model_dump(mode="json"))


class Controller:
    def __init__(self, evaluator: Evaluator, provider: Provider, store: Store):
        self.evaluator = evaluator
        self.provider = provider
        self.store = store

    def signal(self, state: State) -> Signal:
        signal = Signal(
            state_id=digest(state),
            attempts=self.evaluator.evaluate(state.harness, self.provider, "probe"),
        )
        self.store.artifact(
            "signal", signal.model_dump(mode="json"), (snapshot(self.store, state),)
        )
        return signal

    def search(
        self,
        state: State,
        *,
        steps: int,
        mode: Literal["adaptive", "fixed"] = "adaptive",
        start: int = 0,
        checkpoint: Any = None,
        vertical: bool = True,
    ) -> State:
        signal = self.signal(state)
        for step in range(start, steps):
            if self.provider.budget.remaining <= 0:
                break
            old = state
            try:
                context = model_context(state, signal)
                if mode == "fixed":
                    action = "data" if step % 2 == 0 else "harness"
                else:
                    decision = self.provider.propose(
                        "scheduler", state.policies.scheduler, context, Decision
                    )
                    action = decision.action
                    self.store.event("schedule", decision=decision.model_dump(mode="json"))
                if action == "stop":
                    break
                if action == "data":
                    proposal = self.provider.propose(
                        "data", state.policies.data, context, DataProposal
                    )
                    state = distill(state, signal, proposal)
                elif action == "harness":
                    proposal = self.provider.propose(
                        "harness", state.policies.harness, context, HarnessProposal
                    )
                    before = self.evaluator.evaluate(state.harness, self.provider, "selection")
                    after = self.evaluator.evaluate(proposal.harness, self.provider, "selection")
                    accepted = improves(before, after)
                    self.store.artifact(
                        "comparison",
                        {
                            "before": [a.model_dump(mode="json") for a in before],
                            "after": [a.model_dump(mode="json") for a in after],
                        },
                        (
                            snapshot(self.store, state),
                            self.store.artifact("proposal", proposal.model_dump(mode="json")),
                        ),
                    )
                    self.store.event(
                        "harness_gate", accepted=accepted, before=score(before), after=score(after)
                    )
                    if accepted:
                        state = State(
                            harness=proposal.harness,
                            examples=state.examples,
                            policies=state.policies,
                        )
                elif vertical:
                    surface = "data" if action == "rewrite_data" else "harness"
                    state = self.rewrite(state, signal, surface)
                else:
                    self.store.event("reject", reason="Nested policy search is disabled in pilots")
                self.store.event(
                    "transition",
                    before=snapshot(self.store, old),
                    after=snapshot(self.store, state),
                )
                # Recompile evidence after every accepted state change; never reuse stale diagnoses.
                if state != old:
                    signal = self.signal(state)
            except BudgetExceeded:
                state = old  # An incomplete proposal/evaluation cannot promote a candidate.
                self.store.event("budget_exhausted", step=step)
                break
            except (ValidationError, ValueError) as error:
                state = old
                self.store.event("reject", step=step, reason=str(error)[:1000])
            finally:
                if checkpoint:
                    checkpoint(state, step + 1)
        return state

    def rewrite(
        self, state: State, signal: Signal, surface: Literal["data", "harness", "scheduler"]
    ) -> State:
        proposal = self.provider.propose(
            "rewrite_" + surface,
            getattr(state.policies, surface),
            model_context(state, signal),
            PolicyProposal,
        )
        policies = state.policies.model_copy(update={surface: proposal.instruction})
        candidate = State(harness=state.harness, examples=state.examples, policies=policies)
        # Each policy must earn promotion by producing a better successor in an equal-budget pilot.
        required = 2 * self.provider.settings.pilot_calls
        if self.provider.budget.remaining < required:
            self.store.event(
                "policy_gate", surface=surface, accepted=False, reason="Insufficient pilot budget"
            )
            return state
        outcomes = []
        for initial in (state, candidate):
            budget = Budget(self.provider.settings.pilot_calls, parent=self.provider.budget)
            pilot_provider = Provider(self.provider.settings, budget)
            pilot = Controller(self.evaluator, pilot_provider, self.store)
            reserve = len(self.evaluator.tasks) * self.provider.settings.agent_steps
            search_budget = Budget(max(0, budget.remaining - reserve), parent=budget)
            pilot.provider = Provider(self.provider.settings, search_budget)
            try:
                successor = pilot.search(
                    initial, steps=self.provider.settings.pilot_steps, vertical=False
                )
            except BudgetExceeded:
                successor = initial
            pilot.provider = pilot_provider
            outcomes.append(self.evaluator.evaluate(successor.harness, pilot_provider, "selection"))
        accepted = improves(outcomes[0], outcomes[1])
        self.store.artifact(
            "policy_comparison",
            {
                "surface": surface,
                "proposal": proposal.model_dump(mode="json"),
                "before": [a.model_dump(mode="json") for a in outcomes[0]],
                "after": [a.model_dump(mode="json") for a in outcomes[1]],
            },
            (snapshot(self.store, state), snapshot(self.store, candidate)),
        )
        self.store.event(
            "policy_gate",
            surface=surface,
            accepted=accepted,
            before=score(outcomes[0]),
            after=score(outcomes[1]),
        )
        return candidate if accepted else state


def run_term(
    evaluator: Evaluator,
    settings: Settings,
    store: Store,
    mode: Literal["adaptive", "fixed", "frozen"],
    *,
    resume: bool = False,
    initial: State | None = None,
) -> dict:
    initial = initial or State()
    binding = digest(
        {
            "settings": settings.model_dump(mode="json"),
            "tasks": [t.model_dump(mode="json") for t in evaluator.tasks],
            "mode": mode,
            "initial": initial.model_dump(mode="json"),
        }
    )
    state = initial
    start = 0
    root_budget = Budget(settings.calls, on_reserve=lambda used: store.event("request", used=used))
    if resume:
        saved = store.load()
        if saved["binding"] != binding:
            raise ValueError("Resume requires the same model, limits, task splits, and mode")
        if saved.get("complete"):
            return saved["result"]
        if saved.get("phase") == "sealed":
            raise ValueError(
                "Sealed evaluation already started; use a new run with fresh sealed tasks"
            )
        state = State.model_validate(saved["state"])
        start = saved["step"]
        root_budget.used = max(saved["used"], store.used)
    elif store.previous or (store.root / "checkpoint.json").exists():
        raise ValueError("Run directory already exists; use --resume or choose a new directory")
    # Earmark enough calls for both release evaluations before any learning starts.
    release_reserve = 2 * len(evaluator.tasks) * settings.agent_steps
    if settings.calls < release_reserve:
        raise ValueError(
            f"At least {release_reserve} calls are required for the release evaluations"
        )
    search_budget = Budget(max(0, root_budget.remaining - release_reserve), parent=root_budget)
    controller = Controller(evaluator, Provider(settings, search_budget), store)

    def checkpoint(current: State, step: int) -> None:
        store.checkpoint(
            {
                "binding": binding,
                "state": current.model_dump(mode="json"),
                "step": step,
                "used": root_budget.used,
                "complete": False,
            }
        )

    checkpoint(state, start)
    if mode != "frozen":
        try:
            state = controller.search(
                state, steps=settings.steps, mode=mode, start=start, checkpoint=checkpoint
            )
            if mode == "adaptive" and search_budget.remaining:
                signal = controller.signal(state)
                state = controller.rewrite(state, signal, "scheduler")
        except BudgetExceeded:
            store.event("budget_exhausted", phase="meta")
        except (ValidationError, ValueError) as error:
            store.event("reject", phase="meta", reason=str(error)[:1000])
    release_provider = Provider(settings, root_budget)
    checkpoint(state, settings.steps)
    sealed_checkpoint = store.load()
    store.checkpoint({**sealed_checkpoint, "phase": "sealed"})
    before = evaluator.evaluate(initial.harness, release_provider, "sealed")
    after = evaluator.evaluate(state.harness, release_provider, "sealed")
    accepted = improves(before, after)
    released = state if accepted else initial
    result = {
        "mode": mode,
        "model": settings.model,
        "accepted": accepted,
        "baseline_score": score(before),
        "candidate_score": score(after),
        "released_score": score(after) if accepted else score(before),
        "calls": root_budget.used,
        "call_limit": settings.calls,
        "state_id": digest(released),
        "scripted": settings.model == "offline",
    }
    store.artifact(
        "release_evaluation",
        {
            "before": [a.model_dump(mode="json") for a in before],
            "after": [a.model_dump(mode="json") for a in after],
        },
    )
    identity = store.artifact(
        "release",
        released.model_dump(mode="json"),
        (snapshot(store, initial), snapshot(store, state)),
    )
    store.event("release", artifact=identity, **result)
    write_json(store.root / "released-state.json", released.model_dump(mode="json"))
    store.checkpoint({"binding": binding, "complete": True, "result": result})
    return result
