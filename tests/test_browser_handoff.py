import re
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from reflexio_agent.interfaces.browser_requests import BrowserRequests
from reflexio_agent.tools.browser import Browser


@pytest.mark.integration
def test_cart_persists_in_conversation(tmp_path):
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
            browser.visible = False
            try:
                page, _ = browser.act({"op": "open", "url": url})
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
