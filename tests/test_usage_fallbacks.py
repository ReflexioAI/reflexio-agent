import pytest

from reflexio_agent.configuration import settings
from reflexio_agent.interfaces import profile
from reflexio_agent.models import choices, usage

pytestmark = pytest.mark.integration


def test_invalid_and_expired_windows_fall_back_to_token_sample(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    windows = usage.response_limits(
        "openai",
        {
            "x-ratelimit-limit-requests": "3",
            "x-ratelimit-remaining-requests": "5",
            "x-ratelimit-limit-tokens": "4",
            "x-ratelimit-remaining-tokens": "1",
            "x-ratelimit-reset-tokens": "unknown",
        },
        1,
    )
    assert windows == [{"label": "Tokens", "used": 75.0, "reset": None, "limit": 4, "remaining": 1}]
    usage.record("test", 1, [{**windows[0], "reset": 2}], 8)
    sample = usage.snapshot("openai", "test")
    assert sample["limits"] == [] and sample["tokens"] == 8
    assert sample["observed"] == 1


def test_usage_unavailable_when_database_cannot_be_opened(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    (tmp_path / "usage.sqlite3").mkdir()
    usage.record("test", 10, [], 8)
    assert usage.snapshot("openai", "test") == {
        "provider": "openai",
        "observed": None,
        "limits": [],
        "tokens": None,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"name": ["x"]},
        {"name": "n" * 101},
        {"avatar": "data:image/jpeg;base64,YQ=="},
        {"avatar": "data:image/png;base64,YQ=="},
    ],
)
def test_invalid_profile_updates_preserve_saved_values(tmp_path, monkeypatch, changes):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    saved = profile.update({"action": "identity", "name": "Alice", "revision": "absent"})
    with pytest.raises(ValueError):
        profile.update(dict(action="identity", revision=saved["revision"], **changes))
    assert profile.read() == {k: v for k, v in saved.items() if k != "undo"}


def test_unknown_model_rejected_without_changing_saved_model(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    config = settings({"provider": "openai"})
    menu = choices.choices(config)
    for model in ["", "unknown-model"]:
        with pytest.raises(ValueError, match="Choose a model"):
            choices.for_turn(config, {**menu, "model": model, "effort": "default"})
    assert config["model"] == menu["model"]
