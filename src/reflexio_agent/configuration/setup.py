import os
from tempfile import NamedTemporaryFile

import yaml
from filelock import FileLock

from reflexio_agent.configuration import home, read_config, settings
from reflexio_agent.secrets import chatgpt, credential

LABELS = {
    "chatgpt": "ChatGPT subscription",
    "openai": "OpenAI API key",
    "anthropic": "Claude API key",
}
ENDPOINTS = {"openai": chatgpt.API, "anthropic": "https://api.anthropic.com/v1"}


def account(provider):
    if provider == "chatgpt":
        return "chatgpt:" + chatgpt.host()
    return ENDPOINTS[provider]


CUSTOM = "CLI-managed endpoint. Use reflexio key."


def custom_endpoint(provider, current):
    return (
        provider == current["provider"]
        and provider in ENDPOINTS
        and (current["base_url"] != ENDPOINTS[provider])
    )


def overview():
    current = settings()
    connections = {}
    for provider in LABELS:
        if custom_endpoint(provider, current):
            connections[provider] = CUSTOM
            continue
        try:
            saved = bool(credential("get", account(provider)))
            connections[provider] = "Saved" if saved else "Not set up"
        except Exception:
            connections[provider] = "Keychain unavailable"
    return {
        "provider": current["provider"],
        "model": current["model"],
        "endpoint": current["base_url"],
        "connections": connections,
    }


def selection(provider):
    config = read_config()
    old = config.get("provider", "openai")
    if old != provider:
        profiles = config.setdefault("provider_settings", {})
        profiles[old] = {k: config.pop(k) for k in ("model", "base_url") if k in config}
        config.update(profiles.get(provider, {}))
    config["provider"] = provider
    effective = settings(config)
    if effective["provider"] != provider:
        raise ValueError("Change REFLEXIO_PROVIDER in your environment or .env before switching.")
    endpoint = ENDPOINTS.get(provider, chatgpt.API)
    if effective["base_url"] != endpoint:
        raise ValueError("Setup uses the official endpoint. Check your base_url overrides.")
    return config


def configure(provider, action, value=""):
    if provider not in LABELS or action not in {"activate", "connect", "remove"}:
        raise ValueError("Unknown connection or action")
    if custom_endpoint(provider, settings()):
        raise ValueError(CUSTOM)
    if action == "remove":
        if provider == "chatgpt":
            return chatgpt.logout()
        elif credential("get", account(provider)):
            credential("delete", account(provider))
        return
    selection(provider)
    if action == "connect":
        if provider == "chatgpt":
            chatgpt.login()
        else:
            credential("set", account(provider), value.strip())
    elif not credential("get", account(provider)):
        raise ValueError("Set up this connection before selecting it.")
    with FileLock(str(home() / "config.lock")):
        config = selection(provider)
        path = home() / "config.yaml"
        with NamedTemporaryFile("w", dir=home(), delete=False) as tmp:
            try:
                yaml.safe_dump(config, tmp, sort_keys=False)
                tmp.flush()
                tmp.close()
                os.replace(tmp.name, path)
            finally:
                if os.path.exists(tmp.name):
                    os.unlink(tmp.name)
