"""The same approved document survives a handoff, or control stops."""

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock

import pytest
from playwright.sync_api import TimeoutError as FrameTimeout

from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.interfaces.browser_requests import BrowserRequests
from reflexio_agent.interfaces.devices import DevicePresence
from reflexio_agent.interfaces.manual_tab import ManualTab
from reflexio_agent.tools import paired_chrome as pc
from reflexio_agent.tools.browser import Browser, ManagedPage, UncertainAction


@pytest.mark.unit
def test_phone_request_and_grant_are_device_and_turn_scoped():
    phones = DevicePresence()
    owner = phones.pair("https")
    device = phones.observe("d" * 32, "iPhone", False, scheme="https", bearer=owner)
    code, key = device["code"], device["connection"]
    with pytest.raises(ValueError):
        phones.set_computer(code, True, browser=True)
    phones.approve(code, True)
    phones.set_computer(code, True, browser=True)
    assert not phones.computer_grant("https", key, owner)
    grant = phones.computer_grant("https", key, owner, browser=True)
    assert grant and phones.snapshot(None)[0]["browser"]
    assert phones.observe("d" * 32, "iPhone", False, scheme="https", bearer=owner, connection=key)[
        "browser"
    ]
    requests = BrowserRequests()
    site = "https://example.org"
    requests.offer("chat", owner, site)
    offer = requests.available("chat", owner)
    assert offer and not requests.available("chat", "another")
    assert not requests.take("chat", "another", offer["token"])
    assert not requests.take("chat", owner, "stale")
    assert requests.take("chat", owner, offer["token"])
    assert requests.offer("chat", owner, "")
    assert not requests.take("chat", owner, offer["token"])
    requests.offer("chat", owner, site, key)
    signed_in = requests.available("chat", owner, key)
    assert signed_in and not requests.available("chat", owner, "another")
    assert not requests.take("chat", owner, signed_in["token"])
    assert requests.take("chat", owner, signed_in["token"], key)
    assert requests.offer("chat", owner, "", key)
    control = ManualTab(owner, site, Mock(url=site))
    control.connection = key
    ready = threading.Event()
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(
            requests.request, "chat", {"action": "verify", "site": site}, ready.set, control=control
        )
        assert ready.wait(2)
        pending = requests.current("chat")
        assert pending
        token = pending["token"]
        assert not requests.control("chat", token, owner, "another")
        assert requests.control("chat", token, owner, key) is control
        requests.answer("chat", token, True)
        waiting.result(2)
    assert not requests.control("chat", token, owner, key)
    phones.set_computer(code, False, browser=True)
    assert not phones.computer_grant("https", key, owner, browser=True)
    phones.set_computer(code, True, browser=True)
    assert phones.computer_grant("https", key, owner, browser=True) is not grant
    phones.approve(code, False)
    assert not phones.computer_grant("https", key, owner, browser=True)


@pytest.mark.unit
def test_stall_and_timeout_require_observation_without_claiming_a_challenge():
    b = Browser([], remote=True, prompt=Mock())
    click = {"op": "click", "ref": "e2"}
    b.paired = Mock(
        side_effect=[UncertainAction(), ("pending", None), ("same", None), ("same", None)]
    )
    with pytest.raises(UncertainAction):
        b.act(click)
    with pytest.raises(ValueError, match="outcome unknown"):
        b.act(click)
    assert b.paired.call_count == 1
    with pytest.raises(ValueError, match="Inspect it first"):
        b.act({"op": "verify"})
    b.act({"op": "inspect"})
    b.act(click)
    message, _ = b.act(click)
    assert "does not confirm" in message and "op=verify" in message
    with pytest.raises(ValueError, match="Inspect"):
        b.act(click)
    b.close()


