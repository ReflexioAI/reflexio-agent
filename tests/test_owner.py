"""Real TLS listener and Chromium WebAuthn ceremonies with disposable credentials."""

import http.client
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
from contextlib import contextmanager

import pytest
from playwright.sync_api import expect, sync_playwright


@contextmanager
def service(folder, origin, *flags, setup="", demo=True):
    with subprocess.Popen(
        [
            sys.executable,
            "-c",
            setup + "\nfrom reflexio_agent.cli import agent_main; agent_main()",
            "service",
            "start",
            *(["--demo"] if demo else []),
            "--port",
            "0",
            *flags,
        ],
        env={
            **os.environ,
            "REFLEXIO_HOME": str(folder / "profile"),
            "REFLEXIO_OWNER_ORIGIN": origin,
            "REFLEXIO_OWNER_TLS": str(folder),
        },
        stdout=subprocess.PIPE,
        text=True,
    ) as host:
        try:
            assert host.stdout
            link = host.stdout.readline().split()[-1]
            if "--local-only" not in flags:
                assert (
                    host.stdout.readline().strip() == f"Owner sign-in configured at {origin}/owner"
                )
            if os.getenv("REFLEXIO_OWNER_UPLINK"):
                time.sleep(0.6)
            yield link
        finally:
            host.terminate()


@pytest.mark.integration
def test_local_only_disables_owner_listener(tmp_path, endpoint, monkeypatch):
    # No TLS files exist. Local-only must ignore both listener and uplink.
    monkeypatch.setenv("REFLEXIO_OWNER_UPLINK", "127.0.0.1:1")
    with service(tmp_path, endpoint, "--local-only") as link:
        assert link.startswith("http://127.0.0.1:")
        import httpx

        origin, token = link.split("#")
        with httpx.Client(
            base_url=origin, headers={"Authorization": "Bearer " + token}, trust_env=False
        ) as client:
            assert "owner" not in client.get("/sharing").json()


def authenticate(page, credential=None):
    cdp = page.context.new_cdp_session(page)
    cdp.send("WebAuthn.enable")
    auth = cdp.send(
        "WebAuthn.addVirtualAuthenticator",
        {
            "options": {
                "protocol": "ctap2",
                "transport": "internal",
                "hasResidentKey": True,
                "hasUserVerification": True,
                "isUserVerified": True,
                "automaticPresenceSimulation": True,
            }
        },
    )
    if credential:
        cdp.send("WebAuthn.addCredential", {**auth, "credential": credential})
    return lambda: cdp.send("WebAuthn.getCredentials", auth)["credentials"][0]


@pytest.fixture(params=["direct", "relay"])
def route(request, tmp_path, monkeypatch, endpoint):
    monkeypatch.delenv("REFLEXIO_OWNER_BIND", raising=False)
    if request.param == "direct":
        monkeypatch.delenv("REFLEXIO_OWNER_UPLINK", raising=False)
        monkeypatch.delenv("REFLEXIO_OWNER_PORT", raising=False)
        yield None
        return
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    monkeypatch.setenv("REFLEXIO_OWNER_UPLINK", "127.0.0.1:" + port)
    monkeypatch.setenv("REFLEXIO_OWNER_PORT", "0")
    for name in ["admission", "uplink-ca"]:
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
                "-keyout",
                name + "-key.pem",
                "-out",
                name + ".pem",
                "-subj",
                "/CN=Test",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
            ],
            cwd=tmp_path,
            capture_output=True,
            check=True,
        )
    edge = tmp_path / "edge"
    edge.mkdir()
    for src, dst in [
        ("uplink-ca-key", "key"),
        ("uplink-ca", "cert"),
        ("admission", "admission-ca"),
    ]:
        shutil.copyfile(tmp_path / (src + ".pem"), edge / (dst + ".pem"))
    with subprocess.Popen(
        ["node", "cloud/apps/relay/owner.cjs"],
        env={
            **os.environ,
            "OWNER_TLS": str(edge),
            "OWNER_UPLINK": port,
            "OWNER_PORT": endpoint.rsplit(":", 1)[1],
        },
    ) as proc:
        try:
            yield proc
        finally:
            proc.terminate()


@pytest.fixture
def endpoint(monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    return "https://relay.example.test:" + port


def certificate(tmp_path):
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
            "-keyout",
            "key.pem",
            "-out",
            "cert.pem",
            "-subj",
            "/CN=relay.example.test",
        ],
        cwd=tmp_path,
        capture_output=True,
        check=True,
    )


@pytest.mark.browser
@pytest.mark.e2e
def test_native_owner(tmp_path, monkeypatch):
    certificate(tmp_path)
    monkeypatch.setenv("REFLEXIO_OWNER_PORT", "0")
    monkeypatch.setenv("REFLEXIO_OWNER_BIND", "127.0.0.1")
    monkeypatch.delenv("REFLEXIO_OWNER_UPLINK", raising=False)
    origin = "https://relay.reflexio.ai:9443"
    with service(tmp_path, origin) as link, sync_playwright() as p:
        browser = p.chromium.launch()
        host = browser.new_page()
        host.goto(link)
        host.locator("#sidebarDevices").click(timeout=5000)
        host.evaluate("""() => {
          window.reflexioCreatePasskey = options => new Promise(resolve => {
            window.creation = options;
            window.complete = resolve;
          });
        }""")
        create = host.get_by_role("button", name="Create passkey")
        create.click(timeout=5000)
        expect(host.locator("#ownerDevices button")).to_be_disabled()
        host.wait_for_function("!!window.complete", timeout=5000)
        host.evaluate("document.documentElement.lang = 'fr'")
        host.locator("#devicesNav").click()
        expect(host.locator("#ownerDevices button")).to_be_disabled()
        host.evaluate("document.documentElement.lang = 'en'")
        host.evaluate("window.complete(null)")
        expect(create).to_be_enabled()
        expect(host.get_by_role("button", name="Use browser")).to_be_visible()
        assert len(browser.contexts[0].pages) == 1
        host.route("**/sharing", lambda route: route.fulfill(status=503, json={}))
        host.locator("#devicesNav").click()
        expect(host.locator("#deviceRefreshError")).to_be_visible()
        host.unroute("**/sharing")
        host.locator("#devicesNav").click()
        expect(host.locator("#deviceRefreshError")).to_be_hidden()
        host.route("**/owner/setup", lambda route: route.fulfill(status=503, json={}))
        fallback = host.get_by_role("button", name="Use browser")
        host.evaluate("window.open = () => ({close:() => {}})")
        fallback.click()
        expect(host.locator("#devicesStatus")).to_contain_text("Could not update devices")
        expect(fallback).to_be_enabled()
        host.unroute("**/owner/setup")
        # Browser fallback must not open competing setup tabs or race a retry.
        assert host.get_by_role("button", name="Use browser").evaluate("""button => {
          window.opens = 0;
          window.open = () => {
            window.opens++;
            return {location:{replace:() => {}},close:() => {}};
          };
          button.click();
          button.click();
          return button.disabled && document.querySelector("#ownerDevices button").disabled;
        }""")
        expect(create).to_be_enabled()
        assert host.evaluate("window.opens") == 1
        expect(host.locator("#devicesStatus")).not_to_contain_text("Could not update devices")
        old = host.evaluate("window.creation.challenge")
        create.click()
        host.wait_for_function("old => window.creation.challenge !== old", arg=old, timeout=5000)
        # Simulate the Mac platform credential on Apple's portless origin.
        auth = browser.new_page()
        auth.route(
            "https://relay.reflexio.ai/**",
            lambda r: r.fulfill(content_type="text/html", body="<title>Reflexio</title>"),
        )
        auth.goto("https://relay.reflexio.ai/")
        authenticate(auth)
        response = auth.evaluate(
            """async options => (await navigator.credentials.create({
          publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options)
        })).toJSON()""",
            host.evaluate("window.creation"),
        )
        assert host.evaluate(
            """async challenge => {
          try { await post("/owner/native", {challenge, response:{}}); return false; }
          catch { return true; }
        }""",
            old,
        )
        host.evaluate("result => window.complete(result)", response)
        expect(host.locator("#passkeyLink")).to_contain_text("Passkey ready")
        expect(host.locator("#passkeyLink")).to_contain_text(origin + "/owner")
        expect(create).to_have_count(0)
        expect(host.locator("#ownerDevices")).to_be_empty()
        assert host.evaluate(
            """async response => {
          try {
            await post("/owner/native", {challenge:window.creation.challenge, response});
            return false;
          }
          catch { return true; }
        }""",
            response,
        )
        # An updated last-seen time replaces the row during a slow disconnect.
        device = {"id": "test", "name": "Phone", "label": "TEST", "seen": 100}
        owner = {"origin": origin, "registered": True, "devices": [device]}
        host.route("**/sharing", lambda r: r.fulfill(json={"owner": owner}))
        host.locator("#devicesNav").click()
        host.locator("#ownerDevices summary").click(timeout=5000)
        pending = []
        host.route("**/owner/remove", pending.append)
        disconnect = host.locator("#ownerDevices details > button")
        with host.expect_request("**/owner/remove"):
            disconnect.click()
        device.update(seen=10000, name="Updated phone")
        host.locator("#devicesNav").click()
        expect(host.locator("#ownerDevices")).to_contain_text("Updated phone")
        expect(disconnect).to_be_disabled()
        expect(disconnect).to_have_attribute("aria-busy", "true")
        pending[0].fulfill(status=503, json={})
        expect(disconnect).to_be_enabled()
        expect(disconnect).not_to_have_attribute("aria-busy", "true")
        expect(host.locator("#devicesStatus")).to_contain_text("Could not update devices")
        browser.close()


def check_phone_settings(page, host):
    """Exercise the signed-in phone against the same values seen on the host."""
    page.locator("#sidebarToggle").click()
    page.locator("#sidebarSettings").click()
    page.locator("#alertsNav").click()
    expect(page.locator("#alert-sound")).to_be_checked()
    page.locator("#alert-sound").uncheck()
    expect(page.locator("#alert-sound")).to_be_enabled()
    assert not host.evaluate('async()=> (await post("/notifications",{action:"read"})).prefs.sound')
    page.locator("#assistancePhone").evaluate("button=>button.dataset.native='true'")
    page.locator("#settingsAssistance").click()
    panel = page.locator("#assistance")
    expect(panel.locator("[data-google]")).to_contain_text("Connect on the host")
    assert not page.evaluate('async()=> (await post("/assistance-push",{})).enabled')
    assert (
        host.evaluate("""async()=> (await api("/assistance-push",{
        method:"POST",headers:{"Content-Type":"application/json"},body:"{}"})).status""")
        == 403
    )
    expect(panel.locator("#assistancePhone span")).to_have_text("Off")
    page.route(
        "**/assistance-push",
        lambda route: route.fulfill(json={"enabled": False, "configured": False}),
    )

    def refresh_phone():
        panel.locator("#assistancePhone").evaluate("""button=>{
            button.dataset.enabled="false";
            button.dispatchEvent(new Event("push-status"));
        }""")

    refresh_phone()
    expect(panel.locator("#assistancePhone span")).to_have_text("Host setup needed")
    page.unroute("**/assistance-push")
    refresh_phone()
    expect(panel.locator("#assistancePhone span")).to_have_text("Off")
    enroll = 'async args=>await post("/assistance-push",args)'
    initial = page.evaluate(enroll, dict(token="ab" * 32))
    assert initial["enabled"]
    refresh = dict(token="cd" * 32, refresh=initial["registration"])
    renewed = page.evaluate(enroll, refresh)
    assert renewed["enabled"] and renewed["registration"] != initial["registration"]
    # Let the previous Off query fail after a newer On response is visible.
    page.evaluate("""() => {
        const original = window.fetch;
        window.fetch = (url, ...args) => {
            if (!String(url).endsWith("/assistance-push")) return original(url, ...args);
            window.fetch = original;
            return new Promise((_, reject) => { window.failOldStatus = reject; });
        };
    }""")
    refresh_phone()
    page.wait_for_function("!!window.failOldStatus")
    page.locator("#assistancePhone").evaluate("""button=>{
        button.dataset.enabled="true";
        button.dispatchEvent(new Event("push-status"));
    }""")
    expect(panel.locator("#assistancePhone span")).to_have_text("On")
    persist = panel.locator("[data-persist] input")
    expect(persist).to_be_visible()
    page.evaluate("() => window.failOldStatus(new TypeError('offline'))")
    expect(panel).not_to_contain_text("Refresh to check iPhone delivery.")
    persist.check()
    expect(persist).to_be_enabled()
    assert page.evaluate(enroll, {})["remembered"]
    persist.uncheck()
    expect(persist).to_be_enabled()
    assert not page.evaluate(enroll, {})["remembered"]
    expect(panel.locator("[name=calendar]")).to_be_hidden()
    panel.get_by_text("More options", exact=True).click()
    expect(panel.get_by_text("Remote desktop", exact=True)).to_be_visible()
    panel.get_by_text("Preview", exact=True).click()
    panel.get_by_text("Enable assistance").click()
    expect(panel.locator("[data-mode]")).to_have_text("Enabled")
    assert host.evaluate('async()=> (await post("/assistance",{action:"read"})).mode') == "live"
    expect(panel).to_contain_text("Desktop + iPhone")
    assert panel.evaluate("e=>e.scrollWidth<=e.clientWidth")
    review = """async()=>{
        const {revision}=await post("/assistance",{action:"read"});
        return (await post("/assistance",{action:"review",revision})).hasPhones;
    }"""
    assert host.evaluate(review)
    assert not page.evaluate('async ()=>(await post("/assistance-push",{token:""})).enabled')
    assert not page.evaluate(enroll, dict(token="ef" * 32, refresh=renewed["registration"]))[
        "enabled"
    ]
    assert not host.evaluate(review)
    panel.locator("[data-stop]").click()
    expect(panel.locator("[data-mode]")).to_have_text("Off")
    page.keyboard.press("Escape")
    page.locator("#personalNav").click()
    page.locator("#read-contacts").select_option("ask")
    expect(page.locator("#personalStatus")).to_contain_text("saved")
    assert (
        host.evaluate(
            """async()=> (await post("/access-rules",{group:"personal"})).rules["read:contacts"]"""
        )
        == "ask"
    )
    page.locator("#back").click()
    for path, action in [
        ("/assistance", "poll"),
        ("/assistance", "confirm"),
        ("/assistance", "release"),
        ("/assistance", "push"),
        ("/notifications", "poll"),
        ("/notifications", "task"),
        ("/access-rules", "review"),
    ]:
        assert (
            page.evaluate(
                """async ([path,action])=>{
                const {grant}=await post("/notifications",{action:"read"});
                const response=await api(path,{method:"POST",
                    headers:{"Content-Type":"application/json"},
                    body:JSON.stringify({action,grant})});
                return response.status;
            }""",
                [path, action],
            )
            == 403
        )
    draft = page.locator("#chat textarea")
    draft.fill("/notifications")
    draft.press("Enter")
    expect(page.locator("#chatAlerts [role=status]")).to_contain_text("Host time")
    page.keyboard.press("Escape")
    draft.fill("/settings access")
    draft.press("Enter")
    dialog = page.locator("#settingReview")
    chooser = dialog.get_by_role("combobox", name="Permissions")
    expect(chooser).to_have_value("")
    chooser.select_option("read.contacts")
    expect(dialog).to_contain_text("Access from local chats")
    expect(dialog).not_to_contain_text("Remote desktop")
    expect(dialog.locator("select")).to_be_enabled()
    page.keyboard.press("Escape")
    draft.fill("/settings action-review")
    draft.press("Enter")
    expect(page.locator("#settingReview")).to_contain_text("Settings → General → Action review")
    expect(page.locator("#settingReview select")).to_have_count(0)
    expect(page.locator("#settingReview")).to_contain_text("Remote desktop")
    page.keyboard.press("Escape")
    draft.fill("/setup")
    draft.press("Enter")
    expect(page.locator("#settingReview")).to_contain_text("Remote desktop")
    expect(page.locator("#settingReview .setup-guide")).to_have_count(1)
    page.locator("#settingReview").get_by_role("button", name="Notifications", exact=True).click()
    expect(page.locator("#chatAlerts [role=status]")).to_contain_text("Host time")
    page.keyboard.press("Escape")


