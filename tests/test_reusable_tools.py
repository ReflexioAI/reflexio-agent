import json
import shlex
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest

from reflexio_agent.core import engine
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import reusable
from reflexio_agent.tools.browser import Browser


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    browser = Browser([])
    try:
        yield engine.Environment(Session(str(uuid4())), Mock(), Mock(), browser, Mock())
    finally:
        browser.close()


@pytest.mark.integration
def test_build_and_reuse_connector(env, monkeypatch):
    calls = []

    async def fetch(method, url, headers, content):
        calls.append(httpx.URL(url))
        return 200, {}, b'{"current":{"temperature_2m":19.5}}'

    monkeypatch.setattr(reusable, "fetch_resource", fetch)
    spec = {
        "endpoint": "https://api.open-meteo.com/v1/forecast",
        "parameters": ["latitude", "longitude", "current"],
    }
    inputs = {"latitude": 37.3688, "longitude": -122.0363, "current": "temperature_2m"}
    args = {"name": "current-weather", "inputs": inputs}
    assert (
        env.dispatch("build_tool", {**args, "definition": spec}, "")["data"]["current"][
            "temperature_2m"
        ]
        == 19.5
    )
    assert not reusable.tool_path(args["name"]).exists()
    assert env.dispatch("list_tools", {}, "") == ["current-weather"]
    assert env.dispatch("save_tool", {"name": args["name"]}, "") == {"saved": "current-weather"}
    assert json.loads(reusable.tool_path(args["name"]).read_text()) == spec
    second = engine.Environment(Session(str(uuid4())), Mock(), Mock(), env.browser, Mock())
    assert second.dispatch("list_tools", {}, "") == ["current-weather"]
    second.dispatch("use_tool", {**args, "inputs": {**inputs, "latitude": 42}}, "")
    assert [url.params["latitude"] for url in calls] == ["37.3688", "42"]
    with pytest.raises(ValueError, match="already exists"):
        second.dispatch("build_tool", {**args, "definition": spec}, "")


@pytest.mark.unit
def test_build_shell_validates_success_and_discards_scratch(env, monkeypatch):
    runner = Mock(side_effect=[{"returncode": 1}, *[{"returncode": 0}] * 3])
    monkeypatch.setattr(reusable, "shell", runner)
    args = {
        "name": "word-count",
        "definition": {"script": 'wc -w -- "$1"', "parameters": ["file"]},
        "inputs": {"file": "two words; literal"},
    }
    assert env.dispatch("build_tool", args, "")["returncode"] == 1
    assert not reusable.inventory()
    env.dispatch("build_tool", args, "")
    assert not reusable.inventory()
    assert env.dispatch("list_tools", {}, "") == ["word-count"]
    assert not runner.call_args.args[0].exists()
    env.dispatch("use_tool", {"name": args["name"], "inputs": args["inputs"]}, "")
    assert runner.call_args.args[0].is_relative_to(env.session.path / "scratch")
    assert not runner.call_args.args[0].exists()
    env.dispatch("save_tool", {"name": args["name"]}, "")
    env.dispatch("use_tool", {"name": args["name"], "inputs": args["inputs"]}, "")
    assert runner.call_args.args[0] == env.workspace
    assert shlex.split(runner.call_args.args[1])[-1] == "two words; literal"


