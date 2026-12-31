import os
from pathlib import Path

import yaml
from dotenv import dotenv_values

from .providers import PROVIDERS
from .storage import prepare

_HOST_BIN_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin")


def host_search_path() -> str:
    """Keep absolute PATH entries first and include tools outside the desktop launch PATH."""
    paths = [part for part in os.get_exec_path() if os.path.isabs(part)]
    return os.pathsep.join(dict.fromkeys([*paths, *_HOST_BIN_DIRS]))


def profile_root() -> Path:
    path = Path(os.environ.get("REFLEXIO_HOME", "~/.reflexio-agent")).expanduser().resolve()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def home() -> Path:
    root = profile_root()
    prepare(root)
    return root


def read_config() -> dict:
    root = home()
    path = root / "config.yaml"
    return (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}


def settings(config: dict | None = None, *, model_override: bool = True) -> dict:
    root = home()
    config = read_config() if config is None else config
    env = dotenv_values(root / ".env", interpolate=False)
    provider = (
        os.getenv("REFLEXIO_PROVIDER")
        or env.get("REFLEXIO_PROVIDER")
        or config.get("provider", "openai")
    )
    if provider not in {*OFFICIAL_ENDPOINTS, "chatgpt", "server"}:
        raise ValueError("Unknown provider. Run reflexio-agent setup to list connections.")
    values = {
        "model": {
            "server": "",
            "openai": "gpt-4o-mini",
            "anthropic": "claude-sonnet-4-6",
            "chatgpt": "gpt-6.2-sol",
            **{k: spec.models[0] for k, spec in PROVIDERS.items()},
        }[provider],
        "base_url": OFFICIAL_ENDPOINTS.get(provider, OFFICIAL_ENDPOINTS["openai"]),
        "calls": 12,
        "browser_origins": [],
        "otlp_endpoint": "",
        **config,
        "provider": provider,
    }
    values["endpoint_override"] = os.getenv("REFLEXIO_BASE_URL") or env.get("REFLEXIO_BASE_URL")
    for key in ("model", "base_url", "otlp_endpoint", "calls"):
        if key == "model" and not model_override:
            continue
        name = "REFLEXIO_" + key.upper()
        values[key] = os.getenv(name, env.get(name) or values[key])
    server = config.get("model_server", {})
    if provider == "server":
        if values["endpoint_override"]:
            raise ValueError("Remove REFLEXIO_BASE_URL before using a saved model server.")
        values["base_url"] = server.get("endpoint", "")
    elif server.get("restricted"):
        from .model_server import RESTRICTED

        raise ValueError(RESTRICTED)
    if provider in PROVIDERS and not official_endpoint(provider, values["base_url"]):
        raise ValueError("Remove the base_url override for this provider.")
    if provider == "anthropic" and values["base_url"].rstrip("/") != "https://api.anthropic.com/v1":
        raise ValueError("Remove the base_url override when selecting the Claude API")
    if provider == "chatgpt" and values["base_url"] != "https://api.openai.com/v1":
        raise ValueError("ChatGPT sign-in requires the official OpenAI API endpoint")
    values["calls"] = max(1, int(values["calls"]))
    # A configured request limit is always a hard ceiling, including visual turns.
    explicit = "calls" in config or os.getenv("REFLEXIO_CALLS") or env.get("REFLEXIO_CALLS")
    values["request_reserve"] = 0 if explicit else 12
    return values


OFFICIAL_ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    **{k: spec.endpoint for k, spec in PROVIDERS.items()},
}


def official_endpoint(provider, key):
    return key.rstrip("/") == OFFICIAL_ENDPOINTS.get(provider)


def connection_identity(config):
    """Keep queued work scoped to the saved account even at the same URL."""
    provider = config.get("provider")
    if provider == "server":
        return config.get("model_server", {}).get("id")
    return config.get("selected_accounts", {}).get(provider)


def selected_slot(config, provider, key):
    slot = config.get("selected_accounts", {}).get(provider)
    if slot and (provider == "chatgpt" or official_endpoint(provider, key)):
        return slot
    return None


def credential_slot(config, provider, key):
    if provider == "server":
        return f"server:{config['model_server']['slot']}:{key}"
    slot = selected_slot(config, provider, key)
    if provider in PROVIDERS:
        key = f"{provider}:{key.rstrip('/')}"
    elif slot and provider != "chatgpt":
        key = key.rstrip("/")
    return f"{key}:{slot}" if slot else key
