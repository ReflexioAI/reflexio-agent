import os
import socket
import subprocess
import sys

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

from reflexio_agent.interfaces.pairing import pair_desktop
from reflexio_agent.interfaces.web import lan_interfaces


@pytest.mark.browser
@pytest.mark.e2e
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
                "service",
                "start",
                "--demo",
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
            local_line = proc.stdout.readline()
            while local_line.startswith(("Could not share on ", "Discovery unavailable.")):
                local_line = proc.stdout.readline()
            assert local_line.startswith("Open on this computer: http://127.0.0.1:")
            local_link = local_line.split()[-1]
            launch_code = local_link.split("#")[1]
            assert len(launch_code) == 8
            assert proc.stdout.readline() == "\n"
            links = []
            line = proc.stdout.readline()
            while line.startswith("Same network: http://"):
                links.append(line.removeprefix("Same network: ").strip())
                line = proc.stdout.readline()
            assert links and all("#" not in link for link in links)
            assert line.startswith("    Pair code: ")
            printed_code = line.split()[-1]
            code = printed_code.replace("-", "")
            assert printed_code == f"{code[:3]}-{code[3:]}"
            assert len(code) == 6 and code.isdigit()
            lan, local = links[0], local_link.partition("/#")[0]
            pair = client.post(lan + "/pair", json={"code": code}, headers={"Origin": lan})
            pair.raise_for_status()
            key = pair.json()["access"]
            assert pair_desktop(lan, code) == key
            host_key = (tmp_path / "service.url").read_text().split("#")[1]
            headers = {"Authorization": "Bearer " + key, "Origin": lan}
            assert (
                client.get(
                    local + "/sessions", headers={"Authorization": "Bearer " + launch_code}
                ).status_code
                == 403
            )
            assert (
                client.post(
                    lan + "/local-start", json={"code": launch_code}, headers={"Origin": lan}
                ).status_code
                == 403
            )
            browser_key = client.post(
                local + "/local-start", json={"code": launch_code}, headers={"Origin": local}
            ).json()["access"]
            browser_headers = {"Authorization": "Bearer " + browser_key}
            assert client.get(local + "/sessions", headers=browser_headers).status_code == 200
            assert client.get(lan + "/sessions", headers=browser_headers).status_code == 403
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
                page.add_init_script("window.MediaRecorder = undefined")
                page.goto(links[0])
                field = page.get_by_label("Pairing code", exact=True)
                field.fill("000000" if code != "000000" else "111111")
                page.get_by_role("button", name="Connect", exact=True).click()
                page.get_by_text("Could not connect", exact=False).wait_for()
                field.fill(printed_code)
                expect(field).to_have_value(code)
                page.get_by_role("button", name="Connect", exact=True).click()
                page.get_by_label("Message", exact=True).fill("Hello from Wi-Fi")
                assert page.locator("#dictate").is_hidden()
                assert page.locator("#composerStatus").inner_text() == ""
                page.get_by_role("button", name="Send", exact=True).click()
                page.get_by_text("Offline demo: Hello from Wi-Fi", exact=True).wait_for()
                page.get_by_role("button", name="Account menu").click()
                page.get_by_role("button", name="Settings", exact=True).click()
                expect(page.locator("#feedback")).to_have_text(
                    "Open Settings on the agent host to manage saved accounts."
                )
                expect(page.locator("#accountCards")).to_contain_text("Host connection")
                expect(page.locator("#accountCards button")).to_have_count(0)
                browser.close()
            wrong = "999999" if code != "999999" else "000000"
            for _ in range(
                3
            ):  # One desktop exchange and one incorrect browser code already counted.
                assert (
                    client.post(
                        lan + "/pair", json={"code": wrong}, headers={"Origin": lan}
                    ).status_code
                    == 403
                )
            assert (
                client.post(lan + "/pair", json={"code": code}, headers={"Origin": lan}).status_code
                == 429
            )
            assert client.post(local + "/pair", json={}, headers={"Origin": lan}).status_code == 403
            assert (
                client.post(local + "/pair", json={}, headers={"Origin": local}).status_code == 403
            )
        finally:
            proc.terminate()


@pytest.mark.e2e
def test_auto_sharing_survives_interface_discovery_failure(tmp_path):
    setup = """from reflexio_agent.interfaces import web
def offline():
    raise OSError("Adapter unavailable")
web.lan_interfaces = offline
from reflexio_agent.cli import agent_main
agent_main()
"""
    with subprocess.Popen(
        [sys.executable, "-c", setup, "service", "start", "--demo", "--port", "0"],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "REFLEXIO_HOME": str(tmp_path)},
    ) as proc:
        try:
            assert proc.stdout
            origin, key = proc.stdout.readline().split()[-1].split("/#")
            assert proc.stdout.readline().startswith("Local access only.")
            with httpx.Client(trust_env=False) as client:
                key = client.post(
                    origin + "/local-start", headers={"Origin": origin}, json={"code": key}
                ).json()["access"]
                result = client.get(
                    origin + "/sessions", headers={"Authorization": "Bearer " + key}
                )
                result.raise_for_status()
        finally:
            proc.terminate()
