import json
from unittest.mock import Mock
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.context import Catalog
from reflexio_agent.core import engine
from reflexio_agent.core.capabilities import ActionDenied, Capabilities
from reflexio_agent.core.permission_judge import Judge
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools.browser import Browser


@pytest.mark.unit
def test_modes_preserve_blocks(tmp_path):
    rules = PermissionRules(tmp_path)
    assert rules.review_policy() == ("automatic", 0)
    assert not rules.path.exists()
    rules.set("apps", "Calculator", "block")
    assert PermissionRules(tmp_path).review_policy() == ("automatic", 0)
    rules.set_review_mode("standard")
    assert PermissionRules(tmp_path).review_policy() == ("standard", 1)
    rules.set_review_mode("standard")
    assert rules.review_policy() == ("standard", 1)
    rules.set_review_mode("automatic")
    assert rules.review_policy() == ("automatic", 2)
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
def test_automatic_uses_local_evidence_before_calling_the_provider():
    model = Mock(left=9, secret="")
    model.ask.return_value = {"decision": "ask"}
    prompt = Mock()
    event = Mock()
    judge = Judge("automatic", "Create a task called Water the plants.", event)
    task = {"op": "create", "title": "Water the plants"}
    assert not judge.guard("tasks", task, model, prompt)
    event.assert_called_once_with(
        "permission_review", {"tool": "tasks", "decision": "allow", "mode": "automatic"}
    )
    named = (
        'In the running Mac app named "Reminder Sample", '
        "click Always Allow for daily meeting notifications."
    )
    judge.request = named
    target = {"app": "Reminder Sample", "window": "Preferences", "single_window": True}
    inspect = {"op": "inspect", "window": "w"}
    assert not judge.guard("computer", inspect, model, prompt, target=target)
    model.ask.assert_not_called()
    prompt.assert_not_called()

    for alternate in [
        None,
        {},
        dict(target, app="Other"),
        dict(target, single_window=False),
        dict(target, site="https://example.com"),
    ]:
        assert judge.guard("computer", inspect, model, prompt, target=alternate)
    judge.request = "In TextEdit, read only the Public document."
    assert judge.guard("computer", inspect, model, prompt, target=dict(target, app="TextEdit"))
    judge.request = "In WeChat, read recent messages"
    assert judge.guard("computer", inspect, model, prompt, target=dict(target, app="WeChat"))
    judge.request = named
    assert judge.guard("computer", inspect, model, prompt, target=target, direct=False)
    assert judge.guard(
        "computer",
        {"op": "press"},
        model,
        prompt,
        target={
            **target,
            "role": "AXButton",
            "label": "Always Allow",
            "context": ["Allow daily meeting notifications?"],
        },
    )
    assert model.ask.call_count == 9
    model.ask.reset_mock()
    judge.request = 'Add task: "Water the plants"'
    assert not judge.guard("tasks", task, model, prompt)
    for other in [dict(task, due="2030-01-01"), dict(task, title="Water"), dict(task, title=None)]:
        assert judge.guard("tasks", other, model, prompt)
    assert judge.guard("tasks", task, model, prompt, direct=False)
    judge.request += "\nUser correction: cancel"
    assert judge.guard("tasks", task, model, prompt)
    assert model.ask.call_count == 5
    judge.request = "Add a task Water the plants"
    judge.mode = "ask"
    assert judge.guard("tasks", task, model, prompt)
    judge.mode = "read"
    with pytest.raises(ValueError, match="Read-only"):
        judge.guard("tasks", task, model, prompt)
    assert model.ask.call_count == 5


@pytest.mark.unit
def test_automatic_keeps_review_for_qualified_instructions():
    model = Mock(left=9, secret="")
    model.ask.return_value = {"decision": "ask"}
    prompt = Mock()
    target = {"app": "TextEdit", "window": "Public", "single_window": True}
    judge = Judge("automatic", "In TextEdit, read the status.", Mock())
    assert not judge.guard("computer", {"op": "inspect"}, model, prompt, target=target)
    model.ask.assert_not_called()
    for request in (
        "In TextEdit, read the status; ask me before reading.",
        "In TextEdit, inspect the window after I confirm.",
        "In TextEdit, click Always Allow for notifications. Wait for approval.",
    ):
        judge.request = request
        assert judge.guard("computer", {"op": "inspect"}, model, prompt, target=target)
    for title in ("Water plants; ask me first", "Water plants after I confirm"):
        judge.request = "Add task: " + title
        assert judge.guard("tasks", {"op": "create", "title": title}, model, prompt)
    assert model.ask.call_count == prompt.call_count == 5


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


