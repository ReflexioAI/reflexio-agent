import json
import os
import socket
import ssl
import subprocess
import sys

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

from reflexio_agent.interfaces.pairing import pair_desktop
from reflexio_agent.interfaces.web import lan_interfaces


def check_computer(browser, local_link, phone):
    host = browser.new_page()
    host.goto(local_link)
    phone.locator("#sidebarSettings").click()
    phone.locator("#devicesNav").click()
    code = phone.locator("#connectionCode")
    expect(code).not_to_be_empty()
    host.locator("#sidebarSettings").click()
    host.locator("#devicesNav").click()
    row = host.locator("#deviceList li").filter(has_text=code.inner_text())
    assert (
        phone.evaluate(
            """async code => (await fetch("/device-computer", {
        method: "POST", headers: {"Content-Type": "application/json",
        Authorization: "Bearer " + sessionStorage.access},
        body: JSON.stringify({code, enabled:true})})).status""",
            code.inner_text(),
        )
        == 403
    )
    expect(row.get_by_text("Allow Computer Use")).to_have_count(0)
    for label in ("Grant access", "Allow Computer Use"):
        row.get_by_text(label, exact=True).click()
        expect(host.locator(".message-popup")).to_contain_text(code.inner_text())
        host.locator(".message-popup [value=accept]").click()
    expect(row.get_by_text("Revoke Computer Use")).to_be_visible()
    phone.locator("#refreshAccess").click()
    expect(phone.locator("#connectionRole")).to_contain_text("Computer Use")
    row.get_by_text("Allow browser control").click()
    host.locator(".message-popup [value=accept]").click()
    expect(row.get_by_text("Revoke browser control")).to_be_visible()
    phone.locator("#refreshAccess").click()
    expect(phone.locator("#connectionRole")).to_contain_text("Browser control")
    row.get_by_text("Revoke browser control").click()
    expect(row.get_by_text("Allow browser control")).to_be_visible()
    row.get_by_text("Revoke Computer Use").click()
    expect(row.get_by_text("Allow Computer Use")).to_be_visible()
    phone.locator("#refreshAccess").click()
    expect(phone.locator("#connectionRole")).to_have_text("Full workspace access")


