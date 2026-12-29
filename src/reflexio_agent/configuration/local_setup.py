"""Host settings review. Chat can suggest a priority, never an executable or URL."""

import json
import secrets
import threading
import time
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx

from . import model_server, ollama, read_config, settings, setup

STUDIO = "http://127.0.0.1:1234/v1"
STALE = "Setup changed or expired. Review a fresh plan."
# Small starting points, not a compatibility list. Installed models remain selectable.
SIZES = {"qwen3.5:0.8b": 1.4, "qwen3.5:2b": 2.7, "qwen3.5:4b": 4, "qwen3.5:9b": 7}


def inventory(endpoint):
    """Read only a local catalog. Never follow a redirect or use account credentials."""
    studio = endpoint == STUDIO
    url = endpoint + "/models" if studio else endpoint.removesuffix("/v1") + "/api/tags"
    try:
        with httpx.stream(
            "GET", url, timeout=25 if endpoint == ollama.ENDPOINT else 1, trust_env=False
        ) as response:
            response.raise_for_status()
            body = bytearray()
            for part in response.iter_bytes():
                body.extend(part)
                if len(body) > 2_000_000:
                    return None
        rows = json.loads(body)["data" if studio else "models"]
        return {
            name: row.get("digest") or name
            for row in rows
            if isinstance(row, dict)
            and isinstance(name := row.get("id" if studio else "name"), str)
            and model_server.valid_model(name)
            and "cloud" not in name.lower()
            and not row.get("remote_host")
            and not row.get("remote_model")
        }
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        return None


@dataclass(frozen=True)
class Plan:
    endpoint: str
    model: str
    digest: str | None
    runtime: bool
    policy: tuple
    config: dict
    from_disk: bool

    @property
    def managed(self):
        return self.endpoint == ollama.ENDPOINT


def propose(preference, choice, policy):
    config = read_config()
    old = config.get("model_server", {})
    current = settings(config)
    if old.get("authenticated") or old.get("endpoint") not in (
        None,
        model_server.OLLAMA,
        STUDIO,
        ollama.ENDPOINT,
    ):
        raise ValueError("Manage your saved server in AI providers before replacing it.")
    # Fail before offering any downloads when environment overrides block switching.
    prospective = setup.selection("server")
    info = model_server.guidance()
    ram = info["ram"]
    targets = {"auto": 2, "fast": 0, "balanced": 2, "quality": 3}
    if preference not in targets:
        raise ValueError("Choose a local model preference.")
    tier = min(targets[preference], sum(ram >= minimum for minimum in [8, 12, 20]))
    recommended = list(SIZES)[tier]
    servers = [old["endpoint"]] if old else [model_server.OLLAMA, STUDIO]
    catalogs = {}
    for endpoint in servers:
        model_server.check_destination(endpoint)
        catalog = inventory(endpoint)
        if catalog is not None:
            catalogs[endpoint] = catalog
    url = old.get("endpoint") or (
        model_server.OLLAMA if model_server.OLLAMA in catalogs else ollama.ENDPOINT
    )
    if old and url != ollama.ENDPOINT and url not in catalogs:
        raise ValueError("Start your saved local server or disconnect it in AI providers.")
    from_disk = url == ollama.ENDPOINT and url not in catalogs and ollama.release().exists()
    if from_disk:
        catalogs[url] = ollama.cached(SIZES)
    installed = [(url, name) for url, names in catalogs.items() for name in names]
    options = list(installed)
    if url != STUDIO and (url, recommended) not in options:
        options.append((url, recommended))
    if not options:
        raise ValueError("No chat models found. Check the server in AI providers.")
    # Only an exact catalog entry or the host's own recommendation may be selected.
    labels = [
        ("LM Studio" if addr == STUDIO else "Ollama") + " · " + name for addr, name in options
    ]
    if choice:
        if choice not in labels:
            raise ValueError(STALE)
        selected = labels.index(choice)
    elif preference == "auto" and installed:
        selected = next((i for i, (_, name) in enumerate(installed) if name == recommended), 0)
    else:
        selected = next((i for i, (_, name) in enumerate(options) if name == recommended), 0)
    endpoint, model = options[selected]
    if settings({**prospective, "model": model})["model"] != model:
        raise ValueError("Remove the REFLEXIO_MODEL override before choosing a model.")
    digest = catalogs.get(endpoint, {}).get(model)
    runtime = endpoint == ollama.ENDPOINT and not ollama.release().exists()
    download = SIZES[model] if digest is None else 0
    runtime_bytes = ollama.asset()[1] if runtime else 0
    if download and (ram < 5 or info["free"] < download + (6 if runtime_bytes > 10**9 else 2)):
        raise ValueError("Not enough memory or disk space. Try a smaller model or free some space.")
    return Plan(endpoint, model, digest, runtime, policy, config, from_disk and endpoint == url), {
        **info,
        "options": labels,
        "selected": labels[selected],
        "endpoint": endpoint,
        "previous": current["provider"] + " · " + current["model"] if "provider" in config else "",
        "runtime": f"Ollama {ollama.VERSION}" if runtime else "",
        "download": round(download + runtime_bytes / 1e9, 1),
        "model": model,
    }


