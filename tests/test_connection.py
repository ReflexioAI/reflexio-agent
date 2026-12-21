import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

from reflexio_agent.interfaces import connection, desktop
from reflexio_agent.interfaces.pairing import pair_desktop, seal_access

LAUNCH_KEY = "k" * 43


class FakeAgent(ThreadingHTTPServer):
    """A minimal agent service that answers connection proofs and pairing requests."""

    mode = "valid"
    key = LAUNCH_KEY
    code = "123456"

    @property
    def origin(self):
        return f"http://{self.server_address[0]}:{self.server_port}"


class FakeAgentHandler(BaseHTTPRequestHandler):
    @property
    def agent(self):
        return cast(FakeAgent, self.server)

    def log_message(self, format, *args):
        pass

    def answer(self, body):
        self.send_response(200)
        if self.agent.mode != "unsized":
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        nonce = self.path.rsplit("/", 1)[1]
        key = "stale-key" if self.agent.mode == "stale" else self.agent.key
        self.answer(json.dumps(connection.proof(key, nonce)).encode())

    def do_POST(self):
        args = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        sealed = seal_access(self.agent.origin, self.agent.code, args["message"], self.agent.key)
        self.answer(b" " * 600 if self.agent.mode == "oversized" else json.dumps(sealed).encode())


@pytest.fixture
def fake_agent(request):
    host = getattr(request, "param", "127.0.0.1")
    try:
        server = FakeAgent((host, 0), FakeAgentHandler)
    except OSError:
        pytest.skip(f"Requires a loopback listener on {host}")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.browser
@pytest.mark.e2e
def test_picker_recovers_from_stale_record_and_switches_host(tmp_path, monkeypatch):
    client = tmp_path / "client"
    client.mkdir()
    monkeypatch.setenv("REFLEXIO_HOME", str(client))
    stale = "http://127.0.0.1:1/#" + "x" * 43
    (client / "service.url").write_text(stale)
    with subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from reflexio_agent.cli import agent_main; agent_main()",
            "service",
            "start",
            "--local-only",
            "--demo",
            "--port",
            "0",
        ],
        env={**os.environ, "REFLEXIO_HOME": str(tmp_path / "host")},
        stdout=subprocess.PIPE,
        text=True,
    ) as service:
        try:
            assert service.stdout
            private_link = service.stdout.readline().split()[-1]
            host_link = private_link.partition("/#")[0]
            assert (tmp_path / "host/.internal/state/service.url").stat().st_mode & 0o077 == 0

            monkeypatch.setattr(
                connection, "find_agents", lambda: [{"name": "Office", "url": host_link}]
            )

            def window(url):
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    page = browser.new_page()
                    page.goto(url)
                    field = page.get_by_label("Agent URL")
                    field.fill("http://127.0.0.1:1")
                    page.get_by_role("button", name="Connect", exact=True).click()
                    expect(page.get_by_role("status")).to_contain_text("Could not connect")
                    page.get_by_role("button", name="Show nearby agents").click()
                    page.get_by_role("button", name="Office", exact=False).click()
                    expect(field).to_have_value(host_link)
                    field.fill(host_link.removeprefix("http://"))
                    (client / ".internal/state/service.url").write_text(
                        (tmp_path / "host/.internal/state/service.url").read_text()
                    )
                    page.get_by_role("button", name="Connect", exact=True).click()
                    expect(page.get_by_label("Message", exact=True)).to_be_visible()
                    # The chat markup can appear before the Devices listener loads.
                    page.wait_for_load_state("domcontentloaded")
                    (client / ".internal/state/last-agent.url").write_text("http://127.0.0.1:1")
                    page.get_by_role("button", name="Devices", exact=True).click()
                    expect(page.locator("#machineStatus")).to_have_text("Connected")
                    page.get_by_role("button", name="Switch agent").click()
                    expect(page.get_by_role("heading", name="Switch agent")).to_be_visible()
                    expect(field).to_have_value(host_link)
                    expect(page.get_by_label("Pairing code", exact=True)).to_be_hidden()
                    field.fill("http://192.168.1.10:8765")
                    help_button = page.get_by_role("button", name="How to find the pairing code")
                    help_button.hover()
                    expect(page.locator("#hint")).to_be_visible()
                    page.keyboard.press("Escape")
                    expect(page.locator("#hint")).to_be_hidden()
                    help_button.click()
                    expect(page.locator("#hint")).to_be_visible()
                    page.mouse.click(5, 5)
                    expect(page.get_by_label("Message", exact=True)).to_be_visible()
                    # Dismissing the picker navigates back to a fresh chat document.
                    page.wait_for_load_state("domcontentloaded")
                    page.get_by_role("button", name="Open settings").click()
                    settings = page.get_by_role("navigation", name="Settings pages")
                    expect(settings).to_be_visible()
                    expect(settings.get_by_role("button", name="Switch agent")).to_have_count(0)
                    page.get_by_role("button", name="Back to chat").click()
                    page.get_by_role("button", name="Devices", exact=True).click()
                    expect(page.locator("#machineStatus")).to_have_text("Connected")
                    page.get_by_role("button", name="Switch agent").click()
                    expect(page.get_by_role("heading", name="Switch agent")).to_be_visible()
                    close = page.get_by_role("button", name="Close switch agent")
                    close.hover()
                    bounds = close.bounding_box()
                    assert bounds and bounds["width"] == bounds["height"]
                    close.click()
                    expect(page.get_by_role("heading", name="Switch agent")).to_be_hidden()
                    browser.close()

            monkeypatch.setattr(desktop, "open_window", window)
            connection.open_client()
            assert service.poll() is None
            connection.verify_link((tmp_path / "host/.internal/state/service.url").read_text())
        finally:
            service.terminate()


