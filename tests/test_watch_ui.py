import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


def test_watch_settings(chat_page: Page):
    page = chat_page
    actions = []
    states = {
        "status": {"state": "idle"},
        "claim": {"state": "waiting"},
        "cancel": {"state": "idle"},
        "confirm": {"state": "paired", "online": False},
        "disconnect": {"state": "idle"},
    }

    def bridge(route):
        request = route.request.post_data_json
        action = request["action"]
        actions.append(request)
        if action == "claim" and request["code"] != "012345":
            route.fulfill(json={"error": "Enter all six digits shown on the Watch."})
            return
        route.fulfill(json=states[action])
        if action == "claim":
            states["status"] = {"state": "verify", "match": "007654"}

    page.route("**/watch", bridge)
    page.locator("#sidebarSettings").click()
    page.locator("#devicesNav").click()
    connect = page.get_by_role("button", name="Connect Apple Watch")
    connect.click()
    page.locator("#watchCancel").click()
    connect.click()
    digits = page.get_by_label("Apple Watch code")
    digits.fill("12")
    digits.press("Enter")
    expect(page.locator("#watchError")).to_contain_text("six digits")
    digits.fill("012 345")
    digits.press("Enter")
    expect(page.locator("#watchHint")).to_contain_text("Tap Allow")
    expect(page.locator("#watchMatch")).to_have_text("007 654")
    page.locator("#watchSubmit").click()
    expect(page.locator("#watchHint")).to_contain_text("Paired")
    assert {"action": "confirm", "code": "007654"} in actions
    page.get_by_role("button", name="Disconnect Watch").click()
    page.get_by_role("button", name="Disconnect", exact=True).click()
    expect(connect).to_be_visible()