def pull(plan, progress):
    with httpx.stream(
        "POST",
        plan.endpoint.removesuffix("/v1") + "/api/pull",
        json={"model": plan.model, "stream": True},
        trust_env=False,
        timeout=90,
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            event = json.loads(line)
            if "error" in event:
                break
            progress("Downloading model", event.get("completed", 0), event.get("total", 0))
            if event.get("status") == "success":
                return
    raise ValueError("The model download stopped. Retry to resume it.")


def probe(plan):
    payload = {
        "model": plan.model,
        "messages": [
            {"role": "user", "content": 'Return exactly this JSON object: {"reply":"42"}'}
        ],
        "stream": False,
        "max_tokens": 128,
        "temperature": 0,
    }
    if plan.endpoint != STUDIO and plan.model.startswith(("qwen3:", "qwen3.5:")):
        payload["reasoning_effort"] = "none"
    result = httpx.post(
        plan.endpoint + "/chat/completions", json=payload, timeout=90, trust_env=False
    )
    result.raise_for_status()
    try:
        reply = result.json()["choices"][0]["message"]["content"]
        if json.loads(reply) == {"reply": "42"}:
            return
    except (TypeError, IndexError, ValueError, KeyError):
        pass
    raise ValueError("The model failed the chat format test. Try another model.")


class ReviewedSetup(ABC):
    """One short-lived review per service. No durable install queue or reusable grant."""

    def __init__(self, permissions):
        self.plan: Any = None
        self.permissions = permissions
        self.lock = threading.RLock()
        self.token = ""
        self.state = {}
        self.cancelled = False

    def policy(self):
        mode = self.permissions.review_policy()
        if mode[0] == "read":
            raise ValueError("Local setup is unavailable during read-only review.")
        return mode

    def request(self, action, token="", preference="auto", choice="", value=""):
        with self.lock:
            if action == "plan" and not self.state.get("running"):
                self.token = ""
                self.plan, data = self.prepare(preference, choice, self.policy())
                self.token = secrets.token_urlsafe()
                self.expires = time.monotonic() + 300
                self.cancelled = False
                self.state = {}
                return {**data, "token": self.token}
            if not token or token != self.token:
                raise ValueError(STALE)
            if action == "start" and not self.state and time.monotonic() < self.expires:
                self.check()
                self.state = {"running": True, "stage": "Preparing…"}
                threading.Thread(target=self.run, args=(value,), daemon=True).start()
            elif action == "cancel":
                self.cancelled = True
            elif action != "status":
                raise ValueError(STALE)
            return self.state

    def check(self):
        if self.cancelled:
            raise ValueError("Setup canceled.")
        if self.policy() != self.plan.policy or read_config() != self.plan.config:
            raise ValueError(STALE)

    @contextmanager
    def commit(self):
        # Keep cancellation and policy updates available throughout all network I/O.
        with self.lock, self.permissions.lock:
            self.check()
            yield
            self.state = {"ready": True}

    def close(self):
        with self.lock:
            self.cancelled = True

    @abstractmethod
    def prepare(self, preference, choice, policy) -> tuple[Any, dict]: ...

    @abstractmethod
    def run(self, value): ...


class LocalSetup(ReviewedSetup):
    def prepare(self, preference, choice, policy):
        return propose(preference, choice, policy)

    def close(self):
        super().close()
        ollama.close()

    def run(self, value=""):
        plan = self.plan
        checked = 0.0

        def progress(stage, done=0, total=0):
            nonlocal checked
            now = time.monotonic()
            if not total or now - checked > 0.25 or self.cancelled:
                self.check()
                checked = now
            self.state = {
                "running": True,
                "stage": stage,
                "percent": int(100 * done / total) if total else 0,
            }

        stop = None
        try:
            progress("Checking local server")
            if plan.managed:
                if plan.runtime:
                    ollama.install(progress)
                progress("Starting Ollama")
                stop = ollama.start()
            catalog = inventory(plan.endpoint)
            if catalog is None:
                raise ValueError("The local server is not ready. Try again in a moment.")
            # The API digest and the serialized manifest hash can differ for the
            # same weights. Recheck against the source used to prepare the plan.
            identity = ollama.cached(SIZES) if plan.from_disk else catalog
            if plan.digest and (
                plan.model not in catalog or plan.digest != identity.get(plan.model)
            ):
                raise ValueError(STALE)
            if plan.model not in catalog:
                progress("Downloading model")
                pull(plan, progress)
                catalog = inventory(plan.endpoint) or {}
                if plan.model not in catalog:
                    raise ValueError("The downloaded model was not found. Retry setup.")
            tested = catalog[plan.model]
            progress("Testing a sample reply")
            probe(plan)
            progress("Saving local AI settings")
            if tested != (inventory(plan.endpoint) or {}).get(plan.model):
                raise ValueError(STALE)
            model_server.manage(
                "connect",
                endpoint=plan.endpoint,
                model=plan.model,
                previous=plan.config.get("model_server", {}).get("id", ""),
                review=self.commit,
                managed=plan.managed,
            )
            stop = None
        except ValueError as exc:
            self.state = {"error": str(exc)}
        except Exception:
            self.state = {
                "error": "Local setup failed. Check the network, free space and local server."
            }
        finally:
            if stop:
                stop()
