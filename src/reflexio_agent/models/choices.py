"""Composer choices for the active connection and its supported effort levels."""

from filelock import FileLock

from reflexio_agent.configuration import (
    credential_slot,
    home,
    read_config,
    selected_slot,
    settings,
    setup,
)
from reflexio_agent.configuration.providers import PROVIDERS
from reflexio_agent.configuration.storage import internal

EFFORTS = ("low", "medium", "high")
MODELS = {
    "server": {},
    "openai": {"gpt-4o-mini": (), "gpt-5-mini": EFFORTS, "gpt-5": EFFORTS},
    "chatgpt": {"gpt-6.2-sol": EFFORTS, "gpt-6.2-astra": EFFORTS},
    "anthropic": {"claude-sonnet-4-6": EFFORTS, "claude-opus-4-6": EFFORTS},
    **{key: {model: () for model in spec.models} for key, spec in PROVIDERS.items()},
}


MODELS["minimax"]["MiniMax-M3.1-Flash"] = EFFORTS
for key in ("kimi", "kimi-code"):
    MODELS[key] = dict.fromkeys(PROVIDERS[key].models, ("low", "high", "max"))


def choices(config):
    provider = config["provider"]
    models = MODELS[provider]
    custom = provider == "server" or (
        provider == "openai" and setup.custom_endpoint(provider, config)
    )
    levels = models.get(config["model"], ())
    effort = config.get("effort", "medium")
    if custom:
        models = {}
    return {
        "provider": provider,
        "endpoint": config["base_url"],
        "account": config.get("model_server", {}).get("id")
        if provider == "server"
        else selected_slot(config, provider, config["base_url"]),
        "model": config["model"],
        "custom": custom,
        "effort": effort if not custom and effort in levels else "default",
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


def connection(provider, current):
    """Resolve only the host's configured account and endpoint for another provider."""
    if not isinstance(provider, str) or provider not in MODELS:
        raise ValueError("Choose a configured provider.")
    if provider == current["provider"]:
        return current
    config = settings(setup.selection(provider, allow_saved_endpoint=True), model_override=False)
    if provider == "server":
        if not config.get("model_server"):
            raise ValueError("Connect a model server first.")
        return config
    key = setup.account(provider) if provider == "chatgpt" else config["base_url"]
    try:
        saved = setup.credential("get", credential_slot(config, provider, key))
    except Exception as exc:
        raise ValueError("Could not access the saved account.") from exc
    if not saved:
        raise ValueError("Connect this provider in AI providers first.")
    return config


def options():
    current = settings()
    menus = {current["provider"]: choices(current)}
    for provider in MODELS:
        if provider != current["provider"] and (
            provider != "server" or current.get("model_server")
        ):
            try:
                menus[provider] = choices(connection(provider, current))
            except ValueError:
                continue  # A missing credential must not block the active connection.
    return menus


def resolve(current, selection, *, host):
    if host and isinstance(selection, dict) and "switchFrom" in selection:
        check_base(current, selection["switchFrom"])
        current = connection(selection.get("provider"), current)
    elif isinstance(selection, dict) and selection.get("followDefault") is True:
        # Resolve the latest model without letting a stale page silently change accounts.
        menu = choices(current)
        selection = {**selection, "model": menu["model"], "effort": menu["effort"]}
        if "effort" not in current:
            # Preserve the distinction between the menu default and a saved
            # preference for the first spoken reply.
            current = {**current, "implicit_effort": True}
    return for_turn(current, selection)


def check_base(current, base):
    menu = choices(current)
    if not isinstance(base, dict) or any(
        base.get(k) != menu[k] for k in ("provider", "account", "endpoint", "model", "effort")
    ):
        raise ValueError("The default changed. Reopen the model picker.")


def save_default(base, selection):
    with (
        FileLock(internal(home(), "accounts.lock")),
        FileLock(internal(home(), "config.lock")),
    ):
        current = settings()
        check_base(current, base)
        provider = selection.get("provider")
        selected = for_turn(connection(provider, current), selection)
        config = (
            read_config()
            if provider == current["provider"]
            else setup.selection(provider, allow_saved_endpoint=True)
        )
        config.update(model=selected["model"], effort=selected["effort"])
        result = settings(config)
        if result["model"] != selected["model"]:
            raise ValueError("Remove the REFLEXIO_MODEL override before changing the default.")
        setup.write_config(config)
        return choices(result)