def check_workspace(browser, local_link, page, client, lan, headers, local, host_key):
    host = browser.new_page()
    host.goto(local_link)
    host.locator("#sidebarSettings").click()
    host.locator("#devicesNav").click()
    page.locator("#devicesNav").click()
    code = page.locator("#connectionCode")
    expect(code).not_to_be_empty()
    row = host.locator("#deviceList li").filter(has_text=code.inner_text())
    row.get_by_text("Grant access").click()
    expect(host.locator(".message-popup")).to_contain_text(code.inner_text())
    host.locator(".message-popup [value=accept]").click()
    expect(row).to_contain_text("Revoke access")
    page.locator("#refreshAccess").click()
    expect(page.locator("#connectionRole")).to_have_text("Full workspace access")
    page.locator("#vaultNav").click()
    expect(page.locator("#vaultEmpty")).to_be_visible()
    expect(page.locator("#vaultManage")).to_be_hidden()
    connection = page.evaluate("sessionStorage.reflexioConnection")
    trusted = {**headers, "X-Reflexio-Connection": connection}
    assert client.post(lan + "/notes", headers=trusted, json={"op": "list"}).status_code == 403
    assert client.get(lan + "/vault", headers=trusted).status_code == 403
    trusted["Authorization"] = "Bearer " + page.evaluate("sessionStorage.access")
    assert client.get(lan + "/profile", headers=headers).status_code == 403
    assert (
        client.post(
            lan + "/profile", headers=headers, json={"action": "add", "text": "No"}
        ).status_code
        == 403
    )
    assert client.get(lan + "/profile", headers=trusted).status_code == 200
    change = client.post(
        lan + "/profile",
        headers=trusted,
        json={"action": "add", "section": "Food", "text": "I like peaches."},
    )
    assert change.status_code == 200
    page.locator("#profileNav").click()
    expect(page.locator(".profile-copy")).to_have_text("I like peaches.")
    expect(page.locator("#profileName")).to_be_enabled()
    page.locator("#profileName").fill("Phone user")
    page.locator("#vaultNav").click()
    expect(page.locator("#profileStatus")).to_have_text("Profile saved.")
    assert client.get(lan + "/profile", headers=trusted).json()["name"] == "Phone user"
    assert client.get(lan + "/vault", headers=trusted).status_code == 200
    assert client.post(lan + "/notes", headers=trusted, json={"op": "list"}).status_code == 200
    assert client.get(lan + "/vault", headers=headers).status_code == 403
    for route in (
        "/device-access",
        "/settings",
        "/model-server",
        "/local-setup",
        "/assisted-setup",
        "/vault",
        "/access-rules",
        "/launcher",
    ):
        assert client.post(lan + route, headers=trusted, json={}).status_code == 403
    admin = {"Origin": local, "Authorization": "Bearer " + host_key}
    # Paired workspace users can only open revisions shared by the host.
    listing_url = lan + "/personal-pages"
    page_url = listing_url + "?name=counter"
    assert client.get(listing_url, headers=headers).status_code == 403
    keep = {"action": "keep", "name": "counter", "document": "<!doctype html>counter"}
    assert client.post(lan + "/interfaces", headers=trusted, json=keep).status_code == 403
    host.evaluate("args => post('/interfaces', args)", keep)
    assert client.get(page_url, headers=trusted).status_code == 404
    revision = client.get(local + "/personal-pages?name=counter", headers=admin).json()["revision"]
    share = {"action": "share", "name": "counter", "revision": revision, "shared": True}
    host.evaluate("args => post('/interfaces', args)", share)
    assert client.get(listing_url, headers=trusted).json() == ["counter"]
    assert client.get(page_url, headers=trusted).json()["document"] == keep["document"]
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator(".personal-link")).to_have_count(1)
    host.evaluate("args => post('/interfaces', args)", {**share, "shared": False})
    assert client.get(page_url, headers=trusted).status_code == 404
    scope = client.post(local + "/vault", headers=admin, json={"action": "create"}).json()["scope"]
    grant = {"action": "files", "scope": scope, "enabled": True}
    listing = {"op": "files", "scope": scope}
    for change in (
        grant,
        {"action": "note_mode", "scope": scope, "mode": "follow"},
        {"action": "search_model", "scope": scope},
        {"action": "create", "include_files": True},
    ):
        assert client.post(lan + "/vault", headers=trusted, json=change).status_code == 403
    assert not client.post(lan + "/notes", headers=trusted, json=listing).is_success
    assert client.post(local + "/vault", headers=admin, json=grant).json()["files"]
    assert client.post(lan + "/notes", headers=headers, json=listing).status_code == 403
    upload = {"op": "import", "scope": scope, "path": "Trip.txt", "content": "YQ=="}
    assert client.post(lan + "/notes", headers=trusted, json=upload).is_success
    (item,) = client.post(lan + "/notes", headers=trusted, json=listing).json()["items"]
    read = dict(op="file", scope=scope, path="Trip.txt", revision=item["revision"])
    assert client.post(lan + "/notes", headers=trusted, json=read).json()["content"] == "YQ=="
    for action in ("sharing", "folder"):
        assert (
            client.post(lan + "/tasks", headers=trusted, json={"action": action}).status_code == 403
        )
    work = {
        "action": "create",
        "title": "Future work",
        "fields": {"owner": "reflexio", "start": "2035-01-01T12:00"},
    }
    assert client.post(lan + "/tasks", headers=trusted, json=work).status_code == 200
    assert client.post(lan + "/tasks", headers=headers, json=work).status_code == 403
    page.locator("#back").click()
    page.locator("#sidebarToggle").click()
    page.locator("#openTasks").click()
    page.locator("#taskAdd").click()
    page.locator("#taskName").fill("Keep my draft")
    page.locator("#chooseOwner").click()
    page.locator("#taskOwner").select_option("reflexio")
    expect(page.locator("#taskStart")).to_be_visible()
    # Let the server parse this draft, but delay the response until after revocation.
    pending = []
    page.route("**/tasks", lambda route: pending.append((route, route.fetch())), times=1)
    page.locator("#taskSubmit").click()
    expect(page.locator("#taskName")).to_be_disabled()
    row.get_by_text("Revoke access").click()
    expect(row).to_contain_text("Grant access")
    assert client.get(lan + "/vault", headers=trusted).status_code == 403
    assert client.get(lan + "/profile", headers=trusted).status_code == 403
    assert (
        client.post(
            lan + "/profile", headers=trusted, json={"action": "add", "text": "No"}
        ).status_code
        == 403
    )
    assert client.post(lan + "/notes", headers=trusted, json=read).status_code == 403
    assert client.post(lan + "/tasks", headers=trusted, json=work).status_code == 403
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator("#taskName")).to_have_value("Keep my draft")
    expect(page.locator("#chooseOwner")).to_be_hidden()
    expect(page.locator("#taskOwner")).to_have_value("me")
    expect(page.locator("#taskStart")).to_be_hidden()
    expect(page.locator("#connectionRole")).to_have_text("Paired access")
    expect(page.locator("#vaultNav")).to_be_hidden()
    expect(page.locator("#profileNav")).to_be_hidden()
    expect(page.locator("#profileName")).to_have_value("")
    expect(page.locator("#profileMemories")).to_be_empty()
    expect(page.locator("#profileName")).to_be_disabled()
    expect(page.locator("#taskName")).to_be_enabled()
    route, parsed = pending.pop()
    assert route.request.post_data_json["action"] == "parse"
    route.fulfill(response=parsed)
    row.get_by_text("Grant access").click()
    host.locator(".message-popup [value=accept]").click()
    expect(row).to_contain_text("Revoke access")
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator("#taskOwner")).to_have_value("reflexio")
    expect(page.locator("#openNotes")).to_have_text("Files")
    expect(page.locator("#taskName")).to_have_value("Keep my draft")
    assert client.get(lan + "/interfaces", headers=trusted).status_code == 403
    for name in ("dashboard", "settings", "tasks", "notes"):
        change = {"action": "remove", "name": name}
        assert client.post(lan + "/interfaces", headers=trusted, json=change).status_code == 403
        host.evaluate("args => post('/interfaces', args)", change)
    page.reload()
    expect(page.locator("#chat textarea")).to_be_visible()
    expect(page.locator("#sidebarSettings,#openTasks,#openNotes,#sidebarDashboard")).to_have_count(
        0
    )
    assert client.get(lan + "/dashboard?kind=overview", headers=trusted).status_code == 404
    host.close()