@pytest.mark.browser
@pytest.mark.e2e
def test_owner_access(tmp_path, endpoint, route):
    origin = endpoint
    certificate(tmp_path)
    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=["--host-resolver-rules=MAP relay.example.test 127.0.0.1", "--no-proxy-server"]
        )
        client = browser.new_context(
            ignore_https_errors=True,
            viewport={"width": 390, "height": 844},
            user_agent="Mobile Safari (iPhone)",
        )
        page = client.new_page()
        push = (
            "from reflexio_agent.interfaces import apple_push; apple_push.configured=lambda: True"
        )
        with service(tmp_path, origin, "--host-commands", setup=push) as link:
            host = browser.new_page(ignore_https_errors=True)
            host.goto(link)
            host.locator("#sidebarSettings").click()
            host.locator("#devicesNav").click()
            with host.expect_popup(timeout=5000) as popup:
                host.get_by_text("Create passkey", exact=True).click(timeout=5000)
            setup = popup.value
            # A second local setup attempt supersedes the first, even if the
            # previous tab remains open. A ticket must never stay in history.
            expect(setup).to_have_url(origin + "/owner")
            fresh = host.evaluate('async () => (await post("/owner/setup", {})).url')
            setup.locator("#unlock").click()
            expect(setup.get_by_role("status")).to_contain_text("start setup again")
            setup.goto("about:blank")
            setup.goto(fresh)
            expect(setup).to_have_url(origin + "/owner")
            setup.context.set_offline(True)
            setup.context.set_offline(False)
            expect(setup.locator("#unlock")).to_have_text("Create passkey")
            read = authenticate(setup)
            setup.locator("#unlock").click()
            expect(setup).to_have_url(origin + "/")
            credential = read()
            authenticate(page, credential)
            page.goto(origin + "/owner")
            expect(page.get_by_role("status")).to_contain_text(
                "On the computer running Reflexio, go to Settings → Devices → Create passkey"
            )
            page.route(
                "**/usage",
                lambda r: r.fulfill(json={"provider": "openai", "status": "unconfigured"}),
            )
            page.get_by_text("Connect with passkey").click(timeout=5000)
            expect(page).to_have_url(origin + "/")
            page.wait_for_function("() => { try { return workspace } catch { return false } }")
            expect(page.locator("#hostSetup")).to_be_visible()
            expect(page.locator("#setupProvider")).to_be_hidden()
            page.unroute("**/usage")
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            expect(page.locator("#examplePrompt")).to_be_visible()
            assert page.evaluate('async()=> (await api("/devices")).status') == 403
            assert page.evaluate('async()=> (await api("/models")).status') == 200
            for path in [
                "/owner/native",
                "/owner/setup",
                "/pair",
                "/local-start",
                "/device-access",
                "/sharing",
            ]:
                assert (
                    page.evaluate(
                        """async path => (await api(path, {
                    method:"POST",headers:{"Content-Type":"application/json"},body:"{}"
                })).status""",
                        path,
                    )
                    == 403
                )
            if route is not None:
                # Three simultaneous page loads use more than the 12 idle
                # uplinks. All assets and workspace bootstrap must survive.
                tabs = [client.new_page() for _ in range(3)]
                for tab in tabs:
                    tab.goto(origin + "/owner", wait_until="commit")
                for tab in tabs:
                    expect(tab).to_have_url(origin + "/", timeout=15000)
                    tab.wait_for_function(
                        "() => { try { return workspace } catch { return false } }"
                    )
                    expect(tab.get_by_label("Message", exact=True)).to_be_visible()
                    tab.close()
            draft = page.get_by_label("Message", exact=True)
            assert page.evaluate("hostCommandsEnabled && !canReviewCommands()")
            assert page.evaluate("features.task_host") == (sys.platform in {"darwin", "linux"})
            if route is None and sys.platform in {"darwin", "linux"}:
                check_phone_settings(page, host)
            page.evaluate("""async () => await post("/appearance", {theme:"dark"})""")
            draft.fill("Hello from my phone")
            page.get_by_role("button", name="Send", exact=True).click(timeout=8000)
            expect(
                page.get_by_text("Offline demo: Hello from my phone", exact=True)
            ).to_be_visible()
            for command in ["/apply example", "/undo example"]:
                assert (
                    page.evaluate(
                        """async text => (await api("/send", {
                    method:"POST",headers:{"Content-Type":"application/json"},
                    body:JSON.stringify({id: session.id, text})
                })).status""",
                        command,
                    )
                    == 403
                )
            draft.fill("Keep this unsent")
            page.wait_for_function("Object.values(localStorage).includes('Keep this unsent')")
            client.set_offline(True)
            status = page.locator("#connectionStatus")
            expect(status).to_contain_text("Waiting for a connection")
            expect(status.get_by_role("button")).to_be_hidden()
            expect(draft).to_have_value("Keep this unsent")
        with service(tmp_path, origin, "--no-host-commands") as link:
            page.route("**/owner/begin", lambda r: r.abort(), times=1)
            client.set_offline(False)
            expect(status).to_be_hidden(timeout=15000)
            expect(draft).to_have_value("Keep this unsent")
            assert page.evaluate('async()=> (await api("/models")).status') == 200
            assert page.evaluate("!hostCommandsEnabled && !features.task_host")
            expect(page.locator("#openTasks")).to_be_hidden()
            expect(page.locator("#terminalMode")).to_be_disabled()
            page.close()
            page = client.new_page()
            # A dropped request or reply during resume must not make a
            # remembered device sign in interactively or lose its draft.
            page.add_init_script("""
                if (location.pathname === "/owner" && !sessionStorage.lostReply) {
                    const send = window.fetch;
                    window.fetch = async (...args) => {
                        const response = await send(...args);
                        if (args[0] === "/owner/finish" && response.ok) {
                            window.fetch = send;
                            await response.arrayBuffer();
                            sessionStorage.lostReply = "yes";
                            throw new TypeError("Lost sign-in response");
                        }
                        return response;
                    };
                }
            """)
            page.goto(origin + "/owner")
            expect(page).to_have_url(origin + "/")
            assert page.evaluate("sessionStorage.lostReply") == "yes"
            page.route("**/owner/begin", lambda r: r.abort(), times=2)
            page.goto(origin + "/owner")
            expect(page.locator("#unlock")).to_have_text("Try again")
            page.locator("#unlock").click()
            expect(page).to_have_url(origin + "/")
            expect(page.get_by_label("Message", exact=True)).to_have_value("Keep this unsent")
            expect(page.get_by_text("Offline demo: Hello from my phone", exact=True)).to_have_count(
                1
            )
            assert page.evaluate("document.documentElement.dataset.theme") == "dark"
            token = page.evaluate("sessionStorage.access")
            host.goto(link)
            host.locator("#sidebarSettings").click()
            host.locator("#devicesNav").click()
            rows = host.locator("#ownerDevices details > button")
            expect(rows).to_have_count(2)
            host.locator("#ownerDevices summary").last.click()
            rows.last.click()
            expect(rows).to_have_count(1)
            # Polling can independently navigate the revoked tab to sign-in.
            # Check the bearer outside that tab and reconnect in a new one.
            page.close()
            page = client.new_page()
            page.goto(origin + "/owner")
            expect(page.locator("#unlock")).to_have_text("Connect with passkey", timeout=12000)
            rejected = page.evaluate(
                """async token => (await fetch("/models",{
                    headers:{Authorization:"Bearer "+token}
                })).status""",
                token,
            )
            assert rejected == 401
            setup.goto(origin + "/owner")
            expect(setup).to_have_url(origin + "/")
            setup.wait_for_function("typeof api === 'function'")
            # A reused tunnel must use the current request's bearer, not the
            # viewer resolved for an earlier GET on the same connection.
            context = ssl.create_default_context(cafile=str(tmp_path / "cert.pem"))
            context.check_hostname = False
            authority = origin.removeprefix("https://")
            conn = http.client.HTTPSConnection(
                "127.0.0.1", int(authority.split(":")[1]), context=context, timeout=5
            )
            # Invalid request lengths must close the tunnel before it can be reused.
            for size in ("0", "32769", "02"):
                conn.request(
                    "POST",
                    "/owner/begin",
                    b"{}",
                    {
                        "Host": authority,
                        "Origin": origin,
                        "Content-Type": "application/json",
                        "Content-Length": size,
                    },
                )
                rejected = conn.getresponse()
                assert rejected.status == 400
                rejected.read()
                assert conn.sock is None
            token = setup.evaluate("sessionStorage.access")
            alternate = browser.new_page(ignore_https_errors=True)
            alternate.goto(origin + "/owner")
            authenticate(alternate, credential)
            alternate.locator("#unlock").click()
            expect(alternate).to_have_url(origin + "/")
            second_token = alternate.evaluate("sessionStorage.access")
            alternate.close()
            headers = {"Host": authority, "Authorization": "Bearer " + token}
            conn.request("GET", "/models", headers=headers)
            response = conn.getresponse()
            assert response.status == 200
            response.read()
            assert conn.sock is not None
            conn.request(
                "POST",
                "/owner/disconnect",
                "{}",
                {
                    **headers,
                    "Authorization": "Bearer " + second_token,
                    "Origin": origin,
                    "Content-Type": "application/json",
                },
            )
            response = conn.getresponse()
            assert response.status == 200
            response.read()
            conn.close()
            setup.close()
            # Cancelling the platform prompt leaves sign-in available and never
            # revives the previous token.
            page.evaluate("""() => {
                navigator.credentials.get = async () => {
                    throw new DOMException("Cancelled", "NotAllowedError");
                };
            }""")
            page.locator("#unlock").click()
            expect(page.get_by_role("status")).to_contain_text("Couldn’t sign in")
            expect(page.get_by_role("status")).to_contain_text("device passcode")
            expect(page.locator("#unlock")).to_be_enabled()
            assert not page.evaluate("sessionStorage.access")
            retry = browser.new_page(ignore_https_errors=True, locale="en-US")
            retry.add_init_script("""
                const realOpen = indexedDB.open.bind(indexedDB);
                window.opens = 0;
                indexedDB.open = (...args) => {
                    if (++window.opens === 1) throw new DOMException("Storage unavailable");
                    return realOpen(...args);
                };
                navigator.credentials.get = async () => {
                    throw new DOMException("Cancelled", "NotAllowedError");
                };
            """)
            retry.goto(origin + "/owner")
            expect(retry.get_by_role("status")).to_contain_text("Check your connection")
            expect(retry.locator("#unlock")).to_have_text("Try again")
            retry.locator("#unlock").click()
            expect(retry.locator("#unlock")).to_have_text("Connect with passkey")
            retry.locator("#unlock").click()
            expect(retry.get_by_role("status")).to_contain_text("Couldn’t sign in")
            assert retry.evaluate("window.opens") == 2
            retry.close()
            busy = browser.new_page(ignore_https_errors=True, locale="es-ES")
            busy.route("**/owner/begin", lambda route: route.fulfill(status=503, body="{}"))
            busy.goto(origin + "/owner")
            expect(busy.get_by_role("status")).to_have_text("Reconectando…")
            expect(busy.locator("#unlock")).to_have_text("Reintentar")
            busy.close()
            expired = client.new_page()
            expired.goto(origin + "/owner#expired")
            expired.locator("#unlock").click()
            expect(expired.get_by_role("status")).to_contain_text("start setup again")
        browser.close()


@pytest.mark.unit
def test_owner_rejections_and_replay(tmp_path):
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from fido2.utils import websafe_encode

    from reflexio_agent.interfaces.devices import DevicePresence
    from reflexio_agent.interfaces.owner import Owner

    devices = DevicePresence()
    with pytest.raises(ValueError):
        Owner(tmp_path / "owner.json", "http://insecure.example", devices)
    owner = Owner(tmp_path / "owner.json", "https://example.test:443", devices)
    assert owner.origin == "https://example.test"
    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    args = {"key": websafe_encode(key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))}
    for mode in ("create", "resume", "sign", "unknown"):
        with pytest.raises(ValueError):
            owner.begin(dict(args, mode=mode))
    url = owner.setup()["url"]
    request = dict(args, mode="create", ticket=url.split("#")[1])
    nonce = owner.begin(request)["nonce"]
    with pytest.raises(ValueError):
        owner.begin(request)
    with pytest.raises(ValueError):
        owner.finish({"nonce": nonce, "signature": ""}, "")
    with pytest.raises(KeyError):
        owner.finish({"nonce": nonce, "signature": ""}, "")
    owner.save(credential="test")
    with pytest.raises(ValueError):
        owner.setup()
    with pytest.raises(ValueError):
        Owner(tmp_path / "owner.json", "https://other.example", devices)
    viewer, connection = devices.owner_session()
    assert not devices.computer_grant("https", connection, viewer)
    owner.save(devices={"example": {"name": "Test", "seen": 1}})
    owner.viewers["example"] = viewer, connection
    devices.phone_push(connection, "ab" * 32)
    owner.sessions["old"] = ("example", 0)
    owner.sessions["new"] = ("example", time.monotonic() + 900)
    assert not owner.active("old")
    assert owner.active("new") == (viewer, "EXAMPLE")
    assert devices.paired("https", viewer)
    assert devices.phone_push(connection) == "ab" * 32
    owner.remove("example")
    assert not owner.active("new")
    assert not devices.paired("https", viewer)
    assert not devices.phone_push(connection)
    viewer, connection = devices.owner_session(computer=True)
    assert devices.computer_grant("https", connection, viewer)
    devices.forget_owner(viewer)
    assert not devices.computer_grant("https", connection, viewer)
    owner.pending = {str(i): (time.monotonic() + 10, "sign") for i in range(96)}
    with pytest.raises(BlockingIOError):
        owner.begin(dict(args, mode="sign"))
    import hashlib

    identity = hashlib.sha256(
        key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    ).hexdigest()
    owner.save(devices={identity: {"name": "Test", "seen": 1}})
    assert owner.begin(dict(args, mode="resume"))["nonce"]
    with pytest.raises(ValueError):
        Owner(tmp_path / "ip.json", "https://127.0.0.1", devices)
    owner.file.write_text("[]")
    with pytest.raises(ValueError):
        Owner(owner.file, owner.origin, devices)