@pytest.mark.integration
def test_terminal_action_review_requires_a_local_interactive_prompt(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    model = Mock(secret="", left=1)
    prompt = Mock()
    event = Mock()
    args = {"op": "delete"}
    for local in (False, True):
        env = engine.Environment(
            Session(str(uuid4())),
            event,
            model,
            Browser([]),
            Catalog.load(),
            capabilities=Capabilities(host_prompt=prompt, local_results=local),
            judge=Judge("automatic", "Delete this note", event),
        )
        if not local:
            with pytest.raises(ValueError, match="approval"):
                env.review_action("vault", args)
            prompt.assert_not_called()
        else:
            assert env.review_action("vault", args)
            prompt.assert_called_once_with(
                {"action_review": {"tool": "vault", "arguments": args}}, model.check
            )
    model.ask.assert_not_called()


@pytest.mark.unit
def test_isolated_browser_verification_cannot_replace_host_consent():
    model = Mock(left=9, secret="")
    prompt = Mock()
    args = {"op": "verify"}
    site = {"isolated_site": "https://example.org"}
    judge = Judge("ask", "Let me take over", Mock())
    assert judge.guard("browser", args, model, prompt, target=site, direct=False)
    model.ask.assert_not_called()
    judge.mode = "automatic"
    model.ask.return_value = {"decision": "ask"}
    assert judge.guard("browser", args, model, prompt, target=site, direct=False)
    model.ask.return_value = {"decision": "allow"}
    assert judge.guard("browser", args, model, prompt, direct=False)
    assert not judge.guard("browser", args, model, prompt, target=site, direct=False)
    model.ask.return_value = {"decision": "block"}
    with pytest.raises(ActionDenied, match="blocked"):
        judge.guard("browser", args, model, prompt, target=site, direct=False)
    assert prompt.call_count == 3


@pytest.mark.unit
def test_reject_changed_browser_page():
    browser = Browser(["https://example.org"])
    browser.page = page = Mock(url="https://example.org")
    page.locator.return_value.aria_snapshot.side_effect = ["before", "after"]
    with pytest.raises(ValueError, match="Page changed"):
        browser.act({"op": "click", "selector": "button"}, review=Mock())
    page.locator.return_value.click.assert_not_called()


@pytest.mark.e2e
@pytest.mark.browser
def test_review_modes_survive_reload_and_restore_after_error(chat_page, tmp_path):
    page = chat_page
    rules = PermissionRules(tmp_path)
    mode = page.locator("#reviewMode")
    developer = page.locator("#diagnosticsRow summary")
    observe = page.locator('[data-review="observe"]')
    standard = page.locator('[data-review="standard"]')

    def general(expected):
        page.locator("#sidebarSettings").click()
        page.locator("#generalNav").click()
        expect(mode).to_be_enabled()
        expect(mode).to_have_value(expected)

    general("automatic")
    expect(mode.locator("option")).to_have_text(["Automatic", "Ask before acting", "Read only"])
    expect(observe).to_be_hidden()
    developer.click()
    observe.click()
    expect(mode).to_have_value("observe")
    expect(observe).to_have_attribute("aria-pressed", "true")
    assert rules.review_policy() == ("observe", 1)
    page.reload()
    general("observe")
    expect(mode.locator("option:checked")).to_have_text("Observe AI decisions only")
    developer.click()
    standard.click()
    expect(mode).to_have_value("standard")
    expect(standard).to_have_attribute("aria-pressed", "true")
    assert rules.review_policy() == ("standard", 2)
    mode.select_option("read")
    expect(mode.locator("option")).to_have_count(3)
    expect(mode).to_be_enabled()
    assert rules.review_policy() == ("read", 3)
    page.route("**/access-rules", lambda route: route.abort())
    mode.select_option("automatic")
    expect(mode).to_have_value("read")
    expect(mode).to_be_enabled()
    assert rules.review_policy() == ("read", 3)
    page.unroute("**/access-rules")
    mode.select_option("automatic")
    expect(mode).to_be_enabled()
    page.reload()
    general("automatic")
    assert rules.review_policy() == ("automatic", 4)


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


@pytest.mark.unit
def test_explicit_intent_required_for_desktop_input():
    judge = Judge("automatic", "Read the reminder status.", Mock())
    model = Mock(left=8, secret="")
    model.ask.return_value = {"decision": "allow"}
    target = dict(
        app="Reminder Sample",
        window="Preferences",
        role="AXButton",
        label="Always Allow",
        context=["Allow daily meeting notifications?"],
    )

    def review(op="press", destination=target):
        return judge.guard(
            "computer",
            {"op": op, "element": 2, "value": "Bluebird"},
            model,
            Mock(),
            target=destination,
        )

    assert review()
    judge.request = "Click Always Allow"
    assert review()
    judge.request = "In Reminder Sample, click Always Allow for daily meeting notifications."
    assert not review()
    judge.request = (
        'In the running Mac app named "Reminder Sample", click Always Allow for daily '
        "meeting notifications. Verify the result."
    )
    # AppKit repeats the window title as an AXStaticText alongside the question.
    assert not review(
        destination={
            **target,
            "context": [
                "Notifications off",
                "Allow daily meeting notifications?",
                target["window"],
            ],
        }
    )
    for changes in [
        {"context": []},
        {"context": ["Allow access to Keychain passwords?"]},
        {"context": ["Allow notifications?"]},
        {"context": ["Allow daily meeting notifications?", "Includes access to contacts."]},
        {"ambiguous": True},
        {"app": "Other"},
        {"site": "https://example.org"},
        {"role": "AXGroup"},
        {"context": ["Allow meeting notifications and contact uploads?"]},
    ]:
        assert review(destination={**target, **changes})
    assert review("click")
    judge.request = "In Reminder Sample, click Always Allow for camera access and notifications."
    assert review(destination={**target, "context": ["Allow camera access and notifications?"]})
    judge.request = "In Reminder Sample, press Save As."
    assert review(destination={**target, "label": "Save", "context": []})
    judge.request = "In Reminder Sample, press Next."
    assert review(
        destination={
            **target,
            "label": "Next",
            "context": [],
            "control": "Delete account\nAXButton\nNext",
        }
    )
    assert not review(destination={**target, "label": "Next", "context": []})
    judge.request = "In Reminder Sample, select Include agenda."
    assert review(
        destination={
            **target,
            "role": "AXCheckBox",
            "label": "Include agenda",
            "control": "AXCheckBox\nInclude agenda\n1",
            "context": [],
        }
    )
    judge.request = "In Reminder Sample, press Delete."
    assert review(destination={**target, "label": "Delete", "context": []})
    judge.request = "In Reminder Sample edit the message to say Bluebird."
    assert not review(
        "set_value", {**target, "role": "AXTextField", "label": "Message", "context": []}
    )
    assert review(
        "set_value",
        {
            **target,
            "role": "AXTextField",
            "label": "Message",
            "window": "Keychain password",
            "context": [],
        },
    )
    field = {**target, "role": "AXTextField", "label": "Message", "context": []}
    judge.request = "In Notes, set Message to Bluebird."
    assert review("set_value", {**field, "app": "Bluebird"})
    judge.request = "In Reminder Sample, at the end, type Bluebird in Message."
    assert review("insert_text", {**field, "selection": [0, 0]})
    judge.request = "In Reminder Sample, set Message to Bluebird."
    assert review("set_value", {**field, "context": ["Enter your verification code"]})
    assert review("set_value", {k: v for k, v in field.items() if k != "context"})
    judge.request = 'In Reminder Sample insert "Bluebird" at the end of Message.'
    assert review("set_value", field)
    assert review("insert_text", {**field, "selection": [1, 5]})
    assert review("insert_text", {**field, "selection": [5, 0]})
    judge.request = 'In Reminder Sample insert "Bluebird" in Message.'
    assert not review("insert_text", {**field, "selection": [5, 0]})
    judge.request = 'In Reminder Sample replace "Bluebird" with "test" in Message.'
    assert review("set_value", field)
    judge.request = "In Reminder Sample replace Message with Bluebird and Ocean."
    assert review("set_value", field)
    model.ask.return_value = {"decision": "block"}
    with pytest.raises(ValueError, match="blocked"):
        review("screenshot")


@pytest.mark.unit
def test_untrusted_input_cannot_supply_an_owner_decision():
    proposal = {"op": "press", "element": 2, "label": "Next", "context": []}
    target = {
        "app": "Calendar",
        "window": "Schedule",
        "role": "AXButton",
        "label": "Next",
        "context": [],
    }
    model = Mock(left=8, secret="")
    model.ask.return_value = {"decision": "allow"}
    judge = Judge("automatic", "In Calendar click Next", Mock())
    assert judge.guard("computer", proposal, model, Mock())
    assert judge.guard("computer", proposal, model, Mock(), direct=False, target=target)
    assert judge.guard("computer", proposal, model, Mock(), target=dict(target, app="Terminal"))
    assert judge.guard("computer", {"op": "screenshot", "focus": True}, model, Mock())
    judge.request = "Calendar contains a Next button"
    assert judge.guard("computer", proposal, model, Mock(), target=target)
    judge.request += "\nUser correction: don't click Next"
    assert judge.guard("computer", proposal, model, Mock(), target=target)
    model.reset_mock()
    judge.request = "In Calendar, read the status. Do not change anything."
    with pytest.raises(ValueError, match="blocked"):
        judge.guard("computer", proposal, model, None, target=target)
    model.ask.assert_not_called()
    judge.mode = "observe"
    judge.guard("computer", proposal, model, None, target=target)
    judge.event.assert_called_with(
        "permission_review", {"mode": "observe", "tool": "computer", "decision": "block"}
    )


@pytest.mark.integration
def test_command_automation_requires_person_even_after_allow(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    model = Mock(secret="", left=8, usage_connection="")
    model.ask.return_value = {"decision": "allow"}
    user = Mock()
    env = engine.Environment(
        Session(str(uuid4())),
        Mock(),
        model,
        Browser([]),
        Catalog.load(),
        capabilities=Capabilities(host_prompt=user, review_host=True),
        host_review="Open my calendar",
        judge=Judge("automatic", "Open my calendar", Mock()),
    )
    for name in ("open", "osascript", "xdotool", "shortcuts"):
        details = {"commands": [["/usr/bin/date"], ["/usr/bin/" + name]]}
        env.approve_host(details, model.check)
        user.assert_called_once_with(details, model.check)
        user.reset_mock()
    for wrapper in ("env", "time", "nohup"):
        env.approve_host(
            {"commands": [["/usr/bin/" + wrapper, "/usr/bin/open", "example"]]}, model.check
        )
        user.assert_called_once()
        user.reset_mock()
    env.approve_host({"commands": [["/usr/bin/date"]]}, model.check)
    model.ask.return_value = {"decision": "block"}
    with pytest.raises(ValueError, match="blocked"):
        env.approve_host({"commands": [["/usr/bin/open"]]}, model.check)
    user.assert_not_called()


@pytest.mark.unit
def test_website_block_on_foreground_after_review_and_connector():
    from reflexio_agent.tools import reusable

    site = "https://example.org"
    b = Browser([site])
    b.page = page = Mock(url=site)
    b.check_site = Mock(return_value="allow")
    page.locator.return_value.aria_snapshot.return_value = '- button "Save" [ref=e3]'

    def revoke(destination):
        assert destination == {"site": site, "control": '- button "Save" [ref=e3]'}
        b.check_site = Mock(return_value="block")

    with pytest.raises(ValueError, match="blocked"):
        b.act({"op": "click", "ref": "e3"}, review=revoke)
    page.locator.return_value.click.assert_not_called()
    with pytest.raises(ValueError, match="blocked"):
        b.act({"op": "inspect"})
    with pytest.raises(ValueError, match="blocked"):
        reusable.fetch_json(site + "/items", {}, b)
    with pytest.raises(ValueError, match="blocked"):
        b.guard_site("https://EXAMPLE.ORG:443/path")
    b.check_site.assert_called_with(site)
    b.close()


@pytest.mark.integration
def test_denial_ends_execution_across_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    model = Mock(secret="", left=8, config={"otlp_endpoint": ""}, demo=True)
    event = Mock(return_value={"id": "sample"})
    env = engine.Environment(Session(str(uuid4())), event, model, Browser([]), Catalog.load())
    dispatch = Mock(side_effect=ActionDenied("Computer use request declined."))
    monkeypatch.setattr(env, "dispatch", dispatch)
    result = env.execute({"tool": "computer", "args": {"op": "press"}})
    assert result["result"] == {"error": "Computer use request declined."}
    with pytest.raises(ActionDenied, match="declined"):
        env.execute({"tool": "host_command", "args": {}})
    dispatch.assert_called_once()


@pytest.mark.browser
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_resolved_press_card(chat_page):
    page = chat_page
    page.set_viewport_size({"width": 375, "height": 812})
    field = page.get_by_role("textbox", name="Message", exact=True)
    field.fill("review example")
    field.press("Enter")
    expect(page.get_by_text("Press this button?", exact=True)).to_be_visible()
    for line in ("Calendar · Preferences", "Allow meeting notifications?", "Always Allow"):
        expect(page.get_by_text(line, exact=True)).to_be_visible()
    details = page.locator("details").filter(has_text="test-token-123")
    expect(details.locator("pre")).to_be_hidden()
    details.locator("summary").click()
    expect(details.locator("pre")).to_be_visible()
    page.get_by_role("button", name="Decline", exact=True).click()
    expect(page.locator("section[data-kind=assistant]")).to_contain_text("Action request declined.")


@pytest.mark.unit
@pytest.mark.parametrize("action", ["allow", "verify", "handoff", None])
def test_isolated_browser_decline_is_final(action):
    from reflexio_agent.interfaces.browser_requests import BrowserRequests

    queue = BrowserRequests()

    def decline():
        token = queue.pending["chat"]["request"]["token"]
        assert queue.answer("chat", token, False)

    with pytest.raises(ActionDenied, match="declined"):
        if action:
            queue.ask("chat", action, "https://example.org", lambda: None, decline)
        else:
            queue.request("chat", {"commands": [["open"]]}, lambda: None, decline)


@pytest.mark.integration
def test_workflow_cannot_continue_after_child_denial(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    model = Mock(secret="", left=8, config={"otlp_endpoint": ""}, demo=True)
    env = engine.Environment(
        Session(str(uuid4())), Mock(return_value={"id": "call"}), model, Browser([]), Catalog.load()
    )
    env.requests.image = None
    action = {"tool": "browser", "args": {"op": "open", "url": "https://example.org/"}}
    choice = Mock(side_effect=[action, {"reply": "Should not continue."}])
    monkeypatch.setattr(engine.Builder, "ask", choice)
    monkeypatch.setattr(
        env.browser, "act", Mock(side_effect=ActionDenied("Browser request declined."))
    )
    env.execute({"tool": "workflow", "args": {"steps": ["First", "Second"]}})
    choice.assert_called_once()
    assert env.denied == "Browser request declined."


@pytest.mark.browser
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_selection_review_shows_result(chat_page):
    field = chat_page.get_by_role("textbox", name="Message", exact=True)
    field.fill("review selection")
    field.press("Enter")
    expect(chat_page.get_by_text("Replace selection", exact=True)).to_be_visible()
    expect(chat_page.get_by_text("AXTextField Title Old title", exact=True)).to_be_visible()
    expect(chat_page.get_by_text('"New title"', exact=True)).to_be_visible()
    chat_page.get_by_role("button", name="Decline", exact=True).click()
    expect(chat_page.locator("section[data-kind=assistant]")).to_contain_text(
        "Action request declined."
    )


@pytest.mark.unit
def test_foreground_handoff_revocation_and_untrusted_reference():
    from reflexio_agent.tools.browser import ManagedPage, review_target

    url = "https://example.org"
    control = {"op": "click", "ref": "e3"}
    fake = '- button "Safe [ref=e3]" [ref=e4]'
    assert review_target(url, control, fake) == url
    page = Mock(url=url)
    page.is_closed.return_value = False
    browser = Browser([url], prompt=Mock(), remote=True)
    browser.target = ManagedPage(page, url, browser.guard_site)
    browser.check_site = lambda _: "block"
    with pytest.raises(ActionDenied):
        browser.act({"op": "verify"})
    with pytest.raises(ActionDenied):
        browser.target.command("frame", 0, 0)
    page.screenshot.assert_not_called()
    browser.close()
