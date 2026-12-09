import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from reflexio_agent.configuration import settings, setup
from reflexio_agent.interfaces import setup as cli_setup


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


def test_settings_sidebar(tmp_path, monkeypatch):
    # Exercise the real protected HTTP endpoints with an isolated credential store.
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    server_code = """
from reflexio_agent.configuration import setup
from reflexio_agent.interfaces.web import serve
keys = {}
def credential(action, account, value=""):
    if action == "set":
        keys[account] = value
    elif action == "delete":
        keys.pop(account)
    return keys.get(account, "")
setup.credential = credential
grant = '{"sub":"fixture","client_id":"test"}'
setup.chatgpt.login = lambda account: credential("set", account, grant)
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
                edge = separator.bounding_box()
                assert edge
                page.mouse.move(edge["x"] + 4, 120)
                page.mouse.down()
                page.mouse.move(edge["x"] + 104, 120)
                page.mouse.up()
                assert sidebar.evaluate("el => el.offsetWidth") == 346
                page.get_by_role("button", name="Hide sidebar").click()
                assert sidebar.is_hidden()
                account = page.locator("#chat header").get_by_role("button", name="Account menu")
                account.click()
                assert page.locator("#editProfile").is_visible()
                assert account.evaluate("el => innerWidth - el.getBoundingClientRect().right < 24")
                page.keyboard.press("Escape")
                bar = page.get_by_role("region", name="Provider usage")
                with page.expect_response("**/usage"):
                    bar.get_by_role("button", name="Refresh usage").click()
                assert bar.get_by_text("OpenAI", exact=True).is_visible()
                assert bar.evaluate("e => e.getBoundingClientRect().bottom === innerHeight")
                page.reload()
                assert_toggle_outside_drag_regions()
                page.get_by_role("button", name="Show sidebar").click()
                assert sidebar.evaluate("el => el.offsetWidth") == 346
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
                assert page.locator("#greeting").inner_text() == "What’s on your mind?"
                assert account.inner_text().strip() == "Me"
                account.click()
                page.locator("#editProfile").click()
                assert separator.get_attribute("aria-valuenow") == "346"
                separator.press("ArrowLeft")
                assert page.locator("#settingsSidebar").evaluate("el => el.offsetWidth") == 330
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
                page.locator(".account-toggle img").wait_for()
                assert account.get_attribute("title") == "Sam Rivera"
                assert page.locator("#greeting").inner_text() == "Hey Sam, what’s on your mind?"
                account.click()
                page.get_by_role("button", name="Settings", exact=True).click()
                page.get_by_role("button", name="Profile", exact=True).click()
                assert page.get_by_label("About you").input_value() == "I prefer short replies."
                page.get_by_role("button", name="Remove", exact=True).click()
                page.get_by_role("button", name="Save profile").click()
                page.get_by_text("Profile saved.", exact=True).wait_for()
                assert page.locator(".account-toggle .avatar").inner_text() == "SR"
                page.get_by_role("button", name="Back to chat").click()
                account.click()
                page.get_by_role("button", name="Settings", exact=True).click()
                page.locator(".provider-card").filter(has_text="Claude API key").get_by_role(
                    "button", name="System default"
                ).click()
                page.get_by_label("New API key").fill("sample-claude-key")
                page.get_by_role("button", name="Save key and use").click()
                page.get_by_text("Ready for your next message.").wait_for()
                assert page.locator("#activeConnection").inner_text().startswith("Active: Claude")
                assert page.locator("#key").input_value() == ""
                page.locator(".provider-card").filter(has_text="ChatGPT subscription").get_by_role(
                    "button", name="System default"
                ).click()
                page.get_by_role("button", name="Continue with ChatGPT").click()
                page.get_by_text("Active: ChatGPT", exact=False).wait_for()
                plan = bar.get_by_role("link", name="View plan usage")
                plan.wait_for()
                assert plan.get_attribute("href") == "https://chatgpt.com/settings/usage"
                bar.get_by_role("button", name="Refresh usage").click()
                bar.get_by_text("Checked", exact=True).wait_for()
                from reflexio_agent.models import usage

                connection_id = usage.connection_id(
                    "chatgpt", setup.chatgpt.API, ("fixture", "test")
                )
                usage.record(connection_id, 100, [], 42, accepted=True)
                bar.get_by_role("button", name="Refresh usage").click()
                bar.get_by_text("42 tokens · last reported request").wait_for()
                usage.record(connection_id, 101, [], accepted=True)
                bar.get_by_role("button", name="Refresh usage").click()
                bar.get_by_text("2 requests recorded here").wait_for()
                page.locator(".provider-card").filter(has_text="Claude API key").get_by_role(
                    "button", name="System default"
                ).click()
                page.get_by_role("button", name="Use saved connection").click()
                page.get_by_text("Active: Claude", exact=False).wait_for()
                page.get_by_role("button", name="Disconnect").click()
                confirmation = page.get_by_role("dialog", name="Confirm action")
                confirmation.get_by_role("button", name="Disconnect").click()
                page.get_by_text("Disconnected.", exact=True).wait_for()
                page.get_by_role("button", name="Back to chat").click()
                assert page.get_by_label("Message").is_visible()
                page.route("**/send", lambda route: route.fulfill(json="first-run"))
                page.route("**/first-run", lambda route: route.fulfill(json=[{"kind": "started"}]))
                page.route("**/stop", lambda route: route.fulfill(json=True))
                page.get_by_label("Message").fill("Start a run")
                page.get_by_role("button", name="Send", exact=True).click()
                with page.expect_request("**/stop") as stopped:
                    page.get_by_role("button", name="Stop", exact=True).click(timeout=5000)
                assert stopped.value.post_data_json == {"id": "first-run"}
                browser.close()
        finally:
            proc.terminate()


def test_custom_endpoint_never_removes_official_key(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_BASE_URL", "https://custom.example/v1")
    calls = []
    monkeypatch.setattr(setup, "credential", lambda action, account: calls.append(action) or "key")
    assert "CLI" in setup.overview()["connections"]["openai"]
    with pytest.raises(ValueError, match="CLI"):
        setup.configure("openai", "remove")
    assert "delete" not in calls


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
