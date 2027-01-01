"""Getting started is a local chat action, including when the Settings page is absent."""

from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import notifications

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


def desktop(page):
    page.add_init_script("""
        history.replaceState(null, "", "/?client=desktop" + location.hash);
        window.mic = "not-determined";
        window.reflexioPrivacy = {
          microphone: async () => window.mic,
          requestMicrophone: async () => window.mic = "denied"
        };
        window.reflexioNotifications = {
          show(...args) {window.delivery = args;}, onOpen() {}, onMinimized() {}
        };
    """)
    page.reload()


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_get_started_without_sending_or_granting(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    rules = PermissionRules(tmp_path)
    page = chat_page
    desktop(page)
    page.set_viewport_size({"width": 375, "height": 680})
    page.emulate_media(color_scheme="dark", reduced_motion="reduce")
    start = page.locator("#startSetup")
    expect(start).to_be_visible()
    start.press("Enter")
    guide = page.locator("#starterGuide")
    expect(guide.get_by_text("Computer Use")).to_be_focused()
    expect(guide.get_by_text("Voice")).to_be_visible()
    expect(guide.get_by_text("Proactive assistance")).to_be_visible()
    guide.get_by_text("Calendar").click()
    review = page.locator("#settingReview")
    expect(review).to_contain_text("Current · Automatic")
    expect(review.get_by_role("button", name="Apply")).to_be_disabled()
    review.get_by_role("combobox").select_option("ask")
    expect(review).to_contain_text("Automatic → Ask every time")
    review.get_by_text("Cancel").click()
    expect(review).to_contain_text("Cancelled")
    assert not rules.read()["personal"]
    page.keyboard.press("Escape")
    guide.get_by_text("Notifications").click()
    panel = page.locator("#chatAlerts")
    sound = panel.get_by_role("switch", name="Play sound")
    sound.uncheck()
    expect(sound).to_be_enabled()
    assert not notifications.handle({"action": "read"}, True)["prefs"]["sound"]
    panel.get_by_text("Send test notification").click()
    assert page.evaluate("window.delivery") == ["", "test", {"sound": False}]
    system = panel.get_by_text("Open System Settings")
    page.route("**/mac-permissions", lambda r: r.abort(), times=1)
    system.click()
    expect(panel).to_contain_text("Could not reach macOS settings.")
    with page.expect_request("**/mac-permissions") as request:
        system.click()
    assert request.value.post_data_json == {
        "action": "open",
        "kind": "notifications",
        "refresh": False,
    }
    panel.get_by_role("switch", name="Allow notifications").uncheck()
    expect(system).to_be_hidden()
    page.keyboard.press("Escape")
    guide.get_by_text("Proactive assistance").click()
    expect(page.locator("#assistance")).to_be_visible()
    page.keyboard.press("Escape")
    guide.get_by_text("Done").click()
    expect(start).to_be_focused()
    expect(page.locator("#preferences")).to_be_hidden()
    expect(page.locator("article")).to_be_empty()
    expect(page.locator("#chat textarea")).to_be_empty()


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_setup_checks_only_the_selected_feature_and_rechecks_on_return(chat_page):
    page = chat_page
    desktop(page)
    page.locator("#startSetup").click()
    review = page.locator("#settingReview")
    rows = review.locator("li")
    requests = []
    page.on("request", lambda r: requests.append(r) if "/mac-permissions" in r.url else None)
    page.locator("#starterGuide").get_by_text("Voice").click()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Not requested")
    rows.get_by_text("Request access").click()
    expect(rows).to_contain_text("Denied")
    assert not requests
    page.evaluate("window.mic = 'granted'; dispatchEvent(new Event('focus'))")
    expect(rows).to_contain_text("Granted")
    review.get_by_text("Done").click()
    page.locator("#starterGuide").get_by_text("Computer Use").click()
    expect(rows).to_have_count(2)
    expect(review).to_contain_text("Your AI provider may receive screenshots")
    expect(review).not_to_contain_text("Full Disk Access")
    expect(rows.first).to_contain_text("Accessibility · Wave")
    expect(rows.last).to_contain_text("Screen Recording · Wave")
    expect(rows.get_by_role("button")).to_have_count(1)
    rows.first.get_by_role("button").click()
    expect(review).to_contain_text("Allow Wave there")
    assert [r.post_data_json for r in requests if r.method == "POST"] == [
        {"action": "open", "kind": "accessibility", "refresh": False}
    ]
    expect(rows.first).to_contain_text("Denied")
    page.route("**/mac-permissions?scope=computer", lambda r: r.fulfill(status=403), times=1)
    review.get_by_text("Check again").click()
    expect(review).to_contain_text("Could not load macOS permissions.")
    expect(rows).to_have_count(0)
    state = dict(app="Wave", accessibility="granted", capture="granted")
    page.route("**/mac-permissions?scope=computer", lambda r: r.fulfill(json=state))
    review.get_by_text("Check again").click()
    expect(review.get_by_text("Done")).to_be_visible()
    expect(rows.get_by_role("button")).to_have_count(0)
    state["capture"] = "denied"
    page.evaluate("dispatchEvent(new Event('focus'))")
    expect(rows.last.get_by_role("button")).to_be_visible()
    expect(review.get_by_text("Check again")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("article")).to_be_empty()


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_setup_reply_is_inert_until_clicked_and_survives_settings_removal(
    chat_page, tmp_path, monkeypatch
):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    permissions = "What permissions does Computer Use need on my Mac?"
    for question, answer in (
        ("How do I get started?", "Use /settings setup to configure Reflexio."),
        ("I'm new to Reflexio. Help me get started.", "You can configure notifications."),
        (permissions, "/settings setup computer"),
        ("Help me set up Computer Use", "→ /settings setup computer"),
        ("Show me the syntax", "```\n/settings setup\n```\n\n/settings setup files"),
        ("Explain permissions in Linux", "Files can have different permissions."),
        (permissions, "Open System Settings to review your permissions."),
    ):
        run = str(uuid4())
        session.add(run, "user", question)
        session.add(run, "assistant", answer)
        session.add(run, "finished", "complete")
    page = chat_page
    reads = []
    page.on("request", lambda r: reads.append(r) if "/mac-permissions" in r.url else None)
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    cards = page.locator("article .setup-guide")
    expect(cards).to_have_count(5)
    expect(cards.nth(3).get_by_text("Check access")).to_be_visible()
    expect(cards.first.get_by_text("Voice")).to_have_count(0)
    expect(page.locator("#startSetup")).to_be_hidden()
    assert not reads
    draft = page.locator("#chat textarea")
    draft.fill("An unsent thought")
    cards.last.get_by_text("Check access").click()
    expect(page.locator("#setupPermissionList li")).to_have_count(2)
    page.keyboard.press("Escape")
    expect(draft).to_have_value("An unsent thought")
    draft.fill("/interface remove settings")
    draft.press("Enter")
    with page.expect_navigation():
        page.get_by_role("button", name="Apply", exact=True).click()
    expect(page.locator("#macPermissionsNav")).to_have_count(0)
    draft.fill("/setu")
    page.get_by_role("option", name="/setup").click()
    review = page.locator("#settingReview")
    review.get_by_text("Computer Use").click()
    expect(review.locator("li")).to_have_count(2)
    expect(draft).to_have_value("")
    expect(page.locator("article [data-kind=user]")).to_have_count(7)


@pytest.mark.parametrize("launch_link", ["linux"], indirect=True)
@pytest.mark.parametrize("query_supported", [True, False])
def test_setup_linux_retries_mic_in_chat(chat_page, query_supported):
    page = chat_page
    page.add_init_script("""
        window.mic = "denied";
        navigator.permissions.query = async () => ({state: window.mic});
        navigator.mediaDevices.getUserMedia = async () => {
            if (window.mic === "denied") throw Error();
            window.mic = "granted";
            return {getTracks: () => [{stop: () => window.stopped = true}]};
        };
    """)
    page.reload()
    if not query_supported:
        page.evaluate("() => { navigator.permissions.query = async () => { throw Error() } }")
    page.locator("#startSetup").click()
    guide = page.locator("#starterGuide")
    expect(guide).not_to_contain_text("Computer Use")
    guide.get_by_text("Voice").click()
    review = page.locator("#settingReview")
    review.get_by_text("Request access").click()
    expect(review).to_contain_text("Allow microphone access to record.")
    page.evaluate("window.mic = 'prompt'")
    review.get_by_text("Request access").click()
    expect(review.get_by_text("Done")).to_be_visible()
    assert page.evaluate("window.stopped")
    if not query_supported:
        page.evaluate("dispatchEvent(new Event('focus'))")
        expect(review.get_by_text("Request access")).to_be_visible()
    expect(page.locator("#voicePage")).to_be_hidden()


def test_terminal_settings_in_chat(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    for question, answer in (
        ("Use AI review for CLI commands.", "/settings terminal review"),
        ("配置终端命令审批", "可以在设置中更改。"),
        ("Explain host commands", "/settings terminal always"),
        ("Quote an example", "```\n/settings terminal review\n```"),
    ):
        run = str(uuid4())
        session.add(run, "user", question)
        session.add(run, "assistant", answer)
        session.add(run, "finished", "complete")
    page = chat_page
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    cards = page.locator("article .terminal-setting")
    expect(cards).to_have_count(2)
    expect(cards.first.locator("select")).to_have_value("review")
    assert page.evaluate("terminalPreference()") == "ask"
    cards.last.locator("select").select_option("workspace")
    cards.last.get_by_text("Apply").click()
    expect(cards.last).to_contain_text("Saved")
    cards.first.get_by_role("button", name="Apply").click()
    expect(cards.first).to_contain_text("Review expired")
    assert page.evaluate("terminalOptionsFor(id).terminal_mode") == "workspace"
    page.set_viewport_size({"width": 320, "height": 680})
    draft = page.locator("#chat textarea")
    draft.fill("/settings terminal ask")
    draft.press("Enter")
    review = page.locator("#settingReview")
    expect(review).to_contain_text("Workspace only")
    assert review.evaluate("el => el.scrollWidth <= el.clientWidth")
    page.keyboard.press("Escape")
    assert page.evaluate("terminalPreference()") == "workspace"
    draft.fill("/interface remove settings")
    draft.press("Enter")
    with page.expect_navigation():
        page.locator("dialog[open]").get_by_role("button", name="Apply", exact=True).click()
    expect(page.locator("#terminalMode")).to_have_count(0)
    draft.fill("/settings terminal ask")
    draft.press("Enter")
    review.get_by_text("Apply").click()
    expect(review).to_contain_text("Saved")
    assert page.evaluate("terminalPreference()") == "ask"


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_inline_policy_review_and_replay(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    rules = PermissionRules(tmp_path)
    session = Session(str(uuid4()))
    for question, answer in (
        ("Show the permissions I can change in chat.", "/settings mac-apps on"),
        ("Ask before opening websites by default", "/settings terminal review"),
        ("Change action review to read only", "/settings action-review read"),
        ("Show previews", "/settings window-previews on\n\n/settings window-previews on"),
        ("帮我关闭通知声音。", "可以去设置修改。"),
        ("Ask before updates to my calendar", "Open settings."),
        ("What is a Unix file permission?", "File modes."),
        ("Example", "/settings action-review observe\n\n/settings update.location ask"),
    ):
        run = str(uuid4())
        session.add(run, "user", question)
        session.add(run, "assistant", answer)
        session.add(run, "finished", "complete")
    page = chat_page
    page.set_viewport_size({"width": 320, "height": 640})
    reads = []
    page.on("request", lambda r: reads.append(r) if "/access-rules" in r.url else None)
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    cards = page.locator("article .setting-card")
    expect(cards).to_have_count(6)
    expect(cards.first.locator("select")).to_have_value("")
    expect(cards.nth(4)).to_contain_text("Play sound")
    expect(cards.nth(5)).to_contain_text("Calendar · Changes")
    assert not reads
    assert not rules.read().get("mac_all")
    for i, key, current, choice in (
        (1, "Default browsing policy", "ask", "block"),
        (2, "Action review", "automatic", "read"),
        (3, "Show window previews", "off", "on"),
    ):
        card = cards.nth(i)
        expect(card).to_contain_text(key)
        card.get_by_text("Review change").click()
        select = card.get_by_role("combobox")
        expect(select).to_be_enabled()
        apply = card.get_by_role("button", name="Apply")
        assert card.evaluate("c => c.scrollWidth <= c.clientWidth + 1")
        if i == 1:
            expect(select).to_have_value(current)
            expect(apply).to_be_disabled()
            select.select_option(choice)
            rules.set_browser_default("allow")
        elif i == 2:
            rules.set_review_mode("observe")
            rules.set_review_mode(current)
        else:
            rules.configure_mac("mac_preview", True)
        apply.click()
        expect(card).to_contain_text("Review expired")
        card.get_by_text("Review again").click()
        if i == 3:
            expect(card).to_contain_text("Already set")
            continue
        expect(select).to_be_enabled()
        select.select_option(choice)
        apply.evaluate("b => { b.click(); b.click(); }")
        expect(card).to_contain_text("Saved")
    assert rules.review_policy() == ("read", 3)
    assert rules.read()["browser_default"] == "block"
    assert len([r for r in reads if r.post_data_json.get("mode")]) == 2
    page.reload()
    expect(cards).to_have_count(6)
    expect(cards.nth(2)).not_to_contain_text("Saved")
    cards.first.locator("select").select_option("action-review")
    expect(cards.first.get_by_role("combobox")).to_have_value("read")
    expect(cards.first.get_by_role("button", name="Apply")).to_be_disabled()
