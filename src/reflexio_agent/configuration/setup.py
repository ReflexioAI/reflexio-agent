import json
import os
import time
from tempfile import NamedTemporaryFile
from uuid import uuid4

import httpx
import yaml
from filelock import FileLock

from reflexio_agent.configuration import (
    OFFICIAL_ENDPOINTS,
    credential_slot,
    home,
    official_endpoint,
    read_config,
    selected_slot,
    settings,
)
from reflexio_agent.configuration.model_server import RESTRICTED
from reflexio_agent.configuration.providers import PROVIDERS, check_key
from reflexio_agent.configuration.storage import internal
from reflexio_agent.models.codex_quota import host_reading, matching_usage, provider_usage
from reflexio_agent.models.usage import connection_id, record, response_limits, snapshot
from reflexio_agent.secrets import NoKeychain, chatgpt, credential

LABELS = {
    "chatgpt": "ChatGPT subscription",
    "openai": "OpenAI API key",
    "anthropic": "Claude API key",
    **{k: spec.label for k, spec in PROVIDERS.items()},
}
ENDPOINTS = OFFICIAL_ENDPOINTS


def account(provider):
    if provider == "chatgpt":
        return "chatgpt:" + chatgpt.host()
    return credential_slot({}, provider, ENDPOINTS[provider])


CUSTOM = "CLI-managed endpoint. Use reflexio-agent key set."


def custom_endpoint(provider, current):
    return (
        provider == current["provider"]
        and provider in ENDPOINTS
        and not official_endpoint(provider, current["base_url"])
    )


def setup_key(provider, slot, current):
    key = account(provider)
    if slot:
        return key + ":" + slot
    if provider != "chatgpt" and provider not in PROVIDERS:
        profile = (
            current
            if provider == current["provider"]
            else current.get("provider_settings", {}).get(provider, {})
        )
        endpoint = profile.get("base_url", key)
        override = current.get("endpoint_override")
        if override and official_endpoint(provider, override):
            endpoint = override
        if official_endpoint(provider, endpoint):
            return endpoint
    return key


def overview():
    current = settings()
    connections = {}
    statuses = {}
    for provider in LABELS:
        slots = ["", *current.get("accounts", {}).get(provider, {})]
        selected = current.get("selected_accounts", {}).get(provider, "")
        statuses[provider] = {}
        for slot in slots:
            if current.get("model_server", {}).get("restricted"):
                status = "Restricted"
            elif custom_endpoint(provider, current):
                status = CUSTOM
            else:
                try:
                    key = setup_key(provider, slot, current)
                    status = "Saved" if credential("get", key) else "Not set up"
                except Exception:
                    status = "Keychain unavailable"
            statuses[provider][slot] = status
        connections[provider] = statuses[provider].get(selected, "Not set up")
    server = current.get("model_server", {})
    connections["server"] = "Saved" if server else "Not set up"
    return {
        "server": server
        and {
            **server,
            "model": current["model"]
            if current["provider"] == "server"
            else current.get("provider_settings", {}).get("server", {}).get("model", ""),
        },
        "statuses": statuses,
        "accounts": current.get("accounts", {}),
        "selected_accounts": current.get("selected_accounts", {}),
        "provider": current["provider"],
        "model": current["model"],
        "endpoint": current["base_url"],
        "connections": connections,
    }


def selection(provider, *, allow_saved_endpoint=False):
    config = read_config()
    if provider != "server" and config.get("model_server", {}).get("restricted"):
        raise ValueError(RESTRICTED)
    old = config.get("provider", "openai")
    if old != provider:
        profiles = config.setdefault("provider_settings", {})
        profiles[old] = {k: config.pop(k) for k in ("model", "base_url", "effort") if k in config}
        config.update(profiles.get(provider, {}))
    config["provider"] = provider
    effective = settings(config)
    if effective["provider"] != provider:
        raise ValueError("Change REFLEXIO_PROVIDER in your environment or .env before switching.")
    if provider == "server":
        return config
    endpoint = ENDPOINTS.get(provider, chatgpt.API)
    saved_endpoint = (
        allow_saved_endpoint
        and provider == "openai"
        and effective["base_url"] == config.get("base_url")
    )
    if effective["base_url"].rstrip("/") != endpoint and not saved_endpoint:
        raise ValueError("Setup uses the official endpoint. Check your base_url overrides.")
    return config


