import sys

import pytest

from reflexio_agent.tools import paired_chrome as pc


@pytest.mark.integration
def test_paired_chrome_protocol(tmp_path, monkeypatch):
    # A local stdio peer verifies the real subprocess and restricted tool protocol.
    driver = tmp_path / "driver.py"
    driver.write_text(r"""
import json, os, sys
assert "OPENAI_API_KEY" not in os.environ
state = "fresh"
url = "about:blank"
profile = ""
if "--profile-dir-name" in sys.argv:
    profile = sys.argv[sys.argv.index("--profile-dir-name")+1]
for line in sys.stdin:
    req = json.loads(line)
    if "id" not in req: continue
    result = {}
    if req["method"] == "tools/call":
        name = req["params"]["name"]
        args = req["params"]["arguments"]
        if name == "browser_click" and args["target"] == "lost": break
        if name in ("browser_click", "browser_type"):
            assert "--background" not in sys.argv
        if name == "browser_snapshot":
            text = "### Page\n- Page URL: " + url + "\n" + state
            text += os.environ["PLAYWRIGHT_MCP_EXTENSION_TOKEN"]
            if "--background" in sys.argv:
                text += " (background)"
        elif name == "browser_evaluate":
            text = "### Result\n" + json.dumps(url)
        else:
            if name == "browser_navigate": url = args["url"]
            state = name + ":" + str(args)
            text = ""
        result = {"content":[{"type":"text","text":text}], "isError":args.get("target")=="bad"}
        if profile == "Profile 2":
            result["content"][0]["text"] = "Playwright Extension not found /private"
            result["isError"] = True
    print(json.dumps({"id":req["id"],"result":result}),flush=True)
""")
    monkeypatch.setattr(pc, "compute_driver_executable", lambda: (sys.executable, str(driver)))
    monkeypatch.setenv("OPENAI_API_KEY", "should-stay-on-host")
    token = "a" * 36
    keys = {}

    def keychain(action, name, value=""):
        if action == "set":
            keys[name] = value
        elif action == "delete":
            keys.pop(name)
        return keys.get(name, "")

    monkeypatch.setattr(pc, "credential", keychain)
    chrome = pc.Chrome(tmp_path)
    chrome.rules.set("sites", "https://example.com", "allow")
    with pytest.raises(ValueError, match="disconnected"):
        chrome.act("one", {"op": "inspect"})
    for value in ["bad", None]:
        with pytest.raises(ValueError):
            chrome.configure("connect", value)
    with pytest.raises(ValueError):
        chrome.configure("other")
    with pytest.raises(ValueError, match="Connect Chrome first"):
        chrome.configure("test")
    with pytest.raises(ValueError, match="folder name"):
        chrome.configure("connect", token, "../")
    assert chrome.configure("connect", "PLAYWRIGHT_MCP_EXTENSION_TOKEN=" + token)
    assert chrome.configure("test", profile="Profile 1")
    with pytest.raises(ValueError, match="could not find"):
        chrome.configure("connect", "b" * 36, "Profile 2")
    assert chrome.enabled.read_text() == "Profile 1"
    assert keys["playwright-extension"] == token
    assert chrome.token_hint() == "aaaa"
    assert chrome.configure("connect", "", "Default")
    assert chrome.enabled.read_text() == "Default"
    assert keys["playwright-extension"] == token
    assert chrome.configure("connect", "", "Profile 1")
    assert chrome.configure("test")
    assert chrome.configure("status")
    try:
        with pytest.raises(ValueError, match="fresh"):
            chrome.act("one", {"op": "click", "ref": "e1"})
        with pytest.raises(ValueError, match="HTTP"):
            chrome.act("one", {"op": "open", "url": "file:///tmp/test"})
        for args, expected in [
            ({"op": "open", "url": "https://example.com"}, "browser_navigate"),
            ({"op": "fill", "ref": "e2", "value": "water"}, "water"),
            ({"op": "scroll", "pixels": -240}, "-240"),
            ({"op": "click", "ref": "e1"}, "browser_click"),
        ]:
            page, image = chrome.act("one", args)
            assert expected in page and token not in page and image is None
        assert chrome.act("two", {"op": "inspect"})[0].endswith("fresh[redacted]")
        assert "browser_click" in chrome.act("one", {"op": "inspect"})[0]
        with pytest.raises(ValueError, match="failed"):
            chrome.act("one", {"op": "click", "ref": "bad"})
        with pytest.raises(ValueError, match="disconnected"):
            chrome.act("one", {"op": "click", "ref": "lost"})
        assert "one" not in chrome.tabs
        assert not chrome.configure("disconnect")
        assert chrome.token_hint() == ""
        assert not chrome.tabs and not keys
    finally:
        chrome.close()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("driver_error", "message"),
    [
        ("extension did not connect within 30s", "token and Chrome profile match"),
        ("chrome executable not found", "locate Google Chrome"),
        ("net::ERR_NAME_NOT_RESOLVED", "ERR_NAME_NOT_RESOLVED"),
        ("TimeoutError: waiting for element", "Chrome action failed"),
        ("arbitrary error", "Chrome action failed"),
    ],
)
def test_driver_diagnostics_exclude_private_content(monkeypatch, driver_error, message):
    bridge = pc.Bridge.__new__(pc.Bridge)
    result = {"isError": True, "content": [{"text": driver_error + " private-token"}]}
    monkeypatch.setattr(bridge, "request", lambda *_: result)
    with pytest.raises(ValueError, match=message) as error:
        bridge.tool("browser_snapshot")
    assert "private-token" not in str(error.value)


