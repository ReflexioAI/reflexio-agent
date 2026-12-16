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
from reflexio_agent.tools import executable
from reflexio_agent.tools.browser import fetch_resource, origin
from reflexio_agent.tools.shell import shell
from reflexio_agent.tools.workspace import disposable_workspace

PUBLIC_ENDPOINTS = {
    "https://geocoding-api.open-meteo.com/v1/search",
    "https://api.open-meteo.com/v1/forecast",
}


def directory():
    return home() / "tools"


def legacy_directory():
    return None if "REFLEXIO_HOME" in os.environ else Path.home() / ".reflexio" / "tools"


def tool_path(name, *, existing=False):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise ValueError("Use a lowercase hyphenated tool name")
    path = directory() / (name + ".json")
    if len(name) > 64 or path.resolve() != path:
        raise ValueError("Invalid generated tool path")
    if existing and not path.exists() and (legacy := legacy_directory()) is not None:
        previous = legacy / path.name
        if previous.resolve() != previous:
            raise ValueError("Invalid generated tool path")
        if previous.is_file():
            return previous
    return path


def inventory():
    roots = [directory()]
    if (legacy := legacy_directory()) is not None:
        roots.append(legacy)
    return sorted(
        {
            path.stem
            for root in roots
            for path in root.glob("*.json")
            if path.is_file() and path.resolve() == path
        }
    )


def save(name, temporary):
    path = tool_path(name)
    if name not in temporary:
        raise ValueError("Build and test this tool in the current turn before saving it.")
    spec = temporary[name]
    standalone = "executable" in spec
    if standalone:
        path = path.with_suffix("")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent) as temp:
        temp.write((spec["executable"] if standalone else json.dumps(spec)).encode())
        if standalone:
            os.fchmod(temp.fileno(), 0o700)
        temp.flush()
        try:
            os.link(temp.name, path)
        except FileExistsError:
            raise ValueError("A saved tool with this name already exists.") from None
    del temporary[name]
    return {"saved": name}


def parameters(spec):
    if not isinstance(spec, dict) or set(spec) - {"description"} not in (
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
    description = spec.get("description", "")
    if not isinstance(description, str) or len(description) > 160:
        raise ValueError("Use a description of up to 160 characters")
    return names


def discover(entries, temporary, query):
    """Describe the existing execution paths without returning implementation code."""
    if not isinstance(query, str):
        raise ValueError("Expected a text query")
    words = re.findall(r"\w+", query.casefold())
    rows: list[dict] = [
        dict(name=name, source="executable", call="run_tool", parameters=["argv"], description="")
        for name in executable.names()
    ]
    for (kind, name), body in entries.items():
        if kind == "tools":
            description = next(
                (line[2:162] for line in body.splitlines()[:2] if line.startswith("# ")), ""
            )
            rows.append(
                dict(
                    name=name,
                    source="installed",
                    call="run_tool",
                    parameters=[],
                    description=description,
                )
            )
    for name in sorted(set(inventory()) | temporary.keys()):
        try:
            if name in temporary:
                spec = temporary[name]
                if "executable" in spec:
                    rows.append(
                        dict(
                            name=name,
                            source="temporary",
                            call="run_tool",
                            parameters=["argv"],
                            description="",
                        )
                    )
                    continue
            else:
                path = tool_path(name, existing=True)
                if path.stat().st_size > 200000:
                    continue
                spec = json.loads(path.read_bytes())
            names = parameters(spec)
        except (OSError, ValueError, RecursionError):
            continue
        rows.append(
            dict(
                name=name,
                source="temporary" if name in temporary else "saved",
                call="use_tool",
                parameters=names,
                description=spec.get("description", ""),
            )
        )
    return [
        row
        for row in rows
        if all(
            word in " ".join([row["name"], row["description"], *row["parameters"]]).casefold()
            for word in words
        )
    ][:20]


def invoke(args, browser, workspace, *, build, temporary, scratch_root=None):
    name = args["name"]
    path = tool_path(name, existing=True)
    disposable = build or name in temporary
    if build:
        if path.exists() or name in temporary:
            raise ValueError("Tool already exists. Use use_tool to run it.")
        spec = args["definition"]
        if isinstance(spec, dict) and set(spec) == {"executable"}:
            if path.with_suffix("").exists():
                raise ValueError("An installed tool already has this name")
            code = spec["executable"]
            if (
                not isinstance(code, str)
                or not code.startswith("#!")
                or len(code) > 16000
                or args.get("inputs")
            ):
                raise ValueError("Supply a short script with a shebang and use argv for arguments")
            result = executable.execute(code.encode(), args.get("argv", []))
            if not result["returncode"]:
                temporary[name] = spec
            return result
    elif disposable:
        spec = temporary[name]
    else:
        if not path.is_file():
            raise ValueError("Unknown saved tool")
        spec = json.loads(path.read_bytes())
    names = parameters(spec)
    inputs = args.get("inputs", {})
    if not isinstance(inputs, dict) or set(inputs) != set(names):
        raise ValueError(f"Expected inputs: {', '.join(names)}")
    if any(type(v) not in (int, float, str) or len(str(v)) > 2000 for v in inputs.values()):
        raise ValueError("Inputs must be short strings or numbers")
    if "endpoint" in spec:
        label = args.get("label", "")
        if "label" in args:
            if not isinstance(label, str) or not 0 < len(label.strip()) <= 160:
                raise ValueError("Use a short result label.")
        result = fetch_json(spec["endpoint"], inputs, browser)
        if label:
            result["label"] = label.strip()
    else:
        script = spec["script"]
        if not isinstance(script, str) or not 0 < len(script) <= 16000:
            raise ValueError("Expected a shell script of up to 16000 characters")
        command = ["bash", "-c", script, path.stem, *(str(inputs[n]) for n in names)]
        if disposable:
            with disposable_workspace(workspace, scratch_root) as scratch:
                result = shell(scratch, shlex.join(command))
        else:
            workspace.parent.mkdir(exist_ok=True)
            result = shell(workspace, shlex.join(command))
        if result["returncode"]:
            return result
    if build:
        temporary[name] = spec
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