@pytest.mark.integration
def test_reset_only_removes_owner_record(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from filelock import FileLock

    from reflexio_agent.configuration.storage import internal
    from reflexio_agent.interfaces.owner import reset_access

    record = internal(tmp_path, "appearance").parent / "owner.json"
    note = tmp_path / "notes.md"
    note.write_text("keep")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    with pytest.raises(SystemExit, match="terminal"):
        reset_access(tmp_path)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    real = type(record).is_file
    monkeypatch.setattr(type(record), "is_file", lambda p: str(p) == "/usr/bin/sudo" or real(p))
    with pytest.raises(SystemExit, match="not configured"):
        reset_access(tmp_path)
    record.write_text("{}")
    with FileLock(internal(tmp_path, "service.lock")), pytest.raises(SystemExit, match="Stop"):
        reset_access(tmp_path)
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    with pytest.raises(SystemExit, match="Cancelled"):
        reset_access(tmp_path)
    monkeypatch.setattr("builtins.input", lambda prompt: "RESET")
    monkeypatch.setattr(subprocess, "run", lambda args: SimpleNamespace(returncode=1))
    with pytest.raises(SystemExit, match="authentication failed"):
        reset_access(tmp_path)
    assert record.exists()
    monkeypatch.setattr(subprocess, "run", lambda args: SimpleNamespace(returncode=0))
    reset_access(tmp_path)
    assert not record.exists()
    assert note.read_text() == "keep"


@pytest.mark.unit
def test_bridge_unreachable_retries_without_creating_a_session(monkeypatch):
    import asyncio

    from reflexio_agent.interfaces import owner_bridge

    waits = []

    async def unavailable(*args, **kwargs):
        raise OSError

    async def pause(delay):
        waits.append(delay)
        if len(waits) == 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "open_connection", unavailable)
    monkeypatch.setattr(asyncio, "sleep", pause)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(owner_bridge.slot("localhost", 0, None, None))
    assert waits == [1, 2, 4]


@contextmanager
def desktop_clients(tmp_path, endpoint, *, extra=""):
    from pathlib import Path

    origin = endpoint
    certificate(tmp_path)
    icon = Path("src/reflexio_agent/interfaces/assets/app-icon.png")
    fake = f"""
import time
from pathlib import Path
from types import SimpleNamespace
from reflexio_agent.interfaces import owner, private_desktop as desk, web
web.operating_system = lambda: "macOS"
desk.mac_control.desktop_locked = lambda: False
root = Path({str(tmp_path)!r})
def owner_time():
    return time.monotonic() + (600 if (root/"aged").exists() else 0)
owner.time = SimpleNamespace(monotonic=owner_time, time=time.time)
desk.readiness = lambda: "capture" if (root/"missing").exists() else "ready"
class Display:
    def __init__(self, *, all_displays):
        self.layout = [1,2] if all_displays else [1]
    previous_digest = None
    def check(self):
        if (root/"interrupt").exists(): raise InterruptedError
        if (root/"takeover").exists(): raise desk.ControlStopped("local")
    def capture(self): return Path({str(icon.resolve())!r}).read_bytes()
    def perform(self,command, **kwargs):
        with (root/"input").open("a") as log: log.write(command["kind"]+"\\n")
desk.MacDisplay=Display
if (root/"provider").exists():
    import os
    from reflexio_agent.core import engine
    os.environ["REFLEXIO_PROVIDER"]="openai"
    def read(*args):
        with (root/"lookups").open("a") as log: log.write("read\\n")
        for _ in range(600):
            if (root/"allow").exists(): return "sample-key"
            time.sleep(.05)
        raise TimeoutError
    engine.credential = read
    ask = engine.Requests.ask
    def offline(self,*args,**kwargs):
        self.demo=True
        return ask(self,*args,**kwargs)
    engine.Requests.ask=offline
"""
    with (
        sync_playwright() as p,
        service(
            tmp_path,
            origin,
            "--host-commands",
            setup=fake + extra,
            demo=not (tmp_path / "provider").exists(),
        ) as link,
    ):
        browser = p.chromium.launch(
            args=["--host-resolver-rules=MAP relay.example.test 127.0.0.1", "--no-proxy-server"]
        )
        host = browser.new_page()
        host.goto(link)
        host.locator("#chat textarea").fill("Unsent")
        host.locator("#openSearch").click()
        host.locator("#searchQuery").fill("/remote")
        results = host.get_by_role("listbox", name="Search results")
        expect(results.get_by_role("option").filter(has_text="/remote")).to_have_count(0)
        expect(results.get_by_role("option", selected=True)).to_contain_text("/devices")
        host.locator("#searchQuery").press("Enter")
        expect(host.locator("#chat textarea")).to_have_value("Unsent")
        expect(host.locator("#devicesPage")).to_be_visible()
        before = host.evaluate("async () => (await (await api('/sharing')).json()).owner")
        assert before["devices"] == [] and "desktop" not in before
        enroll = host.evaluate('async () => (await post("/owner/setup",{})).url')
        phone = browser.new_page(
            ignore_https_errors=True,
            viewport={"width": 390, "height": 844},
            has_touch=True,
            user_agent="Mobile (iPhone)",
        )
        authenticate(phone)
        requests = []
        phone.on("request", lambda request: requests.append(request.resource_type))
        sign_in = phone.goto(enroll)
        assert sign_in and sign_in.headers["content-encoding"] == "gzip"
        phone.locator("#unlock").click()
        expect(phone).to_have_url(origin + "/")
        phone.wait_for_function("() => typeof workspace !== 'undefined' && workspace")
        assert "script" not in requests and "stylesheet" not in requests
        yield host, phone, icon
        browser.close()


def hold_desktop_reply(phone, action):
    phone.evaluate(
        """action => {
        const send = window.fetch;
        window.deliverReply = null;
        window.fetch = async (...args) => {
            const result = await send(...args);
            if (args[0] === "/private-desktop" && JSON.parse(args[1].body).action === action) {
                window.fetch = send;
                await new Promise(done => { window.deliverReply = done; });
            }
            return result;
        };
    }""",
        action,
    )


def switch_app(phone, hidden):
    phone.evaluate(
        """hidden => {
        if (hidden) Object.defineProperty(document, "hidden", {value:true, configurable:true});
        else delete document.hidden;
        document.dispatchEvent(new Event("visibilitychange"));
    }""",
        hidden,
    )


@pytest.mark.browser
@pytest.mark.e2e
def test_remote_keyboard_long_paste(tmp_path, endpoint):
    with desktop_clients(tmp_path, endpoint) as (host, phone, _):
        host.locator("#ownerDevices [role=switch]").click()
        phone.evaluate("refreshDevices()")
        box = phone.locator("#chat textarea")
        box.fill("/remote")
        box.press("Enter")
        keys = phone.locator("#desktopInput")
        keys.tap(timeout=10000)
        sent = []

        def collect(request):
            if request.url.endswith("/private-desktop") and request.method == "POST":
                if command := request.post_data_json.get("input"):
                    sent.append(command)

        phone.on("request", collect)
        first = "编辑 my long message 👍"
        phone.keyboard.insert_text(first)
        expect(phone.locator("#desktopEcho")).to_have_text("•" * len(first))
        phrase = "文" * 999 + "👍" + "中文 mixed text"
        with phone.expect_response(
            lambda r: (
                r.url.endswith("/private-desktop")
                and (r.request.post_data_json or {}).get("input", {}).get("kind") == "return"
            )
        ) as reply:
            phone.keyboard.insert_text(phrase)
            keys.press("Enter")
        assert reply.value.json()["state"] == "connected"
        assert sent == [
            {"kind": "text", "text": first},
            {"kind": "text", "text": phrase[:1000]},
            {"kind": "text", "text": phrase[1000:]},
            {"kind": "return"},
        ]
        expect(phone.locator("#desktopEcho")).to_be_empty()
        expect(phone.locator("#desktopDropped")).to_be_hidden()
        hold_desktop_reply(phone, "input")
        phone.keyboard.insert_text(phrase)
        phone.wait_for_function("!!window.deliverReply")
        phone.keyboard.insert_text("a" * 32001)
        expect(phone.locator("#desktopDropped")).to_contain_text("shorter paste")
        with phone.expect_response(
            lambda r: (
                r.url.endswith("/private-desktop")
                and (r.request.post_data_json or {}).get("input", {}).get("text") == phrase[1000:]
            )
        ):
            phone.evaluate("deliverReply()")
        assert sent[4:] == sent[1:3]

        # A host with older Unicode tables may decline the second packet.
        def stale(route):
            data = route.request.post_data_json
            if data.get("input", {}).get("text") == phrase[1000:]:
                route.fulfill(
                    json=dict(state="stale", reason="unsupportedText", sequence=data["sequence"])
                )
            else:
                route.continue_()

        phone.route("**/private-desktop", stale)
        phone.keyboard.insert_text(phrase)
        expect(phone.locator("#desktopDropped")).to_contain_text("Only part")
        expect(keys).to_be_visible()
        assert sent[6:] == sent[1:3]


@pytest.mark.browser
@pytest.mark.e2e
def test_slow_desktop_tap_is_checked_once(tmp_path, endpoint):
    extra = """
original = Display.capture
Display.capture = lambda self: original(self) + (b"changed" if (root/"changed").exists() else b"")
"""
    with desktop_clients(tmp_path, endpoint, extra=extra) as (host, phone, _):
        host.locator("#ownerDevices [role=switch]").click()
        phone.evaluate("refreshDevices()")
        box = phone.locator("#chat textarea")
        box.fill("/remote")
        box.press("Enter")
        frame = phone.locator("#desktopFrame")
        viewport = phone.locator("#desktopViewport")
        expect(frame).to_be_visible(timeout=10000)
        log = tmp_path / "input"
        for change in (False, True):
            hold_desktop_reply(phone, "frame")
            phone.wait_for_function("!!window.deliverReply")
            frame.tap()
            expect(viewport).to_have_attribute("aria-busy", "true")
            frame.hover()
            phone.mouse.down()
            phone.wait_for_timeout(3150)
            if change:
                (tmp_path / "changed").touch()
            with phone.expect_response(
                lambda r: (
                    r.url.endswith("/private-desktop")
                    and (r.request.post_data_json or {}).get("action") == "input"
                )
            ) as result:
                phone.evaluate("deliverReply()")
                # The read finishes under the second press. Release must
                # unblock the original tap without enqueueing a duplicate.
                phone.wait_for_timeout(150)
                phone.mouse.up()
            assert result.value.json()["state"] == ("stale" if change else "connected")
            expect(viewport).not_to_have_attribute("aria-busy", "true")
            if change:
                expect(phone.locator("#desktopDropped")).to_contain_text("Tap not sent")
            else:
                expect(phone.locator("#desktopDropped")).to_be_hidden()
            expect(frame).to_be_visible()
            assert log.read_text() == "tap\n"
        expect(host.locator("#remoteActive")).to_be_visible()


@pytest.mark.browser
@pytest.mark.e2e
def test_idle_desktop_accepts_key_after_slow_read(tmp_path, endpoint):
    with desktop_clients(tmp_path, endpoint) as (host, phone, _):
        host.locator("#ownerDevices [role=switch]").click()
        phone.evaluate("refreshDevices()")
        phone.evaluate("""() => {
            const fetch = window.fetch;
            let reads = 0;
            window.fetch = async (...args) => {
                const response = await fetch(...args);
                if (args[0] === "/private-desktop" &&
                    JSON.parse(args[1].body).action === "frame" && ++reads >= 6) {
                    await new Promise(done => setTimeout(done, 1500));
                    window.slowReadComplete = true;
                }
                return response;
            };
        }""")
        box = phone.locator("#chat textarea")
        box.fill("/remote")
        box.press("Enter")
        phone.wait_for_function("window.slowReadComplete", timeout=10000)
        # A key shortly after the idle frame should precede the next long read.
        phone.wait_for_timeout(250)
        with phone.expect_response(
            lambda r: (
                r.url.endswith("/private-desktop")
                and (r.request.post_data_json or {}).get("action") == "input"
            ),
            timeout=3000,
        ) as reply:
            phone.locator("#desktopInput").press("a")
        assert reply.value.json()["state"] == "connected"
        assert (tmp_path / "input").read_text() == "text\n"
        expect(phone.locator("#desktopDropped")).to_be_hidden()


@pytest.mark.browser
@pytest.mark.e2e
def test_desktop_recovers_again_but_discarded_keys_do_not_trigger_probes(tmp_path, endpoint):
    with desktop_clients(tmp_path, endpoint) as (host, phone, _):
        host.locator("#ownerDevices [role=switch]").click()
        phone.evaluate("refreshDevices()")
        box = phone.locator("#chat textarea")
        box.fill("/remote")
        box.press("Enter")
        expect(phone.locator("#desktopFrame")).to_be_visible(timeout=10000)
        phone.evaluate("""() => {
            const send = window.fetch;
            const now = performance.now.bind(performance);
            let lag = 0;
            performance.now = () => now() + lag;
            window.probes = window.afterFailure = 0;
            window.fetch = async (...args) => {
                if (args[0] !== "/private-desktop") return send(...args);
                const req = JSON.parse(args[1].body);
                if (req.action !== "frame" || !req.zoomed) return send(...args);
                if (req.compact) {
                    if (window.probes === 2) window.afterFailure++;
                    return send(...args);
                }
                const reply = await send(args[0], {...args[1],
                    body:JSON.stringify({...req, refresh:true})});
                // Two independent slow redraws. Only the first recovery succeeds.
                if (!req.refresh) lag += 1200;
                else if (++window.probes === 2) {
                    await new Promise(resolve => { window.releaseProbe = resolve; });
                    lag += 3100;
                }
                return reply;
            };
        }""")
        phone.locator("#desktopZoom").press("Enter")
        phone.wait_for_function("!!window.releaseProbe", timeout=12000)
        phone.locator("#desktopInput").press("a")
        phone.evaluate("releaseProbe()")
        expect(phone.locator("#desktopDropped")).to_be_visible()
        phone.wait_for_function("afterFailure >= 8 || probes > 2", timeout=10000)
        assert phone.evaluate("probes") == 2
        assert not (tmp_path / "input").exists()


