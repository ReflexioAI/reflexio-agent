import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from reflexio_agent.interfaces.browser_requests import BrowserRequests
from reflexio_agent.tools import host

pytestmark = pytest.mark.integration


def test_correction_stops_running_command_and_skips_rest_of_batch(tmp_path):
    from reflexio_agent.core.capabilities import Steering

    steering = Steering()
    steering.run = "turn"
    steering.executing = True

    def check():
        if (tmp_path / "started").exists():
            assert steering.offer("turn", "Cancel that.")
        steering.check_action()

    args = {
        "cwd": str(tmp_path),
        "commands": [["sh", "-c", "touch started && sleep 1 && touch late"], ["touch", "next"]],
    }
    with pytest.raises(InterruptedError, match="changed direction"):
        host.execute(args, lambda *_: None, check, lambda *_: None)
    assert steering.take() == ["Cancel that."]
    assert not (tmp_path / "late").exists() and not (tmp_path / "next").exists()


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
    "result, expected",
    [
        ({"decision": "allow"}, "allow"),
        ({"decision": "ask"}, "ask"),
        ({"decision": "block"}, "block"),
        ({"decision": "allow", "extra": True}, "unavailable"),
        ({"decision": []}, "unavailable"),
        (None, "unavailable"),
    ],
)
def test_host_review_only_accepts_explicit_decisions(result, expected):
    from unittest.mock import Mock

    ask = Mock(return_value=result)
    requests = Mock(left=3, secret="redact-this", ask=ask)
    details = {"cwd": "/tmp", "commands": [["/some/tool", "report.txt"]]}
    assert (
        host.review(details, "Read the selected report without using redact-this", requests)
        == expected
    )
    messages, purpose = ask.call_args.args
    assert purpose == "host_review"
    assert messages[0]["role"] == "system"
    payload = json.loads(messages[1]["content"])
    assert payload["commands"] == [["/some/tool", "report.txt"]]
    assert "[redacted]" in payload["request"]


def test_host_review_preserves_the_last_request_and_cancellation():
    from unittest.mock import Mock

    requests = Mock(left=1, secret="")
    assert host.review({}, "Read the report", requests) == "unavailable"
    requests.ask.assert_not_called()
    requests.left = 3
    requests.secret = "private-key"
    assert host.review({"cwd": "/tmp/private-key"}, "Read the report", requests) == "ask"
    requests.ask.assert_not_called()
    requests.left = 3
    requests.ask.side_effect = InterruptedError
    with pytest.raises(InterruptedError):
        host.review({}, "Read the report", requests)


