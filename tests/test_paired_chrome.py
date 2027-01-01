import json
import subprocess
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
        if name == "browser_snapshot":
            text = state + os.environ["PLAYWRIGHT_MCP_EXTENSION_TOKEN"]
            error = False
        else:
            assert name == "browser_run_code_unsafe" and "--background" not in sys.argv
            data = json.loads(args["code"].rsplit(")(page, ", 1)[1][:-1])
            op = data["op"]
            target = data.get("target")
            if target == "aria-ref=e5": break
            error = target == "aria-ref=e4"
            if op == "open": url = target
            if op not in ("location", "inspect"): state = op + ":" + str(data)
            report = {"url": url, "document": "fixture"}
            if op == "inspect":
                report["tree"] = "- button [ref=e1]\n- textbox [ref=e2]\n"
                report["tree"] += "- button [ref=e4]\n- button [ref=e5]\n"
                report["tree"] += state + os.environ["PLAYWRIGHT_MCP_EXTENSION_TOKEN"]
            text = json.dumps({"result": json.dumps(report)})
        result = {"content":[{"type":"text","text":text}], "isError":error}
        if profile == "Profile 2":
            result["content"][0]["text"] = "Playwright Extension not found /private"
            result["isError"] = True
        if profile == "Profile 3":
            result["content"][0]["text"] = (
                'Playwright Extension not found in "' + os.environ["HOME"]
                + '/missing-chrome/Profile 3". Install it.')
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
    # Chrome creates its profile folder on first launch, so a missing one means no Chrome.
    monkeypatch.setenv("HOME", str(tmp_path))
    # The error keeps the type that lets macOS retry the Default profile.
    with pytest.raises(pc.ExtensionNotFound, match="Google Chrome is not set up"):
        chrome.configure("connect", "b" * 36, "Profile 3")
    (tmp_path / "missing-chrome").mkdir()
    with pytest.raises(ValueError, match="could not find"):
        chrome.configure("connect", "b" * 36, "Profile 3")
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
            ({"op": "open", "url": "https://example.com"}, "open"),
            ({"op": "fill", "ref": "e2", "value": "water"}, "water"),
            ({"op": "scroll", "pixels": -240}, "-240"),
            ({"op": "click", "ref": "e1"}, "click"),
        ]:
            page, image = chrome.act("one", args)
            assert expected in page and token not in page and image is None
        assert chrome.act("two", {"op": "inspect"})[0].endswith("about:blank\n")
        with pytest.raises(ValueError, match="approved website"):
            chrome.act("two", {"op": "scroll", "pixels": 100})
        with pytest.raises(ValueError, match="Use open"):
            chrome.act("two", {"op": "eval"})
        assert "click" in chrome.act("one", {"op": "inspect"})[0]
        with pytest.raises(ValueError, match="failed"):
            chrome.act("one", {"op": "click", "ref": "e4"})
        with pytest.raises(ValueError, match="disconnected"):
            chrome.act("one", {"op": "click", "ref": "e5"})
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

        def document(self, op, **args):
            if op == "open":
                self.url = args["target"]
            elif op == "click":
                self.url = "https://account.example"
            if op == "preview":
                return {"image": "YWJj"}
            if op not in {"inspect", "location"}:
                self.actions.append(op)
            result = {"url": self.url, "document": self.url}
            if op == "inspect":
                result["tree"] = (
                    "- generic:\n  - iframe [ref=e2]:\n"
                    '    - button "Private iframe" [ref=f1e1]\n'
                    '  - link "Next" [ref=e3]\n'
                )
            return result

    tab = TaskTab()
    monkeypatch.setattr(pc, "credential", lambda *_: "secret")
    monkeypatch.setattr(pc, "open_bridge", lambda *_, **__: tab)
    chrome = pc.Chrome(tmp_path)
    chrome.enabled.touch()
    decisions = []
    granted = set()

    def allow(action, target, _, *, pairing):
        assert pairing == chrome.pairing
        decisions.append((action, target))

    a = "https://public.example"
    b = "https://account.example"
    with pytest.raises(pc.WebsiteApproval, match="public.example"):
        chrome.act("chat", {"op": "open", "url": a})
    assert not tab.actions
    frames = []
    page, image = chrome.act(
        "chat",
        {"op": "open", "url": a},
        granted=granted,
        prompt=allow,
        show_frame=lambda *args: frames.append(args),
    )
    assert frames == [("Chrome", "open", b"abc")] and image is None
    assert "Private iframe" not in page and "Private popup" not in page and 'link "Next"' in page
    assert decisions == [("chrome", a)]
    with pytest.raises(pc.WebsiteApproval, match="public.example"):
        chrome.act("chat", {"op": "inspect"})
    with pytest.raises(ValueError, match="main Chrome page"):
        chrome.act("chat", {"op": "click", "ref": "f1e1"}, granted=granted, prompt=allow)
    with pytest.raises(ValueError, match="main-page selector"):
        chrome.act(
            "chat",
            {"op": "click", "selector": "iframe >> internal:control=enter-frame"},
            granted=granted,
            prompt=allow,
        )
    click = {"op": "click", "ref": "e3"}
    with pytest.raises(ValueError, match="Page changed"):
        chrome.act(
            "chat", click, granted=granted, review=lambda _: setattr(tab, "url", a + "/other")
        )
    assert tab.actions == ["open"]
    tab.url = a
    reviewed = []
    chrome.act("chat", click, granted=granted, prompt=allow, review=reviewed.append)
    assert reviewed == [{"site": a, "control": '- link "Next" [ref=e3]'}]
    assert decisions == [("chrome", a), ("chrome", b)]
    assert tab.actions == ["open", "click"]
    chrome.rules.set("sites", b, "block")
    with pytest.raises(ValueError, match="blocked"):
        chrome.act("chat", {"op": "fill", "ref": "e1", "value": "private"}, granted=granted)
    assert tab.actions == ["open", "click"]