@pytest.mark.unit
def test_capture_error_cannot_replay_a_gesture_or_cross_a_reload():
    site = "https://example.org"
    page = Mock(url=site, viewport_size={"width": 200, "height": 100})
    page.screenshot.side_effect = [FrameTimeout("slow"), b"new"]
    tab = ManualTab("owner", site, ManagedPage(page, site))
    first = Future()
    tab.commands.put(("frame", 0, 0, first))
    tab.pump()
    assert first.result() is None
    invalid = Future()
    tab.commands.put(("down", 0, 0, invalid))
    with pytest.raises(ValueError, match="current browser view"):
        tab.pump()
    page.mouse.down.assert_not_called()
    next_frame = Future()
    tab.commands.put(("frame", 0, 0, next_frame))
    tab.pump()
    assert next_frame.result() == b"new"
    tab.execute("down", 0.5, 0.5)
    with pytest.raises(ValueError, match="already held"):
        tab.execute("down", 0.5, 0.5)
    tab.last_seen = -30
    with pytest.raises(ValueError, match="disconnected"):
        tab.pump()
    assert tab.execute("up", 0.5, 0.5) == {}
    page.mouse.up.assert_called_once()
    target = tab.target
    assert isinstance(target, ManagedPage)
    target.navigated(Mock())
    target.check()
    target.navigated(page.main_frame)
    with pytest.raises(ValueError, match="page changed"):
        target.check()
    target.close()


@pytest.mark.unit
def test_personal_browser_selection_and_revoke(tmp_path, monkeypatch):
    chrome = pc.Chrome(tmp_path)
    chrome.enabled.touch()
    assert chrome.selection()[:2] == ("chromium", True)
    with pytest.raises(ValueError):
        chrome.select("custom-path")
    with pytest.raises(ValueError):
        Browser([], engine="custom-path")
    chrome.select("firefox")
    assert pc.Chrome(tmp_path).selection()[:2] == ("firefox", False)
    b = Browser([], engine="firefox", state_file=tmp_path / "browser-state.json")
    assert b.state_file == tmp_path / "browser-firefox-state.json"
    b.close()
    chrome.select("personal-webkit")
    assert chrome.selection()[:2] == ("webkit", True)
    cap = Capabilities(
        remote_browser=True,
        control_signed_in=True,
        browser_prompt=Mock(),
        paired_chrome=chrome,
        browser_engine="webkit",
    )
    prompt = build_system_prompt([], cap)
    assert "op=verify" in prompt and "dedicated WebKit" in prompt
    site = "https://example.org"
    chrome.rules.set("sites", site, "allow")
    tab = Mock(voice_draft=(None,))
    monkeypatch.setattr(pc, "Bridge", Mock(return_value=tab))
    tab.document.side_effect = [{"url": site, "document": "one"}, {"tree": "visible"}]
    offers = []
    chrome.act("chat", {"op": "open", "url": site}, offer=offers.append)
    target = offers.pop()
    target.idle()
    revoked = Mock(side_effect=ValueError("Device disconnected"))
    with pytest.raises(ValueError, match="Device disconnected"):
        target.command("down", 0.5, 0.5, revoked)
    assert tab.document.call_count == 2
    tab.document.side_effect = [{"blocked": True}, OSError(), OSError()]
    with pytest.raises(ValueError, match="embedded"):
        target.command("down", 0.5, 0.5)
    with pytest.raises(ValueError, match="disconnected"):
        target.command("frame", 0, 0)
    chrome.rules.set("sites", site, "block")
    with pytest.raises(ValueError, match="blocked"):
        target.command("frame", 0, 0)
    with pytest.raises(ValueError, match="blocked"):
        target.resume()
    target.release()
    with pytest.raises(ValueError, match="tab closed"):
        target.check()
    chrome.select("chromium")
    with pytest.raises(ValueError, match="pairing changed"):
        target.check()
    tab.close.assert_called_once()