@pytest.mark.browser
@pytest.mark.e2e
def test_owner_desktop_return(tmp_path, endpoint):
    with desktop_clients(tmp_path, endpoint) as (h, p, _):
        actions = []
        frames = []

        def record(request):
            if request.url.endswith("/private-desktop"):
                req = request.post_data_json or {}
                actions.append(req.get("action"))
                if actions[-1] == "frame":
                    frames.append(req.get("detail"))

        p.on("request", record)
        h.locator("#ownerDevices [role=switch]").click()
        p.evaluate("refreshDevices()")
        box = p.locator("#chat textarea")
        box.fill("/remote")
        box.press("Enter")
        frame = p.locator("#desktopFrame")
        expect(frame).to_be_visible(timeout=10000)
        assert frames[0]
        expect(p.locator("#desktopTime")).to_have_text(re.compile(r"^(5:00|4:[0-5]\d)$"))
        zoom = p.locator("#desktopZoom")
        assert zoom.evaluate("button => button.offsetWidth < 5")
        zoom.press("Enter")
        expect(zoom).to_have_attribute("aria-pressed", "true")
        zoom.press("Enter")
        c = p.context.new_cdp_session(p)

        def touch(kind, *positions):
            c.send(
                "Input.dispatchTouchEvent",
                {
                    "type": "touch" + kind,
                    "touchPoints": [
                        {"x": x, "y": y, "id": n} for n, (x, y) in enumerate(positions)
                    ],
                },
            )

        r = frame.bounding_box()
        assert r
        # One finger on the letterbox must not turn a pinch into a Mac click.
        y = r["y"]
        touch("Start", (200, y + 30), (180, y - 10))
        touch("Move", (200, y + 30), (150, y - 80))
        touch("End")
        expect(p.locator("#desktopZoom")).to_have_attribute("aria-pressed", "true")
        touch("Start", (110, y + 30), (290, y + 30))
        touch("Move", (190, y + 30), (210, y + 30))
        touch("End")
        expect(zoom).to_have_attribute("aria-pressed", "false")
        y = r["y"] + r["height"] / 2
        touch("Start", (175, y), (215, y))
        touch("Move", (65, y), (325, y))
        touch("End")
        p.wait_for_timeout(300)
        zoomed = frame.bounding_box()
        assert zoomed and zoomed["width"] > 1800 and "input" not in actions
        touch("Start", (190, y))
        touch("Move", (135, y))
        touch("End")
        p.wait_for_timeout(300)
        panned = frame.bounding_box()
        assert panned and panned["x"] < zoomed["x"] and "input" not in actions
        # A zoomed download can succeed after the entire input window.
        # Request a compact replacement without changing the user's zoom.
        p.evaluate("""() => {
            const send = window.fetch;
            window.fetch = async (...args) => {
                if (args[0] !== "/private-desktop") return send(...args);
                const req = JSON.parse(args[1].body);
                if (req.action !== "frame" || !req.zoomed || req.compact) return send(...args);
                window.fetch = send;
                const response = await send(args[0], {...args[1],
                    body:JSON.stringify({...req, refresh:true})});
                await new Promise(resolve => setTimeout(resolve, 3100));
                return response;
            };
        }""")
        p.wait_for_event(
            "request",
            predicate=lambda r: bool(
                r.url.endswith("/private-desktop")
                and (r.post_data_json or {}).get("zoomed")
                and (r.post_data_json or {}).get("compact")
            ),
            timeout=7500,
        )
        assert not frames[-1]
        # The next still picture should recover full detail without a new gesture.
        p.wait_for_event(
            "response",
            predicate=lambda r: bool(
                r.url.endswith("/private-desktop")
                and (req := r.request.post_data_json or {}).get("zoomed")
                and not req["compact"]
                and req["refresh"]
            ),
            timeout=7000,
        )
        expect(frame).to_be_visible()
        expect(zoom).to_have_attribute("aria-pressed", "true")
        expect(p.locator("#desktopDropped")).to_be_hidden()
        assert actions.count("challenge") == 1 and "input" not in actions
        limit = p.locator("#desktopTimeout select")
        expect(limit).to_have_value("180")
        limit.select_option("60")
        assert p.evaluate("localStorage.desktopPauseSeconds") == "60"
        k = p.locator("#desktopInput")
        # Exercise both sources of queueing on a still screen. Type during
        # a download, then queue two commands behind an in-flight write.
        p.evaluate("""() => {
            const original = window.fetch;
            let reads = 0, returns = 0;
            const wait = ms => new Promise(done => setTimeout(done, ms));
            window.fetch = async (...args) => {
                if (args[0] !== "/private-desktop") return original(...args);
                const {action, input} = JSON.parse(args[1].body);
                if (action === "input") {
                    if (input.kind === "return" && ++returns === 2) window.fetch = original;
                    await wait(returns ? 385 : 300);
                }
                const reply = await original(...args);
                if (action === "frame" && ++reads >= 6) {
                    if (reads === 7) window.typingDuringRead = true;
                    await wait(reads === 6 ? 800 : 1010);
                    if (reads === 8) {
                        // Hold the next idle poll until the first key starts its write.
                        const schedule = window.setTimeout;
                        window.setTimeout = (fn, ms, ...args) => {
                            if (ms !== 35) return schedule(fn, ms, ...args);
                            window.setTimeout = schedule;
                            window.typingAfterRead = true;
                            return schedule(fn, 6000);
                        };
                    }
                }
                return reply;
            };
        }""")
        k.tap()
        for signal, keys in (("typingDuringRead", "x"), ("typingAfterRead", "xy")):
            p.wait_for_function(f"window.{signal}")
            with p.expect_response(
                lambda r: (
                    r.url.endswith("/private-desktop")
                    and (r.request.post_data_json or {}).get("input", {}).get("kind") == "return"
                ),
                timeout=6000,
            ) as reply:
                k.press_sequentially(keys)
                k.press("Enter")
            assert reply.value.json()["state"] == "connected"
            expect(p.locator("#desktopDropped")).to_be_hidden()
        assert (tmp_path / "input").read_text() == "text\nreturn\ntext\ntext\nreturn\n"
        k.press("a")
        echo = p.locator("#desktopEcho")
        expect(echo).to_have_text("•")
        p.keyboard.insert_text("👍")
        p.keyboard.insert_text("🏻")
        expect(echo).to_have_text("••")
        k.press("Backspace")
        expect(echo).to_have_text("•")
        p.locator("#desktopReveal").tap()
        k.press_sequentially("abc")
        expect(echo).to_have_text("abc")
        p.wait_for_timeout(5300)
        expect(echo).to_have_text("abc", timeout=500)
        p.locator('[data-remote-key="backspace"]').tap()
        expect(echo).to_have_text("ab")
        expect(k).to_be_focused()
        p.keyboard.insert_text("👍🏻")
        expect(echo).to_have_text("ab👍🏻")
        p.locator('[data-remote-key="backspace"]').tap()
        expect(echo).to_have_text("ab")
        p.keyboard.insert_text("a\u200db")
        expect(p.locator("#desktopDropped")).to_contain_text("Text not sent")
        expect(echo).to_have_text("ab")
        k.press("d")
        expect(echo).to_have_text("abd")
        expect(p.locator("#desktopDropped")).to_be_hidden()
        p.locator('[data-remote-key="return"]').tap()
        expect(echo).to_be_empty()
        expect(p.locator("#desktopReveal")).to_have_attribute("aria-pressed", "false")
        p.wait_for_timeout(500)
        p.locator("#desktopChat").tap()
        expect(box).to_be_visible()
        expect(p.locator("#desktopRemaining")).to_have_text(re.compile(r"^(1:00|0:5[0-9])$"))
        box.fill("Hello from chat")
        box.press("Enter")
        expect(p.locator("article").last).to_contain_text("Offline demo:", timeout=10000)
        # The streamed answer may appear while the turn still owns the desktop.
        expect(p.locator("#stop")).to_be_hidden(timeout=10000)
        p.locator("#returnDesktop").tap()
        expect(frame).to_be_visible()
        p.wait_for_timeout(400)
        switch_app(p, True)
        expect(frame).to_be_hidden()
        expect(p.locator("#desktopEcho")).to_be_empty()
        switch_app(p, False)
        expect(frame).to_be_visible()
        # A responsive Mac can take over four seconds to redraw within the same lease.
        p.route("**/private-desktop", lambda r: r.fulfill(json={"state": "refreshing"}), times=19)
        expect(p.locator("#desktopNotice")).to_contain_text("Opening the shared display")
        expect(p.locator("#desktopTime")).to_be_empty()
        expect(frame).to_be_hidden()
        expect(k).to_be_hidden()
        expect(frame).to_be_visible(timeout=9000)
        assert actions.count("challenge") == 1
        p.locator("#desktopChat").tap()
        p.locator("#endPausedDesktop").tap()
        expect(h.locator("#remoteActive")).to_be_hidden()
        box.fill("/remote")
        box.press("Enter")
        expect(frame).to_be_visible()
        p.evaluate("""() => {
          const send = window.fetch;
          window.fetch = (...args) => {
            if (args[0] === "/private-desktop" && JSON.parse(args[1].body).action === "pause")
              return Response.json({state:"local"});
            return send(...args);
          };
        }""")
        p.locator("#desktopChat").tap()
        expect(p.locator("#returnDesktop")).to_be_hidden()
        expect(p.locator(".message-popup")).to_contain_text("Someone used the Mac")


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("delivered", [True, False, "lost_pause"])
def test_desktop_pause_during_input(tmp_path, endpoint, delivered):
    with desktop_clients(tmp_path, endpoint) as (host, phone, _):
        host.locator("#ownerDevices [role=switch]").click()
        phone.evaluate("refreshDevices()")
        box = phone.locator("#chat textarea")
        box.fill("/remote")
        box.press("Enter")
        expect(phone.locator("#desktopFrame")).to_be_visible()
        phone.evaluate(
            """delivered => {
            const send = window.fetch;
            window.fetch = async (...args) => {
                if (args[0] !== "/private-desktop") return send(...args);
                const action = JSON.parse(args[1].body).action;
                if (action === "pause") {
                    if (delivered === "lost_pause") throw new TypeError("Lost pause");
                    const reply = await send(...args);
                    window.afterPause();
                    return reply;
                }
                if (action === "input") {
                    if (delivered) await send(...args);
                    await new Promise(resolve => {window.afterPause = resolve;});
                    if (delivered) throw new TypeError("Lost acknowledgement");
                }
                return send(...args);
            };
        }""",
            delivered,
        )
        phone.locator("#desktopInput").press("Enter")
        phone.wait_for_function("!!window.afterPause")
        phone.locator("#desktopChat").tap()
        if delivered:
            expect(phone.locator(".message-popup")).to_contain_text("Control interrupted")
            if delivered == "lost_pause":
                phone.evaluate("afterPause()")
            assert (tmp_path / "input").read_text().splitlines().count("return") == 1
        else:
            phone.wait_for_function("!document.querySelector('#desktopDropped').hidden")
            phone.locator("#returnDesktop").tap()
            expect(phone.locator("#desktopDropped")).to_be_visible()
            assert not (tmp_path / "input").exists()