@pytest.mark.unit
def test_website_settings_normalize_origins_and_block_pending_approval(tmp_path):
    chrome = pc.Chrome(tmp_path)
    assert chrome.rules.set("sites", "HTTPS://EXAMPLE.com:443/path", "block") == {
        "https://example.com": "block"
    }
    with pytest.raises(ValueError, match="blocked permission"):
        chrome.rules.set("sites", "https://example.com", "allow", from_prompt=True)
    assert chrome.rules.set("sites", "https://example.com", "default") == {}
    assert chrome.rules.set("sites", "http://[0:0:0:0:0:0:0:1]", "block") == {
        "http://[::1]": "block"
    }
    with pytest.raises(ValueError, match="ASCII domain"):
        chrome.rules.set("sites", "http://127.1", "allow")
    with pytest.raises(ValueError, match="without credentials"):
        chrome.rules.set("sites", "https://user:pass@example.com", "allow")
    with pytest.raises(ValueError, match="HTTP or HTTPS"):
        chrome.rules.set("sites", "https://exa\\mple.com", "allow")


@pytest.mark.unit
def test_chrome_defaults_preserve_legacy_rules_and_scope_conversation_grants(tmp_path):
    (tmp_path / "permissions.json").write_text(
        json.dumps({"sites": {"https://saved.example": "allow"}, "apps": {"Notes": "block"}})
    )
    chrome = pc.Chrome(tmp_path)
    site = "https://new.example"
    with pytest.raises(pc.WebsiteApproval):
        chrome.authorize("first", site, set())
    pairing = chrome.pairing
    chrome.approve_website("first", site, pairing, "conversation")
    chrome.authorize("first", site, set())
    with pytest.raises(pc.WebsiteApproval):
        chrome.authorize("second", site, set())
    chrome.rules.set_browser_default("block")
    with pytest.raises(ValueError, match="blocked"):
        chrome.authorize("first", site, {site})
    with pytest.raises(ValueError, match="website blocked"):
        chrome.approve_website("first", site, pairing, "conversation")
    chrome.authorize("second", "https://saved.example", set())
    assert chrome.rules.read()["apps"] == {"Notes": "block"}
    chrome.rules.set_browser_default("allow")
    chrome.authorize("second", site, set())
    chrome.rules.set("sites", site, "ask")
    with pytest.raises(pc.WebsiteApproval):
        chrome.authorize("second", site, set())
    chrome.close()
    with pytest.raises(pc.WebsiteApproval):
        chrome.authorize("first", site, set())
    for scope in ("turn", "conversation", "always"):
        with pytest.raises(ValueError, match="pairing changed"):
            chrome.approve_website("first", site, pairing, scope)
    chrome.enabled.touch()
    with pytest.raises(ValueError, match="pairing changed"):
        chrome.act("first", {"op": "open", "url": site}, granted={site}, pairing=pairing)


