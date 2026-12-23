import re
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from reflexio_agent.interfaces.browser_requests import BrowserRequests
from reflexio_agent.tools.browser import Browser


@pytest.mark.integration
def test_background_browser_keyboard_pointer_and_takeover(monkeypatch):
    from reflexio_agent.interfaces.manual_tab import ManualTab

    async def resource(*args):
        return (
            200,
            {"content-type": "text/html"},
            b"""
        <input aria-label="Topic" onkeydown="if(event.key==='Enter') document.title=this.value">
        <button onclick="this.textContent='Checked'">Check</button><input type=password>""",
        )

    monkeypatch.setattr("reflexio_agent.tools.browser.fetch_resource", resource)
    site = "https://example.org"
    browser = Browser([site], remote=True)
    browser.background = True
    browser.check_site = lambda _: "allow"
    try:
        before, picture = browser.act(dict(op="open", url=site))
        assert picture and not browser.visible
        assert browser.page is not None
        field = re.search(r'textbox "Topic" \[ref=(\w+)\]', before)
        assert field
        browser.act(dict(op="fill", ref=field[1], value="Monday"))
        keyboard = dict(op="press", ref=field[1], key="Enter")
        with pytest.raises(ValueError):
            browser.act(dict(keyboard, key="Control+L"))
        reviews = []
        browser.act(keyboard, review=reviews.append)
        assert reviews == [site] and browser.page.title() == "Monday"
        shot, _ = browser.act(dict(op="inspect"))
        button = re.search(r'button "Check" \[ref=(\w+)\]', shot)
        assert button
        assert "Checked" in browser.act(dict(op="click", ref=button[1]))[0]
        tab = ManualTab("phone", site, browser.target, keyboard=True)
        browser.page.locator("input").first.focus()
        tab.execute("type", " at noon", None)
        assert browser.page.locator("input").first.input_value() == "Monday at noon"
        browser.page.locator("input").last.focus()
        assert tab.execute("type", "no", None) == {"typed": False}
        assert not browser.page.locator("input").last.input_value()
        for control in ("\n", "\x00", "\t", "\u2028", "\u2029", "\ud800"):
            with pytest.raises(ValueError):
                tab.submit({"action": "type", "text": f"a{control}b"})
        with pytest.raises(ValueError):
            ManualTab("phone", site, browser.target).submit({"action": "type", "text": "x"})
        browser.check_site = lambda _: "block"
        with pytest.raises(ValueError, match="blocked"):
            browser.act(dict(op="inspect"))
    finally:
        browser.close()


@pytest.mark.integration
def test_cart_persists_in_conversation(tmp_path, monkeypatch):
    monkeypatch.setattr("reflexio_agent.tools.mac_control.desktop_locked", lambda: True)

    class Store(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"""<button onclick="localStorage.cart='Spring water';
                document.querySelector('output').textContent=localStorage.cart">Add</button>
                <output></output><script>document.querySelector('output').textContent=
                localStorage.cart || 'Empty cart'</script>""")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Store)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    decisions = []
    state = tmp_path / "browser.json"
    try:
        for turn in range(2):
            browser = Browser([], prompt=lambda *args: decisions.append(args), state_file=state)
            browser.visible = True
            try:
                page, _ = browser.act({"op": "open", "url": url})
                assert not browser.visible
                if turn == 0:
                    assert "Empty cart" in page
                    ref = re.search(r'button "Add" \[ref=(\w+)\]', page)
                    assert ref, page
                    page, _ = browser.act({"op": "click", "ref": ref[1]})
                assert "Spring water" in page
                assert not browser.origins
            finally:
                browser.close()
        assert decisions == [("allow", url, None)] * 2
        assert state.stat().st_mode & 0o077 == 0
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.unit
@pytest.mark.parametrize("allow", [False, True])
def test_browser_decision_binds_to_session_and_request(allow):
    requests = BrowserRequests()
    ready = threading.Event()
    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(requests.ask, "chat", "allow", "https://example.com", ready.set, None)
        assert ready.wait(2)
        pending = requests.current("chat")
        assert pending
        token = pending["token"]
        assert not requests.answer("other", token, True)
        assert not requests.answer("chat", "stale", True)
        assert requests.answer("chat", token, allow)
        if allow:
            task.result(timeout=2)
        else:
            with pytest.raises(ValueError, match="declined"):
                task.result(timeout=2)
        assert requests.current("chat") is None
        assert not requests.answer("chat", token, True)