@pytest.mark.browser
@pytest.mark.e2e
def test_owner_private_desktop(tmp_path, endpoint, route):
    """Real TLS, server, UI and WebAuthn. No access to the developer's display."""
    with desktop_clients(tmp_path, endpoint) as (host, phone, icon):
        origin = endpoint
        async_status = """async args => (await api('/private-desktop',{
            method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)
        })).status"""
        assert host.evaluate(async_status, {"action": "start"}) == 400
        assert phone.evaluate(async_status, {"action": "challenge"}) == 403
        assert phone.evaluate(async_status, {"action": "start", "payload": "x" * 8192}) == 403
        assert phone.evaluate(async_status, {"action": "grant", "enabled": True}) == 403
        phone.locator("#chat textarea").fill("/devices")
        phone.locator("#chat textarea").press("Enter")
        expect(phone.locator("#connectionCode")).to_have_text("Remote desktop off")
        expect(phone.locator("#deviceApps")).to_be_hidden()
        expect(phone.locator("#ownerDevices")).to_be_hidden()
        expect(phone.locator("#refreshAccess")).to_be_hidden()
        phone.locator("#deviceTerminal").tap()
        expect(phone.locator("#terminalMode")).to_be_visible()
        expect(phone.locator("#terminalMode")).to_have_value("ask")
        expect(phone.locator("#terminalHint")).to_be_visible()
        expect(phone.locator("#terminalHint")).to_contain_text("Allow terminal approvals")
        expect(phone.locator("#terminalMode option[value=review]")).to_have_attribute("hidden", "")
        phone.locator("#back").click()
        phone.locator("#chat textarea").fill("/remote")
        phone.locator("#chat textarea").press("Enter")
        expect(phone.locator("#desktopCode")).to_be_visible()
        expect(phone.locator("#connectDesktop")).to_be_hidden()
        assert "requires a Mac" in phone.evaluate("""() => {
            privateDesktop.presence({owner:'other'});
            return document.querySelector("#desktopNotice").textContent;
        }""")
        phone.evaluate("refreshDevices()")
        (tmp_path / "missing").touch()
        host.locator("#devicesNav").click()
        toggle = host.locator("#ownerDevices [role=switch]")
        code = phone.locator("#desktopCode").inner_text()
        expect(host.locator("#ownerDevices")).to_contain_text(code)
        expect(phone.locator("#connectionRole")).to_contain_text(code)
        expect(toggle).to_be_disabled()
        expect(host.locator("#ownerDevices")).to_contain_text("Screen Recording")
        expect(host.locator("#deviceApps")).to_be_visible()
        expect(host.locator("#deviceTerminal")).to_be_visible()
        expect(host.locator(".desktop-signin")).to_have_count(0)
        opened = []

        def settings(route):
            opened.append(route.request.post_data_json)
            route.fulfill(json={"opened": True, "app": "Terminal"})

        host.route("**/mac-permissions", settings)
        host.locator("#ownerDevices").get_by_role("button", name="Open settings").click()
        expect(host.locator("#ownerDevices button[aria-describedby=desktopScope]")).to_be_enabled()
        # Even an unchanged grant refresh replaces the last-seen timestamp.
        stamp = host.locator("#ownerDevices time").element_handle()
        with host.expect_response("**/sharing"):
            host.evaluate("window.dispatchEvent(new Event('focus'))")
        host.wait_for_function("stamp => !stamp.isConnected", arg=stamp)
        expect(host.locator("#desktopScope")).to_contain_text("Allow Terminal")
        expect(host.locator("#desktopScope")).to_contain_text("Screen Recording")
        assert opened == [{"action": "open", "kind": "capture"}]
        (tmp_path / "missing").unlink()
        host.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(toggle).to_be_enabled()
        expect(toggle).not_to_be_checked()
        toggle.click()
        expect(toggle).to_be_checked()
        expect(host.locator(".message-popup")).to_be_hidden()
        expect(phone.locator("#desktopCode")).to_be_hidden()
        expect(phone.locator("#connectionCode")).to_have_text("Remote desktop allowed")
        frame = phone.locator("#desktopFrame")
        connect = phone.locator("#connectDesktop")
        expect(connect).to_have_text("Start remote desktop")
        phone.route("**/private-desktop", lambda r: r.fulfill(status=403), times=1)
        connect.click()
        expect(phone.locator("#desktopNotice")).to_contain_text("Access denied")
        # With less than a full lease left on the chat token, refresh the
        # remembered device first, then request a single desktop passkey check.
        (tmp_path / "aged").touch()
        phone.evaluate("""() => {
            const get = navigator.credentials.get.bind(navigator.credentials);
            window.desktopChecks = 0;
            navigator.credentials.get = args => { window.desktopChecks++; return get(args); };
        }""")
        with phone.expect_response("**/owner/finish") as renewed:
            connect.click()
            expect(frame).to_be_visible()
        assert renewed.value.ok
        expect(phone.locator("#privateTitle")).to_have_text("Mac · All displays")
        # Hold an input acknowledgement across an app switch. The subsequent
        # Return must be dropped even if the original key went through.
        hold_desktop_reply(phone, "input")
        phone.locator("#desktopInput").press("a")
        phone.wait_for_function("!!window.deliverReply")
        phone.locator("#desktopInput").press("Enter")
        original = frame.get_attribute("src")
        enter = phone.locator('[data-remote-key="return"]')
        enter.focus()
        phone.keyboard.down("Space")
        switch_app(phone, True)
        expect(frame).to_be_hidden()
        assert frame.get_attribute("src") is None
        expect(phone.locator("#desktopControls")).to_be_hidden()
        phone.evaluate("deliverReply()")
        with phone.expect_response(
            lambda r: (
                r.url.endswith("/private-desktop")
                and (r.request.post_data_json or {}).get("refresh") is True
            )
        ):
            switch_app(phone, False)
        expect(frame).to_be_visible()
        assert frame.get_attribute("src") != original
        enter.focus()
        phone.keyboard.down("Space")
        phone.keyboard.up("Space")
        expect(phone.locator("#desktopDropped")).to_be_visible()
        assert (tmp_path / "input").read_text() == "text\n"
        (tmp_path / "input").unlink()
        assert phone.evaluate("window.desktopChecks") == 1
        phone.locator("#exitDesktop").click()
        expect(phone.locator("#privateDesktop")).to_be_hidden()
        expect(phone).to_have_url(origin + "/")
        assert phone.evaluate("async () => (await api('/models')).status") == 200
        assert phone.evaluate("window.desktopChecks") == 1
        # Recover a successful start without another passkey prompt.
        phone.evaluate("""() => {
            const send = window.fetch;
            window.fetch = async (...args) => {
                const response = await send(...args);
                if (args[0] === "/private-desktop" && JSON.parse(args[1].body).action === "start") {
                    window.fetch = send;
                    const started = response.ok && (await response.json()).lease;
                    if (started) throw new TypeError("offline");
                }
                return response;
            };
        }""")
        phone.locator("#chat textarea").fill("/remote")
        phone.locator("#chat textarea").press("Enter")
        expect(frame).to_be_visible()
        expect(host.locator("#remoteActive")).to_be_visible()
        assert phone.evaluate("window.desktopChecks") == 2
        # A stale mobile page must never forward this command to the model.
        send = """async text => {
            const id = await post("/new", {});
            const res = await api("/send", {
                method:"POST", headers:{"Content-Type":"application/json"},
                body:JSON.stringify({id, text})
            });
            return [res.status, (await res.json()).error];
        }"""
        status, error = phone.evaluate(send, "/remote")
        assert status == 409 and "app switcher" in error
        for client in (host, phone):
            status, error = client.evaluate(send, "start a new task")
            assert status == 409 and "End remote desktop" in error
        assert (
            host.evaluate("""async () => (await api("/window-share", {
            method:"POST", headers:{"Content-Type":"application/json"},
            body:JSON.stringify({action:"list"})
        })).status""")
            == 409
        )
        assert not phone.evaluate("document.documentElement.scrollWidth>innerWidth")
        expect(host.locator("#remoteActive")).to_be_visible()
        assert phone.evaluate(async_status, {"action": "start"}) == 403
        assert phone.evaluate(async_status, {"action": "status"}) == 403
        phone.locator("#desktopZoom").press("Enter")
        phone.mouse.move(100, 300)
        phone.mouse.down()
        phone.mouse.move(100, 332)
        phone.mouse.up()
        frame.dispatch_event("pointercancel")
        phone.locator("#desktopZoom").press("Enter")
        frame.tap()
        phone.locator("#desktopDouble").tap()
        frame.tap()
        phone.locator("#desktopInput").press("a")
        phone.locator("#desktopInput").press("ArrowLeft")
        phone.locator("[data-remote-key=backspace]").tap()
        for _ in range(50):
            if (tmp_path / "input").is_file() and "backspace" in (tmp_path / "input").read_text():
                break
            phone.wait_for_timeout(100)
        assert (tmp_path / "input").read_text().splitlines() == [
            "tap",
            "double",
            "text",
            "left",
            "backspace",
        ]
        host.route(
            "**/private-desktop",
            lambda r: (
                r.fulfill(status=503)
                if (r.request.post_data_json or {}).get("action") == "end"
                else r.continue_()
            ),
        )
        host.locator("#remoteActive").get_by_role("button", name="Disconnect").click()
        expect(host.locator(".message-popup")).to_contain_text("Couldn’t disconnect")
        host.locator(".message-popup button").last.click()
        host.unroute("**/private-desktop")
        host.locator("#remoteActive").get_by_role("button", name="Disconnect").click()
        expect(frame).to_be_hidden()
        expect(phone.locator("#desktopNotice")).to_contain_text("ended")
        expect(connect).to_have_text("Reconnect")
        connect.click()
        expect(frame).to_be_visible()
        (tmp_path / "takeover").touch()
        expect(phone.locator("#desktopNotice")).to_contain_text("still signed in to chat")
        expect(frame).to_be_hidden()
        expect(connect).to_have_text("Reconnect")
        assert phone.evaluate("async () => (await api('/models')).status") == 200
        (tmp_path / "takeover").unlink()
        connect.click()
        expect(frame).to_be_visible()
        (tmp_path / "interrupt").touch()
        expect(phone.locator("#desktopNotice")).to_contain_text("interrupted")
        (tmp_path / "interrupt").unlink()
        connect.click()
        expect(frame).to_be_visible()
        # Simulate timers frozen by iOS until the grace period has elapsed.
        switch_app(phone, True)
        phone.evaluate("window.realNow = Date.now; Date.now = () => window.realNow() + 181000")
        switch_app(phone, False)
        phone.evaluate("Date.now = window.realNow")
        expect(phone.locator("#privateDesktop")).to_be_hidden()
        assert frame.get_attribute("src") is None
        expect(host.locator("#remoteActive")).to_be_hidden()
        # A failed provider turn offers recovery without re-entering the prompt.
        phone.evaluate("privateDesktop.recover(true)")
        phone.locator("#controlRecovery").click()
        expect(frame).to_be_visible()
        # A failed read gets a fresh frame. Recover a lost acknowledgment
        # only when the Mac confirms that exact action.
        # The last network retry can still need a fresh Screen Sharing capture.
        phone.route(
            "**/private-desktop", lambda r: r.fulfill(json={"state": "refreshing"}), times=1
        )
        phone.route("**/private-desktop", lambda r: r.abort(), times=4)
        with phone.expect_response(
            lambda r: (
                r.url.endswith("/private-desktop")
                and r.headers.get("content-type") == "image/jpeg"
                and (r.request.post_data_json or {}).get("refresh") is True
            )
        ) as refreshed:
            expect(phone.locator("#desktopNotice")).to_contain_text("Reconnecting")
        assert (refreshed.value.request.post_data_json or {})["freshView"] == 1
        assert refreshed.value.headers["content-type"] == "image/jpeg"
        assert refreshed.value.body() == icon.read_bytes()
        expect(frame).to_be_visible()
        phone.evaluate("""() => {
            const send = window.fetch;
            window.fetch = async (...args) => {
                const response = await send(...args);
                if (args[0] === "/private-desktop" && JSON.parse(args[1].body).input) {
                    window.fetch = send;
                    await response.arrayBuffer();
                    throw new TypeError("Lost click response");
                }
                return response;
            };
        }""")
        checks = phone.evaluate("desktopChecks")
        with phone.expect_response(
            lambda r: (
                r.url.endswith("/private-desktop")
                and (r.request.post_data_json or {}).get("action") == "progress"
            )
        ) as confirmed:
            frame.tap()
        assert confirmed.value.json()["state"] == "connected"
        expect(frame).to_be_visible()
        assert phone.evaluate("desktopChecks") == checks
        assert (tmp_path / "input").read_text().splitlines().count("tap") == 2

        # Losing the request itself leaves no acknowledgment. No automatic replay.
        phone.evaluate("""() => {
            const send = window.fetch;
            window.fetch = async (...args) => {
                if (args[0] === "/private-desktop" && JSON.parse(args[1].body).input) {
                    window.fetch = send;
                    throw new TypeError("Lost request");
                }
                return send(...args);
            };
        }""")
        frame.tap()
        expect(phone.locator("#desktopNotice")).to_contain_text("interrupted", timeout=9000)
        expect(host.locator("#remoteActive")).to_be_hidden()
        assert (tmp_path / "input").read_text().splitlines().count("tap") == 2
        connect.click()
        expect(frame).to_be_visible()
        # A delayed acknowledgment must drop expired keys without ending control.
        checks = phone.evaluate("desktopChecks")
        before = (tmp_path / "input").read_text()
        phone.evaluate("""() => {
            const send = window.fetch;
            window.fetch = async (...args) => {
                const response = await send(...args);
                if (args[0] === "/private-desktop" && JSON.parse(args[1].body).input) {
                    window.fetch = send;
                    await new Promise(resolve => setTimeout(resolve, 3200));
                }
                return response;
            };
        }""")
        frame.tap()
        phone.locator("#desktopInput").press("Enter")
        expect(phone.locator("#desktopDropped")).to_be_visible(timeout=7500)
        expect(frame).to_be_visible()
        assert (tmp_path / "input").read_text() == before + "tap\n"
        assert phone.evaluate("desktopChecks") == checks
        phone.route("**/private-desktop", lambda r: r.abort(), times=2)
        expect(phone.locator("#desktopNotice")).to_contain_text("Reconnecting")
        expect(frame).to_be_visible()
        assert phone.evaluate("desktopChecks") == checks
        phone.route("**/private-desktop", lambda r: r.abort(), times=5)
        expect(phone.locator("#desktopNotice")).to_contain_text("Lost contact", timeout=9000)
        expect(host.locator("#remoteActive")).to_be_hidden()

        # Navigating away during start must release a late lease without showing a frame.
        delayed = []
        phone.route(
            "**/private-desktop",
            lambda r: (
                delayed.append(r)
                if (r.request.post_data_json or {}).get("action") == "start"
                else r.continue_()
            ),
        )
        with phone.expect_request(
            lambda req: (
                req.url.endswith("/private-desktop")
                and (req.post_data_json or {}).get("action") == "start"
            )
        ):
            connect.click()
        phone.evaluate("window.dispatchEvent(new Event('pagehide'))")
        for _ in range(30):
            if delayed:
                break
            phone.wait_for_timeout(100)
        with phone.expect_response(
            lambda resp: (
                resp.url.endswith("/private-desktop")
                and (resp.request.post_data_json or {}).get("action") == "end"
            )
        ):
            delayed[0].continue_()
        phone.unroute("**/private-desktop")
        assert frame.get_attribute("src") is None
        phone.evaluate("privateDesktop.open()")
        expect(frame).to_be_visible()
        toggle.click()
        expect(toggle).not_to_be_checked()
        expect(frame).to_be_hidden()
        phone.evaluate("refreshDevices()")
        expect(connect).to_be_hidden()
        expect(phone.locator("#desktopCode")).to_be_visible()
        phone.locator("#exitDesktop").click()
        expect(phone.locator("#privateDesktop")).to_be_hidden()

        # The optional Settings interface can be removed without losing access controls.
        host.locator("#back").click()
        draft = host.locator("#chat textarea")
        draft.fill("/remote")
        expect(host.locator('[role="option"][data-command="/devices"]')).to_be_visible()
        draft.press("Enter")
        expect(host.locator("#devicesPage")).to_be_visible()
        host.locator("#back").click()
        draft.fill("/interface remove settings")
        draft.press("Enter")
        with host.expect_navigation():
            host.get_by_role("button", name="Apply", exact=True).click()
        expect(host.locator("#devicesNav")).to_have_count(0)
        host.locator("#agentHost").click()
        expect(host.locator("#machineStatus")).to_have_text("Connected")
        host.keyboard.press("Escape")
        draft.fill("/remote")
        draft.press("Enter")
        manager = host.locator("#desktopManager")
        control = manager.get_by_role("switch")
        control.click()
        expect(control).to_be_checked()
        control.click()
        expect(control).not_to_be_checked()
        manager.get_by_role("button", name="Close").click()
        expect(manager).to_have_count(0)


@pytest.mark.integration
def test_desktop_defers_task_claim(tmp_path, endpoint, monkeypatch):
    """Polling must leave queued work untouched while a person controls the Mac."""
    monkeypatch.delenv("REFLEXIO_OWNER_UPLINK", raising=False)
    certificate(tmp_path)
    fake = f"""
from pathlib import Path
from reflexio_agent.interfaces import web
from reflexio_agent.tools import calendar_accounts
root = Path({str(tmp_path)!r})
web.operating_system = lambda: "macOS"
web.session_notes.review_recent = lambda *args: None
calendar_accounts.watch = lambda stop: None
def active(self, owner):
    if (root/"connected").exists():
        if web.threading.current_thread().name == "tasks":
            (root/"checked").touch()
        return True
    return False
web.private_desktop.PrivateDesktop.active = active
def claim(perform):
    (root/"claimed").touch()
    perform("scheduled", {{}})
web.tasks.work_once = claim
def run_task(*args, turn_activity):
    turn_activity("working")
    (root/"ran").touch()
web.perform_task = run_task
"""

    def wait_for(name):
        for _ in range(100):
            if (tmp_path / name).exists():
                return
            time.sleep(0.1)
        pytest.fail(f"Did not observe {name}")

    (tmp_path / "connected").touch()
    with service(tmp_path, endpoint, "--host-commands", setup=fake, demo=False):
        wait_for("checked")
        assert not (tmp_path / "claimed").exists()
        (tmp_path / "connected").unlink()
        wait_for("ran")


