import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


def test_watch_popup(chat_page: Page, tmp_path):
    page = chat_page
    actions = []
    state = {"state": "verify", "match": "007654"}

    def bridge(route):
        request = route.request.post_data_json
        assert set(request) == {"action"}
        action = request["action"]
        actions.append(action)
        if action == "present":
            route.fulfill(json={"state": "idle", "prompt": True})
        elif action == "cancel" and "error" in state:
            route.abort()
        elif action == "disconnect" and actions.count("disconnect") == 1:
            route.fulfill(json={"error": "Couldn’t unpair. Try again."})
        elif action in {"cancel", "disconnect"}:
            route.fulfill(json={"state": "idle"})
        else:
            route.fulfill(json=state)

    page.route("**/watch", bridge)
    (tmp_path / "remote").mkdir(exist_ok=True)
    (tmp_path / "remote/watch.json").write_text("{}")
    page.reload()
    dialog = page.get_by_role("dialog", name="Pair Apple Watch")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_role("textbox")).to_have_count(0)
    expect(page.locator("#watchMatch")).to_have_text("007 654")
    expect(dialog.get_by_role("button")).to_have_text(["Cancel"])
    with page.expect_response(lambda r: r.url.endswith("/watch")):
        page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    assert "cancel" in actions
    state = {"error": "Pairing interrupted. Try again."}
    page.locator("#watchOpen").click()
    expect(page.locator("#watchHint")).to_have_text(state["error"])
    with page.expect_event("requestfailed", predicate=lambda r: r.url.endswith("/watch")):
        page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    assert actions.count("cancel") == 2
    state = {"state": "verify", "match": "007654"}
    page.locator("#watchOpen").click()
    expect(page.locator("#watchMatch")).to_have_text("007 654")
    state = {"state": "paired", "online": True}
    expect(page.locator("#watchDialog")).to_be_hidden(timeout=8000)
    assert "confirm" not in actions and "claim" not in actions
    page.locator("#watchOpen").click()
    page.get_by_text("Manage Watch", exact=True).click()
    unpair = page.get_by_role("button", name="Unpair Watch")
    unpair.click()
    expect(page.locator("#watchHint")).to_have_text("Couldn’t unpair. Try again.")
    expect(unpair).to_be_enabled()
    assert actions.count("disconnect") == 1
    unpair.click()
    expect(dialog).to_be_hidden()
    assert actions.count("disconnect") == 2
    expect(page.get_by_role("button", name="Connect Apple Watch")).to_be_visible()


def test_saved_watch_can_request_pairing_again(chat_page: Page, tmp_path):
    page = chat_page

    def bridge(route):
        action = route.request.post_data_json["action"]
        if action in {"probe", "scan"}:
            route.fulfill(json={"state": "verify", "prompt": action == "probe", "match": "012345"})
        else:
            route.fulfill(json={"state": "paired", "online": True})

    page.route("**/watch", bridge)
    (tmp_path / "remote").mkdir(exist_ok=True)
    (tmp_path / "remote/watch.json").write_text("{}")
    page.reload()
    expect(page.get_by_role("button", name="Manage Apple Watch")).to_be_visible()
    expect(page.locator("#watchMatch")).to_have_text("012 345", timeout=12000)
    expect(page.locator("#watchDialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#watchDialog")).to_be_hidden()
    expect(page.get_by_role("button", name="Manage Apple Watch")).to_be_visible()


def test_background_probe_keeps_prompt_retry_and_paired_status(chat_page: Page, tmp_path):
    page = chat_page
    calls = []

    def bridge(route):
        action = route.request.post_data_json["action"]
        calls.append(action)
        if action == "present" and calls.count("present") == 1:
            route.fulfill(json={"state": "idle", "retry": 7})
        elif action == "probe":
            route.fulfill(json={"error": "Relay unavailable"})
        elif action == "present":
            route.fulfill(json={"state": "idle", "prompt": True})
        elif action == "cancel":
            route.fulfill(json={"state": "paired", "online": False})
        elif action == "status" and calls.count("status") == 1:
            route.abort()
        elif action == "status":
            route.fulfill(json={"state": "paired", "online": True})
        else:
            route.fulfill(json={"state": "waiting"})

    page.route("**/watch", bridge)
    (tmp_path / "remote").mkdir(exist_ok=True)
    (tmp_path / "remote/watch.json").write_text("{}")
    page.reload()
    expect(page.locator("#watchDialog")).to_be_visible(timeout=14000)
    assert "probe" in calls
    page.keyboard.press("Escape")
    expect(page.locator("#watchDialog")).to_be_hidden()
    page.get_by_role("button", name="Manage Apple Watch").click()
    expect(page.locator("#watchHint")).to_have_text("Connected to relay", timeout=12000)
