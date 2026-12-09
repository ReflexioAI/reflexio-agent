"""Composer choices for the active connection and its supported effort levels."""

from reflexio_agent.configuration import selected_slot

EFFORTS = ("low", "medium", "high")
MODELS = {
    "openai": {"gpt-4o-mini": (), "gpt-5-mini": EFFORTS, "gpt-5": EFFORTS},
    "chatgpt": {"gpt-6.2-sol": EFFORTS, "gpt-6.2-astra": EFFORTS},
    "anthropic": {"claude-sonnet-4-6": EFFORTS, "claude-opus-4-6": EFFORTS},
}


def choices(config):
    provider = config["provider"]
    models = MODELS[provider]
    custom = provider == "openai" and config["base_url"].rstrip("/") != "https://api.openai.com/v1"
    if custom:
        models = {}
    return {
        "provider": provider,
        "endpoint": config["base_url"],
        "account": selected_slot(config, provider, config["base_url"]),
        "model": config["model"],
        "custom": custom,
        "models": {config["model"]: (), **models},
    }


def for_turn(config, selection):
    if selection is None:
        return config
    menu = choices(config)
    if not isinstance(selection, dict) or any(
        selection.get(key) != menu[key] for key in ("provider", "endpoint", "account")
    ):
        raise ValueError("The connection changed. Reload the model list before sending.")
    model, effort = selection.get("model"), selection.get("effort")
    if not isinstance(model, str) or not model.strip() or len(model) > 256:
        raise ValueError("Choose a model.")
    if model not in menu["models"] and not menu["custom"]:
        raise ValueError("Choose a model offered by this connection.")
    if effort != "default" and effort not in menu["models"].get(model, ()):
        raise ValueError("This model does not support the selected effort.")
    return {**config, "model": model, "effort": effort}
