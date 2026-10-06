"""Exercise upstream agent execution and the complete controller with real Docker."""

import json
from pathlib import Path

import litellm
import pytest

from reflexio_metarsi.controller import run_term
from reflexio_metarsi.demo import demo_tasks
from reflexio_metarsi.evaluation import Evaluator
from reflexio_metarsi.models import Harness, Settings, State
from reflexio_metarsi.provider import Budget, Provider
from reflexio_metarsi.runtime import command, sandbox
from reflexio_metarsi.store import Store

pytestmark = pytest.mark.docker


@pytest.fixture(scope="module", autouse=True)
def require_docker():
    result = command(["docker", "image", "inspect", "python:3.12-slim"], timeout=15)
    assert result["returncode"] == 0, (
        "Docker and python:3.12-slim are required; tests do not silently skip"
    )


def test_real_agent_loop_and_host_grading():
    settings = Settings()
    budget = Budget(10)
    evaluator = Evaluator(demo_tasks(), settings)
    attempts = evaluator.evaluate(Harness(), Provider(settings, budget), "probe")
    assert attempts[0].passed == 1 and attempts[0].total == 3
    assert budget.used == 2
    assert attempts[0].trajectory["info"]["exit_status"] == "Submitted"
    assert "ZeroDivisionError" in attempts[0].evidence[2]["output"]
    assert len(attempts[0].trajectory["messages"]) >= 4


def test_sandbox_has_no_network_secrets_or_host_write_access(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "host-only-secret")
    tmp_path.chmod(0o777)
    with sandbox(tmp_path, Settings()) as environment:
        assert environment.execute({"command": 'test -z "$OPENAI_API_KEY"'})["returncode"] == 0
        assert environment.execute({"command": "touch /forbidden"})["returncode"] != 0
        assert (
            environment.execute({"command": "cat /sys/class/net/eth0/address"})["returncode"] != 0
        )
        assert environment.execute({"command": "echo okay > allowed"})["returncode"] == 0
    with sandbox(tmp_path, Settings(), readonly=True) as grader:
        assert grader.execute({"command": "echo bad > allowed"})["returncode"] != 0
    assert (tmp_path / "allowed").read_text().strip() == "okay"


def test_native_tool_calling_adapter_with_mocked_provider(monkeypatch):
    seen = []

    def completion(**kwargs):
        seen.append(kwargs)
        command_text = (
            "printf 'import json,sys; print(json.dumps(sum(json.load(sys.stdin))))\\n' > solve.py"
            if len(seen) == 1
            else "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
        )
        return litellm.ModelResponse(
            model="gpt-4.1-mini",
            usage={"prompt_tokens": 10, "completion_tokens": 10},
            choices=[
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": f"call_{len(seen)}",
                                "type": "function",
                                "function": {
                                    "name": "bash",
                                    "arguments": json.dumps({"command": command_text}),
                                },
                            }
                        ],
                    },
                }
            ],
        )

    monkeypatch.setattr(litellm, "completion", completion)
    settings = Settings(model="openai/gpt-4.1-mini")
    budget = Budget(10)
    task = demo_tasks()[0]
    task = task.model_copy(update={"probe": (task.probe[2],)})  # sum([]) = 0
    attempt = Evaluator((task,), settings).evaluate(Harness(), Provider(settings, budget), "probe")[
        0
    ]
    assert attempt.passed == 1 and budget.used == 2
    assert seen[0]["tools"][0]["function"]["name"] == "bash"
    assert any(m["role"] == "tool" for m in seen[1]["messages"])
    assert seen[0]["max_tokens"] == settings.max_tokens


def test_fixed_term_release_and_completed_resume(tmp_path: Path):
    settings = Settings(steps=2, calls=40)
    evaluator = Evaluator(demo_tasks(), settings)
    root = tmp_path / "term"
    result = run_term(evaluator, settings, Store(root), "fixed")
    assert result["accepted"] and result["released_score"] == 1
    assert result["baseline_score"] == 0.5
    assert result["calls"] <= 40
    released = State.model_validate_json((root / "released-state.json").read_text())
    assert released.examples and released.harness.skills
    before = (root / "ledger.jsonl").read_text()
    assert run_term(evaluator, settings, Store(root), "fixed", resume=True) == result
    assert (root / "ledger.jsonl").read_text() == before
    with pytest.raises(ValueError, match="same model"):
        run_term(evaluator, Settings(steps=3, calls=40), Store(root), "fixed", resume=True)


def test_release_reserve_survives_search_budget_exhaustion(tmp_path: Path):
    settings = Settings(calls=13, steps=2)
    result = run_term(Evaluator(demo_tasks(), settings), settings, Store(tmp_path), "adaptive")
    assert not result["accepted"]
    assert result["calls"] <= settings.calls
    events = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert any(e["kind"] == "budget_exhausted" for e in events)
