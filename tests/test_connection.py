import os
import subprocess
import sys

import pytest
from playwright.sync_api import expect, sync_playwright

from reflexio_agent.interfaces import connection, desktop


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
            assert (tmp_path / "host/service.url").stat().st_mode & 0o077 == 0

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
                    (client / "service.url").write_text((tmp_path / "host/service.url").read_text())
                    page.get_by_role("button", name="Connect", exact=True).click()
                    expect(page.get_by_label("Message", exact=True)).to_be_visible()
                    (client / "last-agent.url").write_text("http://127.0.0.1:1")
                    page.get_by_role("button", name="Agent details").click()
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
                    page.get_by_role("button", name="Account menu").click()
                    page.get_by_role("button", name="Settings", exact=True).click()
                    settings = page.get_by_role("navigation", name="Settings pages")
                    expect(settings).to_be_visible()
                    expect(settings.get_by_role("button", name="Switch agent")).to_have_count(0)
                    page.get_by_role("button", name="Back to chat").click()
                    page.get_by_role("button", name="Agent details").click()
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
            connection.verify_link((tmp_path / "host/service.url").read_text())
        finally:
            service.terminate()


@pytest.mark.integration
def test_picker_remote_pairing_and_request_errors(tmp_path, monkeypatch):
    import httpx

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    remote = "http://192.168.1.10:8765"
    key = "A" * 43

    def pair(address, code):
        assert address == remote
        if code != "123456":
            response = httpx.Response(429, request=httpx.Request("POST", address + "/pair"))
            response.raise_for_status()
        return key

    def verify(link, local=False):
        if local:
            raise ValueError("No local service")
        assert link == f"{remote}/#{key}"
        return f"{remote}/?client=desktop#{key}"

    def window(url):
        origin, token = url.rstrip("/").split("/#")
        with httpx.Client(base_url=origin, trust_env=False) as client:
            assert client.get("/missing").status_code == 404
            assert client.get("/", headers={"Host": "invalid"}).status_code == 403
            assert client.post("/connect", json={}).status_code == 403
            client.headers.update({"Origin": origin, "Authorization": f"Bearer {token}"})
            assert client.post("/missing", json={}).status_code == 404
            assert client.post("/connect", content=b"").status_code == 400
            for code, status in [("", 400), ("111111", 429), ("123456", 200)]:
                response = client.post("/connect", json={"url": remote, "code": code})
                assert response.status_code == status
            assert client.post("/back", json={}).json() == {
                "target": f"{remote}/?client=desktop#{key}"
            }

    monkeypatch.setattr(connection, "verify_link", verify)
    monkeypatch.setattr(connection, "pair_desktop", pair)
    monkeypatch.setattr(desktop, "open_window", window)
    connection.open_client()
    assert (tmp_path / "last-agent.url").read_text() == remote


@pytest.mark.unit
def test_verify_link_rejects_unexpected_proof(monkeypatch):
    from contextlib import contextmanager
    from unittest.mock import MagicMock, Mock

    import httpx

    @contextmanager
    def stream(*args):
        yield response

    client = MagicMock()
    client.__enter__.return_value.stream = stream
    monkeypatch.setattr(connection.httpx, "Client", lambda **kwargs: client)
    url = "http://127.0.0.1:1234/#" + "a" * 43
    with pytest.raises(ValueError, match="Invalid launch key"):
        connection.verify_link(url[:-1])
    response = Mock(headers={"Transfer-Encoding": "chunked"})
    with pytest.raises(ValueError, match="Unexpected service response"):
        connection.verify_link(url)
    response = httpx.Response(200, request=httpx.Request("GET", url))
    response.headers["Content-Length"] = "66"
    response = Mock(headers=response.headers, iter_raw=lambda **kwargs: iter([b"wrong"]))
    with pytest.raises(ValueError, match="Link has expired"):
        connection.verify_link(url)
