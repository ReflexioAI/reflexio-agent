import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from reflexio_agent.configuration import settings, setup
from reflexio_agent.interfaces import setup as cli_setup


@pytest.mark.integration
def test_wizard_and_switching(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    path = tmp_path / "config.yaml"
    path.write_text("model: previous-model\ncalls: 4\n")
    keys = {}

    def credential(action, account, value=""):
        if action == "set":
            keys[account] = value
        return keys.get(account, "")

    monkeypatch.setattr(setup, "credential", credential)
    monkeypatch.setattr("builtins.input", lambda _: "3")
    monkeypatch.setattr(cli_setup, "getpass", lambda _: "sample-secret")
    cli_setup.wizard()
    assert settings()["provider"] == "anthropic" and settings()["calls"] == 4
    assert "sample-secret" not in path.read_text() + json.dumps(setup.overview())
    setup.configure("openai", "connect", "sample-openai")
    assert settings()["model"] == "previous-model"
    monkeypatch.setenv("REFLEXIO_PROVIDER", "openai")
    with pytest.raises(ValueError, match="REFLEXIO_PROVIDER"):
        setup.configure("anthropic", "connect", "should-not-be-stored")
    assert keys[setup.account("anthropic")] == "sample-secret"


@pytest.mark.browser
@pytest.mark.e2e
def test_settings_sidebar(tmp_path, monkeypatch):
    # Exercise the real protected HTTP endpoints with an isolated credential store.
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    server_code = """
from reflexio_agent.configuration import setup
from reflexio_agent.interfaces.web import serve
keys = {setup.account("openai"): "fixture-key"}
setup.host_reading = lambda refresh: ({}, {})
def credential(action, account, value=""):
    if action == "set":
        keys[account] = value
    elif action == "delete":
        keys.pop(account)
    return keys.get(account, "")
setup.credential = credential
grant = '{"sub":"fixture","client_id":"test"}'
setup.chatgpt.login = lambda account: credential("set", account, grant)
setup.chatgpt.grant = lambda expected, account: (expected, "fixture")
from contextlib import contextmanager
@contextmanager
def catalog(method, url, **kwargs):
    assert method == "GET" and url == setup.chatgpt.API + "/models"
    yield setup.httpx.Response(200, headers={"x-codex-secondary-used-percent": "12"})
setup.httpx.stream = catalog
serve(0, True, "")
"""
    with subprocess.Popen(
        [sys.executable, "-c", server_code],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "REFLEXIO_HOME": str(tmp_path)},
    ) as proc:
        try:
            assert proc.stdout
            url = proc.stdout.readline().split()[-1]
            with sync_playwright() as driver:
                browser = driver.chromium.launch()
                page = browser.new_page(user_agent="Macintosh Electron/45")
                page.goto(url)
                sidebar = page.locator("#sidebar")
                toggle = page.locator("#sidebarToggle")

                # A browser click alone misses Electron's native title-bar hit testing.
                def assert_toggle_outside_drag_regions():
                    assert page.locator("html.mac-window").count() == 1
                    assert toggle.evaluate("""button => {
                        const r = button.getBoundingClientRect();
                        return [r.left + 1, r.right - 1, r.left + r.width / 2].every(x =>
                            document.elementsFromPoint(x, r.top + r.height / 2).every(el =>
                                [null, "::before", "::after"].every(pseudo => {
                                    const style = getComputedStyle(el, pseudo);
                                    return style.webkitAppRegion !== "drag" ||
                                        (pseudo && style.content === "none");
                                })));
                    }""")

                assert_toggle_outside_drag_regions()
                separator = page.get_by_role("separator", name="Resize sidebar")
                resized = sidebar.evaluate("el => el.offsetWidth") + 100
                edge = separator.bounding_box()
                assert edge
                page.mouse.move(edge["x"] + 4, 120)
                page.mouse.down()
                page.mouse.move(edge["x"] + 104, 120)
                page.mouse.up()
                assert sidebar.evaluate("el => el.offsetWidth") == resized
                page.get_by_role("button", name="Hide sidebar").click()
                assert sidebar.is_hidden()
                account = page.get_by_role("button", name="Account menu")
                account.click()
                assert page.locator("#editProfile").is_visible()
                assert account.evaluate("el => innerWidth - el.getBoundingClientRect().right < 24")
                page.keyboard.press("Escape")
                bar = page.get_by_role("region", name="Provider usage")
                with page.expect_response("**/usage?refresh=1"):
                    bar.get_by_role("button", name="Refresh usage").click()
                assert bar.get_by_title("OpenAI", exact=True).is_visible()
                assert bar.evaluate("e => e.getBoundingClientRect().bottom === innerHeight")
                bar.get_by_role("button", name="Show provider usage").click()
                panel = page.locator("#usagePanel")
                assert panel.is_visible()
                assert (
                    panel.evaluate("p => getComputedStyle(p, '::backdrop').backdropFilter")
                    == "none"
                )
                panel.get_by_role("button", name="OpenAI").click()
                detail = page.locator("#providerDetail")
                assert detail.is_visible()
                detail.get_by_role("button", name="Close provider details").click()
                panel.get_by_role("button", name="Manage accounts").click()
                assert page.get_by_role("main", name="AI providers", exact=True).is_visible()
                assert page.locator("#settingsSidebar").evaluate("""sidebar => {
                  const drag = getComputedStyle(sidebar, "::before");
                  return drag.content !== "none" && drag.webkitAppRegion === "drag" &&
                    parseFloat(drag.height) <= sidebar.querySelector("#back").offsetTop;
                }""")
                usage_switch = page.get_by_role("switch", name="Show provider usage bar")
                assert usage_switch.evaluate("el => el.offsetWidth") == 34
                for width in (390, 1280):
                    page.set_viewport_size({"width": width, "height": 800})
                    page.locator(".provider-card > header button").first.wait_for()
                    page.locator("#activeConnection").wait_for()
                    assert page.locator("#preferences").evaluate("""root => {
                      const rect = el => el.getBoundingClientRect();
                      const label = root.querySelector('label[for="showUsageBar"]');
                      const left = rect(label).left;
                      const right = rect(root.querySelector("#showUsageBar")).right;
                      const summary = document.createRange();
                      summary.selectNodeContents(root.querySelector("#activeConnection"));
                      return summary.getBoundingClientRect().left === left &&
                        [...root.querySelectorAll(".provider-card")].every(card => {
                          const row = card.querySelector(":scope > button");
                          const add = card.querySelector("header button");
                          return rect(card.querySelector("header h2")).left === left &&
                            rect(row).left === left && rect(row).right === right &&
                            (!add || rect(add).right === right);
                        });
                    }""")
                usage_switch.uncheck()
                assert bar.is_hidden()
                assert page.evaluate("localStorage.showUsageBar") == "false"
                usage_switch.check()
                bar.wait_for()
                claude = page.get_by_role("region", name="Claude API key")
                picker = page.locator("#newProvider")
                picker.select_option("minimax-plan")
                assert "sk-cp" in page.locator("#providerKeyHint").inner_text()
                page.get_by_label("New API key").fill("fixture")
                picker.select_option("kimi-code")
                assert page.get_by_label("New API key").input_value() == ""
                assert "interactive" in page.locator("#providerKeyHint").inner_text()
                picker.select_option("glm")
                assert "Coding Plan" in page.locator("#providerKeyHint").inner_text()
                picker.select_option("deepseek")
                assert page.locator("#providerKeyHint").is_hidden()
                picker.select_option("anthropic")
                page.get_by_label("New API key").fill("sample-claude-key")
                page.get_by_role("button", name="Save key and use").click()
                claude.get_by_role("button", name="System default Active").wait_for()
                page.get_by_role("button", name="Add Claude API key account").click()
                page.get_by_label("Account name").fill("Work")
                page.get_by_label("New API key").fill("work-key")
                page.get_by_role("button", name="Save key and use").click()
                page.get_by_text("Ready for your next message.").wait_for()
                page.get_by_role("button", name="Work Active").wait_for()
                page.get_by_role("button", name="Back to chat").click()
                page.reload()
                assert_toggle_outside_drag_regions()
                page.get_by_role("button", name="Show sidebar").click()
                assert sidebar.evaluate("el => el.offsetWidth") == resized
                page.set_viewport_size({"width": 390, "height": 800})
                page.get_by_role("button", name="Show sidebar").click()
                assert sidebar.is_visible() and separator.count() == 0
                assert sidebar.evaluate(
                    "el => el.getBoundingClientRect().bottom <= "
                    "document.querySelector('#providerUsage').getBoundingClientRect().top"
                )
                page.keyboard.press("Escape")
                assert sidebar.is_hidden()
                page.set_viewport_size({"width": 1120, "height": 780})
                # The saved open sidebar returns on the media change, with its account button.
                sidebar.wait_for(state="visible")
                assert page.locator("#greeting").inner_text() == "What’s on your mind?"
                assert account.locator(".avatar").inner_text().strip() == "Me"
                account.click()
                page.locator("#editProfile").click()
                assert separator.get_attribute("aria-valuenow") == str(resized)
                separator.press("ArrowLeft")
                assert sidebar.evaluate("el => el.offsetWidth") == resized - 16
                page.get_by_label("Name", exact=True).fill("Sam Rivera")
                page.get_by_label("Email", exact=True).fill("sam@example.org")
                page.get_by_label("About you").fill("I prefer short replies.")
                icon = (
                    Path(__file__).parents[1] / "src/reflexio_agent/interfaces/assets/app-icon.png"
                )
                page.get_by_label("Upload photo").set_input_files(icon)
                page.locator(".avatar-editor img").wait_for()
                page.get_by_role("button", name="Save profile").click()
                page.get_by_text("Profile saved.", exact=True).wait_for()
                page.reload()
                page.locator(".sidebar-account img").wait_for()
                assert account.get_attribute("title") == "Sam Rivera"
                assert page.locator("#greeting").inner_text() == "Hey Sam, what’s on your mind?"
                page.get_by_role("button", name="Open settings").click()
                page.get_by_role("button", name="Profile", exact=True).click()
                assert page.get_by_label("About you").input_value() == "I prefer short replies."
                page.get_by_role("button", name="Remove", exact=True).click()
                page.get_by_role("button", name="Save profile").click()
                page.get_by_text("Profile saved.", exact=True).wait_for()
                assert page.locator(".sidebar-account .avatar").inner_text() == "SR"
                page.get_by_role("button", name="Back to chat").click()
                page.get_by_role("button", name="Open settings").click()
                page.locator("#connectionNav").click()
                claude.get_by_role("button", name="System default Saved").click()
                assert page.get_by_role("button", name="Use this account").is_visible()
                assert page.get_by_label("New API key").is_hidden()
                assert page.get_by_role("button", name="Disconnect", exact=True).is_hidden()
                page.get_by_role("button", name="Use this account").click()
                page.get_by_text("Ready for your next message.").wait_for()
                assert page.locator("#activeConnection").inner_text().startswith("Active: Claude")
                assert page.get_by_role("button", name="Use this account").is_hidden()
                claude.get_by_text("Manage account", exact=True).click()
                page.get_by_role("button", name="Replace API key").click()
                assert page.get_by_label("New API key").is_visible()
                assert page.locator("#key").input_value() == ""
                page.locator("#accountEditor").get_by_role("button", name="Cancel").click()
                assert page.get_by_label("New API key").is_hidden()
                chatgpt = page.get_by_role("region", name="ChatGPT subscription")
                assert chatgpt.get_by_role("button").count() == 1
                chatgpt.get_by_role("button", name="Connect ChatGPT").click()
                page.get_by_text("Active: ChatGPT", exact=False).wait_for()
                bar.locator("#openUsage").click()
                panel.get_by_role("button", name="ChatGPT").click()
                plan = detail.get_by_role("link", name="View plan usage")
                plan.wait_for()
                assert plan.get_attribute("href") == "https://chatgpt.com/settings/usage"
                bar.get_by_role("button", name="Refresh usage").click()
                bar.locator("#refreshUsage:not([aria-busy])").wait_for()
                assert not bar.locator("#usageFeedback").text_content()
                bar.get_by_label("Secondary used").wait_for()
                from reflexio_agent.models import usage

                connection_id = usage.connection_id(
                    "chatgpt", setup.chatgpt.API, ("fixture", "test")
                )
                usage.record(connection_id, 100, [], 42, accepted=True)
                bar.get_by_role("button", name="Refresh usage").click()
                bar.locator("#openUsage").click()
                panel.get_by_role("button", name="ChatGPT").click()
                detail.get_by_text("42 tokens · last reported request").wait_for()
                usage.record(connection_id, 101, [], accepted=True)
                bar.get_by_role("button", name="Refresh usage").click()
                bar.locator("#openUsage").click()
                panel.get_by_role("button", name="ChatGPT").click()
                detail.get_by_text("2 requests recorded here").wait_for()
                page.keyboard.press("Escape")
                page.keyboard.press("Escape")
                chatgpt.get_by_role("button", name="Add ChatGPT subscription account").click()
                page.get_by_label("Account name").fill("Personal")
                chatgpt.get_by_role("button", name="Continue with ChatGPT").click()
                chatgpt.get_by_role("button", name="Personal Active").wait_for()
                chatgpt.get_by_role("button", name="System default Saved").click()
                assert chatgpt.get_by_role("button", name="Use this account").is_visible()
                assert chatgpt.get_by_role("button", name="Continue with ChatGPT").is_hidden()
                chatgpt.get_by_role("button", name="Use this account").click()
                chatgpt.get_by_role("button", name="System default Active").wait_for()
                chatgpt.get_by_text("Manage account", exact=True).click()
                chatgpt.get_by_role("button", name="Sign in again", exact=True).click()
                assert chatgpt.get_by_role("button", name="Sign in again and use").is_visible()
                assert chatgpt.get_by_role("button", name="Disconnect", exact=True).is_hidden()
                chatgpt.get_by_role("button", name="Cancel").click()
                claude.get_by_role("button", name="System default").click()
                page.get_by_role("button", name="Use this account").click()
                page.get_by_text("Active: Claude", exact=False).wait_for()
                claude.get_by_text("Manage account", exact=True).click()
                page.get_by_role("button", name="Disconnect").click()
                confirmation = page.get_by_role("dialog", name="Confirm action")
                assert (
                    confirmation.evaluate("d => getComputedStyle(d, '::backdrop').backdropFilter")
                    == "blur(3px)"
                )
                confirmation.get_by_role("button", name="Disconnect").click()
                page.get_by_text("Disconnected.", exact=True).wait_for()
                page.get_by_role("button", name="Back to chat").click()
                assert page.get_by_label("Message", exact=True).is_visible()
                page.route("**/send", lambda route: route.fulfill(json="first-run"))
                page.route("**/first-run", lambda route: route.fulfill(json=[{"kind": "started"}]))
                page.route("**/stop", lambda route: route.fulfill(json=True))
                page.get_by_label("Message", exact=True).fill("Start a run")
                page.get_by_role("button", name="Send", exact=True).click()
                with page.expect_request("**/stop") as stopped:
                    page.get_by_role("button", name="Stop", exact=True).click(timeout=5000)
                assert stopped.value.post_data_json == {"id": "first-run"}
                browser.close()
        finally:
            proc.terminate()