@pytest.mark.browser
@pytest.mark.e2e
def test_phone_city_is_one_shot_and_bound_to_the_requesting_phone(tmp_path, endpoint, route):
    extra = """
from reflexio_agent.models import Requests
def ask(self,messages,purpose,**kw):
    if purpose == "host_review": return {"decision":"allow"}
    if purpose != "chat": return {}
    if not hasattr(self, "asked"):
        self.asked = True
        return {"tool":"personal","args":{"op":"read","source":"location"}}
    for city in ("Las Cruces, NM, USA", "Phoenix, AZ, USA"):
        if city in str(messages[-1]):
            return {"reply":city}
    return {"reply":"Which city?"}
Requests.ask = ask
"""
    with desktop_clients(tmp_path, endpoint, extra=extra) as (host, phone, _):
        phone.evaluate("""() => {
            document.documentElement.dataset.phoneAlerts = "";
            document.documentElement.dataset.alertInstall = "a".repeat(64);
        }""")
        phone.context.grant_permissions(["geolocation"])
        phone.context.set_geolocation({"latitude": 32.319942, "longitude": -106.76376})
        draft = phone.locator("#chat textarea")
        share = phone.get_by_role("button", name="Share nearby city")
        reply = phone.get_by_label("Assistant reply").last

        def ask():
            expect(phone.locator("#stop")).to_be_hidden()
            draft.fill("What's the weather now for today?")
            draft.press("Enter")
            expect(share).to_be_visible(timeout=10000)

        ask()
        request = phone.evaluate("""async () => {
            const headers = {"X-Reflexio-Render":"markdown"};
            const rows = await (await api("/" + id, {headers})).json();
            return {id, token:rows.find(row => row.kind === "browser_request").data.token,
                city:"Las Cruces, NM, USA"};
        }""")
        decide = """async data => (await api('/phone-city', {method:'POST',
            headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})).status"""
        assert host.evaluate(decide, request) == 403
        assert (
            host.evaluate(
                "async sid => (await api('/' + sid + '/pending-city')).json()", request["id"]
            )
            == {}
        )
        assert (
            phone.evaluate(
                """async data => {
              const key = sessionStorage.reflexioConnection;
              try {
                sessionStorage.reflexioConnection = "other";
                return (await api("/phone-city", {method:"POST",
                  headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)})).status;
              } finally {sessionStorage.reflexioConnection = key;}
            }""",
                request,
            )
            == 403
        )
        assert phone.evaluate(decide, request | {"city": "untrusted text"}) == 400
        with phone.expect_request("**/phone-city") as submit:
            share.tap()
        assert submit.value.post_data_json == request
        expect(reply).to_contain_text(request["city"])
        assert phone.evaluate(decide, request) == 403
        phone.context.set_geolocation({"latitude": 33.4484, "longitude": -112.074})
        ask()
        share.tap()
        expect(reply).to_contain_text("Phoenix, AZ, USA")
        ask()
        phone.get_by_role("button", name="Decline", exact=True).tap()
        expect(reply).to_contain_text("Which city?")
        phone.context.set_geolocation(None)
        ask()
        share.tap()
        expect(share).to_be_hidden()
        expect(reply).to_contain_text("Which city?")
        expect(phone.locator("#stop")).to_be_hidden()
        # Stop before the system location dialog returns. No late city submission.
        late = []
        phone.on("request", lambda r: late.append(r) if r.url.endswith("/phone-city") else None)
        phone.evaluate("""() => {
            navigator.geolocation.getCurrentPosition = ok => {
                const coords = {latitude:32.32,longitude:-106.76,accuracy:10};
                window.finishFix = () => ok({coords});
            };
        }""")
        ask()
        share.tap()
        phone.wait_for_function("!!window.finishFix")
        phone.locator("#stop").tap()
        expect(share).to_be_hidden()
        expect(phone.locator("#stop")).to_be_hidden()
        phone.evaluate("window.finishFix()")
        phone.evaluate("update()")
        assert not late

        # Switching Off then back to Automatic must invalidate the original share.
        phone.evaluate("delete window.finishFix")
        ask()
        phone.get_by_role("button", name="Share and remember").tap()
        phone.wait_for_function("!!window.finishFix")
        phone.evaluate("""() => {
          const mode = document.querySelector("#phoneCityMode");
          for (const value of ["block", "auto"]) {
            mode.value = value;
            mode.dispatchEvent(new Event("change"));
          }
          window.finishFix();
        }""")
        expect(phone.locator("#stop")).to_be_hidden()
        assert len(late) == 1 and "city" not in late[0].post_data_json
        assert phone.evaluate("document.documentElement.dataset.cityChoice") == "auto"
        late.clear()

        # A saved grant skips only the disclosure prompt, never the device lookup.
        phone.evaluate("delete navigator.geolocation.getCurrentPosition")
        phone.context.set_geolocation({"latitude": 32.32, "longitude": -106.77})
        ask()
        phone.get_by_role("button", name="Share and remember").tap()
        expect(reply).to_contain_text("Las Cruces")
        phone.context.set_geolocation({"latitude": 33.4484, "longitude": -112.074})
        expect(phone.locator("#stop")).to_be_hidden()
        draft.fill("What's the weather here now?")
        draft.press("Enter")
        expect(reply).to_contain_text("Phoenix")
        assert len(late) == 2
        assert all(set(r.post_data_json) == {"city", "id", "token"} for r in late)
        phone.evaluate("document.documentElement.dataset.locationState = 'denied'")
        expect(phone.locator("#stop")).to_be_hidden()
        draft.fill("What's the weather here?")
        draft.press("Enter")
        expect(reply).to_contain_text("Which city?")
        assert len(late) == 2


@pytest.mark.browser
@pytest.mark.e2e
def test_away_browser_on_owner_phone(tmp_path, endpoint, route):
    extra = """
from reflexio_agent.core import engine
from reflexio_agent.tools import browser
web.desktop_state = lambda: "locked" if (root/"locked").exists() else "unlocked"
desk.mac_control.desktop_locked = lambda: web.desktop_state() == "locked"
def no_app_discovery():
    raise ValueError("Saving a background permission must not enumerate Mac apps.")
web.installed_apps = no_app_discovery
async def sample(*args):
    return 200, {"content-type":"text/html"}, b'''<div id="host"></div><script>
        const root = document.querySelector("#host").attachShadow({mode: "open"});
        root.innerHTML = '<input aria-label="Topic">';
        root.querySelector("input").focus();
    </script>'''
browser.fetch_resource = sample
def ask(self,messages,purpose,**kw):
    if purpose == "host_review": return {"decision":"allow"}
    if purpose != "chat": return {}
    if not hasattr(self,"steps"):
        self.steps = iter([
          {"tool":"browser","args":{"op":"open","url":"https://example.org"}},
          {"tool":"browser","args":{"op":"verify"}},
          {"reply":"Control returned."}])
    return next(self.steps)
engine.Requests.ask = ask
"""
    with desktop_clients(tmp_path, endpoint, extra=extra) as (host, phone, _):
        host.locator("#devicesNav").click()
        toggle = host.locator("#ownerDevices [role=switch]")
        toggle.click()
        expect(toggle).to_be_checked()
        phone.evaluate("refreshDevices()")
        enable = """async () => (await api('/access-rules', {method:'POST',
            headers:{'Content-Type':'application/json'},
            body:JSON.stringify({group:'apps',mac_background:true})})).status"""
        assert phone.evaluate(enable) == 403
        assert host.evaluate(enable) == 200
        (tmp_path / "locked").touch()
        draft = phone.locator("#chat textarea")
        dialog = phone.locator("dialog.verification")
        for revoke in (False, True):
            draft.fill("Open the sample in the separate browser")
            draft.press("Enter")
            allow = phone.get_by_role("button", name="Allow", exact=True)
            expect(allow).to_be_visible(timeout=8000)
            allow.tap()
            take = phone.get_by_role("button", name="Take control", exact=True)
            expect(take).to_be_visible(timeout=10000)
            take.tap()
            expect(dialog.locator("img")).to_have_attribute("src", re.compile("blob:.*"))
            expect(dialog.locator("input")).to_be_visible()
            assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth")
            if revoke:
                toggle.click()
                expect(toggle).not_to_be_checked()
                expect(phone.locator("#stop")).to_be_hidden(timeout=10000)
                expect(phone.locator("article")).to_contain_text("revoked")
                break
            dialog.locator("input").fill("火曜日　👩‍💻")
            dialog.get_by_role("button", name="Insert text", exact=True).tap()
            expect(dialog.locator("input")).to_have_value("")
            dialog.get_by_role("button", name="Resume").tap()
            expect(phone.locator("article")).to_contain_text("Control returned.")
            expect(phone.locator("#stop")).to_be_hidden()
        assert not (tmp_path / "input").exists()


def held_during_refresh(phone, viewer, button, slow=None):
    """Hold a control across an expired key. Release must not act on the new view."""
    phone.evaluate("""() => {
        const original = window.fetch;
        window.fetch = async (...args) => {
            if (args[0] === "/private-desktop" && JSON.parse(args[1].body).input) {
                window.fetch = original;
                await new Promise(resolve => { window.deliverKey = resolve; });
            }
            return original(...args);
        };
    }""")
    phone.locator("#desktopInput").press("a")
    if slow:
        phone.locator("#desktopInput").press("Enter")
    phone.wait_for_function("!!window.deliverKey")
    # A touch beginning before rejection may finish after the new picture.
    touch = phone.context.new_cdp_session(phone)
    rect = button.bounding_box()
    assert rect
    touch.send(
        "Input.dispatchTouchEvent",
        {
            "type": "touchStart",
            "touchPoints": [
                {"x": rect["x"] + 20, "y": rect["y"] + (rect["height"] - 7 if slow else 7)}
            ],
        },
    )
    if slow:
        slow.unlink()
    phone.wait_for_timeout(1700 if slow else 3100)
    phone.evaluate("deliverKey()")
    dropped = phone.locator("#desktopDropped")
    expect(dropped).to_be_visible()
    expect(viewer).to_be_visible()
    touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    expect(dropped).to_be_visible()


@pytest.mark.browser
@pytest.mark.e2e
def test_resume_original_phone_request(tmp_path, endpoint, route):
    """Only the sending phone can join its own pending provider read."""
    (tmp_path / "provider").touch()
    with desktop_clients(tmp_path, endpoint) as (host, phone, icon):
        host.locator("#devicesNav").click()
        toggle = host.locator("#ownerDevices [role=switch]")
        toggle.click()
        expect(toggle).to_be_checked()
        phone.evaluate("refreshDevices()")
        # A parked viewer cannot resume while its own provider lookup is pending.
        draft = phone.locator("#chat textarea")
        draft.fill("/remote")
        draft.press("Enter")
        expect(phone.locator("#desktopFrame")).to_be_visible()
        phone.locator("#desktopChat").tap()
        expect(phone.locator("#returnDesktop")).to_be_visible()
        phone.locator("#attach").set_input_files(icon)
        expect(phone.locator("#attachmentPreview")).to_be_visible()
        draft = phone.locator("#chat textarea")
        draft.fill("Review this screenshot")
        draft.press("Enter")
        take = phone.locator("#controlRecovery")
        expect(take).to_have_text("Take control", timeout=10000)
        expect(take).to_be_visible(timeout=10000)
        status = host.evaluate(
            """async id => (await api('/' + id, {headers:{"X-Reflexio-Render":"markdown"}}))
                .headers.get('X-Reflexio-Waiting')""",
            phone.evaluate("localStorage.session"),
        )
        assert status == "provider"
        # A task can only be joined through its own verification flow.
        phone.locator("#returnDesktop").tap()
        expect(phone.locator(".message-popup")).to_contain_text("current task")
        phone.locator(".message-popup button[value=accept]").tap()
        expect(take).to_be_enabled()
        # A single tap starts verification. Cancellation leaves a manual retry
        # and must never open a screen or silently request verification twice.
        phone.evaluate("""() => {
            const get = navigator.credentials.get.bind(navigator.credentials);
            window.checks = 0;
            navigator.credentials.get = args => ++window.checks === 1 ?
                Promise.reject(new DOMException("Canceled", "NotAllowedError")) : get(args);
        }""")
        # A delayed and then lost disconnect must not start a passkey check.
        phone.evaluate("""() => {
            const send = window.fetch;
            window.fetch = async (...args) => {
                if (args[0] === "/private-desktop" && JSON.parse(args[1].body).action === "end") {
                    window.fetch = send;
                    await new Promise(resolve => { window.failEnd = resolve; });
                    throw new TypeError("Lost disconnect");
                }
                return send(...args);
            };
        }""")
        take.tap()
        phone.wait_for_function("!!window.failEnd")
        expect(take).to_be_disabled()
        expect(phone.locator("#returnDesktop")).to_be_disabled()
        phone.evaluate("failEnd()")
        expect(phone.locator(".message-popup")).to_contain_text("confirm disconnect")
        phone.locator(".message-popup button[value=accept]").tap()
        expect(phone.locator("#returnDesktop")).to_be_enabled()
        assert phone.evaluate("checks") == 0
        take.tap()
        expect(phone.locator("#returnDesktop")).to_be_hidden()
        expect(phone.locator("#desktopNotice")).to_contain_text("Passkey verification")
        expect(phone.locator("#desktopNotice")).to_contain_text("device passcode")
        frame = phone.locator("#desktopFrame")
        expect(frame).to_be_hidden()
        assert phone.evaluate("checks") == 1
        phone.locator("#connectDesktop").click()
        expect(frame).to_be_visible()
        resume = phone.locator("#desktopHandoff button")
        expect(resume).to_be_hidden()
        phone.locator("#exitDesktop").click()
        (tmp_path / "allow").touch()
        expect(host.locator("#remoteActive")).to_be_hidden()
        # Navigation must not strand the first message or expose the unredacted prompt.
        original = phone.evaluate("localStorage.session")
        phone.locator("#toolbarNewChat").tap()
        phone.locator("#sidebarToggle").tap()
        paused = phone.locator(f'.session-link[data-id="{original}"]')
        expect(paused).to_have_text("Waiting for provider access")
        expect(paused.locator("[data-state=credentials]")).to_be_visible()
        assert original not in str(host.evaluate("async()=>await (await api('/sidebar')).json()"))
        paused.tap()
        expect(take).to_be_visible()
        expect(phone.locator("#greeting")).to_be_hidden()
        # Finishing the original OS read while disconnected must not unpause the agent.
        take.tap()
        expect(resume).to_be_visible()
        assert phone.evaluate("checks") == 3
        assert not phone.evaluate("document.documentElement.scrollWidth>innerWidth")
        held_during_refresh(phone, frame, resume)
        expect(resume).to_be_enabled()
        phone.locator("#desktopInput").press_sequentially("sample")
        expect(resume).to_be_enabled()
        resume.click()
        expect(frame).to_be_hidden()
        expect(phone.locator("article")).to_contain_text("Offline demo:", timeout=10000)
        expect(take).to_be_hidden()
        assert (tmp_path / "lookups").read_text().splitlines() == ["read"]
        rows = phone.evaluate("async()=>await (await api('/'+localStorage.session)).json()")
        assert [r["data"] for r in rows if r["kind"] == "user"] == ["Review this screenshot"]
        assert [r["kind"] for r in rows].count("started") == 1
        assert "sample-key" not in str(rows)
        assert any(r["kind"] == "attachment" for r in rows)


@pytest.mark.browser
@pytest.mark.e2e
def test_stop_then_control(tmp_path, endpoint):
    """A non-resumable wait must stop before asking for the desktop passkey."""
    (tmp_path / "provider").touch()
    with desktop_clients(tmp_path, endpoint) as (host, phone, _):
        host.locator("#devicesNav").click()
        toggle = host.locator("#ownerDevices [role=switch]")
        toggle.click()
        expect(toggle).to_be_checked()
        phone.evaluate("refreshDevices()")
        phone.evaluate("""() => {
            const send = window.fetch;
            window.fetch = async (...args) => {
                const response = await send(...args);
                if (response.headers.get("X-Reflexio-Waiting")?.startsWith("desktop:")) {
                    const headers = new Headers(response.headers);
                    headers.set("X-Reflexio-Waiting", "credentials");
                    return new Response(await response.blob(), {headers});
                }
                if (args[0] === "/private-desktop" && JSON.parse(args[1].body).action === "frame") {
                    await new Promise(resolve => setTimeout(resolve, 1800));
                }
                return response;
            };
        }""")
        draft = phone.locator("#chat textarea")
        draft.fill("Review this")
        draft.press("Enter")
        take = phone.locator("#controlRecovery")
        expect(take).to_have_text("Stop and take control", timeout=10000)
        take.tap()
        frame = phone.locator("#desktopFrame")
        expect(frame).to_be_visible(timeout=10000)
        expect(phone.locator("#stop")).to_be_hidden()
        expect(phone.locator("#desktopHandoff")).to_be_hidden()
        # Time spent downloading the picture counts toward its freshness.
        rect = frame.bounding_box()
        assert rect
        phone.mouse.move(rect["x"] + 50, rect["y"] + 50)
        phone.mouse.down()
        phone.mouse.move(rect["x"] + 50, rect["y"] + 100)
        phone.wait_for_timeout(1500)
        phone.mouse.up()
        # The expired scroll never left the phone. Refresh without ending control.
        expect(phone.locator("#desktopDropped")).to_be_visible()
        expect(frame).to_be_visible(timeout=7500)
        expect(host.locator("#remoteActive")).to_be_visible()
        assert not (tmp_path / "input").exists()
        (tmp_path / "allow").touch()


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("outcome", ["host_stop", "lost_resume"])
def test_phone_intervention_ends_without_replay(tmp_path, endpoint, outcome):
    (tmp_path / "provider").touch()
    with desktop_clients(tmp_path, endpoint) as (host, phone, _):
        host.locator("#devicesNav").click()
        toggle = host.locator("#ownerDevices [role=switch]")
        toggle.click()
        expect(toggle).to_be_checked()
        phone.evaluate("refreshDevices()")
        draft = phone.locator("#chat textarea")
        draft.fill("Check the original request")
        draft.press("Enter")
        phone.locator("#controlRecovery").tap(timeout=15000)
        expect(phone.locator("#desktopFrame")).to_be_visible()
        session = phone.evaluate("localStorage.session")
        popup = phone.locator(".message-popup")
        if outcome == "host_stop":
            host.evaluate("id=>post('/stop', {id})", session)
            expect(popup).to_contain_text("no longer waiting")
            (tmp_path / "allow").touch()
        else:
            # Deliver Resume to the host but lose the response on the way back.
            phone.evaluate("""() => {
                const send = window.fetch;
                window.resumes = 0;
                window.fetch = async (...args) => {
                    const response = await send(...args);
                    if (args[0] === "/private-desktop" &&
                        JSON.parse(args[1].body).action === "resume") {
                        window.resumes++;
                        await response.arrayBuffer();
                        throw new TypeError("Lost Resume response");
                    }
                    return response;
                };
            }""")
            (tmp_path / "allow").touch()
            phone.locator("#desktopHandoff button").tap()
            expect(popup).to_contain_text("Couldn’t confirm Resume")
        expect(phone.locator("#privateDesktop")).to_be_hidden()
        expect(phone.locator("#stop")).to_be_hidden(timeout=10000)
        expect(host.locator("#remoteActive")).to_be_hidden()
        rows = phone.evaluate("async id=>await (await api('/'+id)).json()", session)
        kinds = [row["kind"] for row in rows]
        assert kinds.count("started") == kinds.count("finished") == 1
        assert kinds.count("assistant") == (1 if outcome == "lost_resume" else 0)
        if outcome == "lost_resume":
            assert phone.evaluate("resumes") == 1


