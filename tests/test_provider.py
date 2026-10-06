import json

import litellm
import pytest

from reflexio_metarsi.models import Harness, Settings
from reflexio_metarsi.provider import Budget, BudgetExceeded, Provider


def test_upstream_retries_charge_budget_and_exhaustion_does_not_retry(monkeypatch):
    monkeypatch.setenv("MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT", "2")
    requests = []

    def completion(**kwargs):
        requests.append(kwargs)
        if len(requests) == 1:
            raise RuntimeError("Transient test failure")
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
                                "id": "call_test",
                                "type": "function",
                                "function": {
                                    "name": "bash",
                                    "arguments": json.dumps({"command": "echo hello"}),
                                },
                            }
                        ],
                    },
                }
            ],
        )

    monkeypatch.setattr(litellm, "completion", completion)
    budget = Budget(2)
    model = Provider(Settings(model="openai/gpt-4.1-mini"), budget).coding_model(Harness())
    result = model.query([{"role": "user", "content": "hello"}])
    assert result["extra"]["actions"][0]["command"] == "echo hello"
    assert budget.used == 2 and len(requests) == 2
    assert requests[0]["num_retries"] == 0
    with pytest.raises(BudgetExceeded):
        model.query([{"role": "user", "content": "again"}])
    assert len(requests) == 2
