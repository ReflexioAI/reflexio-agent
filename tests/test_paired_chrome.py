import sys

import pytest

from reflexio_agent.tools import paired_chrome as pc


@pytest.mark.integration
def test_paired_chrome_protocol(tmp_path, monkeypatch):
    # A local stdio peer verifies the real subprocess and restricted tool protocol.
    driver = tmp_path / "driver.py"
    driver.write_text("""
import json, os, sys
assert "OPENAI_API_KEY" not in os.environ
state = "fresh"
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
        if name == "browser_snapshot":
            text = state + os.environ["PLAYWRIGHT_MCP_EXTENSION_TOKEN"]
        else:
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
    with pytest.raises(ValueError, match="disconnected"):
        chrome.act("one", {"op": "inspect"})
    for value in ["bad", None]:
        with pytest.raises(ValueError):
            chrome.configure("connect", value)
    with pytest.raises(ValueError):
        chrome.configure("other")
    assert chrome.configure("connect", "PLAYWRIGHT_MCP_EXTENSION_TOKEN=" + token)
    assert chrome.configure("test", profile="Profile 1")
    with pytest.raises(ValueError, match="could not find"):
        chrome.configure("connect", "b" * 36, "Profile 2")
    assert chrome.enabled.read_text() == "Profile 1"
    assert keys["playwright-extension"] == token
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
        assert chrome.act("two", {"op": "inspect"})[0] == "fresh[redacted]"
        assert "browser_click" in chrome.act("one", {"op": "inspect"})[0]
        with pytest.raises(ValueError, match="failed"):
            chrome.act("one", {"op": "click", "ref": "bad"})
        with pytest.raises(ValueError, match="disconnected"):
            chrome.act("one", {"op": "click", "ref": "lost"})
        assert "one" not in chrome.tabs
        assert not chrome.configure("disconnect")
        assert not chrome.tabs and not keys
    finally:
        chrome.close()
