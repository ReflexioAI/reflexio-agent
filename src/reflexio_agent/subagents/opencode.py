"""OpenCode v1 in a disposable home. Use only a reviewed local Ollama model."""

import json
import platform
import re
import tempfile
from pathlib import Path

from reflexio_agent.configuration import host_search_path, local_setup, model_server, ollama
from reflexio_agent.tools.shell import command

VERSION = "1.19.6"
DEFAULT = "http://127.0.0.1:11434/v1"


def native_package():
    system = platform.system().lower()
    cpu = platform.machine().lower()
    if system not in ("darwin", "linux") or cpu not in ("arm64", "aarch64", "x86_64", "amd64"):
        raise ValueError("No supported OpenCode installer on this host.")
    # npm can install multiple CPU variants. The baseline works without AVX2.
    arch = "arm64" if cpu in ("arm64", "aarch64") else "x64-baseline"
    if system == "linux":
        libc = platform.libc_ver()[0]
        if libc == "musl" or (not libc and any(Path("/lib").glob("ld-musl-*.so.1"))):
            arch += "-musl"
    return f"opencode-{system}-{arch}"


def resolve(job):
    config = job.env.requests.config
    base = config.get("base_url", "").rstrip("/")
    model = job.args.get("model") or (
        config.get("model") if base in (DEFAULT, ollama.ENDPOINT) else None
    )
    endpoint = ollama.ENDPOINT if base == ollama.ENDPOINT else DEFAULT
    if model and re.fullmatch(
        r"(?:[a-zA-Z0-9_][a-zA-Z0-9_.-]*/)*[a-zA-Z0-9_][a-zA-Z0-9_.:-]*", model
    ):
        server = config.get("model_server", {})
        connection = server.get("id") if base == endpoint else None
        model_server.check_destination(endpoint, connection=connection)
        identity = (local_setup.inventory(endpoint) or {}).get(model)
        if identity:
            return dict(endpoint=endpoint, model=model, identity=identity)
    raise ValueError(
        "Choose an installed local Ollama model for OpenCode or use Set up local AI in chat."
    )


def execute(executable, prompt, check, target, validate):
    model = target["model"]
    config = {
        "enabled_providers": ["ollama"],
        "provider": {
            "ollama": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Ollama",
                "options": {"baseURL": target["endpoint"]},
                "models": {model: {"name": model}},
            }
        },
        "permission": {"*": "deny"},
        "share": "disabled",
        "snapshot": False,
    }
    with tempfile.TemporaryDirectory() as tmp:
        env = {
            "PATH": host_search_path(),
            "HOME": tmp,
            "OPENCODE_DISABLE_MODELS_FETCH": "1",
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
            "OPENCODE_CONFIG_CONTENT": json.dumps(config),
        }
        version = command([executable, "--version"], timeout=15, env=env, cwd=tmp, check=check)
        if version["returncode"] or version["output"].strip() != VERSION:
            raise OSError(f"Use OpenCode {VERSION} for this permission contract.")
        validate()
        check()  # Model inventory can block while the host cancels or revokes access.
        result = command(
            [executable, "run", "--pure", "--format", "json", "--model", "ollama/" + model],
            stdin=prompt,
            timeout=300,
            limit=1 << 20,
            env=env,
            cwd=tmp,
            check=check,
        )
    if result.get("exception_info") == "Command timed out":
        raise OSError("OpenCode timed out. Try a smaller task or a faster local model.")
    events = [json.loads(line) for line in result["output"].splitlines() if line.strip()]
    if (
        result["returncode"]
        or not events
        or any(
            not isinstance(event, dict)
            or event.get("type") not in ("step_start", "text", "step_finish")
            for event in events
        )
        or events[-1]["type"] != "step_finish"
        or events[-1]["part"]["reason"] != "stop"
    ):
        raise ValueError("OpenCode did not return a usable text change.")
    return "".join(event["part"]["text"] for event in events if event["type"] == "text")