def check_paired_tasks(client, local, host_key, lan, headers, page):
    sharing = {"action": "sharing", "fields": {"enabled": True}}
    host = {"Origin": local, "Authorization": "Bearer " + host_key}
    for action in (sharing, {"action": "read"}):
        assert client.post(lan + "/tasks", json=action, headers=headers).status_code == 403
    page.get_by_role("button", name="Back to chat").click()
    page.locator("#sidebarToggle").click()
    page.locator("#openTasks").click()
    expect(page.locator("#taskAccess")).to_be_visible()
    expect(page.locator("#taskAdd")).to_be_hidden()
    assert client.post(local + "/tasks", json=sharing, headers=host).json()["sharing"]
    page.locator("#checkTaskAccess").click()
    page.locator("#taskAdd").click()
    expect(page.locator("#chooseOwner")).to_be_hidden()
    page.locator("#taskName").fill("Shopping")
    page.locator("#taskSubmit").click()
    page.locator(".task-body").click()
    page.locator("#taskName").fill("Buy milk")
    page.locator("#taskFields .primary").click()
    expect(page.locator(".task-body strong")).to_have_text("Buy milk")
    page.locator("#taskGroups input[type=checkbox]").click()
    expect(page.locator(".task-body")).to_have_count(0)
    items = client.post(local + "/tasks", json={"action": "read"}, headers=host).json()["items"]
    assert items[0]["title"] == "Buy milk" and items[0]["done"]
    for action in (
        "sharing",
        "delete",
        "download",
        "folder",
        "parse",
        "suggestions",
        "auto_suggest",
        "dismiss",
        "accept_suggestion",
        "plan",
        "pause_run",
    ):
        assert (
            client.post(lan + "/tasks", json={"action": action}, headers=headers).status_code == 403
        )
    page.locator("#taskAdd").click()
    page.locator("#taskName").fill("Unsaved draft")
    sharing["fields"]["enabled"] = False
    assert not client.post(local + "/tasks", json=sharing, headers=host).json()["sharing"]
    assert client.post(lan + "/tasks", json={"action": "read"}, headers=headers).status_code == 403
    page.locator("#taskSubmit").click()
    expect(page.locator("#taskError")).to_contain_text("Task sharing is off")
    expect(page.locator("#taskName")).to_have_value("Unsaved draft")
    page.locator("#taskClose").click()
    expect(page.locator("#taskAccess")).to_be_visible()


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("with_https", [False, True])
def test_lan_and_host_share_chat_but_have_separate_access(tmp_path, with_https):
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
    extra_args = []
    if with_https:
        addresses = ["127.0.0.2"] if setup else list(lan_interfaces())
        setup += (
            "from reflexio_agent.interfaces import dictation, web; "
            "web.operating_system = lambda: 'macOS'; "
            'dictation.transcribe = lambda pcm: "Wi-Fi dictation" if pcm else ""; '
        )
        cert, key = tmp_path / "test.pem", tmp_path / "key.pem"
        # A short-lived test trust anchor for the actual interface used by the server.
        config = tmp_path / "cert.cnf"
        config.write_text(
            "[req]\nprompt=no\ndistinguished_name=name\nx509_extensions=extensions\n"
            "[name]\nCN=LAN test\n[extensions]\nsubjectAltName="
            + ",".join("IP:" + ip for ip in addresses)
            + "\nbasicConstraints=critical,CA:TRUE\nsubjectKeyIdentifier=hash\n"
            + "authorityKeyIdentifier=keyid:always\n"
            "keyUsage=critical,keyCertSign,digitalSignature,keyEncipherment\n"
        )
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-config",
                str(config),
                "-keyout",
                str(key),
                "-out",
                str(cert),
            ],
            check=True,
            capture_output=True,
        )
        extra_args = ["--https", str(cert), str(key), "--https-port", "0"]
    with (
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                # Multicast can be unavailable even when direct LAN connections work.
                setup + "import logging; logging.getLogger('zeroconf').setLevel(logging.ERROR); "
                "from reflexio_agent.cli import agent_main; agent_main()",
                "service",
                "start",
                "--demo",
                "--port",
                "0",
                *extra_args,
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
            from reflexio_agent.interfaces.connection import verify_link

            second = pair_desktop(lan, code)
            assert second != key
            verify_link(lan + "#" + second)
            host_key = (tmp_path / ".internal/state/service.url").read_text().split("#")[1]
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
            assert client.get(lan + "/devices", headers=headers).status_code == 403
            # macOS permissions belong to the host, so paired devices never see the page.
            assert client.get(lan + "/mac-permissions", headers=headers).status_code == 403
            assert (
                client.get(lan + "/mac-permissions?scope=computer", headers=headers).status_code
                == 403
            )
            presence = client.post(
                lan + "/device-presence",
                json={"id": "a" * 32},
                headers={**headers, "User-Agent": "iPhone Safari/1"},
            )
            presence.raise_for_status()
            (device,) = client.get(local + "/devices", headers=browser_headers).json()
            assert (device["client"], device["platform"], device["local"]) == (
                "Safari",
                "iOS",
                False,
            )
            assert (
                client.post(lan + "/new", json={}, headers={**headers, "Origin": local}).status_code
                == 403
            )
            assert client.get(lan + "/", headers={"Host": "unexpected.test"}).status_code == 403
            session = client.post(lan + "/new", json={}, headers=headers)
            session.raise_for_status()
            private_url = lan + "/" + session.json() + "/local-result/" + "a" * 32
            assert client.get(private_url, headers=headers).status_code == 403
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
                cells = page.locator(".code-cells span")
                boxes = [cell.bounding_box() for cell in cells.all()]
                field.fill("")
                field.press_sequentially("012345")
                expect(cells).to_have_text(list("012345"))
                assert [cell.bounding_box() for cell in cells.all()] == boxes
                expect(field).to_be_focused()
                expect(field).to_have_css("caret-color", "rgba(0, 0, 0, 0)")
                field.press("Backspace")
                expect(cells).to_have_text([*"01234", ""])
                field.fill(printed_code)
                expect(cells).to_have_text(list(code))
                expect(field).to_have_value(code)
                page.get_by_role("button", name="Connect", exact=True).click()
                page.get_by_label("Message", exact=True).fill("Hello from Wi-Fi")
                assert page.locator("#dictate").is_hidden()
                assert page.locator("#composerStatus").inner_text() == ""
                page.get_by_role("button", name="Send", exact=True).click()
                page.get_by_text("Offline demo: Hello from Wi-Fi", exact=True).wait_for()
                page.get_by_role("button", name="Show sidebar").click()
                page.get_by_role("button", name="Open settings").click()
                expect(page.locator("#feedback")).to_have_text(
                    "Open Settings on the agent host to manage saved accounts."
                )
                expect(page.locator("#macPermissionsNav")).to_be_hidden()
                expect(page.locator("#accountCards")).to_contain_text("Host connection")
                expect(page.locator("#accountCards button")).to_have_count(0)
                expect(page.locator("#tasksNav")).to_be_hidden()
                if not with_https:
                    check_paired_tasks(client, local, host_key, lan, headers, page)
                    page.reload()
                    page.locator("#sidebarToggle").click()
                    page.get_by_role("button", name="Open settings").click()
                    check_workspace(
                        browser, local_link, page, client, lan, headers, local, host_key
                    )
                browser.close()
            if with_https:
                line = proc.stdout.readline()
                secure_links = []
                while line.startswith("Phone dictation: "):
                    secure_links.append(line.split()[-1])
                    line = proc.stdout.readline()
                assert line.startswith("    HTTPS pair code: ")
                secure_code = line.split()[-1]
                secure_url = secure_links[0]
                trust = ssl.create_default_context(cafile=str(tmp_path / "test.pem"))
                with httpx.Client(verify=trust, trust_env=False) as secure:
                    assert secure.get(secure_url).is_success
                    assert secure.get(secure_url + "/sessions", headers=headers).status_code == 403
                    assert (
                        secure.post(
                            secure_url + "/pair",
                            json={"code": secure_code},
                            headers={"Origin": lan},
                        ).status_code
                        == 403
                    )
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(
                        args=[
                            "--use-fake-device-for-media-stream",
                            "--use-fake-ui-for-media-stream",
                        ]
                    )
                    page = browser.new_page(is_mobile=True, ignore_https_errors=True)
                    page.goto(secure_url)
                    page.get_by_label("Pairing code", exact=True).fill(secure_code)
                    page.get_by_role("button", name="Connect", exact=True).click()
                    mic = page.get_by_role("button", name="Start recording")
                    expect(mic).to_be_visible()
                    assert page.evaluate("window.isSecureContext")
                    page.evaluate("""() => {
                        const start = MediaRecorder.prototype.start;
                        MediaRecorder.prototype.start = function() {
                            this.addEventListener('dataavailable', e => {
                                if (e.data.size) window.hasAudio = true;
                            });
                            start.call(this, 100);
                        };
                    }""")
                    mic.click()
                    finish = page.get_by_role("button", name="Stop and transcribe")
                    expect(finish).to_be_enabled()
                    page.wait_for_function("window.hasAudio")
                    finish.click()
                    expect(page.get_by_label("Message", exact=True)).to_have_value(
                        "Wi-Fi dictation"
                    )
                    check_computer(browser, local_link, page)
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


@pytest.mark.integration
@pytest.mark.parametrize("failure", ["large", "wrong-code"])
def test_desktop_pairing_rejects_invalid_host_response(monkeypatch, failure):
    from reflexio_agent.interfaces import pairing

    address = "http://192.168.1.20:8765"

    def reply(request):
        if failure == "large":
            return httpx.Response(200, stream=httpx.ByteStream(b" " * 513))
        message = json.loads(request.content)["message"]
        sealed = pairing.seal_access(address, "111111", message, "access")
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(sealed).encode()))

    client = httpx.Client(transport=httpx.MockTransport(reply))
    monkeypatch.setattr(pairing.httpx, "Client", lambda **kwargs: client)
    message = "Invalid pairing response" if failure == "large" else "Could not verify host"
    with pytest.raises(ValueError, match=message):
        pairing.pair_desktop(address, "123456")


