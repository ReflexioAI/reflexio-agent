import os
import subprocess
import sys

from playwright.sync_api import expect, sync_playwright

from reflexio_agent.interfaces import connection, desktop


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
            "serve",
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
            host_link = service.stdout.readline().split()[-1]
            assert (tmp_path / "host/service.url").stat().st_mode & 0o077 == 0

            def window(url):
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    page = browser.new_page()
                    page.goto(url)
                    field = page.get_by_label("Agent URL")
                    field.fill(stale)
                    page.get_by_role("button", name="Connect", exact=True).click()
                    expect(page.get_by_role("status")).to_contain_text("Could not connect")
                    field.fill(host_link)
                    page.get_by_role("button", name="Connect", exact=True).click()
                    expect(page.get_by_label("Message", exact=True)).to_be_visible()
                    page.get_by_role("button", name="Switch agent").click()
                    expect(field).to_have_value(host_link)
                    browser.close()

            monkeypatch.setattr(desktop, "open_window", window)
            connection.open_client()
            assert service.poll() is None
            connection.verify_link(host_link)
        finally:
            service.terminate()
