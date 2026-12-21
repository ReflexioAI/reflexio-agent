"""Settings pages as a Linux host and a Linux client see them."""

import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]

# A Linux client without speech-dispatcher voices, the default on many distributions.
LINUX_CLIENT = """(() => {
    Object.defineProperty(navigator, "platform", {get: () => "Linux x86_64"});
    Object.defineProperty(window, "speechSynthesis", {value: {
        getVoices: () => [], speak() {}, pause() {}, resume() {}, cancel() {},
    }});
})()"""


def open_settings(page: Page, name: str):
    page.get_by_role("button", name="Open settings").click()
    page.locator("#settingsSidebar").get_by_role("button", name=name).click()


@pytest.mark.parametrize("launch_link", ["linux"], indirect=True)
def test_linux_host_shows_only_the_settings_it_supports(chat_page: Page):
    page = chat_page
    page.add_init_script(LINUX_CLIENT)
    page.reload()
    open_settings(page, "Notifications")
    nav = page.locator("#settingsSidebar nav")
    for name in ("Computer Use", "macOS permissions", "Keyboard shortcuts"):
        expect(nav.get_by_role("button", name=name)).to_be_hidden()

    alerts = page.locator("#alertsPage")
    expect(alerts.get_by_text("Keep Reflexio Desktop open or minimized")).to_be_visible()
    alerts.locator("#alertTypes summary").click()
    expect(alerts.get_by_label("Your tasks")).to_be_visible()
    expect(alerts.get_by_label("Morning brief")).to_be_visible()
    expect(alerts.get_by_label("Check-ins")).to_be_visible()
    expect(alerts.get_by_text("Also sets the morning brief time.")).to_be_visible()

    # Without a Secret Service keyring, the page names the store and how to recover.
    nav.get_by_role("button", name="AI providers").click()
    providers = page.locator("#accountCards")
    expect(providers.get_by_text("Keyring unavailable")).to_have_count(1)
    expect(providers.get_by_text("Keychain unavailable")).to_have_count(0)
    expect(page.locator("#keyringHint")).to_contain_text("GNOME Keyring or KWallet")
    expect(page.locator("#keyringHint")).to_contain_text("--session-key")

    # A device without voices can't choose them, and the saved choice explains the fix.
    nav.get_by_role("button", name="Voice").click()
    device = page.locator('#speechEngine option[value="system"]')
    expect(device).to_have_text("Device voice · none installed")
    expect(device).to_be_disabled()
    page.evaluate("localStorage.speechEngine = 'system'")
    page.reload()
    open_settings(page, "Voice")
    expect(page.locator("#speechEngine")).to_have_value("system")
    expect(page.locator("#speechHint")).to_contain_text("Install speech-dispatcher")
    page.locator("#speechEngine").select_option("local")
    expect(device).to_be_disabled()


@pytest.mark.parametrize("launch_link", ["linux"], indirect=True)
def test_linux_desktop_names_the_super_key_and_offers_test_alerts(chat_page: Page):
    page = chat_page
    page.add_init_script(
        LINUX_CLIENT
        + """;(() => {
        window.reflexioShortcuts = {setDictation: async () => true, onDictation() {}};
        window.reflexioNotifications = {
            show: (...args) => (window.shown ||= []).push(args), onOpen() {}, onMinimized() {},
        };
        history.replaceState(null, "", "/?client=desktop" + location.hash);
    })()"""
    )
    page.reload()
    open_settings(page, "Keyboard shortcuts")
    recorder = page.locator("#dictationShortcut")
    recorder.click()
    recorder.press("Meta+Shift+KeyD")
    expect(page.locator("#dictationShortcutKeys kbd")).to_have_text(["Super", "Shift", "D"])
    assert page.evaluate("localStorage.dictationShortcut") == "Super+Shift+D"

    page.locator("#settingsSidebar").get_by_role("button", name="Notifications").click()
    page.get_by_role("button", name="Send test notification").click()
    assert page.evaluate("window.shown.at(-1).slice(0, 2)") == ["", "test"]


@pytest.mark.parametrize("launch_link", ["linux"], indirect=True)
def test_linux_permission_actions(chat_page: Page):
    page = chat_page
    page.add_init_script(
        LINUX_CLIENT
        + """
    window.mic = "prompt";
    navigator.permissions.query = async () => ({state: window.mic});
    navigator.mediaDevices.getUserMedia = async () => {
      window.mic = "granted";
      return {getTracks: () => [{stop: () => window.stopped = true}]};
    };
    window.reflexioNotifications = {show() {}, onOpen() {}, onMinimized() {}};
    history.replaceState(null, "", "/?client=desktop" + location.hash);
    """
    )
    page.reload()
    open_settings(page, "Permissions")
    expect(page.locator("#refreshMacPermissions svg")).to_be_visible()
    rows = page.locator("#macPermissionList > li")
    expect(rows).to_have_count(2)
    expect(rows.locator("button")).to_have_count(2)
    mic = rows.filter(has_text="Microphone")
    mic.get_by_role("button", name="Request access").click()
    expect(mic.get_by_role("button", name="Open settings")).to_be_focused()
    assert page.evaluate("window.stopped")
    mic.get_by_role("button").click()
    expect(page.locator("#voicePage")).to_be_visible()
    page.evaluate("window.mic = 'denied'")
    page.locator("#macPermissionsNav").click()
    expect(mic.get_by_role("button", name="Request access")).to_be_visible()
    rows.filter(has_text="Notifications").get_by_role("button").click()
    expect(page.locator("#alertsPage")).to_be_visible()