def configure(provider, action, value: str | bool = "", account_id=None, name=""):
    if (
        not isinstance(value, str)
        or provider not in LABELS
        or action not in {"activate", "connect", "remove", "add"}
    ):
        raise ValueError("Unknown connection or action")
    if action in {"connect", "add"}:
        check_key(provider, value.strip())
    with FileLock(internal(home(), "accounts.lock")):
        current = settings()
        if custom_endpoint(provider, current):
            raise ValueError(CUSTOM)
        profiles = current.get("accounts", {}).get(provider, {})
        selected = current.get("selected_accounts", {}).get(provider, "")
        slot = selected if account_id is None else account_id
        if slot and slot not in profiles:
            raise ValueError("Unknown account")
        if action == "add":
            name = name.strip()
            if not name or len(name) > 80:
                raise ValueError("Enter an account name of up to 80 characters.")
            if name.casefold() in {n.casefold() for n in ["System default", *profiles.values()]}:
                raise ValueError("Choose a different account name for this provider.")
            slot = uuid4().hex
        target = current if action == "remove" else settings(selection(provider))
        key = setup_key(provider, slot, target)
        warning = None
        if action == "add":
            # Publish the slot first so even a process exit leaves a manageable account.
            with FileLock(internal(home(), "config.lock")):
                config = read_config()
                config.setdefault("accounts", {}).setdefault(provider, {})[slot] = name
                write_config(config)
        if action in {"connect", "add"}:
            try:
                if provider == "chatgpt":
                    chatgpt.login(key)
                else:
                    credential("set", key, value.strip())
            except Exception as exc:
                if action == "add" and (isinstance(exc, NoKeychain) or not credential("get", key)):
                    release_slot(provider, slot)
                raise
        elif action == "remove":
            if provider == "chatgpt":
                warning = chatgpt.logout(key, forget=bool(slot))
            elif credential("get", key):
                credential("delete", key)
        elif not credential("get", key):
            raise ValueError("Set up this connection before selecting it.")
        try:
            with FileLock(internal(home(), "config.lock")):
                config = read_config() if action == "remove" else selection(provider)
                accounts = config.setdefault("accounts", {}).setdefault(provider, {})
                if action == "remove":
                    accounts.pop(slot, None)
                    if slot == selected:
                        config.setdefault("selected_accounts", {}).pop(provider, None)
                else:
                    config.setdefault("selected_accounts", {})[provider] = slot
                write_config(config)
        except Exception as exc:
            if action == "add":
                if provider == "chatgpt":
                    warning = chatgpt.logout(key, forget=True)
                else:
                    credential("delete", key)
                try:
                    release_slot(provider, slot)
                except OSError as cleanup_error:
                    detail = (
                        warning
                        or "Remove the empty account in Settings after restoring disk access."
                    )
                    raise ValueError(
                        "Could not remove the empty account. " + detail
                    ) from cleanup_error
                if warning:
                    raise ValueError("Could not save this account. " + warning) from exc
            raise
        return warning


def release_slot(provider, slot):
    with FileLock(internal(home(), "config.lock")):
        config = read_config()
        config.get("accounts", {}).get(provider, {}).pop(slot, None)
        write_config(config)


def context_diagnostics(enabled: bool | None = None) -> bool:
    with FileLock(internal(home(), "config.lock"), timeout=2):
        config = read_config()
        if not isinstance(config, dict):
            raise ValueError("Expected a configuration mapping")
        if enabled is not None:
            if enabled:
                config["context_diagnostics"] = True
            else:
                config.pop("context_diagnostics", None)
            write_config(config)
        return config.get("context_diagnostics") is True


def write_config(config):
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


def usage_report(current, session_key="", *, refresh=False):
    active = current["provider"]
    if active == "server":
        server = current.get("model_server")
        status = "unconfigured"
        connection = None
        if server:
            try:
                endpoint = current["base_url"]
                saved = session_key[1] if session_key and session_key[0] == endpoint else ""
                if server["authenticated"] and not saved:
                    saved = credential("get", credential_slot(current, active, endpoint))
                if saved or not server["authenticated"]:
                    connection = connection_id(active, endpoint, saved)
                    status = "ready"
            except Exception:
                status = "unavailable"
        result = {
            **snapshot(active, connection),
            "status": status,
            "account_name": current["model"],
        }
        return {
            **result,
            "providers": [result],
            "temporary_key": bool(session_key and session_key[1]),
        }
    providers = []
    host_matched = False
    candidates = [active] if session_key else dict.fromkeys([active, *LABELS])
    for provider in candidates:
        profile = current.get("provider_settings", {}).get(provider, {})
        endpoint = (
            current["base_url"]
            if provider == active
            else profile.get("base_url", ENDPOINTS.get(provider, chatgpt.API))
        )
        if (
            provider != active
            and current.get("endpoint_override")
            and official_endpoint(provider, current["endpoint_override"])
        ):
            endpoint = current["endpoint_override"]
        connection = None
        name = None
        status = "ready"
        live_usage = {}
        refresh_status = None
        try:
            if session_key and (session_key[1] or session_key[0] != endpoint):
                saved = session_key[1] if session_key[0] == endpoint else ""
            else:
                key = account(provider) if provider == "chatgpt" else endpoint
                selected_key = credential_slot(current, provider, key)
                saved = credential("get", selected_key)
                if slot := selected_slot(current, provider, key):
                    name = current.get("accounts", {}).get(provider, {}).get(slot)
            if saved:
                if provider == "chatgpt":
                    grant = json.loads(saved)
                    identity = (grant["sub"], grant["client_id"])
                    live_usage = matching_usage(grant, refresh)
                else:
                    identity = saved
                connection = connection_id(provider, endpoint, identity)
                if live_usage:
                    host_matched = True
                    refresh_status = "updated"
                if refresh and isinstance(identity, tuple) and not live_usage.get("limits"):
                    refresh_status = "failed"
                    _, token = chatgpt.grant(identity, account=chatgpt.selected_account(current))
                    with httpx.stream(
                        "GET",
                        chatgpt.API + "/models",
                        headers={"Authorization": "Bearer " + token},
                        timeout=5,
                    ) as response:
                        now = time.time()
                        limits = response_limits(provider, response.headers, now)
                        if response.is_success or (response.status_code == 429 and limits):
                            record(connection, now, limits)
                            refresh_status = "updated" if limits else "no_quota"

            else:
                status = "unconfigured"
        except Exception:
            if not connection:
                status = "unavailable"
        if connection or provider == active:
            providers.append(
                {
                    **snapshot(provider, connection),
                    **{k: v for k, v in live_usage.items() if k != "limits" or v},
                    "status": status,
                    "account_name": name,
                    "refresh_status": refresh_status,
                }
            )
    if not session_key and not host_matched:
        host_account, host_report = host_reading(refresh)
        if host_usage := provider_usage(host_account, host_report):
            providers.append(
                {
                    "provider": "codex",
                    "account_name": "Host account",
                    "status": "ready",
                    **host_usage,
                }
            )
    return {
        **providers[0],
        "providers": providers,
        "temporary_key": bool(session_key and session_key[1]),
    }
