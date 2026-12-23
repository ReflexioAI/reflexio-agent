import json
from unittest.mock import Mock
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.context import Catalog
from reflexio_agent.core import engine
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.permission_judge import Judge
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools.browser import Browser


@pytest.mark.unit
def test_modes_preserve_blocks(tmp_path):
    rules = PermissionRules(tmp_path)
    assert rules.review_mode() == "standard"
    rules.set("apps", "Calculator", "block")
    rules.set_review_mode("ask")
    with pytest.raises(ValueError):
        rules.set_review_mode("always")
    assert rules.review_mode() == "ask"
    assert rules.read()["apps"]["Calculator"] == "block"
    rules.path.write_text('{"review_mode":null}')
    assert rules.review_mode() == "read"


@pytest.mark.unit
def test_observations_and_read_only():
    requests = Mock()
    judge = Judge("read", "check", Mock())
    for tool, args in [
        ("tasks", {"op": "list"}),
        ("computer", {"op": "help"}),
        ("search", {}),
        ("terminal", {"action": "wait"}),
        ("browser", {"op": "inspect"}),
    ]:
        judge.guard(tool, args, requests, None)
    for tool, args in [
        ("other", {"op": "list"}),
        ("tasks", {"op": "book"}),
        ("computer", {"op": "screenshot", "focus": True}),
        ("shell", {}),
        ("host_command", {}),
        ("terminal", {"action": "send"}),
    ]:
        with pytest.raises(ValueError, match="Read-only"):
            judge.guard(tool, args, requests, None)
    judge.mode = "automatic"
    for tool, args in [
        ("host_command", {}),
        ("terminal", {"action": "start"}),
        ("tasks", {"op": "list"}),
        ("computer", {"op": "wait"}),
    ]:
        judge.guard(tool, args, requests, None)
    assert not requests.mock_calls


@pytest.mark.unit
def test_one_use_and_observe():
    model = Mock(left=10, secret="test-secret")
    event, prompt = Mock(), Mock()
    judge = Judge("automatic", "Add a task", event)
    model.ask.return_value = {"decision": "allow"}
    assert not judge.guard("tasks", {"op": "create"}, model, prompt)
    prompt.assert_not_called()
    for _ in range(2):
        assert judge.guard("browser", {"op": "click"}, model, prompt, target="https://example.org")
    assert prompt.call_count == 2
    assert json.loads(model.ask.call_args.args[0][-1]["content"])["target"] == "https://example.org"
    for tool, op in [("computer", "press"), ("tasks", "delete"), ("standalone", "run")]:
        with pytest.raises(ValueError, match="approval"):
            judge.guard(tool, {"op": op}, model, None)
    model.ask.return_value = {"decision": "allow", "extra": 1}
    judge.guard("tasks", {"op": "create"}, model, prompt)
    assert prompt.call_count == 3
    model.ask.return_value = {"decision": "block"}
    with pytest.raises(ValueError, match="blocked"):
        judge.guard("tasks", {}, model, prompt)
    with pytest.raises(ValueError, match="main conversation"):
        judge.guard("shell", {}, model, prompt, parallel=True)
    for arg in ("test-secret", "x" * 17000):
        with pytest.raises(ValueError, match="safely"):
            judge.guard("shell", {"script": arg}, model, prompt)
    judge.mode = "observe"
    judge.guard("shell", {}, model, prompt, parallel=True)
    judge.guard("shell", {"script": "test-secret"}, model, prompt)
    judge.guard("shell", {}, model, prompt)
    assert "test-secret" not in str(event.mock_calls + model.ask.mock_calls + prompt.mock_calls)
    assert prompt.call_count == 3
    judge.mode = "ask"
    model.check.side_effect = InterruptedError
    with pytest.raises(InterruptedError):
        judge.guard("shell", {}, model, prompt)


@pytest.mark.integration
def test_inherited_judge_and_host_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    model = Mock(left=10, secret="", demo=True)
    model.ask.return_value = {"decision": "allow"}
    judge = Judge("automatic", "Collect", Mock())
    prompt = Mock()
    env = engine.Environment(
        Session(str(uuid4())),
        Mock(),
        model,
        Mock(),
        Catalog.load(),
        judge=judge,
        capabilities=Capabilities(host_prompt=prompt),
    )

    def invoke(child, *_):
        assert child.judge is judge
        child.review_action("tasks", {"op": "create"})
        return "ok"

    monkeypatch.setattr(engine, "invoke", invoke)
    assert env.dispatch("workflow", {"steps": ["Collect"]}, "id") == ["ok"]
    assert model.ask.call_count == 2
    env.approve_host({}, model.check)
    prompt.assert_called_once()
    model.ask.return_value = {"decision": "block"}
    with pytest.raises(ValueError, match="blocked"):
        env.approve_host({}, model.check)
    judge.mode = "ask"
    env.approve_host({}, model.check)
    assert prompt.call_count == 2


@pytest.mark.unit
def test_reject_changed_browser_page():
    browser = Browser(["https://example.org"])
    browser.page = page = Mock(url="https://example.org")
    page.locator.return_value.aria_snapshot.side_effect = ["before", "after"]
    with pytest.raises(ValueError, match="Page changed"):
        browser.act({"op": "click", "selector": "button"}, review=Mock())
    page.locator.return_value.click.assert_not_called()


@pytest.mark.browser
@pytest.mark.parametrize("launch_link", ["review"], indirect=True)
def test_host_action_card(chat_page, tmp_path):
    page = chat_page

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    button("Open settings").click()
    button("General").click()
    mode = page.locator("#reviewMode")
    expect(mode).to_be_enabled()
    mode.select_option("ask")
    expect(page.locator("#reviewStatus")).to_contain_text("saved")
    button("Settings · Back to chat").click()
    field = page.get_by_role("textbox", name="Message", exact=True)
    for i, choice in enumerate(("Decline", "Allow once")):
        field.fill("Add a task")
        field.press("Enter")
        expect(page.get_by_text("Allow this action once?", exact=True)).to_be_visible()
        assert not list(tmp_path.rglob("*.ics"))
        button(choice).click()
        expect(page.get_by_text("Finished test.", exact=True)).to_have_count(i + 1)
        assert len(list(tmp_path.rglob("*.ics"))) == i


@pytest.mark.browser
@pytest.mark.parametrize("move_focus", [False, True])
def test_action_search_waits_for_policy_without_stealing_focus(chat_page, move_focus):
    page = chat_page
    pending = []
    page.route(
        "**/access-rules",
        lambda route: (
            pending.append(route)
            if route.request.post_data_json.get("group") == "review"
            else route.continue_()
        ),
    )
    page.locator("#chat textarea").dispatch_event(
        "keydown", {"key": "k", "code": "KeyK", "ctrlKey": True}
    )
    page.locator("#searchQuery").fill("Action review")
    page.locator("#searchResults [role=option]").filter(has_text="Action review").first.click()
    mode = page.locator("#reviewMode")
    expect(mode).to_be_visible()
    expect(mode).to_be_disabled()
    expect(page.locator("#generalNav")).to_be_focused()
    if move_focus:
        page.locator("#terminalMode").focus()
    pending[0].continue_()
    expect(mode).to_be_enabled()
    expect(page.locator("#terminalMode") if move_focus else mode).to_be_focused()
