import os
from pathlib import Path

import yaml
from dotenv import dotenv_values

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
    if provider not in {"openai", "anthropic", "chatgpt"}:
        raise ValueError("Expected provider openai, anthropic or chatgpt")
    values = {
        "model": {
            "openai": "gpt-4o-mini",
            "anthropic": "claude-sonnet-4-6",
            "chatgpt": "gpt-6.2-sol",
        }[provider],
        "base_url": "https://api.openai.com/v1"
        if provider != "anthropic"
        else "https://api.anthropic.com/v1",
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
    if provider == "anthropic" and values["base_url"].rstrip("/") != "https://api.anthropic.com/v1":
        raise ValueError("Remove the base_url override when selecting the Claude API")
    if provider == "chatgpt" and values["base_url"] != "https://api.openai.com/v1":
        raise ValueError("ChatGPT sign-in requires the official OpenAI API endpoint")
    values["calls"] = max(1, int(values["calls"]))
    return values


OFFICIAL_ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
}


def official_endpoint(provider, key):
    return key.rstrip("/") == OFFICIAL_ENDPOINTS.get(provider)


def selected_slot(config, provider, key):
    slot = config.get("selected_accounts", {}).get(provider)
    if slot and (provider == "chatgpt" or official_endpoint(provider, key)):
        return slot
    return None


def credential_slot(config, provider, key):
    slot = selected_slot(config, provider, key)
    if slot and provider != "chatgpt":
        key = key.rstrip("/")
    return f"{key}:{slot}" if slot else key
