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


@pytest.mark.browser
def test_chat_runs_command_only_after_approval(tmp_path):
    import os
    import subprocess
    import sys

    from playwright.sync_api import expect, sync_playwright

    script = """
from reflexio_agent.interfaces.web import serve
from reflexio_agent.models import Requests
def ask(self, messages, purpose, **kwargs):
    if purpose != 'chat':
        return {'changes': []}
    if 'Tool observation:' in str(messages[-1]):
        return {'reply': 'Host check finished.'}
    return {'tool': 'host_command', 'args': {'commands': [['uname', '-s']]}}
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
                page.get_by_role("button", name="Agent details").click()
                expect(page.get_by_text("Host commands enabled", exact=True)).to_be_visible()
                page.keyboard.press("Escape")
                page.get_by_role("textbox", name="Message").fill("Check the OS on this host")
                page.get_by_role("textbox", name="Message").press("Enter")
                expect(page.get_by_role("button", name="Run once")).to_be_visible()
                expect(page.get_by_text("Host command started")).to_have_count(0)
                card = page.locator('section[data-kind="host_request"]')
                expect(card.locator("input")).to_have_count(0)
                expect(card.locator("li code")).to_have_text(re.compile(r"/uname -s$"))
                page.get_by_role("button", name="Run once").click()
                expect(page.get_by_text("Host check finished.")).to_be_visible()
                page.get_by_text("Exit status 0").click()
                expect(page.get_by_text(os.uname().sysname, exact=True)).to_be_visible()

                def ask_again():
                    message = page.get_by_role("textbox", name="Message")
                    message.fill("Check this host again")
                    message.press("Enter")

                ask_again()
                page.get_by_role("button", name="Allow for this chat").click()
                expect(page.get_by_text("Host check finished.")).to_have_count(2)
                ask_again()
                expect(page.get_by_text("Host check finished.")).to_have_count(3)
                page.get_by_role("button", name="Revoke host access").click()
                ask_again()
                expect(page.get_by_role("button", name="Run once")).to_be_visible()
                browser.close()
        finally:
            server.terminate()


def test_session_grant_is_bound_to_requesting_client():
    prompts = BrowserRequests()
    waiting = threading.Event()
    with ThreadPoolExecutor() as worker:
        task = worker.submit(prompts.request, "chat", {}, lambda: None, waiting.set, client="first")
        assert waiting.wait(2)
        request = prompts.current("chat", client="second")
        assert request and "canGrant" not in request
        token = request["token"]
        assert not prompts.answer("chat", token, True, remember_for="second")
        assert prompts.answer("chat", token, True, remember_for="first")
        task.result(timeout=2)
    assert prompts.granted("chat", "first")
    assert not prompts.granted("chat", "second")
    assert not prompts.granted("chat", None)
    assert not prompts.granted("other", "first")
    prompts.revoke("chat")
    assert not prompts.granted("chat", "first")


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