@pytest.mark.browser
def test_chat_runs_command_only_after_approval(tmp_path, monkeypatch):
    import os
    import subprocess
    import sys

    from playwright.sync_api import expect, sync_playwright

    from reflexio_agent.core.sessions import Session

    script = """
import json
import sys
from reflexio_agent.interfaces.web import serve
from reflexio_agent.models import Requests
def ask(self, messages, purpose, **kwargs):
    if purpose == 'host_review':
        data = json.loads(messages[-1]['content'])
        user = data['request']
        if user == 'Review unavailable':
            raise RuntimeError('offline judge')
        if user == 'Review blocked':
            return {'decision': 'block'}
        if user == 'Review uncertain':
            return {'decision': 'ask'}
        if user == 'Review recurring action' and not data['prior_approvals']:
            return {'decision': 'ask'}
        return {'decision': 'allow'}
    if purpose != 'chat':
        return {'changes': []}
    if 'Tool observation:' in str(messages[-1]):
        if 'Unknown tool' in str(messages[-1]):
            return {'reply': 'Host commands unavailable in workspace mode.'}
        return {'reply': 'Host check finished.'}
    user = str(messages[-1])
    if 'Launch PTY' in user:
        return {'tool':'terminal','args':{'action':'start','job':'colors','interactive':True,
            'command':[sys.executable,'-c','print("x"*3000);print(input("color?").upper())']}}
    if 'Review' in user:
        commands = [[sys.executable, '-c', 'print("reviewed")']]
        return {'tool': 'host_command', 'args': {'commands': commands}}
    return {'tool': 'host_command', 'args': {'commands': [['/usr/bin/uname', '-s']]}}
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
                    page.get_by_role("button", name="Open settings").click()
                    page.get_by_role("button", name="General", exact=True).click()

                expect(mode).to_be_hidden()
                expect(banner).to_be_hidden()
                open_general()
                expect(page.get_by_role("main", name="General", exact=True)).to_be_visible()
                expect(mode).to_have_value("ask")
                page.get_by_role("button", name="Back to chat").click()
                page.get_by_role("button", name="Devices", exact=True).click()
                expect(page.locator("#machineCommands")).to_be_hidden()
                page.locator("#agentDetails summary").press("Enter")
                expect(page.get_by_text("Host commands enabled", exact=True)).to_be_visible()
                page.locator("#back").click()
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
                expect(page.get_by_text("Command request declined.", exact=True)).to_be_visible()
                expect(page.get_by_text("Host check finished.")).to_have_count(1)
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
                mode.select_option("review")
                page.get_by_role("button", name="Back to chat").click()
                page.reload()
                page.get_by_role("button", name="New chat", exact=True).click()
                message = page.get_by_role("textbox", name="Message")
                for prompt, decision, count in (
                    ("Review routine action", "allow", 1),
                    ("Review blocked", "block", 1),
                    ("Review uncertain", "ask", 1),
                    ("Review unavailable", "unavailable", 2),
                ):
                    message.fill(prompt)
                    message.press("Enter")
                    if decision in ("ask", "unavailable"):
                        banner.get_by_role("button", name="Run once").wait_for()
                        banner.get_by_role("button", name="Decline").click()
                    response = {
                        "allow": "Host check finished.",
                        "block": "The terminal reviewer blocked this command batch.",
                        "ask": "Command request declined.",
                        "unavailable": "Command request declined.",
                    }[decision]
                    expect(page.get_by_text(response, exact=True)).to_have_count(count)
                    expect(banner).to_be_hidden()
                    latest = activity.last
                    latest.get_by_text("Activity", exact=True).click()
                    latest.get_by_text("Terminal review", exact=True).click()
                    expect(
                        latest.get_by_text(re.compile(r'"decision": "' + decision + '"'))
                    ).to_be_visible()
                    if decision == "allow":
                        latest.get_by_text("Host command", exact=True).click()
                        expect(latest.get_by_text("reviewed", exact=True)).to_be_visible()
                    else:
                        latest.get_by_text("Host command · Failed", exact=True).click()
                        expect(latest.get_by_text("reviewed", exact=True)).to_have_count(0)

                monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
                session = Session(page.evaluate("localStorage.session"))
                session.add("legacy", "host_review_approval", {"request": "Legacy"})
                session.add(
                    "other-provider",
                    "host_review_approval",
                    {"connection": "other", "approval": {"request": "Other provider"}},
                )
                message.fill("Review recurring action")
                message.press("Enter")
                banner.get_by_role("button", name="Run once").click()
                finished = page.get_by_text("Host check finished.")
                expect(finished).to_have_count(2)
                page.wait_for_function("""async () => {
                  const response = await fetch("/" + localStorage.session, {
                    headers: {
                      Authorization: "Bearer " + sessionStorage.access,
                      "X-Reflexio-Render": "markdown",
                    },
                  });
                  return response.headers.get("X-Reflexio-Working") === "0";
                }""")
                message.fill("Review recurring action")
                message.press("Enter")
                expect(finished).to_have_count(3)
                expect(banner).to_be_hidden()
                open_general()
                mode.select_option("ask")
                page.get_by_role("button", name="Back to chat").click()
                message.fill("Launch PTY")
                message.press("Enter")
                banner.get_by_role("button", name="Run once").click()
                icon = page.locator("#recents [aria-current=true] svg")
                expect(icon).to_have_attribute("data-state", "background")
                panel = page.locator("#terminalJobs")
                panel.locator("summary").click()
                expect(panel.locator("pre")).to_contain_text("color?")
                expect(panel.get_by_text("Showing the end of the output.")).to_be_visible()
                page.reload()
                panel.locator("summary").click()
                panel.locator("input").fill("jade")
                message.fill("Review current job")
                message.press("Enter")
                expect(icon).to_have_attribute("data-state", "attention")
                banner.get_by_role("button", name="Decline").click()
                expect(icon).to_have_attribute("data-state", "background")
                expect(panel.locator("input")).to_be_visible()
                expect(panel.locator("input")).to_have_value("jade")
                panel.get_by_text("Send line").click()
                expect(panel.locator("summary")).to_contain_text("Completed")
                expect(panel.locator("pre")).to_contain_text("JADE")
                expect(icon).to_have_attribute("data-state", "chat")
                browser.close()
        finally:
            server.terminate()


def test_host_prompt_describes_current_target(monkeypatch):
    from reflexio_agent.context.prompt import build_system_prompt
    from reflexio_agent.core.capabilities import Capabilities

    monkeypatch.setattr(host.platform, "system", lambda: "Darwin")
    enabled = build_system_prompt(
        set(), Capabilities(html_preview=True, host_prompt=lambda *_: None)
    )
    assert "service computer runs macOS" in enabled
    assert '"tool":"host_command"' in enabled
    disabled = build_system_prompt(set(), Capabilities(html_preview=True))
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
        keyboard.write(b"chat\n")
        with pytest.raises(ValueError, match="declined"):
            approve({**details, "input": "test"}, lambda: None)
        keyboard.write(b"once\n")
        approve({**details, "input": "test"}, lambda: None)
        for answer in (b"once\n", b"no\n", b"chat\n"):
            keyboard.write(answer)
            if answer == b"no\n":
                with pytest.raises(ValueError, match="declined"):
                    approve(details, lambda: None)
            else:
                approve(details, lambda: None)
        approve(details, pytest.fail)
        action = {"action_review": {"tool": "tasks", "arguments": {"op": "delete"}}}
        keyboard.write(b"once\n")
        approve(action, lambda: None)
        keyboard.write(b"chat\n")
        with pytest.raises(ValueError, match="declined"):
            approve(action, lambda: None)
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
        desktop_apps.open_app("../Terminal", pytest.fail, lambda: None)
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