@pytest.mark.integration
def test_custom_endpoint_never_removes_official_key(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_BASE_URL", "https://custom.example/v1")
    calls = []
    monkeypatch.setattr(setup, "credential", lambda action, account: calls.append(action) or "key")
    assert "CLI" in setup.overview()["connections"]["openai"]
    with pytest.raises(ValueError, match="CLI"):
        setup.configure("openai", "remove")
    assert "delete" not in calls


@pytest.mark.integration
def test_key_set_keeps_prompt_endpoint(tmp_path, monkeypatch):
    from reflexio_agent import cli

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_PROVIDER", "openai")
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", "key", "set"])
    writes = []

    def enter(_):
        monkeypatch.setenv("REFLEXIO_PROVIDER", "anthropic")
        return "fixture"

    monkeypatch.setattr(cli.getpass, "getpass", enter)
    monkeypatch.setattr(cli, "credential", lambda action, account, key: writes.append(account))
    cli.agent_main()
    assert writes == [setup.ENDPOINTS["openai"]]


@pytest.mark.integration
def test_named_accounts_keep_separate_keys_and_usage(tmp_path, monkeypatch):
    from reflexio_agent.configuration import credential_slot
    from reflexio_agent.models import usage

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    keys = {}

    def credential(action, account, value=""):
        if action == "set":
            keys[account] = value
        if action == "delete":
            del keys[account]
        return keys.get(account, "")

    monkeypatch.setattr(setup, "credential", credential)
    endpoint = setup.account("openai")
    setup.configure("openai", "connect", "default-key")
    setup.configure("openai", "add", "work-key", name="Work")
    work = settings()["selected_accounts"]["openai"]
    usage.record(usage.connection_id("openai", endpoint, "work-key"), 100, [], 31)
    setup.configure("openai", "add", "personal-key", name="Personal")
    personal = settings()["selected_accounts"]["openai"]
    assert setup.usage_report(settings())["tokens"] is None
    setup.configure("openai", "activate", account_id=work)
    report = setup.usage_report(settings())
    assert (report["account_name"], report["tokens"]) == ("Work", 31)
    assert keys[credential_slot(settings(), "openai", endpoint)] == "work-key"
    monkeypatch.setenv("REFLEXIO_BASE_URL", endpoint + "/")
    assert setup.overview()["connections"]["openai"] == "Saved"
    assert keys[credential_slot(settings(), "openai", endpoint + "/")] == "work-key"
    setup.configure("openai", "activate", account_id=work)
    monkeypatch.delenv("REFLEXIO_BASE_URL")
    setup.configure("openai", "remove", account_id=personal)
    assert settings()["selected_accounts"]["openai"] == work
    setup.configure("openai", "remove", account_id=work)
    assert keys == {endpoint: "default-key"}
    assert setup.usage_report(settings())["tokens"] is None
    assert "work-key" not in (tmp_path / "config.yaml").read_text()


@pytest.mark.unit
@pytest.mark.parametrize(("choices", "action"), [(["invalid", "q"], None), (["2", ""], "activate")])
def test_wizard_cancels_or_activates_an_existing_account(monkeypatch, choices, action):
    from unittest.mock import Mock

    providers = cli_setup.LABELS
    provider = list(providers)[1]
    state = {
        "selected_accounts": {provider: "work"},
        "accounts": {provider: {"work": "Work"}},
        "connections": {key: "Saved" for key in providers},
    }
    configure = Mock()
    monkeypatch.setattr(cli_setup, "overview", lambda: state)
    monkeypatch.setattr(cli_setup, "configure", configure)
    answers = iter(choices)
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert cli_setup.wizard() is bool(action)
    if action:
        configure.assert_called_once_with(provider, action, "", account_id="work")
    else:
        configure.assert_not_called()


@pytest.mark.unit
def test_wizard_reprompts_until_cancelled(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    answers = iter(["", "999", "Q"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(cli_setup, "configure", lambda *args, **kwargs: pytest.fail("configured"))
    assert cli_setup.wizard() is False
    assert "Run reflexio-agent to chat" not in capsys.readouterr().out


@pytest.mark.unit
@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        (["2", ""], ("openai", "activate", "")),
        (["2", "n"], ("openai", "connect", "replacement-key")),
        (["1"], ("chatgpt", "connect", "")),
    ],
)
def test_wizard_reuses_saved_connection_or_asks_for_a_key(tmp_path, monkeypatch, answers, expected):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    saved = {setup.account("openai"): "saved-key"}
    monkeypatch.setattr(setup, "credential", lambda action, account, value="": saved.get(account))
    replies = iter(answers)
    monkeypatch.setattr("builtins.input", lambda _: next(replies))
    monkeypatch.setattr(cli_setup, "getpass", lambda _: "replacement-key")
    calls = []
    monkeypatch.setattr(
        cli_setup, "configure", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    assert cli_setup.wizard() is True
    assert calls == [(expected, {"account_id": ""})]