@pytest.mark.unit
def test_legacy_tools_stay_visible_and_new_saves_use_the_agent_home(tmp_path, monkeypatch):
    monkeypatch.delenv("REFLEXIO_HOME", raising=False)
    monkeypatch.setattr(reusable.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(reusable, "home", lambda: tmp_path / ".reflexio-agent")
    legacy = tmp_path / ".reflexio" / "tools" / "previous.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text('{"script":"pwd","parameters":[]}')
    assert reusable.inventory() == ["previous"]
    assert reusable.tool_path("previous", existing=True) == legacy
    reusable.save("new", {"new": {"script": "pwd", "parameters": []}})
    assert (tmp_path / ".reflexio-agent" / "tools" / "new.json").is_file()
    assert reusable.inventory() == ["new", "previous"]


@pytest.mark.unit
def test_connector_checks_access_on_reuse_and_does_not_save_errors(env, monkeypatch):
    async def unavailable(*args):
        return 503, {}, b""

    monkeypatch.setattr(reusable, "fetch_resource", unavailable)
    args = {
        "name": "metrics",
        "definition": {"endpoint": "https://example.org/stats", "parameters": []},
    }
    env.browser.origins.add("https://example.org")
    with pytest.raises(ValueError, match="HTTP 503"):
        env.dispatch("build_tool", args, "")
    assert not reusable.inventory()
    path = reusable.tool_path("metrics")
    path.parent.mkdir()
    path.write_text(json.dumps(args["definition"]))
    env.browser.origins.clear()
    with pytest.raises(ValueError, match="configured HTTPS"):
        env.dispatch("use_tool", {"name": "metrics"}, "")
    with pytest.raises(ValueError, match="name"):
        reusable.tool_path("../escape")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("definition", "inputs", "reason"),
    [
        ({"script": "ls", "endpoint": "example", "parameters": []}, {}, "one script or endpoint"),
        ({"script": "ls", "parameters": ["dir", "dir"]}, {}, "parameter names"),
        ({"script": "ls", "parameters": ["dir"]}, {}, "Expected inputs: dir"),
        ({"script": "ls", "parameters": ["dir"]}, {"dir": ["foo"]}, "strings or numbers"),
        ({"script": "", "parameters": []}, {}, "Expected a shell script"),
        ({"endpoint": None, "parameters": []}, {}, "Invalid connector endpoint"),
    ],
)
def test_invalid_builds_never_save(env, definition, inputs, reason):
    with pytest.raises(ValueError, match=reason):
        env.dispatch(
            "build_tool", {"name": "invalid", "definition": definition, "inputs": inputs}, ""
        )
    assert not reusable.inventory()


@pytest.mark.unit
def test_saved_tool_cannot_resolve_outside_directory(env, tmp_path):
    with pytest.raises(ValueError, match="Unknown saved tool"):
        env.dispatch("use_tool", {"name": "missing"}, "")
    path = reusable.tool_path("linked")
    path.parent.mkdir()
    path.symlink_to(tmp_path / "other.json")
    with pytest.raises(ValueError, match="Invalid generated tool path"):
        env.dispatch("use_tool", {"name": "linked"}, "")


@pytest.mark.unit
def test_large_and_unreachable_source(env, monkeypatch):
    endpoint = "https://api.open-meteo.com/v1/forecast"

    async def large(*args):
        return 200, {}, b"x" * 32001

    async def timeout(*args):
        raise httpx.ReadTimeout("provider timed out")

    for fetch, reason in [(large, "too large"), (timeout, "Could not reach")]:
        monkeypatch.setattr(reusable, "fetch_resource", fetch)
        with pytest.raises(ValueError, match=reason):
            reusable.fetch_json(endpoint, {}, env.browser)


@pytest.mark.unit
def test_saved_connector_forecast_card_preserves_missing_precipitation():
    from reflexio_agent.interfaces.weather import SOURCE, connector_card

    daily = {
        "time": ["2026-12-09"],
        "weathercode": [0],
        "temperature_2m_min": [5],
        "temperature_2m_max": [18],
    }
    event = {
        "tool": "use_tool",
        "result": {
            "source": SOURCE,
            "data": {
                "latitude": 37.37,
                "longitude": -122.04,
                "daily": daily,
                "daily_units": {"temperature_2m_min": "°C", "temperature_2m_max": "°C"},
            },
        },
    }
    card = connector_card(event)
    assert card and isinstance(card["days"], list)
    assert card["days"][0]["precipitation"] is None
    assert card["location"] == "37.37°, -122.04°"
    assert "precipitation_probability_max" not in daily
    daily["temperature_2m_min"] = []
    assert connector_card(event) is None


@pytest.mark.unit
def test_connector_only_formats_complete_comparable_daily_temperatures():
    from reflexio_agent.interfaces.weather import SOURCE, connector_card

    data = {
        "latitude": -33.0,
        "longitude": 18.4,
        "daily_units": {"temperature_2m_min": "°F", "temperature_2m_max": "°F"},
        "daily": {
            "time": ["2026-12-09"],
            "weather_code": [0],
            "temperature_2m_min": [-2],
            "temperature_2m_max": [30],
            "precipitation_probability_max": [9],
        },
    }

    def card(payload, source=SOURCE):
        return connector_card({"tool": "build_tool", "result": {"source": source, "data": payload}})

    assert card(data)
    assert not card(data, "https://example.org")
    assert not card({**data, "latitude": None})
    assert not card({**data, "daily_units": {"temperature_2m_min": "K"}})
    assert not card(
        {**data, "daily_units": {"temperature_2m_min": "°F", "temperature_2m_max": "°C"}}
    )
    assert not card({**data, "daily": {"time": []}})
    assert not card({**data, "daily": {**data["daily"], "temperature_2m_min": [50]}})


