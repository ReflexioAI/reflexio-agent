"""Build parameterized workspace tools and read-only JSON connectors for a chat."""

import asyncio
import json
import os
import re
import shlex
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import httpx
from filelock import FileLock

from reflexio_agent.components import revisions
from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.context import Catalog
from reflexio_agent.interfaces import weather
from reflexio_agent.interfaces.locales import catalogs
from reflexio_agent.tools import executable, variants
from reflexio_agent.tools.browser import fetch_resource, origin
from reflexio_agent.tools.shell import shell
from reflexio_agent.tools.workspace import disposable_workspace
from reflexio_agent.workflows import steps

PUBLIC_ENDPOINTS = {
    "https://geocoding-api.open-meteo.com/v1/search",
    weather.SOURCE,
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


BUILTINS = {"bash": "script", "python": "code"}


def resolve(args, entries, temporary):
    """Map a public name and named inputs to a private execution path."""
    name = args["name"]
    # Old programs select an isolated executable explicitly. Never fall
    # through to a workspace, network connector or nested program.
    if "delivery" in args or "previous" in args:
        raise ValueError("Place delivery and previous inside Python inputs.")
    if "argv" in args:
        return "standalone", args
    inputs = args.get("inputs", {})
    if not isinstance(inputs, dict):
        raise ValueError("Expected named inputs")
    if name in BUILTINS and "inputs" in args:
        if name == "python" and "delivery" in inputs and "code" in inputs:
            return "run_code", inputs
        if set(inputs) != {BUILTINS[name]}:
            raise ValueError(f"Expected input: {BUILTINS[name]}")
        return ("shell" if name == "bash" else "run_code"), inputs
    if ("tools", name) in entries and not inputs and name not in temporary:
        return "shell", {"script": entries["tools", name]}
    if name in temporary or tool_path(name, existing=True).is_file():
        return "use_tool", args
    if family := families(temporary).get(name):
        return "use_tool", {**args, "name": family.select(inputs)}
    if set(inputs) - {"argv"}:
        raise ValueError("Unknown tool or invalid arguments. Check list_tools.")
    return "standalone", {"name": name, "argv": inputs.get("argv", [])}


class SessionTools(dict):
    """Successful definitions live with the session, outside its sandbox and scratch."""

    def __init__(self, session):
        super().__init__()
        self.root = session / "tools"
        if self.root.resolve() != self.root:
            raise ValueError("Invalid session tools directory")
        for path in self.root.glob("*.json"):
            try:
                tool_path(path.stem)
                if path.is_symlink() or not path.is_file() or path.stat().st_size > 200000:
                    continue
                spec = json.loads(path.read_bytes())
                if isinstance(spec, dict) and set(spec) == {"executable"}:
                    executable_code(spec)
                else:
                    parameters(spec)
                super().__setitem__(path.stem, spec)
            except (ValueError, OSError, RecursionError):
                continue

    def __setitem__(self, name, spec):
        self.root.mkdir(mode=0o700, exist_ok=True)
        publish(self.root / tool_path(name).name, json.dumps(spec).encode())
        super().__setitem__(name, spec)

    def __delitem__(self, name):
        (self.root / tool_path(name).name).unlink(missing_ok=True)
        super().__delitem__(name)


def publish(path, data, standalone=False):
    with NamedTemporaryFile(dir=path.parent) as temp:
        temp.write(data)
        if standalone:
            os.fchmod(temp.fileno(), 0o700)
        temp.flush()
        try:
            os.link(temp.name, path)
        except FileExistsError:
            raise ValueError("A saved tool with this name already exists.") from None


def available(name):
    path = tool_path(name, existing=True)
    if name in BUILTINS or path.exists() or path.with_suffix("").exists() or name in families():
        raise ValueError("Tool already exists. Use run_tool to run it.")


def remove(name, scope, temporary):
    path = tool_path(name)
    if scope == "session":
        if name not in temporary:
            raise ValueError("Unknown session tool")
        del temporary[name]
    elif scope == "saved":
        with FileLock(internal(home(), "changes.lock")):
            if name in BUILTINS or path.with_suffix("").is_dir():
                raise ValueError("Built-in and installed component tools are protected")
            if not path.is_file():
                path = executable.executable(name)
            trash = internal(home(), ".trash") / "tools" / str(uuid4())
            if trash.resolve() != trash:
                raise ValueError("Invalid tool trash directory")
            trash.mkdir(mode=0o700, parents=True)
            path.rename(trash / path.name)
            if path.suffix == ".json":
                revisions.published("generated", name, None, origin="manual")
            return {"removed": name, "recovery": str((trash / path.name).relative_to(home()))}
    else:
        raise ValueError("Choose session or saved scope")
    return {"removed": name}


def save(name, temporary):
    home().mkdir(mode=0o700, parents=True, exist_ok=True)
    with FileLock(internal(home(), "changes.lock")):
        return _save(name, temporary)


def _save(name, temporary):
    path = tool_path(name)
    if name not in temporary:
        raise ValueError("Build and test this tool in the current chat before saving it.")
    spec = temporary[name]
    available(name)
    standalone = set(spec) == {"executable"}
    if standalone:
        path = path.with_suffix("")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    publish(path, (spec["executable"] if standalone else json.dumps(spec)).encode(), standalone)
    del temporary[name]
    return {"saved": name}


def executable_code(spec):
    code = spec["executable"]
    if not isinstance(code, str) or not code.startswith("#!") or len(code) > 16000:
        raise ValueError("Supply a short script with a shebang")
    return code.encode()


def parameters(spec):
    if not isinstance(spec, dict) or set(spec) - {"description"} not in (
        {"script", "parameters"},
        {"executable", "parameters"},
        {"endpoint", "parameters"},
    ):
        raise ValueError("Supply parameters and one script or endpoint or executable")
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


def workflow_metadata(body):
    """Only an intentional description leaves local search. Never display program text."""
    try:
        sequence = steps(body)
    except (ValueError, RecursionError):
        return "", ""
    if isinstance(sequence[0], str):
        first = sequence[0]
        terms = " ".join(sequence)
    else:
        first = sequence[0]["code"]
        terms = " ".join(field for step in sequence for field in step["expect"])
    heading = first.splitlines()[0]
    prefix = "# Description: "
    description = heading[len(prefix) :][:160] if heading.startswith(prefix) else ""
    return description, terms


def check_description_change(old, body):
    """Revision and undo may change only a connector's discovery text."""
    if not body or not old:
        raise ValueError("Expected an existing connector")
    before, after = json.loads(old), json.loads(body)
    for spec in (before, after):
        parameters(spec)
        spec.pop("description", None)
    if not isinstance(before.get("endpoint"), str) or before != after:
        raise ValueError("Only connector descriptions can be tuned")


def covered_connector(spec):
    """An HTTPS query is keyed by its exact destination and named inputs, not order."""
    return "endpoint" in spec and any(
        spec["endpoint"] == saved.get("endpoint")
        and set(spec["parameters"]) == set(saved["parameters"])
        for saved in saved_specs().values()
    )


def saved_specs():
    specs = {}
    for name in inventory():
        try:
            path = tool_path(name, existing=True)
            if path.stat().st_size > 200000:
                continue
            spec = json.loads(path.read_bytes())
            parameters(spec)
            specs[name] = spec
        except (OSError, ValueError, RecursionError):
            continue
    return specs


def families(temporary=(), *, saved=None):
    if saved is None:
        saved = saved_specs()
    reserved = set(inventory()) | set(BUILTINS) | set(temporary)
    reserved.update(p.name for p in directory().glob("*"))
    return variants.group({n: s for n, s in saved.items() if n not in temporary}, reserved)


def visible(temporary):
    grouped = families(temporary)
    aliases = {n for group in grouped.values() for n in group.members}
    return sorted((set(inventory()) - aliases) | set(grouped) | set(temporary))


def _connector_metadata(endpoint, name, keys=()):
    """Give existing public connectors local search terms and concrete input types."""
    if endpoint != weather.SOURCE:
        return "", ""
    terms = " ".join(c["messages"].get("Weather forecast", "") for c in catalogs().values())
    if not keys:
        return "Weather forecast.", terms
    examples = {
        "current": "temperature_2m",
        "hourly": "temperature_2m",
        "daily": weather.FIELDS,
        "temperature_unit": "fahrenheit",
        "wind_speed_unit": "mph",
        "timezone": "auto",
        "forecast_days": 2,
    }
    inputs = {k: examples.get(k, f"<{k}>") for k in keys}
    call = {"tool": "run_tool", "args": {"name": name, "inputs": inputs}}
    return "Weather forecast. Replace placeholders: " + json.dumps(
        call, separators=(",", ":")
    ), terms


def operations(entries, temporary, *, focus="", saved_tools=True):
    """Keep private search terms separate from the public operation descriptions."""
    index = {}
    rows: list[dict] = [
        dict(name=name, source="executable", call="run_tool", parameters=["argv"], description="")
        for name in (executable.names() if saved_tools else ())
    ]
    rows.extend(
        dict(name=name, source="builtin", call="run_tool", parameters=[key], description="")
        for name, key in BUILTINS.items()
    )
    for (kind, name), body in entries.items():
        if kind == "workflows":
            description, terms = workflow_metadata(body)
            index["installed/workflows", name] = terms
            rows.append(
                dict(
                    name=name,
                    source="installed",
                    call="workflow",
                    parameters=[],
                    description=description,
                )
            )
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
    saved = saved_specs() if saved_tools else {}
    for name, family in (families(temporary, saved=saved) if saved else {}).items():
        descriptions = []
        for member in family.members:
            text = saved.pop(member).get("description")
            if text and text not in descriptions:
                descriptions.append(text)
        options = family.choices()
        selected = variants.matching_keys(options, focus) if focus else None
        keys = family.common + (selected or [])
        hint, terms = _connector_metadata(
            next(iter(family.members.values()))["endpoint"],
            name,
            keys if selected is not None else (),
        )
        if selected is not None:
            hint += " Other variants via list_tools."
        index["saved/tools", name] = (
            terms + " " + " ".join(f"{n} {' '.join(fields)}" for n, fields in options.items())
        )
        rows.append(
            dict(
                name=name,
                source="saved",
                call="run_tool",
                parameters=keys,
                variants=options if selected is None else {},
                description=" ".join([*descriptions, hint]).strip(),
            )
        )
    for name in sorted(saved.keys() | temporary.keys()):
        try:
            if name in temporary:
                spec = temporary[name]
                if set(spec) == {"executable"}:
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
                spec = saved[name]
            names = parameters(spec)
        except (OSError, ValueError, RecursionError):
            continue
        source = "temporary" if name in temporary else "saved"
        hint, terms = _connector_metadata(spec.get("endpoint"), name)
        index[source + "/tools", name] = terms
        rows.append(
            dict(
                name=name,
                source=source,
                call="run_tool",
                parameters=names,
                description=spec.get("description", "") or hint,
            )
        )
    metadata = {}
    for row in rows:
        kind = "workflows" if row["call"] == "workflow" else "tools"
        key = row["source"] + "/" + kind, row["name"]
        metadata[key] = row
        index[key] = " ".join([row["description"], *row["parameters"], index.get(key, "")]).strip()
    return metadata, index


def discover(entries, temporary, query, *, saved_tools=True):
    if not isinstance(query, str):
        raise ValueError("Expected a text query")
    rows, index = operations(entries, temporary, saved_tools=saved_tools)
    if not query.strip():
        return list(rows.values())[:20]
    for row in rows.values():
        if "variants" in row and (query.strip() == row["name"] or query.strip() in row["variants"]):
            return [row]
    return [rows[k, n] for k, n, _ in Catalog.select(index, query)]


def context(entries, temporary, query, budget=3000, *, saved_tools=True):
    rows, index = operations(entries, temporary, focus=query, saved_tools=saved_tools)
    lines = {}
    for key, row in rows.items():
        if row["source"] == "builtin":
            continue
        kind = key[0].split("/")[1]
        params = ", ".join(row["parameters"])
        label = " (tested in chat)" if row["source"] == "temporary" else ""
        description = " ".join(row["description"].split())
        if "variants" in row:
            if row["variants"]:
                description = variants.summary(row["variants"]) + " " + description
            # fit() only keeps whole records. Always leave a route to the full signatures.
            line = f"tools: {row['name']} via run_tool. Inputs: {params} {description}"
            if len(line) > min(800, budget):
                line = f"tools: {row['name']} (variants, see list_tools)"
            lines[key] = line
            continue
        lines[key] = f"{kind}: {row['name']}({params}){label} {description}".strip()
    return Catalog.listing(lines, {key: index[key] for key in lines}, query, budget)


def invoke(
    args,
    browser,
    workspace,
    *,
    build,
    temporary,
    scratch_root=None,
    check=None,
    review=None,
    used=None,
):
    name = args["name"]
    path = tool_path(name, existing=True)
    original = None
    disposable = build or name in temporary
    if build:
        available(name)
        if name in temporary:
            raise ValueError("Tool already exists. Use run_tool to run it.")
        spec = args["definition"]
    elif disposable:
        spec = temporary[name]
    else:
        if not path.is_file():
            raise ValueError("Unknown saved tool")
        original = path.read_text()
        spec = json.loads(original)
    inputs = args.get("inputs", {})
    if review:
        review("build_tool" if build else "use_tool", {**args, "definition": spec})
    standalone = isinstance(spec, dict) and set(spec) == {"executable"}
    if standalone:
        if not isinstance(inputs, dict) or set(inputs) - {"argv"}:
            raise ValueError("Use argv for arguments")
        argv = inputs.get("argv", args.get("argv", []))
    else:
        names = parameters(spec)
        if not isinstance(inputs, dict) or set(inputs) != set(names):
            raise ValueError(f"Expected inputs: {', '.join(names)}")
        for field, value in inputs.items():
            if type(value) not in (int, float, str) or len(str(value)) > 2000:
                raise ValueError(
                    f"Inputs must be short strings or numbers. Check {field} "
                    f"({type(value).__name__})."
                )
        argv = [str(inputs[n]) for n in names]
    if "executable" in spec:
        result = executable.execute(executable_code(spec), argv, check)
        if result["returncode"]:
            return result
    elif "endpoint" in spec:
        label = args.get("label", "")
        if "label" in args:
            if not isinstance(label, str) or not 0 < len(label.strip()) <= 160:
                raise ValueError("Use a short result label.")
        if original is not None:
            if tool_path(name, existing=True) != path or path.read_text() != original:
                raise ValueError("Saved tool changed. Check list_tools before retrying.")
        if check:
            check()
        result = fetch_json(spec["endpoint"], inputs, browser)
        if original is not None and used:
            used(name, original)
        if label:
            result["label"] = label.strip()
    else:
        script = spec["script"]
        if not isinstance(script, str) or not 0 < len(script) <= 16000:
            raise ValueError("Expected a shell script of up to 16000 characters")
        command = ["bash", "-c", script, path.stem, *argv]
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
        browser.guard_site(origin(str(url)))
        request = fetch_resource(
            "GET", str(url.copy_merge_params(inputs)), {"accept-encoding": "identity"}, None
        )
        status, _, body = browser.transport.submit(asyncio.run, request).result()
        browser.guard_site(origin(str(url)))
    except (httpx.InvalidURL, httpx.HTTPError, TimeoutError) as exc:
        raise ValueError("Could not reach the connector endpoint") from exc
    if not 200 <= status < 300:
        raise ValueError(f"Connector returned HTTP {status}")
    if len(body) > 32_000:
        raise ValueError("Connector response too large. Request fewer records or fields.")
    return {"source": str(url), "data": json.loads(body)}