@pytest.mark.browser
@pytest.mark.e2e
def test_owner_mac_sign_in(tmp_path, endpoint, route):
    """The real sandbox with a disposable user, no Apple service or real credentials."""
    extra = r"""
import base64
desk.getpass=SimpleNamespace(getuser=lambda: "sample")
def locked(): return 'locked' if (root/'locked').exists() else 'unlocked'
desk.readiness=lambda: 'locked' if locked()=='locked' else 'ready'
desk.mac_control.desktop_state=web.desktop_state=locked
desk.screen_sharing.available=lambda: not (root/'disabled').exists()
class Login:
    offer=base64.b64encode(b'RFB 003.889\n\x01\x1e\x00').decode()
    submitted=False
    def __init__(self):
        if (root/'timeout').exists(): raise TimeoutError
    def submit(self,response):
        assert response=='c2FtcGxl'
        self.submitted=True
    def poll(self):
        if not hasattr(self,'pending'):
            self.pending=True
            return None
        if (root/'reject').exists(): return False
        return True
    def open_display(self): return self
    @property
    def partial(self): return (root/'partial').exists()
    def snapshot(self):
        if (root/'no-picture').exists(): return None
        return Path("src/reflexio_agent/interfaces/assets/app-icon.png").read_bytes()
    def set_paused(self,paused): pass
    def perform(self,command):
        assert locked()=='locked'
        with (root/'shared-input').open("a") as f: f.write(command['kind']+"\n")
    def close(self): pass
def render(self, session):
    age = 1.5 if (root/'slow-picture').exists() else 0
    if (root/'expired-start').exists():
        (root/'expired-start').unlink()
        age = 2.9
    return time.monotonic()-age, session.snapshot()
Display.render_shared=render
desk.screen_sharing.SignIn=Login
"""
    with desktop_clients(tmp_path, endpoint, extra=extra) as (host, phone, _):
        host.locator("#devicesNav").click()
        toggle = host.locator("#ownerDevices [role=switch]")
        toggle.click()
        button = host.locator(".desktop-signin button")
        expect(button).to_be_enabled()
        locked = tmp_path / "locked"
        locked.touch()
        # Opening must refresh a stale grant and start without a second click.
        phone.wait_for_function("!checkingDevices")
        phone.evaluate("""() => {
            privateDesktop.presence({desktop:false});
            const original = window.fetch;
            window.fetch = async (...args) => {
                window.fetch = original;
                await new Promise(resolve => { window.finishHeartbeat = resolve; });
                return Response.json({desktop:false, owner:"test", workspace:true});
            };
            void refreshDevices();
        }""")
        phone.locator("#chat textarea").fill("/remote")
        phone.locator("#chat textarea").press("Enter")
        expect(phone.locator("#privateDesktop")).to_be_visible()
        phone.evaluate("finishHeartbeat()")
        connect = phone.locator("#connectDesktop")
        notice = phone.locator("#desktopNotice")
        expect(notice).to_contain_text("Unlock the Mac locally")
        locked.unlink()
        button.click()
        expect(button).to_have_text("Remove Mac sign-in")
        locked.touch()
        # A viewer cached across an upgrade cannot process intermediate
        # verification states. Do not offer Mac sign-in to that page.
        assert phone.evaluate("""async () => (await api('/private-desktop', {
            method:'POST', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({action:'challenge'})
        })).json()""") == {"state": "locked"}
        form = phone.frame_locator("#privateDesktop iframe")
        viewer = phone.locator("#desktopFrame")
        exit_button = phone.locator("#exitDesktop")
        (tmp_path / "timeout").touch()
        connect.click()
        expect(notice).to_contain_text("didn’t respond in time")
        expect(phone.locator("#privateDesktop iframe")).to_have_count(0)
        (tmp_path / "timeout").unlink()
        # A late start reply cannot display the login form until the Mac
        # rechecks the still-active grant after the app switch.
        hold_desktop_reply(phone, "start")
        connect.click()
        phone.wait_for_function("!!window.deliverReply")
        switch_app(phone, True)
        phone.evaluate("deliverReply()")
        expect(phone.locator("#privateDesktop iframe")).to_have_count(0)
        with phone.expect_request(
            lambda req: (
                req.url.endswith("/private-desktop")
                and (req.post_data_json or {}).get("action") == "sign-in"
            ),
            timeout=2500,
        ):
            switch_app(phone, False)
        # The account is populated before the resumed view acknowledges the form.
        # Wait for the parent to expose the iframe before sending keyboard input.
        expect(phone.locator("#privateDesktop iframe")).to_be_visible()
        account, password = form.locator("#account"), form.locator("#secret")
        expect(account).to_have_value("sample")
        expect(account).to_have_attribute("autocomplete", "username")
        expect(password).to_have_attribute("type", "password")
        expect(password).to_have_attribute("autocomplete", "current-password")
        expect(form.locator("p")).to_contain_text("Password AutoFill")
        expect(form.locator("p")).to_contain_text(
            "macOS may lock the Mac on disconnect or leave it unlocked"
        )
        account.press("Enter")
        expect(password).to_be_focused()
        phone.evaluate("""() => {
            const post = MessagePort.prototype.postMessage;
            MessagePort.prototype.postMessage = function(...args) {
                if (typeof args[0] !== "number") return post.apply(this, args);
                MessagePort.prototype.postMessage = post;
                window.resumeForm = () => post.apply(this, args);
            };
        }""")
        switch_app(phone, True)
        expect(phone.locator("#privateDesktop iframe")).to_be_hidden()
        switch_app(phone, False)
        phone.wait_for_function("!!window.resumeForm")
        expect(phone.locator("#privateDesktop iframe")).to_be_hidden()
        phone.evaluate("resumeForm()")
        expect(password).to_be_visible()
        expect(account).to_have_value("sample")
        password.fill("disposable")
        # Releasing a press begun in the old view cannot submit credentials.
        sign_in = form.locator("button")
        box = sign_in.bounding_box()
        assert box
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        phone.mouse.move(x, y)
        phone.mouse.down()
        switch_app(phone, True)
        switch_app(phone, False)
        expect(sign_in).to_be_visible()
        phone.mouse.up()
        expect(password).to_have_value("disposable")
        sign_in.dispatch_event("pointerdown")
        sign_in.dispatch_event("pointercancel")
        sign_in.dispatch_event("click", {"detail": 1})
        expect(password).to_have_value("disposable")
        sign_in.focus()
        phone.keyboard.down("Space")
        switch_app(phone, True)
        switch_app(phone, False)
        expect(sign_in).to_be_visible()
        sign_in.focus()
        sign_in.evaluate("""button => {
            button.addEventListener("keyup", event => {
                button.dataset.canceled = String(event.defaultPrevented);
            }, {once:true});
        }""")
        phone.keyboard.down("Space")
        phone.keyboard.up("Space")
        expect(sign_in).to_have_attribute("data-canceled", "true")
        expect(password).to_have_value("disposable")
        expect(viewer).to_be_hidden()
        assert phone.evaluate(
            'document.querySelector("#privateDesktop iframe").contentDocument === null'
        )
        phone.wait_for_timeout(3200)
        exit_button.click()
        expect(phone.locator("#privateDesktop iframe")).to_have_count(0)
        assert locked.exists()
        # An owner iPhone reads its offer independently. Switching apps must
        # retire the first panel and ignore its late response.
        phone.evaluate("""() => {
            window.panels = [];
            window.webkit = {messageHandlers:{macLogin:{postMessage:async({action,lease,manual})=>{
                if (action === "close") return;
                const result = await api("/private-desktop", {method:"POST",
                    headers:{"Content-Type":"application/json"},
                    body:JSON.stringify({action:"phone-login",lease})});
                const offer = await result.json();
                return new Promise(resolve => panels.push({resolve,offer,manual}));
            }}}};
        }""")
        phone.locator("#chat textarea").fill("/remote")
        phone.locator("#chat textarea").press("Enter")
        phone.wait_for_function("panels.length === 1")
        assert phone.evaluate("panels[0].offer.account") == "sample"
        # Let the pause reach the host ahead of an in-flight heartbeat.
        phone.evaluate("""() => {
            const send = window.fetch;
            window.fetch = async (...args) => {
                if (args[0] === "/private-desktop" &&
                    JSON.parse(args[1].body).action === "sign-in") {
                    window.fetch = send;
                    await new Promise(resolve => window.releaseBeat = resolve);
                    const reply = await send(...args);
                    window.beatState = (await reply.clone().json()).state;
                    return reply;
                }
                return send(...args);
            };
        }""")
        phone.wait_for_function("!!window.releaseBeat")
        with phone.expect_response(
            lambda r: (
                r.url.endswith("/private-desktop")
                and (r.request.post_data_json or {}).get("action") == "pause"
            )
        ):
            switch_app(phone, True)
        phone.evaluate("releaseBeat()")
        phone.wait_for_function("window.beatState === 'paused'")
        switch_app(phone, False)
        phone.wait_for_function("panels.length === 2")
        assert phone.evaluate("panels[0].offer.scope === panels[1].offer.scope")
        phone.evaluate("panels[0].resolve('stale')")
        expect(viewer).to_be_hidden()
        assert phone.evaluate("panels[0].manual") == "no"
        (tmp_path / "reject").touch()
        phone.evaluate("panels[1].resolve('c2FtcGxl')")
        expect(notice).to_contain_text("Mac sign-in failed")
        (tmp_path / "reject").unlink()
        connect.click()
        phone.wait_for_function("panels.length === 3")
        assert phone.evaluate("panels[2].manual") == "yes"
        phone.evaluate("panels[2].resolve(null); delete window.webkit")
        expect(phone.locator("#privateDesktop")).not_to_be_visible()
        phone.locator("#chat textarea").fill("/remote")
        phone.locator("#chat textarea").press("Enter")
        # A missing or too-long field cannot be silently truncated by the library.
        expect(password).to_have_value("")
        form.locator("#secret").press("Enter")
        expect(form.locator("button")).to_be_enabled()
        form.locator("#secret").fill("x" * 64)
        form.locator("#secret").press("Enter")
        expect(notice).to_contain_text("interrupted")
        assert locked.exists()

        def submit():
            expect(account).to_have_value("sample")
            form.locator("#secret").fill("disposable")
            # Stub the unavailable account service at the noVNC boundary.
            form.locator("button").evaluate("""button => {
                window.ScreenClient.prototype.sendCredentials = function() {
                    this._sock._websocket.send(new TextEncoder().encode('sample'));
                };
            }""")
            form.locator("#secret").press("Enter")

        # A delayed noVNC callback belongs to the view that submitted it.
        connect.click()
        expect(account).to_have_value("sample")
        password.fill("disposable")
        form.locator("button").evaluate("""button => {
            window.ScreenClient.prototype.sendCredentials = function() {
                const bytes = new TextEncoder().encode("sample");
                window.delayed = () => this._sock._websocket.send(bytes);
            };
            button.click();
        }""")
        switch_app(phone, True)
        switch_app(phone, False)
        expect(password).to_be_visible()
        form.locator("button").evaluate("() => window.delayed()")
        expect(notice).to_contain_text("ended")
        expect(viewer).to_be_hidden()

        # Submit while a heartbeat reply is outstanding. Leaving must cancel
        # the queued submission, even if that heartbeat succeeds later.
        connect.click()
        expect(password).to_be_visible()
        hold_desktop_reply(phone, "sign-in")
        phone.wait_for_function("!!window.deliverReply")
        submit()
        expect(phone.locator("#privateDesktop iframe")).to_have_count(0)
        switch_app(phone, True)
        phone.evaluate("""() => {
            const send = window.fetch;
            window.fetch = async (...args) => {
                const result = await send(...args);
                if (args[0] === "/private-desktop" && JSON.parse(args[1].body).action === "end") {
                    window.fetch = send;
                    window.ended = true;
                    throw new Error("Lost end acknowledgement");
                }
                return result;
            };
            deliverReply();
        }""")
        switch_app(phone, False)
        expect(notice).to_contain_text("ended")
        expect(viewer).to_be_hidden()
        phone.wait_for_function("window.ended === true")
        (tmp_path / "reject").touch()
        connect.click()
        submit()
        expect(notice).to_contain_text("Mac sign-in failed")
        assert locked.exists()
        (tmp_path / "reject").unlink()
        # Apple account authentication is independent of a console unlock.
        (tmp_path / "no-picture").touch()
        if route is not None:
            (tmp_path / "partial").touch()
        connect.click()
        submit()
        expect(notice).to_contain_text("Opening the shared display")
        expect(viewer).to_be_hidden()
        error = "only part of the display arrived" if route is not None else "didn’t send a display"
        expect(notice).to_contain_text(error, timeout=18000)
        expect(connect).to_be_visible()
        assert not (tmp_path / "input").exists()
        (tmp_path / "no-picture").unlink()
        (tmp_path / "partial").unlink(missing_ok=True)
        exit_button.click()
        phone.locator("#chat textarea").fill("/remote")
        phone.locator("#chat textarea").press("Enter")
        slow = tmp_path / "slow-picture"
        slow.touch()
        (tmp_path / "expired-start").touch()
        with phone.expect_request(
            lambda r: (
                r.url.endswith("/private-desktop")
                and bool((r.post_data_json or {}).get("refresh"))
                and not (tmp_path / "expired-start").exists()
            )
        ):
            submit()
        expect(viewer).to_be_visible()
        assert locked.exists()
        expect(phone.locator("#privateTitle")).to_have_text("Mac · Screen Sharing")
        # An old shared picture plus a little network delay can expire before
        # the first key reaches the Mac. Return queued behind it must not run.
        held_during_refresh(phone, viewer, phone.locator('[data-remote-key="return"]'), slow)
        dropped = phone.locator("#desktopDropped")
        assert not (tmp_path / "shared-input").exists()
        viewer.tap()
        expect(dropped).to_be_hidden()
        phone.locator("#desktopInput").press("a")
        phone.locator("#desktopInput").press("Enter")
        log = tmp_path / "shared-input"
        for _ in range(100):
            if log.exists() and "return" in log.read_text():
                break
            phone.wait_for_timeout(50)
        assert log.read_text().splitlines() == ["tap", "text", "return"]
        assert not (tmp_path / "input").exists()
        assert locked.exists()
        expect(exit_button).to_have_text("Disconnect")
        switch_app(phone, True)
        expect(viewer).to_be_hidden()
        switch_app(phone, False)
        expect(viewer).to_be_visible()
        # Simulate a successful console unlock during Screen Sharing.
        locked.unlink()
        expect(host.locator("#remoteActive")).to_be_visible()
        with phone.expect_response(
            lambda r: (
                r.url.endswith("/private-desktop")
                and (r.request.post_data_json or {}).get("action") == "end"
            )
        ):
            exit_button.click()
        expect(host.locator("#remoteActive")).to_be_hidden()
        assert not locked.exists()
        locked.touch()
        # Lose replies after the Mac processed each step, including the final
        # transition to frames. Neither verification may be submitted twice.
        phone.evaluate("""() => {
            const send = window.fetch;
            window.steps = [];
            window.fetch = async (...args) => {
                const reply = await send(...args);
                if (args[0] !== "/private-desktop") return reply;
                const body = JSON.parse(args[1].body);
                if (body.action === "progress") {
                    if (Object.keys(body).sort().join() !== "action,receipt")
                        throw Error("payload");
                    window.steps.push("progress");
                }
                if (body.action === "start" || body.action === "sign-in" &&
                    (body.response || (await reply.clone().json()).state === "connected")) {
                    window.steps.push(body.response ? body.action : "connected");
                    throw new TypeError("reply lost");
                }
                return reply;
            };
        }""")
        phone.locator("#chat textarea").fill("/remote")
        phone.locator("#chat textarea").press("Enter")
        submit()
        expect(viewer).to_be_visible()
        assert phone.evaluate("steps") == [
            "start",
            "progress",
            "sign-in",
            "progress",
            "connected",
            "progress",
        ]
        switch_app(phone, True)
        (tmp_path / "disabled").touch()
        button.click()
        switch_app(phone, False)
        expect(button).to_have_text("Allow Mac sign-in")
        expect(button).to_be_disabled()
        expect(notice).to_contain_text("ended")
        assert locked.exists()
        toggle.click()
        expect(button).to_have_count(0)