@pytest.mark.unit
@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:8765",
        "http://127.0.0.1",
        "http://127.0.0.1:8765/chat",
        "http://127.0.0.1:8765/?x=1",
        "http://8.8.8.8:8765",
        "http://0.0.0.0:8765",
    ],
)
def test_agent_origin_rejects_incomplete_or_public_links(url):
    with pytest.raises(ValueError, match="complete private Reflexio link"):
        connection.agent_origin(url)


@pytest.mark.unit
def test_agent_origin_normalizes_localhost_and_limits_local_links():
    assert connection.agent_origin("http://localhost:8765/") == "http://127.0.0.1:8765"
    assert connection.agent_origin("http://192.168.1.10:8765") == "http://192.168.1.10:8765"
    with pytest.raises(ValueError):
        connection.agent_origin("http://192.168.1.10:8765", local=True)


@pytest.mark.integration
def test_verify_link_requires_a_fresh_proof_of_the_launch_key(fake_agent):
    link = f"{fake_agent.origin}/#{LAUNCH_KEY}"
    assert connection.verify_link(link) == f"{fake_agent.origin}/?client=desktop#{LAUNCH_KEY}"
    with pytest.raises(ValueError, match="Invalid launch key"):
        connection.verify_link(f"{fake_agent.origin}/#short")
    fake_agent.mode = "stale"
    with pytest.raises(ValueError, match="Link has expired"):
        connection.verify_link(link)
    fake_agent.mode = "unsized"
    with pytest.raises(ValueError, match="Unexpected service response"):
        connection.verify_link(link)


@pytest.mark.unit
def test_seal_access_rejects_a_malformed_pairing_message():
    with pytest.raises(ValueError, match="Invalid pairing message"):
        seal_access("http://192.168.1.10:8765", "123456", "00" * 33, LAUNCH_KEY)


@pytest.mark.integration
def test_pair_desktop_returns_access_only_for_the_matching_code(fake_agent):
    assert pair_desktop(fake_agent.origin, "123456") == LAUNCH_KEY
    with pytest.raises(ValueError, match="Could not verify host"):
        pair_desktop(fake_agent.origin, "654321")
    fake_agent.mode = "oversized"
    with pytest.raises(ValueError, match="Invalid pairing response"):
        pair_desktop(fake_agent.origin, "123456")