@pytest.mark.unit
def test_timed_out_click_suggests_selecting_task_tab(monkeypatch):
    bridge = pc.Bridge.__new__(pc.Bridge)
    result = {"isError": True, "content": [{"text": "TimeoutError: waiting for element"}]}
    monkeypatch.setattr(bridge, "request", lambda *_: result)
    with pytest.raises(ValueError, match="Keep the Reflexio task tab selected"):
        bridge.tool("browser_click", target="e1")


@pytest.mark.integration
def test_failed_bridge_start_keeps_existing_pairing(tmp_path, monkeypatch):
    driver = tmp_path / "unavailable.py"
    driver.write_text("import sys\nsys.stdin.readline()\n")
    monkeypatch.setattr(pc, "compute_driver_executable", lambda: (sys.executable, str(driver)))
    chrome = pc.Chrome(tmp_path)
    chrome.enabled.write_text("Default")
    with pytest.raises(ValueError, match="bridge did not respond"):
        chrome.configure("connect", "a" * 43, "Profile 1")
    assert chrome.enabled.read_text() == "Default"


@pytest.mark.unit
def test_explicit_mac_profile_launches_installed_chrome(tmp_path, monkeypatch):
    chrome = tmp_path / "Google Chrome"
    monkeypatch.setattr(pc.sys, "platform", "darwin")
    monkeypatch.setattr(pc, "MAC_CHROME", chrome)
    assert pc.profile_options("Default") == ["--profile-dir-name", "Default"]
    chrome.touch()
    assert pc.profile_options("") == []
    assert pc.profile_options("Default") == [
        "--profile-dir-name",
        "Default",
        "--executable-path",
        str(chrome),
    ]


@pytest.mark.unit
@pytest.mark.parametrize("error", [None, pc.ExtensionNotFound("missing"), ValueError("timeout")])
def test_automatic_mac_probe_only_retries_missing_extension(tmp_path, monkeypatch, error):
    from unittest.mock import Mock

    chrome = tmp_path / "Google Chrome"
    chrome.touch()
    monkeypatch.setattr(pc.sys, "platform", "darwin")
    monkeypatch.setattr(pc, "MAC_CHROME", chrome)
    discovered, direct = Mock(), Mock()
    discovered.tool.side_effect = error
    launch = Mock(side_effect=[discovered, direct])
    monkeypatch.setattr(pc, "Bridge", launch)
    if type(error) is ValueError:
        with pytest.raises(ValueError, match="timeout"):
            pc.open_bridge("fixture", "")
        launch.assert_called_once_with("fixture", "", background=True)
        discovered.close.assert_called_once()
    elif error:
        assert pc.open_bridge("fixture", "") is direct
        launch.assert_called_with("fixture", "Default", background=True)
        discovered.close.assert_called_once()
    else:
        assert pc.open_bridge("fixture", "") is discovered
        discovered.close.assert_not_called()
    discovered.tool.assert_called_once_with("browser_snapshot")


@pytest.mark.integration
def test_website_permission_is_scoped_and_never_replays_navigation(tmp_path, monkeypatch):
    class TaskTab:
        url = "about:blank"
        actions = []

        def tool(self, tool, **args):
            if tool == "browser_snapshot":
                return f"### Page\n- Page URL: {self.url}\nPrivate page contents"
            if tool == "browser_evaluate":
                return f'### Result\n"{self.url}"'
            self.actions.append(tool)
            if tool == "browser_navigate":
                self.url = args["url"]
            elif tool == "browser_click":
                self.url = "https://account.example"

    tab = TaskTab()
    monkeypatch.setattr(pc, "credential", lambda *_: "secret")
    monkeypatch.setattr(pc, "open_bridge", lambda *_, **__: tab)
    chrome = pc.Chrome(tmp_path)
    chrome.enabled.touch()
    decisions = []
    granted = set()

    def allow(action, target, _):
        decisions.append((action, target))

    a = "https://public.example"
    b = "https://account.example"
    with pytest.raises(pc.WebsiteApproval, match="public.example"):
        chrome.act("chat", {"op": "open", "url": a})
    assert not tab.actions
    chrome.act("chat", {"op": "open", "url": a}, granted=granted, prompt=allow)
    assert decisions == [("chrome", a)]
    with pytest.raises(pc.WebsiteApproval, match="public.example"):
        chrome.act("chat", {"op": "inspect"})
    chrome.act("chat", {"op": "click", "ref": "e1"}, granted=granted, prompt=allow)
    assert decisions == [("chrome", a), ("chrome", b)]
    assert tab.actions == ["browser_navigate", "browser_click"]
    chrome.rules.set("sites", b, "block")
    with pytest.raises(ValueError, match="blocked"):
        chrome.act("chat", {"op": "fill", "ref": "e1", "value": "private"}, granted=granted)
    assert tab.actions == ["browser_navigate", "browser_click"]


@pytest.mark.unit
def test_website_settings_normalize_origins_and_block_pending_approval(tmp_path):
    chrome = pc.Chrome(tmp_path)
    assert chrome.rules.set("sites", "HTTPS://EXAMPLE.com:443/path", "block") == {
        "https://example.com": "block"
    }
    with pytest.raises(ValueError, match="blocked permission"):
        chrome.rules.set("sites", "https://example.com", "allow", from_prompt=True)
    assert chrome.rules.set("sites", "https://example.com", "ask") == {}
    with pytest.raises(ValueError, match="without credentials"):
        chrome.rules.set("sites", "https://user:pass@example.com", "allow")
