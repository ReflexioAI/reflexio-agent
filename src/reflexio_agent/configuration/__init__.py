import os
from pathlib import Path

import yaml
from dotenv import dotenv_values


def home() -> Path:
    path = Path(os.environ.get("REFLEXIO_HOME", "~/.reflexio-agent")).expanduser().resolve()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def settings() -> dict:
    root = home()
    path = root / "config.yaml"
    config = yaml.safe_load(path.read_text()) if path.exists() else {}
    values = {
        "model": "gpt-4o-mini",
        "base_url": "https://api.openai.com/v1",
        "calls": 12,
        "browser_origins": [],
        "otlp_endpoint": "",
        **(config or {}),
    }
    env = dotenv_values(root / ".env", interpolate=False)
    for key in ("model", "base_url", "otlp_endpoint", "calls"):
        name = "REFLEXIO_" + key.upper()
        values[key] = os.getenv(name, env.get(name) or values[key])
    values["calls"] = max(1, int(values["calls"]))
    return values