@pytest.mark.unit
def test_chrome_metadata_and_targets_fail_closed(monkeypatch):
    bridge = pc.Bridge.__new__(pc.Bridge)
    report = json.dumps({"result": json.dumps({"moved": True})})
    monkeypatch.setattr(bridge, "tool", lambda *_args, **_kwargs: report)
    with pytest.raises(ValueError, match="page changed"):
        bridge.document("fill", url="https://one.example", document="old")
    with pytest.raises(ValueError, match="main Chrome page"):
        pc.main_page_target("f1e1", '- link "Title [ref=f1e1]" [ref=e3]')
    assert pc.main_page_target("css=a.next", "") == "css=a.next"


@pytest.mark.unit
def test_document_adapter_rejects_navigation_during_snapshot_or_target_lookup():
    script = f"""
    const run = {pc.DOCUMENT_OPERATION};
    async function exercise(op) {{
      const mainFrame = {{}};
      let listener, filled = false, url = "https://one.example/";
      const navigate = () => {{ url = "https://two.example/"; listener(mainFrame); }};
      const page = {{
        url: () => url,
        mainFrame: () => mainFrame,
        on: (_, callback) => {{ listener = callback; }},
        ariaSnapshot: async () => {{ navigate(); return "private page content"; }},
        locator: () => ({{
          elementHandle: async () => {{
            navigate();
            return {{ fill: async () => {{ filled = true; }}, dispose: async () => {{}} }};
          }},
        }}),
      }};
      const state = await run(page, {{op: "location"}});
      const report = await run(page, {{...state, op, target: "input", value: "private value"}});
      return {{ report, filled }};
    }}
    Promise.all([exercise("inspect"), exercise("fill")]).then(result =>
      console.log(JSON.stringify(result))
    );
    """
    node, _ = pc.compute_driver_executable()
    results = json.loads(subprocess.check_output([node, "-e", script], timeout=5))
    for case in results:
        assert case["report"]["moved"] is True
        assert case["report"]["url"] == "https://two.example/"
        assert "tree" not in case["report"]
        assert not case["filled"]


@pytest.mark.unit
def test_preview_only_returns_stable_top_level_images():
    script = f"""
    const run = {pc.DOCUMENT_OPERATION};
    let frames = [{{}}], events = {{}}, during = () => {{}};
    const page = {{
        url: () => "https://one.example/",
        mainFrame: () => frames[0], frames: () => frames,
        on: (name, callback) => events[name] = callback,
        off: name => delete events[name],
        locator: selector => selector,
        screenshot: async options => {{
            if (!options.mask[0].includes("password")) throw Error();
            during();
            return Buffer.from("abc");
        }}
    }};
    (async () => {{
        const state = await run(page, {{op: "location"}});
        const preview = () => run(page, {{...state, op:"preview"}});
        const results = [await preview()];
        frames.push({{}});
        results.push(await preview());
        frames.pop();
        during = () => events.frameattached();
        results.push(await preview());
        during = () => events.framenavigated(frames[0]);
        results.push(await preview());
        console.log(JSON.stringify(results));
    }})();
    """
    node, _ = pc.compute_driver_executable()
    assert json.loads(subprocess.check_output([node, "-e", script], timeout=5)) == [
        {"image": "YWJj"},
        {},
        {},
        {},
    ]


@pytest.mark.integration
@pytest.mark.parametrize("mode", ["done", "stop", "keep", "disconnected"])
def test_chrome_turn_releases_only_its_own_tab(tmp_path, monkeypatch, mode):
    from unittest.mock import Mock
    from uuid import uuid4

    from reflexio_agent.core import engine
    from reflexio_agent.core.capabilities import Capabilities
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    chrome = pc.Chrome(tmp_path)
    chrome.enabled.touch()
    site = "https://example.org"
    chrome.rules.set("sites", site, "allow")
    tab = Mock(voice_draft=(None,), attached=True)
    tab.document.side_effect = [
        {"url": site, "document": "one"},
        {"tree": "Sample"},
        OSError() if mode == "disconnected" else {},
    ]
    monkeypatch.setattr(pc, "credential", lambda *_: "fixture")
    monkeypatch.setattr(pc, "open_bridge", lambda *a, **kw: tab)

    def browse(env, *_):
        args = {"op": "open", "url": site, "keep": mode == "keep"}
        assert "Sample" in env.browser.act(args)[0]
        chrome.finish_turn(session.id, "older-turn")
        tab.close.assert_not_called()
        if mode == "stop":
            raise InterruptedError("stopped")
        return "done"

    monkeypatch.setattr(engine, "invoke", browse)
    engine.run(session, "look up", demo=True, capabilities=Capabilities(paired_chrome=chrome))
    if mode == "keep":
        tab.close.assert_not_called()
        assert chrome.tabs[session.id] is tab
        chrome.close()
        return
    tab.document.assert_called_with("finish")
    tab.close.assert_called_once()
    assert not chrome.tabs


