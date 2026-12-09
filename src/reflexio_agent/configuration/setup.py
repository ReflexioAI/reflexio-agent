import json
import os
from tempfile import NamedTemporaryFile

import yaml
from filelock import FileLock

from reflexio_agent.configuration import home, read_config, settings
from reflexio_agent.models.usage import connection_id, snapshot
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


CUSTOM = "CLI-managed endpoint. Use reflexio-agent key set."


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


def usage_report(current, session_key=""):
    active = current["provider"]
    providers = []
    candidates = [active] if session_key else dict.fromkeys([active, *LABELS])
    for provider in candidates:
        profile = current.get("provider_settings", {}).get(provider, {})
        endpoint = (
            current["base_url"]
            if provider == active
            else profile.get("base_url", ENDPOINTS.get(provider, chatgpt.API))
        )
        connection = None
        status = "ready"
        try:
            if session_key and (session_key[1] or session_key[0] != endpoint):
                saved = session_key[1] if session_key[0] == endpoint else ""
            else:
                saved = credential("get", account(provider) if provider == "chatgpt" else endpoint)
            if saved:
                if provider == "chatgpt":
                    grant = json.loads(saved)
                    identity = (grant["sub"], grant["client_id"])
                else:
                    identity = saved
                connection = connection_id(provider, endpoint, identity)
            else:
                status = "unconfigured"
        except Exception:
            status = "unavailable"
        if connection or provider == active:
            providers.append({**snapshot(provider, connection), "status": status})
    return {**providers[0], "providers": providers}