@pytest.mark.unit
def test_discover_across_sources_without_running(env, monkeypatch):
    env.catalog.entries = {
        ("tools", "count"): "#!/bin/bash\n# Count words\necho private",
        ("memory", "other"): "unrelated",
    }
    reusable.directory().mkdir()
    reusable.tool_path("count").write_text(
        json.dumps({"parameters": ["words"], "script": "echo secret"})
    )
    reusable.tool_path("broken").write_text("{")
    reusable.tool_path("large").write_text(" " * 200001)
    monkeypatch.setattr(reusable, "shell", lambda *_: {"returncode": 0})
    spec = {"parameters": [], "script": "echo test", "description": "Sorted words"}
    env.dispatch("build_tool", {"name": "sort", "definition": spec}, "")
    assert env.dispatch("list_tools", {}, "") == ["broken", "count", "large", "sort"]
    rows = env.dispatch("list_tools", {"query": "WORDS"}, "")
    assert len(env.dispatch("list_tools", {"details": True}, "")) == len(rows) + 2
    assert sorted((r["name"], r["source"], r["call"]) for r in rows) == [
        ("count", "installed", "run_tool"),
        ("count", "saved", "run_tool"),
        ("sort", "temporary", "run_tool"),
    ]
    assert "echo" not in str(rows)
    env.dispatch("save_tool", {"name": "sort"}, "")
    assert env.dispatch("list_tools", {"query": "sorted words"}, "")[0]["source"] == "saved"
    with pytest.raises(ValueError, match="text query"):
        reusable.discover({}, {}, 4)
    with pytest.raises(ValueError, match="description"):
        reusable.parameters(dict(spec, description=123))


@pytest.mark.unit
def test_standalone_tool_contract(tmp_path, monkeypatch, capsys):
    import sys
    from contextlib import nullcontext

    from reflexio_agent import cli
    from reflexio_agent.tools import executable

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = tmp_path / "tools"
    root.mkdir()
    path = root / "upper"
    path.write_text("#!/usr/bin/env python3")
    (root / "linked").symlink_to(path)
    assert not list(executable.names())
    path.chmod(0o700)
    assert list(executable.names()) == ["upper"]
    assert reusable.discover({}, {}, "upper")[0]["parameters"] == ["argv"]
    with pytest.raises(ValueError, match="arguments"):
        executable.run("upper", ["bad\x00"])
    with pytest.raises(ValueError, match="local"):
        executable.run("linked", [])
    monkeypatch.setattr(executable, "sandbox", lambda **kwargs: nullcontext("guest"))
    command = Mock(return_value={"returncode": 0, "output": "HELLO", "exception_info": ""})
    monkeypatch.setattr(executable, "command", command)
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", "tool", "upper", "hello"])
    cli.agent_main()
    assert capsys.readouterr().out == "HELLO"
    command.side_effect = [
        {"returncode": 0},
        {"returncode": 1, "output": "", "exception_info": "oops"},
    ]
    with pytest.raises(SystemExit, match="1"):
        cli.agent_main()
    command.side_effect = None
    command.return_value = {"returncode": 1}
    with pytest.raises(SystemExit, match="2"):
        cli.agent_main()
    monkeypatch.setattr(executable, "SIZE", 1)
    with pytest.raises(ValueError, match="8 MiB"):
        executable.run("upper", [])


@pytest.mark.unit
def test_build_standalone(env, monkeypatch):
    from reflexio_agent.tools import executable

    env.catalog.entries = {}
    code = "#!/usr/bin/env python3\nprint(3)"
    spec = {"name": "three", "definition": {"executable": code}, "argv": []}
    execute = Mock(return_value={"returncode": 1})
    monkeypatch.setattr(executable, "execute", execute)
    env.dispatch("build_tool", spec, "")
    assert not env.temporary_tools
    execute.return_value = {"returncode": 0}
    env.dispatch("build_tool", spec, "")
    assert env.dispatch("list_tools", {"query": "three"}, "")[0]["call"] == "run_tool"
    env.dispatch("run_tool", spec, "")
    env.dispatch("save_tool", spec, "")
    assert executable.executable("three").read_text() == code
    assert not env.temporary_tools
    with pytest.raises(ValueError, match="already"):
        env.dispatch("build_tool", spec, "")
    with pytest.raises(ValueError, match="shebang"):
        env.dispatch("build_tool", dict(spec, name="bad", definition={"executable": "echo hi"}), "")


