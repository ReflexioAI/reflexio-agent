from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from playwright.sync_api import expect

from reflexio_agent.configuration.permissions import PERSONAL, PermissionRules
from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import Environment
from reflexio_agent.tools import personal


@pytest.fixture
def mac(monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    for key in PERSONAL:
        PermissionRules(tmp_path).set("personal", key, "ask")
    monkeypatch.setattr(personal, "sys", SimpleNamespace(platform="darwin"))
    run = Mock()
    monkeypatch.setattr(personal, "command", run)
    return run


@pytest.mark.unit
def test_region_only_after_approval_in_local_turn(mac, tmp_path):
    browser = Mock()
    event = Mock(return_value={"id": "call"})
    env = Environment(
        Mock(path=tmp_path),
        event,
        Mock(config={"otlp_endpoint": ""}),
        browser,
        Mock(),
        workspace=tmp_path,
        capabilities=Capabilities(app_access=True),
    )
    mac.return_value = {"returncode": 0, "output": '{"locale":"example"}'}
    action = {"tool": "personal", "args": {"op": "read", "source": "region"}}
    browser.prompt.side_effect = ValueError("declined")
    assert env.execute(action)["result"] == {"error": "declined"}
    mac.assert_not_called()
    browser.prompt.side_effect = None
    assert env.execute(action)["result"] == {"locale": "example"}
    assert "example" not in str(event.call_args_list)
    mac.return_value = {"returncode": 1}
    assert "Could not read" in env.execute(action)["result"]["error"]
    env.capabilities = env.capabilities.delegated()
    assert "error" in env.execute(action)["result"]
    assert mac.call_count == 2


@pytest.mark.unit
def test_personal_shortcut(mac):
    approve = Mock()
    change = "Correct December total to €42."

    def run(argv, **kwargs):
        approve.assert_called_once_with(
            "personal", {"name": "Reflexio Update Finance", "text": change}, None
        )
        assert argv[:3] == ["/usr/bin/shortcuts", "run", "Reflexio Update Finance"]
        path = Path(argv[argv.index("-i") + 1])
        assert path.read_text() == change and change not in str(argv)
        Path(argv[argv.index("-o") + 1]).write_text("Saved")
        return {"returncode": 0}

    mac.side_effect = run
    args = dict(op="update", source="finance", text=change)
    assert personal.execute(args, approve, Mock()) == {"shortcut_output": "Saved"}
    assert not Path(mac.call_args.args[0][-1]).exists()
    mac.side_effect = None
    mac.return_value = {"returncode": 0}
    assert "without confirming" in personal.execute(args, approve, Mock())["status"]
    args = dict(op="read", source="health")
    with pytest.raises(ValueError, match="text summary"):
        personal.execute(args, approve, Mock())
    assert "-i" not in mac.call_args.args[0]
    mac.return_value = {"returncode": 1, "output": "private"}
    with pytest.raises(ValueError, match="Could not confirm") as error:
        personal.execute(args, approve, Mock())
    assert "private" not in str(error.value)

    def large(argv, **kwargs):
        Path(argv[argv.index("-o") + 1]).write_bytes(b"x" * 8193)
        return {"returncode": 0}

    mac.side_effect = large
    with pytest.raises(ValueError, match="8 KiB"):
        personal.execute(args, approve, Mock())


@pytest.mark.unit
def test_personal_allowlist(mac):
    approve = Mock()
    for args in [
        dict(op="read", source="other"),
        dict(op="read", source="health", text="edit"),
        dict(op="update", source="health", text=" "),
        dict(op="update", source="location", text="x"),
    ]:
        with pytest.raises(ValueError):
            personal.execute(args, approve, Mock())
    personal.sys.platform = "linux"
    with pytest.raises(ValueError, match="Mac"):
        personal.execute(dict(op="read", source="region"), approve, Mock())
    approve.assert_not_called()
    mac.assert_not_called()


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_personal_approval(chat_page):
    page = chat_page
    page.get_by_role("button", name="Open settings").click()
    page.get_by_role("button", name="Computer Use").click()
    update = page.get_by_role("switch", name="Update health data")
    expect(update).to_be_enabled()
    expect(update).not_to_be_checked()
    update.check()
    expect(page.locator("#personalStatus")).to_have_text("Permission saved.")
    expect(page.get_by_role("switch", name="Read health summary")).not_to_be_checked()
    page.get_by_role("button", name="Back to chat").click()
    message = page.get_by_role("textbox", name="Message")
    message.fill("personal synthetic update")
    message.press("Enter")
    expect(page.get_by_text("synthetic update", exact=True)).to_be_visible()
    expect(page.get_by_text("Run “Reflexio Update Health”", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="Always allow this app")).to_have_count(0)
    page.get_by_role("button", name="Decline").click()
    expect(page.get_by_text("Personal data request declined.")).to_be_visible()


@pytest.mark.unit
def test_revoke_during_approval(mac, tmp_path):
    rules = PermissionRules(tmp_path)
    caps = Capabilities(app_access=True)
    assert "read:health" in build_system_prompt([], caps)
    assert "read:health" not in build_system_prompt([], caps.delegated())
    with pytest.raises(ValueError):
        rules.set("personal", "read:health", "allow")

    def revoke(*_):
        rules.set("personal", "read:health", "block")

    with pytest.raises(ValueError, match="turned off"):
        personal.execute(dict(op="read", source="health"), revoke, Mock())
    assert "read:health" not in build_system_prompt([], caps)
    approve = Mock()
    with pytest.raises(ValueError, match="Access is off"):
        personal.execute(dict(op="read", source="health"), approve, Mock())
    approve.assert_not_called()
    mac.assert_not_called()
