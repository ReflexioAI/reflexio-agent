import httpx
import pytest

from reflexio_agent.models import Requests
from reflexio_agent.models.choices import choices, for_turn


@pytest.mark.integration
@pytest.mark.parametrize(
    "provider,model",
    [("anthropic", "claude-sonnet-4-6"), ("openai", "gpt-5-mini"), ("chatgpt", "gpt-6.2-sol")],
)
def test_selected_model_and_effort_reach_provider(monkeypatch, provider, model):
    config = dict(
        provider=provider,
        model=model,
        calls=1,
        base_url="https://api.openai.com/v1",
        otlp_endpoint="",
    )
    request = for_turn(
        config, dict(provider=provider, endpoint=config["base_url"], model=model, effort="high")
    )

    def stream(*args, json, **kwargs):
        assert json["model"] == model
        if provider == "anthropic":
            assert json["output_config"] == {"effort": "high"}
            assert json["thinking"] == {"type": "adaptive"}
        elif provider == "chatgpt":
            assert json["reasoning"] == {"effort": "high"}
        else:
            assert json["reasoning_effort"] == "high"
            assert "max_completion_tokens" in json and "max_tokens" not in json
        raise httpx.ConnectError("payload checked")

    monkeypatch.setattr(httpx, "stream", stream)
    with pytest.raises(httpx.ConnectError, match="payload checked"):
        Requests(request, lambda *args: None, lambda: None).ask([], "chat")
    assert "effort" not in config


@pytest.mark.unit
def test_custom_model_and_stale_connection():
    config = dict(provider="openai", model="local", base_url="http://localhost:8080/v1")
    menu = choices(config)
    assert menu["custom"] and list(menu["models"]) == ["local"]
    selection = dict(
        provider="openai", model="local-2", endpoint=config["base_url"], effort="default"
    )
    assert for_turn(config, selection)["model"] == "local-2"
    with pytest.raises(ValueError, match="effort"):
        for_turn(config, {**selection, "effort": "high"})
    with pytest.raises(ValueError, match="connection changed"):
        for_turn(config, {**selection, "endpoint": "different"})


@pytest.mark.unit
def test_scoped_model_switches_and_defaults(tmp_path, monkeypatch):
    from reflexio_agent.configuration import settings, setup
    from reflexio_agent.models.choices import options, resolve, save_default

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(setup, "credential", lambda action, key: "")
    current = settings()
    base = choices(current)
    assert options() == {"openai": base}
    with pytest.raises(ValueError, match="configured"):
        save_default(base, {"provider": "unknown"})
    monkeypatch.setattr(setup, "credential", lambda action, key: "saved")
    target = {**options()["anthropic"], "switchFrom": base, "effort": "high"}
    with pytest.raises(ValueError, match="connection changed"):
        resolve(current, target, host=False)
    assert resolve(current, target, host=True)["effort"] == "high"
    assert settings() == current
    with pytest.raises(ValueError, match="connection changed"):
        resolve(current, {**target, "endpoint": "https://example.org"}, host=True)
    changed = save_default(base, target)
    assert changed == choices(settings())
    with pytest.raises(ValueError, match="default changed"):
        save_default(base, base)
    assert save_default(changed, base) == base
    assert options()["anthropic"]["effort"] == "high"
    monkeypatch.setenv("REFLEXIO_MODEL", base["model"])
    with pytest.raises(ValueError, match="REFLEXIO_MODEL"):
        save_default(base, {**base, "model": "gpt-5"})