@pytest.mark.integration
@pytest.mark.docker
def test_session_tool_restart_promotion_and_removal(env):
    from reflexio_agent.core.capabilities import Capabilities
    from reflexio_agent.core.sessions import change_session

    def restart(identity):
        agent = engine.Environment(
            Session(identity),
            Mock(),
            Mock(),
            env.browser,
            Mock(),
            capabilities=Capabilities(manage_tools=True),
        )
        agent.catalog.entries = {}
        return agent

    definition = {
        "parameters": ["left", "right"],
        "description": "Join two fields",
        "executable": "#!/usr/bin/env python3\nimport sys\nprint(':'.join(sys.argv[1:]))",
    }
    args = {"name": "join-fields", "inputs": {"right": "private sample", "left": "1"}}
    assert (
        env.dispatch("build_tool", {**args, "definition": definition}, "")["output"]
        == "1:private sample\n"
    )
    path = env.session.path / "tools/join-fields.json"
    assert json.loads(path.read_bytes()) == definition and path.stat().st_mode & 0o077 == 0
    other = restart(str(uuid4()))
    with pytest.raises(ValueError, match="Unknown tool"):
        other.dispatch("run_tool", args, "")
    chat = restart(env.session.id)
    args["inputs"]["left"] = "new"
    assert chat.dispatch("run_tool", args, "")["output"] == "new:private sample\n"
    chat.dispatch("save_tool", {"name": "join-fields"}, "")
    assert not path.exists() and not restart(env.session.id).temporary_tools
    assert other.dispatch("run_tool", args, "")["output"] == "new:private sample\n"
    remove = {"name": "join-fields", "scope": "saved"}
    with pytest.raises(ValueError, match="host access"):
        env.dispatch("remove_tool", remove, "")
    result = other.dispatch("remove_tool", remove, "")
    assert json.loads((reusable.home() / result["recovery"]).read_bytes()) == definition
    assert not reusable.inventory()
    chat.dispatch("build_tool", {**args, "definition": definition}, "")
    chat.dispatch("remove_tool", {**remove, "scope": "session"}, "")
    assert not restart(env.session.id).temporary_tools
    chat.dispatch("build_tool", {**args, "definition": definition}, "")
    change_session(env.session.id, "delete")
    assert not path.exists()


@pytest.mark.unit
def test_tool_boundaries(env, monkeypatch):
    env.catalog.entries = {}
    for name in ["bash", "python"]:
        with pytest.raises(ValueError, match="already"):
            env.dispatch("build_tool", {"name": name}, "")
        with pytest.raises(ValueError, match="protected"):
            reusable.remove(name, "saved", {})
        with pytest.raises(ValueError, match="Expected input"):
            env.dispatch("run_tool", {"name": name, "inputs": {}}, "")
    with pytest.raises(ValueError, match="named inputs"):
        env.dispatch("run_tool", {"name": "test", "inputs": []}, "")
    for scope in ["session", "invalid"]:
        with pytest.raises(ValueError):
            reusable.remove("missing", scope, {})
    folder = env.session.path / "tools"
    folder.mkdir()
    (folder / "bad.json").write_text("{")
    (folder / "test.json").symlink_to(folder / "bad.json")
    assert not reusable.SessionTools(env.session.path)
    (folder / "bad.json").unlink()
    (folder / "test.json").unlink()
    folder.rmdir()
    folder.symlink_to(env.session.path)
    with pytest.raises(ValueError, match="Invalid session"):
        reusable.SessionTools(env.session.path)
    env.parallel = True
    with pytest.raises(ValueError, match="parallel"):
        env.dispatch("run_tool", {"name": "python", "inputs": {"code": "result=1"}}, "")
    runner = Mock(return_value={"returncode": 0})
    monkeypatch.setattr(engine, "shell", runner)
    env.dispatch("run_tool", {"name": "bash", "inputs": {"script": "pwd"}}, "")
    runner.assert_called_once_with(env.workspace, "pwd")


@pytest.mark.unit
def test_flat_tool_session_and_saved(env, monkeypatch):
    env.catalog.entries = {}
    runner = Mock(return_value={"returncode": 0})
    monkeypatch.setattr(reusable.executable, "execute", runner)
    args = {"name": "plain", "inputs": {"argv": ["hello"]}}
    spec = {"executable": "#!/bin/sh\necho $1"}
    env.dispatch("build_tool", {**args, "definition": spec}, "")
    env.temporary_tools = reusable.SessionTools(env.session.path)
    env.dispatch("run_tool", args, "")
    env.dispatch("save_tool", args, "")
    env.dispatch("run_tool", args, "")
    assert [c.args[:2] for c in runner.call_args_list] == [
        (spec["executable"].encode(), ["hello"])
    ] * 3
    assert reusable.remove("plain", "saved", {})["removed"] == "plain"
