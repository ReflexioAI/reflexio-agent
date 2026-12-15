import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


def test_watch_popup(chat_page: Page, tmp_path):
    page = chat_page
    actions = []
    states = {
        "status": {"state": "idle"},
        "claim": {"state": "waiting"},
        "cancel": {"state": "idle"},
        "shown": {},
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
        if action == "confirm":
            states["status"] = states["confirm"]
        if action == "claim":
            states["status"] = {"state": "verify", "match": "007654"}

    page.route("**/watch", bridge)
    (tmp_path / "remote").mkdir(exist_ok=True)
    (tmp_path / "remote/watch.json").write_text("{}")
    states["present"] = {"state": "idle", "prompt": True}
    page.reload()
    dialog = page.get_by_role("dialog", name="Connect Apple Watch")
    expect(dialog).to_be_visible()
    expect(page.locator("#watchDigits")).to_be_focused()
    states["present"].pop("prompt")
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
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
    expect(page.locator("#watchTitle")).to_have_text("Apple Watch paired")
    assert {"action": "confirm", "code": "007654"} in actions
    page.get_by_text("Manage Watch", exact=True).click()
    page.get_by_role("button", name="Disconnect Watch").click()
    page.get_by_role("button", name="Disconnect", exact=True).click()
    expect(connect).to_be_visible()
