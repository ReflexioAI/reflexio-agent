import re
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


def test_browse_and_search_beyond_sidebar_preview(chat_page: Page, launch_link: str):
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
    oldest = sessions[-1]
    chat_page.route("**/sidebar", lambda route: route.fulfill(json=sessions))
    chat_page.route(
        f"**/{oldest['id']}",
        lambda route: route.fulfill(json=[{"kind": "user", "data": oldest["title"]}]),
    )
    # Reload the document after installing the routes. The launch link only changes its hash.
    chat_page.goto(launch_link)
    chat_page.reload()
    expect(chat_page.locator("#recents .session-link")).to_have_count(10)
    chat_page.get_by_role("button", name="View all").click()
    recents = chat_page.get_by_role("main", name="Recents")
    expect(recents.locator("time")).to_have_count(12)
    search = recents.get_by_role("button", name="Search recent sessions")
    search.click()
    query = recents.get_by_role("searchbox")
    query.fill("missing")
    expect(recents.get_by_role("status")).to_have_text("No matching sessions")
    query.press("Escape")
    expect(recents.locator("time")).to_have_count(12)
    search.click()
    query.fill("TOPIC 12")
    expect(recents.locator("time")).to_have_count(1)
    expect(recents.get_by_role("button", name="Pin Recent topic 12")).to_be_visible()
    recents.get_by_role("button", name=re.compile("^Recent topic 12")).click()
    expect(chat_page.locator("#chat article")).to_contain_text(str(oldest["title"]))
