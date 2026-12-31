"""One optional OpenAI-compatible server, managed on the agent host."""

import json
import os
import shutil
from contextlib import nullcontext
from time import monotonic
from uuid import uuid4

import httpx
from filelock import FileLock

from . import credential_slot, home, read_config, settings
from .storage import internal

RESTRICTED = (
    "Only your model server is allowed. To switch, turn off the restriction in AI providers."
)
OLLAMA = "http://127.0.0.1:11434/v1"


def endpoint_url(value):
    value = value.strip().rstrip("/")
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL as exc:
        raise ValueError("Check the model server URL.") from exc
    if (
        not url.host
        or url.userinfo
        or any(c in value for c in "?#\\@")
        or any(c.isspace() for c in value)
        or not (
            url.scheme == "https"
            or (url.scheme == "http" and url.host in {"127.0.0.1", "localhost", "::1"})
        )
    ):
        raise ValueError("Use HTTPS or local HTTP. Enter the key separately from the server URL.")
    return str(url).rstrip("/")


def keyless(config):
    if config["provider"] != "server":
        return False
    if not config.get("model_server"):
        raise ValueError("Connect a model server in AI providers.")
    return not config["model_server"]["authenticated"]


MODEL_TIMEOUT = "The model server took too long. Check whether the model is still loading."


def request_error(exc):
    """Describe a failed turn without printing the server's response or URL."""
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status in (401, 403):
            return "Check the server API key in AI providers."
        if status == 404:
            return "Check the model ID and API URL in AI providers. The server returned 404."
        return f"The model server returned HTTP {status}. Check the model and server settings."
    if isinstance(exc, httpx.TimeoutException):
        return MODEL_TIMEOUT
    return "Could not reach the model server. Check that it is running and the API URL is correct."


def check_destination(endpoint, *, connection=None):
    """Recheck at dispatch, including jobs prepared before a settings change."""
    server = read_config().get("model_server", {})
    if connection is not None and (
        connection != server.get("id") or endpoint != server.get("endpoint")
    ):
        raise ValueError("Model server changed. Reopen AI providers.")
    if connection and server.get("managed"):
        from . import ollama

        if endpoint != ollama.ENDPOINT:
            raise ValueError("Check the saved local runtime address.")
        stop = ollama.start()
        # Starting a cold runtime can outlast the grant that queued this request.
        if read_config().get("model_server") != server:
            if stop:
                stop()
            raise ValueError("Model server changed. Reopen AI providers.")
    if server.get("restricted") and httpx.URL(endpoint) != httpx.URL(server["endpoint"]):
        raise ValueError(RESTRICTED)


def guidance():
    # Only consulted when the user opens the install guide.
    gib = 1024**3
    return {
        "ram": round(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / gib),
        "free": shutil.disk_usage(os.path.expanduser("~")).free // gib,
    }


def discover(endpoint, key=""):
    url = endpoint_url(endpoint)
    if key and (not key.isascii() or not key.isprintable()):
        raise ValueError("Check the API key for this server.")
    check_destination(url)
    headers = {"Authorization": "Bearer " + key} if key else {}
    deadline = monotonic() + 4
    try:
        with httpx.stream("GET", url + "/models", headers=headers, timeout=4, trust_env=False) as r:
            if r.status_code in (401, 403):
                raise ValueError("Check the API key for this server.")
            if r.status_code in (404, 405, 501):
                return []
            r.raise_for_status()
            body = bytearray()
            for part in r.iter_bytes():
                if monotonic() >= deadline:
                    raise ValueError(
                        "Listing models took too long. Check the server and try again."
                    )
                body.extend(part)
                if len(body) > 2_000_000:
                    return []

            try:
                rows = json.loads(body)["data"]
                return sorted({item["id"] for item in rows if valid_model(item["id"])})
            except (ValueError, TypeError, KeyError):
                return []
    except httpx.HTTPError as exc:
        raise ValueError(
            "Could not reach the server. Check the URL and make sure the server is running."
        ) from exc


def valid_model(model):
    return (
        isinstance(model, str)
        and 0 < len(model) <= 256
        and model.isprintable()
        and bool(model.strip())
    )


def manage(
    action,
    *,
    endpoint="",
    model="",
    value="",
    restricted=True,
    previous="",
    review=None,
    managed=False,
):
    from . import setup

    if action == "guide":
        return guidance()
    if action == "discover":
        return {"models": discover(endpoint, value.strip())}
    if action == "connect":
        endpoint = endpoint_url(endpoint)
        model = model.strip()
        if not valid_model(model):
            raise ValueError("Enter a model ID of up to 256 characters.")
        # Confirm reachability before replacing the active connection. A missing
        # catalog is fine. Model IDs can be aliases or loaded on first use.
        if previous != read_config().get("model_server", {}).get("id", ""):
            raise ValueError("Model server changed. Reopen AI providers.")
        discover(endpoint, value.strip())
    if action not in {"connect", "activate", "remove", "restrict"}:
        raise ValueError("Unknown server action.")
    with FileLock(internal(home(), "accounts.lock")), FileLock(internal(home(), "config.lock")):
        config = read_config()
        old = config.get("model_server", {})
        if previous != old.get("id", "") or (not old and action != "connect"):
            raise ValueError("Model server changed. Reopen AI providers.")
        if action == "restrict":
            if config.get("provider") != "server":
                raise ValueError("Select this server first.")
            old.update(restricted=restricted, id=uuid4().hex)
        elif action == "remove":
            del config["model_server"]
            if config.get("provider") == "server":
                config.pop("model", None)
            config.get("provider_settings", {}).pop("server", None)
        elif action == "activate":
            config = setup.selection("server")
        else:
            if old.get("restricted") and (old["endpoint"] != endpoint or not restricted):
                raise ValueError(RESTRICTED)
            config = setup.selection("server")
            config.update(
                model=model,
                model_server={
                    "endpoint": endpoint,
                    "id": uuid4().hex,
                    "restricted": restricted,
                    "authenticated": bool(value.strip()),
                    "slot": uuid4().hex,
                },
            )
            if managed or (old.get("managed") and endpoint == old.get("endpoint")):
                config["model_server"]["managed"] = True
            if settings(config)["model"] != model:
                raise ValueError("Remove the REFLEXIO_MODEL override before choosing a model.")
        new = config.get("model_server", {})
        key = (
            credential_slot(config, "server", new["endpoint"])
            if action == "connect" and new["authenticated"]
            else None
        )
        if key:
            setup.credential("set", key, value.strip())
        try:
            with review() if review else nullcontext():
                setup.write_config(config)
        except OSError:
            if key:
                setup.credential("delete", key)
            raise
        if action in {"remove", "connect"} and old.get("authenticated"):
            try:
                setup.credential(
                    "delete", credential_slot({"model_server": old}, "server", old["endpoint"])
                )
            except Exception:
                return {
                    "saved": True,
                    "warning": (
                        "The connection was updated. Remove the old server key from the OS "
                        "credential store after unlocking it."
                    ),
                }
    return {"saved": True}