@pytest.mark.unit
def test_browser_access_errors_leave_browser_closed():
    browser = Browser([])
    try:
        for url, error in [
            ("https://user@example.org", "without credentials"),
            ("file:///private", "HTTP or HTTPS"),
            ("https://example.org", "outside configured"),
        ]:
            with pytest.raises(ValueError, match=error):
                browser.act({"op": "open", "url": url})
        with pytest.raises(ValueError, match="browser_origins"):
            browser.act({"op": "inspect"})
        assert browser.page is None
    finally:
        browser.close()


@pytest.mark.unit
def test_handoff_wait_cleans_up_after_cancel_and_timeout(monkeypatch):
    from reflexio_agent.interfaces import browser_requests

    requests = BrowserRequests()

    def cancelled():
        raise InterruptedError("cancelled")

    with pytest.raises(InterruptedError):
        requests.ask("chat", "handoff", "https://example.org", cancelled, None)
    times = iter([0, 301])
    monkeypatch.setattr(browser_requests.time, "monotonic", lambda: next(times))
    with pytest.raises(ValueError, match="expired"):
        requests.ask("chat", "allow", "https://example.org", lambda: None, None)
    assert requests.current("chat") is None


@pytest.mark.unit
def test_browser_handoff_requires_visible_window_and_waits_for_resume():
    from unittest.mock import Mock

    def resume(action, site, pump):
        assert (action, site) == ("handoff", "https://store.example")
        pump()

    browser = Browser(["https://store.example"], prompt=resume)
    browser.page = Mock(url="https://store.example/login")
    browser.page.locator.return_value.aria_snapshot.return_value = "Signed in"
    browser.visible = False
    try:
        with pytest.raises(ValueError, match="graphical display"):
            browser.act({"op": "handoff"})
        browser.visible = True
        page, _ = browser.act({"op": "handoff"})
        assert page == "Signed in"
        browser.page.bring_to_front.assert_called_once()
        browser.page.wait_for_timeout.assert_called_once()
    finally:
        browser.close()


@pytest.mark.unit
def test_browser_launch_retries_only_for_missing_runtime(monkeypatch):
    from unittest.mock import Mock

    from reflexio_agent.tools import browser as module

    chromium = Mock(executable_path="/old/chrome")
    installed = Mock(return_value="/new/chrome")
    monkeypatch.setattr(module, "ensure_chromium", installed)
    monkeypatch.setenv("DISPLAY", ":42")
    chromium.launch.side_effect = [module.PlaywrightError("Executable doesn't exist"), "browser"]
    assert module.launch_browser(chromium, visible=True) == "browser"
    installed.assert_called_once_with("/old/chrome")
    assert chromium.launch.call_args.kwargs["executable_path"] == "/new/chrome"
    assert chromium.launch.call_args.kwargs["env"]["DISPLAY"] == ":42"
    chromium.launch.side_effect = module.PlaywrightError("Permission denied")
    with pytest.raises(module.PlaywrightError, match="Permission denied"):
        module.launch_browser(chromium)
    assert installed.call_count == 1


