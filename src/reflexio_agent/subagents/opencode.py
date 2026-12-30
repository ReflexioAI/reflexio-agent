"""OpenCode v1 in a disposable home. Use only a reviewed local Ollama model."""

import json
import re
import tempfile

from reflexio_agent.configuration import host_search_path, local_setup, ollama
from reflexio_agent.tools.shell import command

VERSION = "1.19.6"
DEFAULT = "http://127.0.0.1:11434/v1"


def resolve(job):
    config = job.env.requests.config
    base = config.get("base_url", "").rstrip("/")
    model = job.args.get("model") or (
        config.get("model") if base in (DEFAULT, ollama.ENDPOINT) else None
    )
    endpoint = ollama.ENDPOINT if base == ollama.ENDPOINT else DEFAULT
    if model and re.fullmatch(r"[a-zA-Z0-9_.:-]+", model):
        identity = (local_setup.inventory(endpoint) or {}).get(model)
        if identity:
            return dict(endpoint=endpoint, model=model, identity=identity)
    raise ValueError(
        "Choose an installed local Ollama model for OpenCode or use Set up local AI in chat."
    )


def execute(executable, prompt, check, target):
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
        check()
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
        raise ValueError
    return "".join(event["part"]["text"] for event in events if event["type"] == "text")