@pytest.mark.integration
def test_connected_handoff_runs_fixed_bridge_on_one_document(tmp_path, monkeypatch):
    class Sample(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"""<body style="margin:0">
              <button style="width:100%;height:80vh" onclick="this.innerText='Done'">Sample</button>
              <iframe style="position:fixed;bottom:0;left:0;width:100%;height:10vh"></iframe>
              <a href="https://example.org/audio.wav">Song</a></body>""")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Sample)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(pc, "display_available", lambda: False)
    chrome = pc.Chrome(tmp_path)
    chrome.enabled.touch()
    chrome.rules.set("sites", site, "allow")

    # CI has bundled Chromium. Exercise the actual bridge with a disposable task tab.
    def prompt(action, origin, pump, *, page=None):
        assert origin == site
        if action == "handoff":
            return
        assert action == "verify"
        tab = ManualTab("phone", site, page)
        image = tab.execute("frame", 0, 0)
        assert isinstance(image, bytes) and image.startswith(b"\xff\xd8")
        tab.execute("scroll-up", 0, 0)
        tab.execute("down", 0.5, 0.3)
        tab.execute("up", 0.5, 0.3)
        with pytest.raises(ValueError, match="embedded"):
            tab.execute("down", 0.5, 0.95)
        tab.release()

    b = Browser([], remote=True, prompt=prompt)
    b.paired = lambda args, **kw: chrome.act("chat", args, **kw)
    try:
        chrome.tabs["chat"] = tab = pc.Bridge("", engine="chromium", background=False)
        assert "Sample" in b.act({"op": "open", "url": site})[0]
        found, _ = b.act({"op": "inspect", "media": "audio"})
        assert found["media"][0]["url"] == "https://example.org/audio.wav"
        observation, image = b.act({"op": "verify"})
        assert "Done" in observation and image is None
        b.visible = True
        assert "Done" in b.act({"op": "handoff"})[0]
        tab.document("open", target=site)
        with pytest.raises(ValueError, match="page changed"):
            b.act({"op": "verify"})
        with pytest.raises(ValueError, match="outcome unknown"):
            b.act({"op": "click", "ref": "e1"})
    finally:
        b.close()
        chrome.close()
        server.shutdown()
        server.server_close()


@pytest.mark.unit
def test_connected_browser_needs_its_own_grant_and_a_current_document(tmp_path):
    from unittest.mock import patch

    from reflexio_agent.tools.chromium import prepare_engine

    cap = Capabilities(
        remote_browser=True, browser_prompt=Mock(), paired_chrome=pc.Chrome(tmp_path)
    )
    prompt = build_system_prompt([], cap)
    assert "op=verify" not in prompt and "Allow browser control" in prompt
    with (
        patch("playwright.sync_api.sync_playwright") as playwright,
        patch("reflexio_agent.tools.chromium.install_engine") as install,
    ):
        binary = tmp_path / "firefox"
        playwright.return_value.__enter__.return_value.firefox.executable_path = str(binary)
        prepare_engine("firefox")
        binary.touch()
        prepare_engine("firefox")
        install.assert_called_once_with("firefox", str(binary), check=None)
    tab = pc.Bridge.__new__(pc.Bridge)
    tab.engine = "firefox"
    tab.request = Mock(
        return_value={"isError": True, "content": [{"text": "TimeoutError: private"}]}
    )
    with pytest.raises(UncertainAction, match="Inspect"):
        tab.tool("browser_run_code_unsafe")


@pytest.mark.unit
def test_approved_redirect_reinspects_for_media_without_repeating_open(tmp_path):
    chrome = pc.Chrome(tmp_path)
    chrome.enabled.touch()
    tab = Mock(voice_draft=(None,), temporary_for="turn")
    chrome.tabs["chat"] = tab
    state = {"url": "https://publisher.example/paper", "document": "new"}
    clips = [
        {"kind": "audio", "label": f"Audio S{i}", "url": f"https://publisher.example/{i}.wav"}
        for i in (1, 2)
    ]
    tab.document.side_effect = [state, state, {"tree": "Paper", "scan": {"rows": clips}}]
    prompt = Mock()
    start = "https://library.example"
    result, _ = chrome.act(
        "chat",
        {"op": "open", "url": start, "media": "audio", "query": "S2"},
        granted={start},
        prompt=prompt,
    )
    chrome.finish_turn("chat", "turn")
    tab.close.assert_not_called()
    assert result["media"][0]["label"] == "Audio S2"
    prompt.assert_called_once_with(
        "chrome", "https://publisher.example", None, pairing=chrome.pairing
    )
    assert [c.args[0] for c in tab.document.call_args_list] == ["open", "location", "inspect"]