@pytest.mark.integration
def test_temporary_page_cleanup_checks_document_and_user_activity(monkeypatch):
    from contextlib import closing

    monkeypatch.setattr(pc, "display_available", lambda: False)
    with closing(pc.Bridge("", engine="chromium", background=False)) as tab:
        tab.temporary_for = "turn"
        url = "data:text/html,<title>Research</title><input>"
        state = tab.document("open", target=url)
        # The editor can be usable before the first agent inspection.
        tab.tool("browser_run_code_unsafe", code="async page => page.fill('input', 'draft')")
        tab.document("inspect", **state)
        tab.document("finish")
        assert "Research" in tab.tool("browser_tabs", action="list")
        tab.tool("browser_run_code_unsafe", code="async page => page.reload()")
        tab.document("finish")
        assert "Research" in tab.tool("browser_tabs", action="list")
    with closing(pc.Bridge("", engine="chromium", background=False)) as tab:
        tab.temporary_for = "turn"
        state = tab.document(
            "open",
            target=url + """<button onclick="history.pushState(null,null,'%23next')">Go</button>""",
        )
        tab.document("inspect", **state)
        state = tab.document("click", **state, target="button")
        assert state["url"].endswith("#next")
        tab.document("open", target=state["url"].removesuffix("#next") + "#again")
        tab.document("finish")
        assert "Research" not in tab.tool("browser_tabs", action="list")


@pytest.mark.integration
def test_chrome_keeps_edits_inside_a_dynamic_frame(monkeypatch):
    from contextlib import closing

    monkeypatch.setattr(pc, "display_available", lambda: False)
    with closing(pc.Bridge("", engine="chromium", background=False)) as tab:
        tab.temporary_for = "turn"
        state = tab.document("open", target="data:text/html,<title>Editor</title><input>")
        tab.document("inspect", **state)
        tab.tool(
            "browser_run_code_unsafe",
            code="""async page => {
                await page.evaluate(() => {
                    const frame = document.createElement("iframe");
                    frame.sandbox = "allow-scripts";
                    frame.srcdoc = "<input>";
                    document.body.append(frame);
                });
                await page.frameLocator("iframe").locator("input").fill("draft");
                await page.locator("input").focus();
            }""",
        )
        tab.document("finish")
        assert "Editor" in tab.tool("browser_tabs", action="list")


@pytest.mark.unit
@pytest.mark.parametrize("interrupted", [False, True])
def test_only_popups_from_the_click_are_retired(interrupted):
    script = f"""
    const run = {pc.DOCUMENT_OPERATION};
    const context = {{addInitScript: async () => {{}}}};
    const tab = url => Object.assign(new (require('events').EventEmitter)(), {{
      url: () => url, context: () => context, isClosed() {{ return !!this.closed; }},
      async close() {{ this.closed = true; }},
      async goto(target) {{ url = target; }},
      async evaluate() {{ return true; }},
      async ariaSnapshot() {{ return 'Sample'; }},
      locator: () => ({{elementHandle: async () => ({{
        click: async () => {{}}, dispose: async () => {{}}}})}})
    }});
    (async () => {{
      const page = tab('about:blank'), target = 'https://one.example/';
      const dispatch = input => run(page, {{...input, temporary:true}});
      const state = await dispatch({{op:'open',target}});
      await dispatch({{op:'click', ...state, target:'button'}});
      const child = tab(target), other = tab('https://two.example/'), user = tab(target);
      page.emit('popup', child);
      page.emit('popup', other);
      await dispatch({{op:'inspect', ...state}});
      page.emit('popup', user);
      if ({json.dumps(interrupted)}) page.evaluate = async () => false;
      await run(page, {{op:'finish'}});
      console.log(JSON.stringify([page,child,other,user].map(t => t.isClosed())));
    }})();
    """
    node, _ = pc.compute_driver_executable()
    result = subprocess.check_output([node, "-e", script], timeout=5)
    assert json.loads(result) == [not interrupted, not interrupted, False, False]
