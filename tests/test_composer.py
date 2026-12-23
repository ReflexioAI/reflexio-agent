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
        client = Requests(request, lambda *args: None, lambda: None)
        client.quick_reply = True
        client.ask([], "chat")
    assert "effort" not in config


@pytest.mark.integration
@pytest.mark.parametrize(
    "saved,follow,opening",
    [(None, True, "low"), ("medium", True, "medium"), (None, False, "medium")],
)
def test_spoken_menu_default_respects_saved_and_session_effort(monkeypatch, saved, follow, opening):
    from reflexio_agent.models.choices import resolve

    config = dict(
        provider="chatgpt",
        model="gpt-6.2-sol",
        calls=3,
        base_url="https://api.openai.com/v1",
        otlp_endpoint="",
    )
    if saved:
        config["effort"] = saved
    selection = {**choices(config), "followDefault": follow}
    resolved = resolve(config, selection, host=True)
    sent = []

    def stream(*args, json, **kwargs):
        sent.append(json["reasoning"]["effort"])
        raise httpx.ConnectError("payload checked")

    monkeypatch.setattr(httpx, "stream", stream)
    client = Requests(resolved, lambda *args: None, lambda: None)
    client.quick_reply = True
    for _ in range(2):
        with pytest.raises(httpx.ConnectError, match="payload checked"):
            client.ask([], "chat")
    assert sent == [opening, "medium"]


@pytest.mark.integration
def test_spoken_default_effort_applies_only_to_the_opening_call(monkeypatch):
    sent = []

    def stream(*args, json, **kwargs):
        sent.append(json.get("reasoning_effort"))
        raise httpx.ConnectError("payload checked")

    monkeypatch.setattr(httpx, "stream", stream)
    config = dict(
        provider="openai",
        model="gpt-5-mini",
        calls=3,
        effort="default",
        base_url="https://api.openai.com/v1",
        otlp_endpoint="",
    )
    client = Requests(config, lambda *args: None, lambda: None)
    client.quick_reply = True
    for _ in range(2):
        with pytest.raises(httpx.ConnectError, match="payload checked"):
            client.ask([], "chat")
    assert sent == ["low", None]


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


@pytest.mark.unit
def test_live_default_and_custom_endpoint_undo(tmp_path, monkeypatch):
    from reflexio_agent.configuration import settings, setup
    from reflexio_agent.models.choices import options, resolve, save_default

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    endpoint = "http://localhost:8010/v1"
    setup.write_config({"provider": "openai", "model": "local-model", "base_url": endpoint})
    monkeypatch.setattr(
        setup,
        "credential",
        lambda action, key: "saved" if key in {endpoint, setup.ENDPOINTS["anthropic"]} else "",
    )
    base = choices(settings())
    claude = options()["anthropic"]
    changed = save_default(base, claude)
    assert options()["openai"] == base
    with pytest.raises(ValueError, match="connection changed"):
        resolve(settings(), {**base, "followDefault": True}, host=True)
    assert save_default(changed, base) == base
    save_default(base, {**base, "model": "new-local"})
    assert resolve(settings(), {**base, "followDefault": True}, host=True)["model"] == "new-local"
    assert resolve(settings(), base, host=True)["model"] == "local-model"
    monkeypatch.setenv("REFLEXIO_MODEL", "gpt-5")
    assert options()["anthropic"]["model"] == claude["model"]
    with pytest.raises(ValueError, match="REFLEXIO_MODEL"):
        save_default(choices(settings()), claude)
