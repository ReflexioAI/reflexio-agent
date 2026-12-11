import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from reflexio_agent.interfaces.browser_requests import BrowserRequests
from reflexio_agent.tools import host

pytestmark = pytest.mark.integration


def test_approved_batch(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_TEST_SECRET", "private")
    prompts = BrowserRequests()
    pending = threading.Event()
    ran = []

    def approve(details, check):
        prompts.request("session", details, check, pending.set)

    args = {"cwd": str(tmp_path), "commands": [["pwd"], ["env"], ["false"], ["touch", "extra"]]}
    with ThreadPoolExecutor() as worker:
        task = worker.submit(host.execute, args, approve, lambda: None, lambda *e: ran.append(e))
        assert pending.wait(2)
        request = prompts.current("session")
        assert request and request["commands"][0][0].startswith("/")
        assert request["cwd"] == str(tmp_path) and not ran
        assert not prompts.answer("other", request["token"], True)
        assert prompts.answer("session", request["token"], True)
        assert not prompts.answer("session", request["token"], True)
        result = task.result(timeout=5)
    assert result[0]["output"].strip() == str(tmp_path)
    assert "REFLEXIO_TEST_SECRET" not in result[1]["output"]
    assert len(ran) == 3 and result[-1]["returncode"] != 0
    assert not (tmp_path / "extra").exists()


@pytest.mark.parametrize("commands", [[], ["pwd"], [[""]], [["a\0"]], [["missing-reflexio-cli"]]])
def test_invalid_batch(commands):
    with pytest.raises(ValueError):
        host.execute({"commands": commands}, pytest.fail, pytest.fail, pytest.fail)


@pytest.mark.parametrize(
    "commands, allowed",
    [
        ([["/usr/bin/uname", "-s"], ["/bin/ls", "-la"]], True),
        ([], False),
        ([["/tmp/uname", "-s"]], False),
        ([["/usr/bin/uname", "-X"]], False),
        ([["/usr/bin/uname", "-s"], ["/bin/sh", "-c", "uname -s"]], False),
        ([["/usr/bin/security", "find-generic-password"]], False),
    ],
)
def test_trust_requires_supported_system_executables_and_arguments(commands, allowed):
    assert host.can_trust({"commands": commands}) is allowed


@pytest.mark.browser
def test_chat_runs_command_only_after_approval(tmp_path):
    import os
    import subprocess
    import sys

    from playwright.sync_api import expect, sync_playwright

    alternate = tmp_path / "two  spaces café"
    alternate.mkdir()
    script = """
from reflexio_agent.configuration import home
from reflexio_agent.interfaces.web import serve
from reflexio_agent.models import Requests
def ask(self, messages, purpose, **kwargs):
    if purpose != 'chat':
        return {'changes': []}
    if 'Tool observation:' in str(messages[-1]):
        if 'Unknown tool' in str(messages[-1]):
            return {'reply': 'Host commands unavailable in workspace mode.'}
        return {'reply': 'Host check finished.'}
    user = str(messages[-1])
    if 'shell script' in user:
        return {'tool': 'host_command', 'args': {'commands': [['/bin/sh', '-c', 'uname -s']]}}
    args = {'commands': [['/usr/bin/uname', '-s']]}
    if 'different directory' in user:
        args['cwd'] = str(home() / 'two  spaces café')
    if 'different arguments' in user:
        args['commands'] = [['/usr/bin/uname', '-m']]
    return {'tool': 'host_command', 'args': args}
Requests.ask = ask
serve(0, True, '')
"""
    with subprocess.Popen(
        [sys.executable, "-c", script],
        env={**os.environ, "REFLEXIO_HOME": str(tmp_path)},
        stdout=subprocess.PIPE,
        text=True,
    ) as server:
        try:
            assert server.stdout
            url = server.stdout.readline().split()[-1]
            with sync_playwright() as driver:
                browser = driver.chromium.launch()
                page = browser.new_page()
                page.goto(url)
                banner = page.get_by_role("region", name="Terminal approval")
                mode = page.get_by_role("combobox", name="Terminal permissions")

                def open_general():
                    page.get_by_role("button", name="Account menu").click()
                    page.get_by_role("button", name="Settings", exact=True).click()
                    page.get_by_role("button", name="General", exact=True).click()

                expect(mode).to_be_hidden()
                expect(banner).to_be_hidden()
                open_general()
                expect(page.get_by_role("heading", name="General", exact=True)).to_be_visible()
                expect(mode).to_have_value("ask")
                page.get_by_role("button", name="Back to chat").click()
                page.get_by_role("button", name="Agent details").click()
                expect(page.get_by_text("Host commands enabled", exact=True)).to_be_visible()
                page.keyboard.press("Escape")
                page.get_by_role("textbox", name="Message").fill("Check the OS on this host")
                page.get_by_role("textbox", name="Message").press("Enter")
                expect(banner.get_by_role("button", name="Run once")).to_be_visible()
                expect(banner).to_contain_text("Run terminal commands on")
                expect(
                    page.locator("article").get_by_role("button", name="Run once")
                ).to_have_count(0)
                expect(page.locator("#runActivity")).to_have_text("Waiting for terminal approval…")
                expect(banner.locator("input")).to_have_count(0)
                expect(banner.locator("li code")).to_have_text(re.compile(r"/uname -s$"))
                banner.get_by_role("button", name="Run once").click()
                expect(banner).to_be_hidden()
                expect(page.get_by_text("Host check finished.")).to_be_visible()
                activity = page.locator('section[data-kind="activity"]')
                expect(activity).to_have_count(1)
                command = activity.get_by_text(re.compile(r'/uname","-s"'))
                expect(command).to_be_hidden()
                activity.get_by_text("Activity", exact=True).click()
                expect(activity.get_by_text("Host command", exact=True)).to_be_visible()
                expect(command).to_be_hidden()
                activity.get_by_text("Host command", exact=True).click()
                expect(command).to_be_visible()
                expect(activity.get_by_text("Exit status 0")).to_be_visible()
                expect(activity.get_by_text(os.uname().sysname, exact=True)).to_be_visible()
                page.reload()
                expect(page.get_by_text("Host check finished.")).to_be_visible()
                expect(command).to_be_hidden()
                activity.get_by_text("Activity", exact=True).click()
                activity.get_by_text("Host command", exact=True).click()
                expect(command).to_be_visible()

                def ask_again():
                    message = page.get_by_role("textbox", name="Message")
                    message.fill("Check this host again")
                    message.press("Enter")

                ask_again()
                banner.get_by_role("button", name="Decline").click()
                expect(banner).to_be_hidden()
                expect(page.get_by_text("Host check finished.")).to_have_count(2)
                open_general()
                mode.select_option("workspace")
                expect(
                    page.get_by_text(
                        "Keep terminal commands in the isolated Docker workspace.", exact=False
                    )
                ).to_be_visible()
                page.get_by_role("button", name="Back to chat").click()
                ask_again()
                expect(
                    page.get_by_text("Host commands unavailable in workspace mode.")
                ).to_be_visible()
                expect(activity).to_have_count(3)
                activity.nth(1).get_by_text("Activity", exact=True).click()
                activity.nth(1).get_by_text("Host command · Failed", exact=True).click()
                expect(command).to_have_count(1)
                activity.last.get_by_text("Activity", exact=True).click()
                activity.last.get_by_text("Host command · Failed", exact=True).click()
                expect(activity.last.get_by_text("Unknown tool", exact=False)).to_be_visible()
                expect(banner).to_be_hidden()
                page.reload()
                open_general()
                expect(mode).to_have_value("workspace")
                mode.select_option("trusted")
                page.get_by_role("button", name="Back to chat").click()
                ask_again()
                trust_button = banner.get_by_role("button", name="Run and trust this batch")
                expect(trust_button).to_be_visible()
                permissions = tmp_path / "permissions.json"
                permissions.mkdir()
                page.once("dialog", lambda dialog: dialog.dismiss())
                with (
                    page.expect_response("**/host-decision") as denied,
                    page.expect_event("dialog") as alert,
                ):
                    trust_button.click()
                assert denied.value.status == 409
                expect(banner.get_by_role("button", name="Run once")).to_be_visible()
                assert alert.value.message == "Could not save this trusted command. Try Run once."
                permissions.rmdir()
                trust_button.click()
                expect(page.get_by_text("Host check finished.")).to_have_count(3)

                # A new conversation can use the saved host rule after a reload.
                page.reload()
                page.get_by_role("button", name="New chat", exact=True).click()
                ask_again()
                expect(page.get_by_text("Host check finished.")).to_have_count(1)
                expect(banner).to_be_hidden()
                activity.get_by_text("Activity", exact=True).click()
                activity.get_by_text("Host command", exact=True).click()
                expect(activity.get_by_text("Exit status 0")).to_be_visible()

                message = page.get_by_role("textbox", name="Message")
                for prompt, eligible, count in (
                    ("Check in a different directory", True, 2),
                    ("Check with different arguments", True, 3),
                    ("Check with a shell script", False, 4),
                ):
                    message.fill(prompt)
                    message.press("Enter")
                    expect(banner.get_by_role("button", name="Run once")).to_be_visible()
                    expect(trust_button).to_have_count(int(eligible))
                    if prompt == "Check in a different directory":
                        expected_directory = json.dumps(str(alternate.resolve()))
                        assert banner.locator("p code").inner_text() == expected_directory
                    if not eligible:
                        forged = page.evaluate("""async () => {
                          const id = localStorage.session;
                          const headers = {Authorization: 'Bearer ' + sessionStorage.access};
                          const rows = await fetch('/' + id, {
                            headers: {...headers, 'X-Reflexio-Render': 'markdown'},
                          }).then(response => response.json());
                          const token = rows.find(row => row.kind === 'host_request').data.token;
                          const response = await fetch('/host-decision', {
                            method: 'POST',
                            headers: {...headers, 'Content-Type': 'application/json'},
                            body: JSON.stringify({id, token, allow: true, scope: 'trusted'}),
                          });
                          return response.status;
                        }""")
                        assert forged == 400
                    banner.get_by_role("button", name="Decline").click()
                    expect(page.get_by_text("Host check finished.")).to_have_count(count)

                open_general()
                page.get_by_role("button", name="Revoke").click()
                expect(page.get_by_text("No trusted commands saved.")).to_be_visible()
                page.get_by_role("button", name="Back to chat").click()
                ask_again()
                expect(trust_button).to_be_visible()
                banner.get_by_role("button", name="Decline").click()
                browser.close()
        finally:
            server.terminate()


def test_host_prompt_describes_current_target(monkeypatch):
    from reflexio_agent.context.prompt import build_system_prompt

    monkeypatch.setattr(host.platform, "system", lambda: "Darwin")
    enabled = build_system_prompt(set(), html_preview=True, host_commands=True)
    assert "service computer runs macOS" in enabled
    assert '"tool":"host_command"' in enabled
    disabled = build_system_prompt(set(), html_preview=True, host_commands=False)
    assert "unavailable in this execution context" in disabled
    assert "interactive terminal chat" in disabled
    assert '"tool":"host_command"' not in disabled


def test_terminal_approval_uses_tty_and_scopes_grant(monkeypatch):
    import os
    import pty

    from reflexio_agent.interfaces import terminal

    master, slave = pty.openpty()
    with os.fdopen(master, "wb", buffering=0) as keyboard, os.fdopen(slave) as tty:
        monkeypatch.setattr(terminal.sys, "stdin", tty)
        monkeypatch.setattr(terminal.sys.stderr, "isatty", lambda: True)
        approve = terminal.terminal_host_prompt()
        assert approve
        details = {"host": "test host", "commands": [["uname"]]}
        for answer in (b"once\n", b"no\n", b"chat\n"):
            keyboard.write(answer)
            if answer == b"no\n":
                with pytest.raises(ValueError, match="declined"):
                    approve(details, lambda: None)
            else:
                approve(details, lambda: None)
        approve(details, pytest.fail)
        fresh = terminal.terminal_host_prompt()
        assert fresh
        keyboard.write(b"\n")
        with pytest.raises(ValueError, match="declined"):
            fresh(details, lambda: None)


def test_desktop_app_approval_is_for_a_fixed_launch_only(monkeypatch):
    from reflexio_agent.tools import desktop_apps

    monkeypatch.setattr(desktop_apps.sys, "platform", "darwin")
    calls = []

    def start(argv, **_):
        calls.append(argv)
        return {"returncode": 0}

    def denied(*_):
        raise ValueError("declined")

    monkeypatch.setattr(desktop_apps, "command", start)
    with pytest.raises(ValueError, match="declined"):
        desktop_apps.open_app("Calculator", denied, lambda: None)
    with pytest.raises(ValueError, match="supported Mac app"):
        desktop_apps.open_app("Terminal", pytest.fail, lambda: None)
    assert not calls
    requested = []
    assert desktop_apps.open_app(
        "Calculator", lambda *args: requested.append(args), lambda: None
    ) == {"opened": "Calculator"}
    assert requested == [("app", "Calculator", None)]
    assert calls == [["/usr/bin/open", "-a", "/System/Applications/Calculator.app"]]
    monkeypatch.setattr(desktop_apps, "command", lambda *_, **__: {"returncode": 1})
    with pytest.raises(ValueError, match="Could not open Calculator"):
        desktop_apps.open_app("Calculator", lambda *_: None, lambda: None)