@pytest.mark.unit
@pytest.mark.parametrize("stage", ["launch", "page"])
def test_failed_browser_start_releases_driver(monkeypatch, stage):
    from unittest.mock import Mock

    from reflexio_agent.tools import browser as module

    playwright = Mock()
    launched = Mock()
    launched.new_context.return_value.new_page.side_effect = RuntimeError("unavailable")
    launch = Mock(side_effect=RuntimeError("unavailable")) if stage == "launch" else Mock()
    launch.return_value = launched
    monkeypatch.setattr(module, "sync_playwright", lambda: playwright)
    monkeypatch.setattr(module, "launch_browser", launch)
    browser = Browser(["https://example.test"])
    try:
        with pytest.raises(RuntimeError, match="unavailable"):
            browser.act({"op": "open", "url": "https://example.test"})
        playwright.start.return_value.stop.assert_called_once()
        assert browser.driver is None and browser.page is None
    finally:
        browser.close()


@pytest.mark.unit
def test_paired_browser_receives_every_operation():
    from unittest.mock import Mock

    browser = Browser([])
    browser.paired = Mock(return_value=("Paired page", b"png"))
    try:
        args = {"op": "open", "url": "https://outside.example"}
        assert browser.act(args) == ("Paired page", b"png")
        browser.paired.assert_called_once_with(args)
        assert browser.driver is None and browser.page is None
    finally:
        browser.close()


@pytest.mark.unit
def test_managed_browser_requires_a_page_before_interaction():
    for browser in (Browser(["https://store.example"]), Browser([], prompt=lambda *args: None)):
        try:
            for args in ({"op": "inspect"}, {"op": "click", "ref": "e1"}):
                with pytest.raises(ValueError, match="No page is open"):
                    browser.act(args)
            assert browser.driver is None and not browser.uncertain
        finally:
            browser.close()


@pytest.mark.unit
def test_inspect_snapshots_current_page_and_unknown_operations_fail():
    from unittest.mock import Mock

    browser = Browser(["https://store.example"])
    browser.page = Mock()
    browser.page.locator.return_value.aria_snapshot.return_value = "x" * 7000
    browser.page.screenshot.return_value = b"png"
    try:
        page, screenshot = browser.act({"op": "inspect"})
        assert page == "x" * 6000 and screenshot == b"png"
        browser.page.goto.assert_not_called()
        with pytest.raises(ValueError, match="Unknown browser operation"):
            browser.act({"op": "download"})
    finally:
        browser.close()


@pytest.mark.integration
def test_page_cannot_load_resources_from_other_origins():
    visits = []

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            visits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            # localhost is a different origin from the allowed 127.0.0.1 address.
            port = server.server_port
            self.wfile.write(
                f'<p>Main page</p><script src="http://localhost:{port}/tracker.js"></script>'.encode()
            )

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    browser = Browser([url])
    try:
        page, _ = browser.act({"op": "open", "url": url + "/"})
        assert "Main page" in page
        assert visits == ["/"]
    finally:
        browser.close()
        server.shutdown()
        server.server_close()


@pytest.mark.unit
@pytest.mark.parametrize(
    "platform,display,available",
    [("linux", None, False), ("linux", ":0", True), ("darwin", None, True)],
)
def test_handoff_is_offered_only_when_the_host_can_show_a_window(
    monkeypatch, platform, display, available
):
    from reflexio_agent.context.prompt import build_system_prompt
    from reflexio_agent.core.capabilities import Capabilities
    from reflexio_agent.tools import browser as module

    monkeypatch.setattr(module.sys, "platform", platform)
    if display:
        monkeypatch.setenv("DISPLAY", display)
    else:
        monkeypatch.delenv("DISPLAY", raising=False)
    assert module.display_available() is available
    browser = Browser([], prompt=lambda *args: None)
    try:
        assert browser.visible is available
    finally:
        browser.close()
    prompt = build_system_prompt([], Capabilities(browser_prompt=lambda *args: None))
    assert ("op=handoff" in prompt) is available
    assert ("no graphical display" in prompt) is not available
    assert "handoff" not in build_system_prompt(["https://example.org"], Capabilities())
    assert "op=verify" not in prompt
    remote = Capabilities(browser_prompt=lambda *args: None, remote_browser=True)
    assert "op=verify" in build_system_prompt([], remote)
