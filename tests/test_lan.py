import os
import socket
import subprocess
import sys

import httpx
import pytest
from playwright.sync_api import sync_playwright

from reflexio_agent.interfaces.web import lan_interfaces


def test_lan_and_host_share_chat_but_have_separate_access(tmp_path):
    # Prefer an isolated loopback listener where supported. Other hosts use a LAN adapter.
    setup = ""
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.2", 0))
        except OSError:
            if not lan_interfaces():
                pytest.skip("Requires a private IPv4 interface or second loopback address")
        else:
            setup = (
                "from ipaddress import IPv4Network; from reflexio_agent.interfaces import web; "
                'web.lan_interfaces = lambda: {"127.0.0.2": IPv4Network("127.0.0.0/8")}; '
            )
    with (
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                setup + "from reflexio_agent.cli import agent_main; agent_main()",
                "web",
                "--demo",
                "--lan",
                "--port",
                "0",
            ],
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ, "REFLEXIO_HOME": str(tmp_path)},
        ) as proc,
        httpx.Client(trust_env=False) as client,
    ):
        try:
            assert proc.stdout
            links = []
            local_link = ""
            for line in proc.stdout:
                if line.startswith("Wi-Fi link"):
                    links.append(line.split()[-1])
                if line.startswith("reflexio agent"):
                    local_link = line.split()[-1]
                    break
            assert links and local_link
            lan, key = links[0].split("/#")
            local, host_key = local_link.split("/#")
            headers = {"Authorization": "Bearer " + key, "Origin": lan}
            assert client.get(lan + "/sessions").status_code == 403
            assert client.get(local + "/settings", headers=headers).status_code == 403
            assert client.get(lan + "/settings", headers=headers).status_code == 403
            assert (
                client.post(lan + "/new", json={}, headers={**headers, "Origin": local}).status_code
                == 403
            )
            assert client.get(lan + "/", headers={"Host": "unexpected.test"}).status_code == 403
            session = client.post(lan + "/new", json={}, headers=headers)
            session.raise_for_status()
            response = client.get(
                local + "/" + session.json(), headers={"Authorization": "Bearer " + host_key}
            )
            response.raise_for_status()
            assert isinstance(response.json(), list)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=playwright.chromium.executable_path
                )
                page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True)
                page.goto(links[0])
                page.get_by_label("Message", exact=True).fill("Hello from Wi-Fi")
                page.get_by_role("button", name="Send", exact=True).click()
                page.get_by_text("Offline demo: Hello from Wi-Fi", exact=True).wait_for()
                browser.close()
        finally:
            proc.terminate()
