import os
import socket
import subprocess
import sys

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

from reflexio_agent.interfaces.web import lan_interfaces

HOST = """
from ipaddress import IPv4Network
from threading import Event
from playwright.sync_api import TimeoutError as FrameTimeout
from reflexio_agent.interfaces import web
from reflexio_agent.tools import browser
requested = Event()
class ObservableRequests(web.BrowserRequests):
    def take(self, *args):
        accepted = super().take(*args)
        if accepted:
            requested.set()
        return accepted
web.BrowserRequests = ObservableRequests
suffix = "/32" if address != "127.0.0.2" else "/8"
web.lan_interfaces = lambda: {address: IPv4Network(address + suffix, strict=False)}
web.advertise = lambda *_: None
browser.display_available = lambda: False
async def fixture(*args):
    return 200, {"content-type":"text/html"}, b'''<body style="margin:0">
    <button style="width:100%;height:100%" onpointerdown="startTime=Date.now()"
    onpointerup="this.textContent+=Date.now()-startTime>400?' held':' tapped'"
    onpointermove="if(event.buttons)this.dataset.drag='yes'"
    onclick="if(this.dataset.drag)this.textContent+=' dragged'">Fixture</button></body>'''
browser.fetch_resource = fixture
def scripted_turn(session, text, *args, capabilities, **kwargs):
    session.add("fixture", "started", {})
    session.add("fixture", "user", text)
    def prompt(action, site, pump, **extra):
        capabilities.browser_prompt(action, site, lambda:None, pump, **extra)
    tab = browser.Browser(["https://example.org"],prompt=prompt,remote=capabilities.remote_browser)
    try:
        tab.act({"op":"open","url":"https://example.org"})
        if text == "Request the tab":
            capabilities.browser_offer("https://example.org")
            assert requested.wait(15)
            assert capabilities.browser_offer("")
            # The viewer should recover from a slow initial capture without
            # a second control request or replaying any input.
            command = tab.target.command
            def slow_frame(action, *args):
                assert action == "frame"
                tab.target.command = command
                raise FrameTimeout("Capture timed out")
            tab.target.command = slow_frame
        result, _ = tab.act({"op":"verify"})
        session.add("fixture", "assistant", "Resumed " + result)
    except ValueError as exc:
        session.add("fixture", "assistant", str(exc))
    finally:
        tab.close()
        session.add("fixture", "finished", "complete")
web.send = scripted_turn
web.serve(0, True, "", lan=True)
"""


