"""Host-owned black-box grading. Expected answers never enter the agent sandbox."""

import json
import math
import tempfile
from pathlib import Path
from typing import Any, Literal

from .models import Attempt, Harness, Settings, Task, digest
from .provider import BudgetExceeded, Provider
from .runtime import run_agent, sandbox


def same_json(actual: Any, expected: Any) -> bool:
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is type(expected) and actual == expected
    if isinstance(expected, (int, float)):
        return isinstance(actual, (int, float)) and actual == expected
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            same_json(a, b) for a, b in zip(actual, expected, strict=True)
        )
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            same_json(actual[k], v) for k, v in expected.items()
        )
    return actual == expected


def reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON constant: {value}")


def finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


class Evaluator:
    def __init__(self, tasks: tuple[Task, ...], settings: Settings):
        if not tasks or len({t.id for t in tasks}) != len(tasks):
            raise ValueError("Task IDs must be unique and at least one task is required")
        self.tasks = tasks
        self.settings = settings

    def evaluate(
        self, harness: Harness, provider: Provider, split: Literal["probe", "selection", "sealed"]
    ) -> tuple[Attempt, ...]:
        return tuple(self._attempt(task, harness, provider, split) for task in self.tasks)

    def _attempt(
        self,
        task: Task,
        harness: Harness,
        provider: Provider,
        split: Literal["probe", "selection", "sealed"],
    ) -> Attempt:
        before = provider.budget.used
        model = provider.coding_model(harness)
        status = "Failed"
        with tempfile.TemporaryDirectory(prefix="metarsi-task-") as directory:
            workspace = Path(directory)
            workspace.chmod(0o777)
            source = workspace / "solve.py"
            source.write_text(task.source)
            source.chmod(0o666)
            with sandbox(workspace, self.settings) as environment:
                try:
                    trajectory = run_agent(
                        model, environment, harness, task.instruction, self.settings
                    )
                    status = trajectory["info"]["exit_status"]
                except BudgetExceeded:
                    raise
                except Exception:
                    # Provider/runtime failures cannot become successful submissions.
                    trajectory = model.last_trajectory
            evidence = []
            # A new container removes process/env changes made by the coding agent.
            with sandbox(workspace, self.settings, readonly=True) as grader:
                for case in getattr(task, split):
                    result = (
                        grader.invoke(case.input)
                        if status == "Submitted"
                        else {
                            "returncode": -1,
                            "output": "",
                            "exception_info": f"Agent exit: {status}",
                        }
                    )
                    actual = None
                    passed = False
                    if result["returncode"] == 0:
                        try:
                            actual = json.loads(
                                result["output"],
                                parse_constant=reject_constant,
                                parse_float=finite_float,
                            )
                            passed = same_json(actual, case.expected)
                        except (ValueError, TypeError, RecursionError):
                            pass
                    item = {
                        "task_id": task.id,
                        "harness_id": digest(harness),
                        "split": split,
                        "input": case.input,
                        "actual": actual,
                        "passed": passed,
                        "returncode": result["returncode"],
                        "error": result["exception_info"],
                        "output": result["output"][:4000],
                    }
                    evidence.append({"id": digest(item), **item})
        return Attempt(
            task_id=task.id,
            harness_id=digest(harness),
            split=split,
            passed=sum(e["passed"] for e in evidence),
            total=len(evidence),
            evidence=tuple(evidence),
            trajectory=trajectory,
            calls=provider.budget.used - before,
        )


def score(attempts: tuple[Attempt, ...]) -> float:
    return sum(a.passed for a in attempts) / sum(a.total for a in attempts)


def improves(before: tuple[Attempt, ...], after: tuple[Attempt, ...]) -> bool:
    """Strict aggregate gain with no per-task regression, on identical case counts."""
    if [(a.task_id, a.total, a.split) for a in before] != [
        (a.task_id, a.total, a.split) for a in after
    ]:
        raise ValueError("Promotion requires matched evaluation tasks")
    return all(b.passed >= a.passed for a, b in zip(before, after, strict=True)) and score(
        after
    ) > score(before)