@pytest.mark.browser
@pytest.mark.e2e
def test_desktop_sharing(tmp_path):
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.2", 0))
            address = "127.0.0.2"
        except OSError:
            if not lan_interfaces():
                pytest.skip("Requires a private IPv4 interface")
            address = next(iter(lan_interfaces()))
    script = f"""
from ipaddress import IPv4Network
from reflexio_agent.interfaces import web
network = "{address}/32" if "{address}" != "127.0.0.2" else "127.0.0.0/8"
web.lan_interfaces = lambda: {{"{address}": IPv4Network(network)}}
web.advertise = lambda *_: None
import segno, os
from pathlib import Path
original = segno.make_qr
def capture(value):
    (Path(os.environ["REFLEXIO_HOME"]) / "qr").write_text(value)
    return original(value)
segno.make_qr = capture
web.serve(0,True,"",manage_sharing=True,on_ready=lambda _:print("ready",flush=True))
"""
    for restart in (False, True):
        with (
            subprocess.Popen(
                [sys.executable, "-c", script],
                stdout=subprocess.PIPE,
                text=True,
                env={**os.environ, "REFLEXIO_HOME": str(tmp_path)},
            ) as proc,
            httpx.Client(trust_env=False) as client,
        ):
            try:
                assert proc.stdout
                assert any(line.strip() == "ready" for line in proc.stdout)
                local, key = (tmp_path / ".internal/state/service.url").read_text().split("/#")
                host = {"Origin": local, "Authorization": "Bearer " + key}

                def change(action, local=local, host=host, **extra):
                    response = client.post(
                        local + "/sharing", headers=host, json=dict(action=action, **extra)
                    )
                    response.raise_for_status()
                    return response.json()

                state = client.get(local + "/sharing", headers=host).json()
                assert state["enabled"] == restart
                if not restart:
                    with sync_playwright() as pw:
                        browser = pw.chromium.launch()
                        page = browser.new_page()
                        page.goto(local + "/#" + key)
                        devices = page.locator("#sidebarDevices")
                        expect(page.locator(".sidebar-account .account-name")).to_be_hidden()
                        expect(page.locator("#sidebarDevices + #sidebarDashboard")).to_be_visible()
                        devices.click()
                        expect(page.locator("#devicesPage")).to_be_visible()
                        page.locator("#back").click()
                        expect(devices).to_be_focused()
                        devices.click()
                        toggle = page.locator("#shareNetwork")
                        expect(toggle).not_to_be_checked()
                        toggle.click()
                        expect(page.locator("#shareLinks img")).to_be_visible()
                        shown = page.locator("#shareCode")
                        expect(shown).not_to_be_empty()
                        before = shown.inner_text()
                        page.locator("#rotateCode").click()
                        expect(shown).not_to_have_text(before)
                        state = client.get(local + "/sharing", headers=host).json()
                        assert shown.inner_text().replace(" ", "") == state["code"]
                        qr = (tmp_path / "qr").read_text()
                        phone = browser.new_page(
                            viewport={"width": 390, "height": 844}, is_mobile=True
                        )
                        phone.goto(qr)
                        assert "#" not in phone.url
                        expect(phone.locator("#code")).to_have_value(state["links"][0]["match"])
                        assert not phone.evaluate("sessionStorage.access")
                        phone.get_by_role("button", name="Confirm", exact=True).click()
                        expect(phone.get_by_label("Message", exact=True)).to_be_visible()
                        phone.locator("#agentHost").click(timeout=5000)
                        expect(phone.locator("#machineStatus")).to_have_text("Connected")
                        expect(phone.locator("#shareNetwork")).to_be_hidden()
                        replay = browser.new_page()
                        replay.goto(qr)
                        replay.get_by_role("button", name="Confirm", exact=True).click()
                        expect(replay.locator("#feedback")).to_contain_text("expired")
                        replay.get_by_text("Enter a code manually").click()
                        expect(replay.locator("#code")).to_be_editable()
                        browser.close()
                lan = state["links"][0]["url"]
                assert state["links"][0]["qr"].startswith("data:image/png;base64,")
                code = change("rotate")["code"]

                def pair(value, lan=lan):
                    return client.post(lan + "/pair", headers={"Origin": lan}, json={"code": value})

                assert pair(state["code"]).status_code == 403
                first, second = [
                    {"Origin": lan, "Authorization": "Bearer " + pair(code).json()["access"]}
                    for _ in range(2)
                ]
                assert client.get(lan + "/sharing", headers=first).status_code == 403
                assert (
                    client.post(
                        lan + "/sharing", headers=first, json={"action": "disable"}
                    ).status_code
                    == 403
                )
                label = client.post(
                    lan + "/device-presence", headers=first, json={"id": "b" * 32}
                ).json()["code"]
                assert change("disconnect", code=label)["code"] != code
                assert client.get(lan + "/sessions", headers=first).status_code == 403
                assert client.get(lan + "/sessions", headers=second).status_code == 200
                if restart:
                    assert not change("disable")["enabled"]
                    with pytest.raises(httpx.ConnectError):
                        client.get(lan + "/")
                    change("enable")
                    assert client.get(lan + "/sessions", headers=second).status_code == 403
                    change("disable")
            finally:
                proc.terminate()


@pytest.mark.unit
def test_invitations_expire_and_are_single_use(monkeypatch):
    from reflexio_agent.interfaces import pairing

    invites = pairing.Invitations()
    now = 10
    monkeypatch.setattr(pairing.time, "monotonic", lambda: now)
    token = invites.issue("one")
    assert invites.issue("one") == token
    assert not invites.consume("other", token)
    assert not invites.consume("one", None)
    assert invites.consume("one", token)
    assert not invites.consume("one", token)
    second = invites.issue("one")
    now += 300
    assert not invites.consume("one", second)
    new = invites.issue("one")
    assert new != second
    invites.clear()
    assert not invites.consume("one", new)
