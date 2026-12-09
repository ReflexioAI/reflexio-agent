import json
import shlex
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from reflexio_agent.core import engine
from reflexio_agent.tools import reusable
from reflexio_agent.tools.browser import Browser


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    browser = Browser([])
    try:
        yield engine.Environment(SimpleNamespace(id="first"), Mock(), Mock(), browser, Mock())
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
    assert json.loads(reusable.tool_path(args["name"]).read_text()) == spec
    second = engine.Environment(SimpleNamespace(id="second"), Mock(), Mock(), env.browser, Mock())
    assert second.dispatch("list_tools", {}, "") == ["current-weather"]
    second.dispatch("use_tool", {**args, "inputs": {**inputs, "latitude": 42}}, "")
    assert [url.params["latitude"] for url in calls] == ["37.3688", "42"]
    with pytest.raises(ValueError, match="already exists"):
        second.dispatch("build_tool", {**args, "definition": spec}, "")


@pytest.mark.unit
def test_build_shell_only_saves_success_and_quotes_inputs(env, monkeypatch):
    runner = Mock(side_effect=[{"returncode": 1}, {"returncode": 0}])
    monkeypatch.setattr(reusable, "shell", runner)
    args = {
        "name": "word-count",
        "definition": {"script": 'wc -w -- "$1"', "parameters": ["file"]},
        "inputs": {"file": "two words; literal"},
    }
    assert env.dispatch("build_tool", args, "")["returncode"] == 1
    assert not reusable.inventory()
    env.dispatch("build_tool", args, "")
    assert reusable.inventory() == ["word-count"]
    assert shlex.split(runner.call_args.args[1])[-1] == "two words; literal"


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
