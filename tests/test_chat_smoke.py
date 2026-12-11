from time import time
from uuid import uuid4

import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


def test_composer_focus_and_send(chat_page: Page):
    draft = chat_page.get_by_label("Message", exact=True)
    composer = chat_page.locator("#chat form")
    chat_page.get_by_role("button", name="New chat", exact=True).focus()
    idle_border = composer.evaluate("form => getComputedStyle(form).borderColor")
    composer.click(position={"x": 12, "y": 12})
    expect(draft).to_be_focused()
    expect(composer).to_have_css("border-color", idle_border)
    expect(draft).to_have_css("outline-style", "none")
    chat_page.keyboard.type("Hello from Playwright")
    chat_page.get_by_role("button", name="Send", exact=True).click()
    expect(chat_page.get_by_text("Offline demo: Hello from Playwright", exact=True)).to_be_visible()


def test_view_all_opens_the_sessions_dashboard(chat_page: Page, launch_link: str):
    now = int(time() * 1000)
    sessions = [
        {
            "id": str(uuid4()),
            "title": f"Recent topic {index + 1}",
            "pinned": False,
            "updated_ms": now - index * 86_400_000,
        }
        for index in range(12)
    ]
    chat_page.route("**/sidebar", lambda route: route.fulfill(json=sessions))
    # Reload the document after installing the routes. The launch link only changes its hash.
    chat_page.goto(launch_link)
    chat_page.reload()
    expect(chat_page.locator("#recents .session-link")).to_have_count(10)
    # The sidebar previews ten chats; "View all" opens every chat in the dashboard's table.
    chat_page.get_by_role("button", name="View all").click()
    expect(chat_page.get_by_role("heading", name="Sessions", level=1)).to_be_visible()
    expect(
        chat_page.get_by_role("navigation", name="Dashboard pages").get_by_role(
            "button", name="Sessions"
        )
    ).to_have_attribute("aria-current", "page")
    chat_page.get_by_role("button", name="Back to chat").click()
    expect(chat_page.get_by_role("textbox", name="Message")).to_be_visible()