@pytest.mark.browser
@pytest.mark.e2e
def test_phone_handoff(tmp_path):
    with socket.socket() as probe:
        try:
            address = "127.0.0.2"
            probe.bind((address, 0))
        except OSError:
            if not lan_interfaces():
                pytest.skip("Requires a private IPv4 interface")
            address = next(iter(lan_interfaces()))
    with subprocess.Popen(
        [sys.executable, "-c", f"address={address!r}\n" + HOST],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "REFLEXIO_HOME": str(tmp_path)},
    ) as proc:
        try:
            assert proc.stdout
            for line in proc.stdout:
                if "Pair code:" in line:
                    code = line.split()[-1].replace("-", "")
                    break
            else:
                pytest.fail("No pairing code")
            local = (tmp_path / ".internal/state/service.url").read_text().split("/#")[0]
            lan = local.replace("127.0.0.1", address)
            with sync_playwright() as pw, httpx.Client(trust_env=False) as client:
                browser = pw.chromium.launch()
                page = browser.new_page(
                    viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
                )
                page.set_default_timeout(10000)
                page.on("pageerror", lambda error: print(error))
                # Send the first message while the new device is still registering.
                presence = []
                page.route("**/device-presence", presence.append)
                page.goto(lan)
                page.get_by_label("Pairing code", exact=True).fill(code)
                page.get_by_role("button", name="Connect", exact=True).click()

                def send(request=False):
                    page.get_by_label("Message", exact=True).fill(
                        "Request the tab" if request else "Show fixture"
                    )
                    with page.expect_request("**/send"):
                        page.get_by_role("button", name="Send", exact=True).click()
                    if request:
                        assert not page.evaluate("sessionStorage.reflexioConnection")
                        for pending in presence:
                            pending.continue_()
                        page.unroute("**/device-presence")
                        page.wait_for_function("!!sessionStorage.reflexioConnection")
                        page.get_by_text("Request control", exact=True).tap()
                    page.get_by_text("Take control", exact=True).wait_for()

                send(request=True)
                with page.expect_request("**/browser-handoff") as request:
                    page.get_by_text("Take control", exact=True).tap()
                body = request.value.post_data_json
                assert isinstance(body, dict)
                other = client.post(
                    lan + "/pair", headers={"Origin": lan}, json={"code": code}
                ).json()["access"]

                def post(key, action):
                    return client.post(
                        lan + "/browser-handoff",
                        headers={"Origin": lan, "Authorization": "Bearer " + key},
                        json={**body, "action": action},
                    ).status_code

                for action in ("frame", "resume", "decline", "release"):
                    assert post(other, action) == 403
                key = page.evaluate("sessionStorage.access")
                assert post(key, "down") == 409
                assert post(key, "evaluate") == 409
                img = page.locator(".verification img")
                expect(img).to_have_attribute("alt", "https://example.org")
                dialog = page.locator(".verification")
                for label in (
                    "Zoom",
                    "Pan",
                    "Interact",
                    "Fit",
                    "Scroll down",
                    "Scroll up",
                ):
                    dialog.get_by_role("button", name=label, exact=True).tap()

                # A slow release must not deactivate a newly reopened viewer.
                held = []

                def delay_release(route):
                    if route.request.post_data_json.get("action") == "release":
                        held.append(route)
                    else:
                        route.continue_()

                page.route("**/browser-handoff", delay_release)
                with page.expect_request(
                    lambda r: (
                        r.url.endswith("/browser-handoff")
                        and (r.post_data_json or {}).get("action") == "release"
                    )
                ):
                    dialog.get_by_role("button", name="Close", exact=True).tap()
                take = page.get_by_text("Take control", exact=True)
                expect(take).to_be_disabled(timeout=1500)
                held[0].continue_()
                page.unroute("**/browser-handoff", delay_release)
                take.tap()
                expect(img).to_have_attribute("alt", "https://example.org")
                img.tap()
                expect(dialog.get_by_role("button", name="Resume")).to_be_enabled()
                box = img.bounding_box()
                assert box
                x, y = box["x"] + 60, box["y"] + 60
                page.mouse.move(x, y)

                def pointer_down(response):
                    if response.url.endswith("/browser-handoff"):
                        payload = response.request.post_data_json
                        return isinstance(payload, dict) and payload.get("action") == "down"
                    return False

                with page.expect_response(pointer_down):
                    page.mouse.down()
                page.wait_for_timeout(700)
                assert post(key, "resume") == 409
                page.mouse.move(x + 80, y)
                page.mouse.up()
                dialog.get_by_role("button", name="Resume", exact=True).click()
                expect(page.locator("body")).to_contain_text("Fixture tapped held dragged")
                assert post(key, "frame") == 403
                send()
                page.get_by_text("Decline", exact=True).click()
                expect(page.locator("body")).to_contain_text("Browser request declined.")
                browser.close()
        finally:
            proc.terminate()


@pytest.mark.unit
def test_manual_tab_fails_closed():
    from concurrent.futures import Future
    from unittest.mock import Mock

    from reflexio_agent.interfaces.manual_tab import ManualTab

    page = Mock(url="https://example.org/start", viewport_size={"width": 100, "height": 50})
    tab = ManualTab("phone", "https://example.org", page)
    tab.execute("down", 1, 1)
    page.mouse.move.assert_called_once_with(99, 49)
    tab.last_seen = -10
    tab.pump()
    page.mouse.up.assert_called_once()
    for args in [{"action": "move", "x": -1, "y": 0}, {"action": "down", "x": 0, "y": 1.01}]:
        with pytest.raises(ValueError):
            tab.submit(args)
    for _ in range(2):
        expired = Future()
        expired.cancel()
        tab.commands.put(("down", 0, 0, expired))
    with pytest.raises(ValueError):
        tab.submit({"action": "frame"})
    tab.pump()
    tab.pump()
    page.mouse.down.assert_called_once()
    frame = Future()

    def navigate(**kwargs):
        page.url = "https://other.example/"
        return b"hidden"

    page.screenshot.side_effect = navigate
    tab.commands.put(("frame", 0, 0, frame))
    with pytest.raises(ValueError, match="site changed"):
        tab.pump()
    with pytest.raises(ValueError):
        frame.result()
