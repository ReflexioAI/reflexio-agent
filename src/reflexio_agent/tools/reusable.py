"""Build parameterized workspace tools and read-only JSON connectors during a turn."""

import asyncio
import json
import os
import re
import shlex
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

from reflexio_agent.configuration import home
from reflexio_agent.tools.browser import fetch_resource, origin
from reflexio_agent.tools.shell import shell

PUBLIC_ENDPOINTS = {
    "https://geocoding-api.open-meteo.com/v1/search",
    "https://api.open-meteo.com/v1/forecast",
}


def directory():
    root = home() if "REFLEXIO_HOME" in os.environ else Path.home() / ".reflexio"
    return root / "tools"


def tool_path(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise ValueError("Use a lowercase hyphenated tool name")
    path = directory() / (name + ".json")
    if len(name) > 64 or path.resolve() != path:
        raise ValueError("Invalid generated tool path")
    return path


def inventory():
    return sorted(p.stem for p in directory().glob("*.json") if p.is_file() and not p.is_symlink())


def invoke(args, browser, workspace, *, build):
    path = tool_path(args["name"])
    if build:
        if path.exists():
            raise ValueError("Tool already exists. Use use_tool to run it.")
        spec = args["definition"]
    else:
        if not path.is_file():
            raise ValueError("Unknown saved tool")
        spec = json.loads(path.read_bytes())
    if not isinstance(spec, dict) or set(spec) not in (
        {"script", "parameters"},
        {"endpoint", "parameters"},
    ):
        raise ValueError("Supply parameters and one script or endpoint")
    names = spec["parameters"]
    if (
        not isinstance(names, list)
        or len(names) > 20
        or not all(
            isinstance(n, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,63}", n) for n in names
        )
        or len(names) != len(set(names))
    ):
        raise ValueError("Invalid parameter names")
    inputs = args.get("inputs", {})
    if not isinstance(inputs, dict) or set(inputs) != set(names):
        raise ValueError(f"Expected inputs: {', '.join(names)}")
    if any(type(v) not in (int, float, str) or len(str(v)) > 2000 for v in inputs.values()):
        raise ValueError("Inputs must be short strings or numbers")
    if "endpoint" in spec:
        result = fetch_json(spec["endpoint"], inputs, browser)
    else:
        script = spec["script"]
        if not isinstance(script, str) or not 0 < len(script) <= 16000:
            raise ValueError("Expected a shell script of up to 16000 characters")
        workspace.parent.mkdir(exist_ok=True)
        command = ["bash", "-c", script, path.stem, *(str(inputs[n]) for n in names)]
        result = shell(workspace, shlex.join(command))
        if result["returncode"]:
            return result
    if build:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent) as temp:
            temp.write(json.dumps(spec).encode())
            temp.flush()
            os.link(temp.name, path)
    return result


def fetch_json(endpoint, inputs, browser):
    if not isinstance(endpoint, str) or len(endpoint) > 2048:
        raise ValueError("Invalid connector endpoint")
    try:
        url = httpx.URL(endpoint)
        if (
            url.scheme != "https"
            or not url.host
            or url.userinfo
            or url.query
            or url.fragment
            or (str(url) not in PUBLIC_ENDPOINTS and origin(str(url)) not in browser.origins)
        ):
            raise ValueError("Use a supported public endpoint or a configured HTTPS origin")
        request = fetch_resource(
            "GET", str(url.copy_merge_params(inputs)), {"accept-encoding": "identity"}, None
        )
        status, _, body = browser.transport.submit(asyncio.run, request).result()
    except (httpx.InvalidURL, httpx.HTTPError, TimeoutError) as exc:
        raise ValueError("Could not reach the connector endpoint") from exc
    if not 200 <= status < 300:
        raise ValueError(f"Connector returned HTTP {status}")
    if len(body) > 32_000:
        raise ValueError("Connector response too large. Request fewer records or fields.")
    return {"source": str(url), "data": json.loads(body)}