@pytest.mark.integration
@pytest.mark.parametrize("fake_agent", ["127.0.0.2"], indirect=True)
def test_picker_guards_requests_and_pairs_with_a_remote_agent(tmp_path, monkeypatch, fake_agent):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    (tmp_path / "appearance").write_text("dark")
    (tmp_path / "service.url").write_text("http://127.0.0.1:1/#" + LAUNCH_KEY)
    pairings = []

    def pair(address, code):
        pairings.append((address, code))
        if code == "429429":
            raise httpx.HTTPStatusError(
                "busy", request=httpx.Request("POST", address), response=httpx.Response(429)
            )
        if code == "500500":
            raise httpx.HTTPStatusError(
                "failed", request=httpx.Request("POST", address), response=httpx.Response(500)
            )
        return LAUNCH_KEY

    monkeypatch.setattr(connection, "pair_desktop", pair)
    outcomes = {}

    def window(url):
        origin, _, key = url.partition("/#")
        authority = origin.removeprefix("http://")
        headers = {"Origin": origin, "Authorization": "Bearer " + key}
        with httpx.Client(base_url=origin, trust_env=False) as client:

            def connect(url, code="", **kwargs):
                body = json.dumps({"url": url, "code": code})
                return client.post("/connect", content=body, headers=headers, **kwargs)

            page = client.get("/")
            outcomes["page"] = page.status_code, 'data-theme="dark"' in page.text
            outcomes["asset"] = client.get("/assets/popup.css").headers["Content-Type"]
            outcomes["wrong host"] = client.get("/", headers={"Host": "evil.test"}).status_code
            outcomes["missing"] = client.get("/missing").status_code
            outcomes["unauthorized"] = client.post("/state", headers={"Origin": origin}).status_code
            outcomes["wrong origin"] = client.post(
                "/state", headers={**headers, "Origin": "http://evil.test"}
            ).status_code
            outcomes["empty"] = client.post("/connect", headers=headers).status_code
            outcomes["oversized"] = client.post(
                "/connect", content=b"x" * 2049, headers=headers
            ).status_code
            outcomes["unknown"] = client.post("/unknown", headers=headers).status_code
            outcomes["back before connect"] = client.post("/back", headers=headers).status_code
            outcomes["other local"] = connect("http://127.0.0.1:2").status_code
            outcomes["bad code"] = connect(fake_agent.origin, "12").status_code
            outcomes["rate limited"] = connect(fake_agent.origin, "429429").status_code
            outcomes["pair failed"] = connect(fake_agent.origin, "500500").status_code
            outcomes["before"] = client.post("/state", headers=headers).json()
            outcomes["connect"] = connect(
                fake_agent.origin.removeprefix("http://") + "/", " 123456 "
            ).json()
            outcomes["after"] = client.post("/state", headers=headers).json()
            outcomes["back"] = client.post("/back", headers=headers).json()
        assert authority.startswith("127.0.0.1:")

    monkeypatch.setattr(desktop, "open_window", window)
    connection.open_client()
    target = {"target": f"{fake_agent.origin}/?client=desktop#{LAUNCH_KEY}"}
    assert outcomes == {
        "page": (200, True),
        "asset": "text/css",
        "wrong host": 403,
        "missing": 404,
        "unauthorized": 403,
        "wrong origin": 403,
        "empty": 400,
        "oversized": 400,
        "unknown": 404,
        "back before connect": 400,
        "other local": 400,
        "bad code": 400,
        "rate limited": 429,
        "pair failed": 400,
        "before": {"previous": "", "connected": False},
        "connect": target,
        "after": {"previous": fake_agent.origin, "connected": True},
        "back": target,
    }
    assert pairings == [(fake_agent.origin, c) for c in ("429429", "500500", "123456")]
    assert (tmp_path / ".internal/state/last-agent.url").read_text() == fake_agent.origin