@pytest.mark.browser
@pytest.mark.e2e
def test_own_terminal_preference(tmp_path, endpoint, route):
    """A suggested reviewer cannot grant the phone permission to approve commands."""
    extra = """
from reflexio_agent.core import engine
def ask(self, messages, purpose, **kw):
    if purpose != "chat": return {}
    if (root/"reply").read_text() == "unsupported tool":
        return {"tool":"settings","args":{"terminal":"review","browser_default":"allow"}}
    return {"reply": (root/"reply").read_text()}
engine.Requests.ask = ask
"""
    with desktop_clients(tmp_path, endpoint, extra=extra) as (host, phone, _):
        host.locator("#devicesNav").click()
        grant = host.get_by_text("Allow terminal approvals", exact=True)
        revoke = host.get_by_text("Revoke terminal approvals", exact=True)
        draft = phone.locator("#chat textarea")
        cards = phone.locator("article .terminal-setting")

        def send(question, reply):
            count = cards.count()
            (tmp_path / "reply").write_text(reply)
            draft.fill(question)
            draft.press("Enter")
            expect(cards).to_have_count(count + 1)
            expect(phone.locator("#stop")).to_be_hidden()
            return cards.last

        card = send(
            "Can you review CLI commands instead of asking for approval?", "/settings action-review"
        )
        expect(card).to_contain_text("Allow terminal approvals")
        expect(card.locator("option[value=review]")).to_have_count(0)
        expect(card).not_to_contain_text("Remote desktop")
        card = send("Show me the CLI permission", "unsupported tool")
        expect(card.locator("select")).to_have_value("ask")
        expect(card.get_by_text("Apply")).to_be_disabled()
        assert phone.evaluate("terminalPreference()") == "ask"
        grant.click()
        expect(revoke).to_be_visible()
        phone.evaluate("refreshDevices()")
        expect(card.locator("select")).to_have_value("ask")
        card = send("Use the AI judge for CLI", "/settings terminal review")
        expect(card.locator("select")).to_have_value("review")
        expect(card).to_contain_text("Ask for approval")
        expect(card).to_contain_text("Awaiting confirmation")
        assert phone.evaluate("terminalPreference()") == "ask"
        card.get_by_text("Apply").tap()
        expect(card).to_contain_text("Saved")
        assert phone.evaluate("terminalOptionsFor(id).terminal_mode") == "review"
        assert host.evaluate("terminalPreference()") == "ask"
        card = send("How to change CLI approval?", "Check your settings.")
        card.locator("select").select_option("chat")
        card.get_by_text("Apply").tap()
        expect(card).to_contain_text("Saved")
        assert phone.evaluate("terminalPreference()") == "chat"
        assert phone.evaluate("terminalOptionsFor('other').terminal_mode") == "ask"
        card.locator("select").select_option("review")
        revoke.click()
        expect(grant).to_be_visible()
        grant.click()
        expect(revoke).to_be_visible()
        card.get_by_text("Apply").tap()
        expect(card).to_contain_text("Review expired")
        assert phone.evaluate("terminalPreference()") == "ask"
        phone.locator("#generalNav").evaluate("button => button.click()")
        setting = phone.locator("#terminalMode")
        pending = []
        phone.route("**/device-presence", lambda route: pending.append(route), times=1)
        with phone.expect_request("**/device-presence"):
            setting.select_option("review")
        phone.evaluate("document.dispatchEvent(new Event('interface-language-change'))")
        expect(setting).to_be_disabled()
        expect(setting).to_have_value("review")
        pending.pop().continue_()
        expect(setting).to_be_enabled()
        assert phone.evaluate("terminalPreference()") == "review"
        revoke.click()
        expect(grant).to_be_visible()
        phone.evaluate("refreshDevices()")
        expect(setting).to_have_value("ask")
        expect(phone.locator("#terminalHint")).to_contain_text("Allow terminal approvals")
        grant.click()
        expect(revoke).to_be_visible()
        phone.evaluate("refreshDevices()")
        expect(setting).to_have_value("ask")


@pytest.mark.browser
@pytest.mark.e2e
def test_phone_command_approval(tmp_path, endpoint, route):
    extra = """
from reflexio_agent.core import engine
start = web.DevicePresence.owner_session
def remember_device(self, **kwargs):
    global registry, code
    viewer, key = start(self, **kwargs)
    registry, code = self, self.grants["https", key][0]
    return viewer, key
web.DevicePresence.owner_session = remember_device
def ask(self, messages, purpose, **kw):
    if purpose == "host_review":
        if (root/"replace").exists():
            registry.approve(code, False)
            registry.approve(code, True)
            (root/"replaced").touch()
        return {"decision": (root/"verdict").read_text()}
    if purpose != "chat": return {}
    if "Tool observation:" in str(messages[-1]):
        return {"reply": "Finished check."}
    return {"tool":"host_command","args":{"commands":[["/usr/bin/touch", str(root/"ran")]]}}
engine.Requests.ask = ask
"""
    with desktop_clients(tmp_path, endpoint, extra=extra) as (host, phone, _):
        host.locator("#devicesNav").click()
        menu = host.locator("#ownerDevices details")
        expect(menu).not_to_have_attribute("open", "")
        identity = menu.get_attribute("data-device")
        assert (
            phone.evaluate(
                """async id => (await api("/owner/commands", {
            method:"POST", headers:{"Content-Type":"application/json"},
            body:JSON.stringify({id, enabled:true})})).status""",
                identity,
            )
            == 403
        )
        enable = host.get_by_text("Allow terminal approvals", exact=True)
        revoke = host.get_by_text("Revoke terminal approvals", exact=True)
        draft = phone.locator("#chat textarea")
        banner = phone.locator("#hostApproval")
        run = banner.get_by_text("Run once", exact=True)
        marker = tmp_path / "ran"

        def send():
            draft.fill("Create the test marker")
            draft.press("Enter")

        send()
        expect(banner).to_contain_text("Approve on the server")
        expect(run).to_have_count(0)
        enable.click()
        expect(revoke).to_be_visible()
        phone.evaluate("refreshDevices()")
        expect(run).to_have_count(0)
        phone.locator("#stop").click()
        expect(banner).to_be_hidden()
        assert not marker.exists()
        send()
        expect(run).to_be_visible()
        pending = phone.evaluate(
            "() => ({id, token:banner.dataset.key.split(':').pop(), allow:true})"
        )
        decide = """async data => (await api('/host-decision', {method:'POST',
            headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})).status"""
        assert phone.evaluate(decide, {**pending, "token": "stale"}) == 403
        assert phone.evaluate(decide, {**pending, "scope": "always"}) == 400
        banner.locator("select").select_option("chat")
        run.tap()
        expect(phone.locator("article")).to_contain_text("Finished check.")
        assert marker.exists()
        marker.unlink()
        assert phone.evaluate(decide, pending) == 403
        assert phone.evaluate("terminalPreference()") == "chat"
        assert phone.evaluate("terminalPreference('another')") == "ask"
        (tmp_path / "verdict").write_text("allow")
        send()
        expect(phone.get_by_text("Finished check.", exact=True)).to_have_count(2)
        assert marker.exists()
        marker.unlink()
        # A stale tab must not reuse its previous AI selection on a new grant.
        revoke.click()
        expect(enable).to_be_visible()
        enable.click()
        expect(revoke).to_be_visible()
        send()
        expect(run).to_be_visible()
        assert not marker.exists()
        phone.locator("#stop").click()
        expect(banner).to_be_hidden()
        expect(phone.locator("#stop")).to_be_hidden()
        phone.evaluate("refreshDevices()")
        (tmp_path / "verdict").write_text("ask")
        send()
        expect(run).to_be_visible()
        revoke.click()
        expect(enable).to_be_visible()
        enable.click()
        expect(banner).to_be_hidden()
        assert not marker.exists()
        expect(revoke).to_be_visible()
        expect(phone.locator("#stop")).to_be_hidden()
        phone.evaluate("refreshDevices()")
        assert phone.evaluate("terminalPreference()") == "ask"
        draft.fill("/settings terminal chat")
        draft.press("Enter")
        review = phone.locator("#settingReview")
        review.get_by_text("Apply").tap()
        expect(review).to_contain_text("Saved")
        phone.keyboard.press("Escape")
        assert phone.evaluate("terminalPreference()") == "chat"
        (tmp_path / "verdict").write_text("allow")
        (tmp_path / "replace").touch()
        stop = phone.locator("#stop")
        previous = stop.get_attribute("data-run")
        send()
        expect(stop).not_to_have_attribute("data-run", previous)
        expect(stop).to_be_hidden()
        assert (tmp_path / "replaced").exists()
        assert not marker.exists()


@pytest.mark.browser
@pytest.mark.e2e
def test_setup_handoff_is_navigation_only(tmp_path, endpoint):
    (tmp_path / "provider").touch()
    with desktop_clients(tmp_path, endpoint) as (host, phone, _):
        host.locator("#ownerDevices [role=switch]").click()
        phone.evaluate("refreshDevices()")
        expect(phone.locator("#controlRecovery")).to_be_hidden()
        box = phone.locator("#chat textarea")
        box.fill("/settings setup browser")
        box.press("Enter")
        menu = phone.locator("#settingReview")
        expect(menu).to_contain_text("Review setup")
        assert (
            phone.evaluate("""async () => (await api("/assisted-setup",{
          method:"POST",headers:{"Content-Type":"application/json"},
          body: JSON.stringify({action:"plan", preference:"browser"})})).status""")
            == 403
        )
        calls = []
        host.on(
            "request",
            lambda r: (
                calls.append((r.post_data_json or {})["action"])
                if r.url.endswith("/assisted-setup")
                else None
            ),
        )
        menu.get_by_text("Take control").click()
        expect(phone.locator("#desktopFrame")).to_be_visible(timeout=12000)
        review = host.locator("#remoteSetup")
        expect(review).to_be_visible(timeout=10000)
        assert not calls
        review.click()
        expect(host.locator(".assisted-setup")).to_contain_text("Isolated browser")
        assert calls == ["plan"]
        phone.locator("#exitDesktop").click()
        expect(host.locator("#remoteActive")).to_be_hidden(timeout=8000)
        assert calls == ["plan"]


@pytest.mark.browser
@pytest.mark.e2e
def test_local_personal_access_in_chat_without_settings(tmp_path, endpoint):
    from reflexio_agent.configuration.permissions import PermissionRules

    sample = tmp_path / "profile/personal/contacts/Alex.vcf"
    sample.parent.mkdir(parents=True)
    sample.write_text("BEGIN:VCARD\nVERSION:3.0\nUID:example\nFN:Test Person\nEND:VCARD\n")
    rules = PermissionRules(tmp_path / "profile")
    setup = """
from reflexio_agent.models import Requests
def ask(self,messages,purpose,**kw):
    if purpose == "host_review": return {"decision":"allow"}
    if purpose != "chat": return {}
    if not hasattr(self,"asked"):
        self.asked = True
        return {"tool":"personal","args":{"op":"read","source":"contacts","id":"Alex.vcf"}}
    return {"reply":"Found Alex" if "Test Person" in str(messages[-1]) else "No result"}
Requests.ask = ask
"""
    with (
        sync_playwright() as p,
        service(tmp_path, endpoint, "--host-commands", "--local-only", setup=setup) as link,
    ):
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(link)
        draft = page.locator("#chat textarea")
        draft.fill("/interface remove settings")
        draft.press("Enter")
        with page.expect_navigation():
            page.get_by_role("button", name="Apply", exact=True).click()
        expect(page.locator("#personalNav")).to_have_count(0)
        for choice in ("Decline", "Allow once", "Allow and remember", None):
            draft.fill("Find my contact Alex")
            draft.press("Enter")
            if choice:
                page.get_by_role("button", name=choice, exact=True).click(timeout=10000)
            expect(page.locator("#stop")).to_be_hidden(timeout=10000)
            expected = "No result" if choice == "Decline" else "Found Alex"
            expect(page.get_by_label("Assistant reply").last).to_contain_text(expected)
            assert bool(rules.read().get("personal_grants")) == (
                choice in ("Allow and remember", None)
            )
        rules.set("personal", "read:contacts", "block")
        draft.fill("Find my contact Alex again")
        draft.press("Enter")
        expect(page.get_by_label("Assistant reply").last).to_contain_text("No result")
        assert sample.is_file()
        browser.close()
