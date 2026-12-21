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
    composer.click(position={"x": 70, "y": 4})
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
            "pinned": index in (3, 11),
            "updated_ms": now - index * 86_400_000,
        }
        for index in range(13)
    ]
    chat_page.route("**/sidebar", lambda route: route.fulfill(json=sessions))
    # Reload the document after installing the routes. The launch link only changes its hash.
    chat_page.goto(launch_link)
    chat_page.reload()
    # Pinned rows stay in activity order and do not use the ten recent slots.
    links = chat_page.locator("#recents .session-link")
    expect(links).to_have_text(
        [f"Recent topic {n}" for n in (4, 12, 1, 2, 3, 5, 6, 7, 8, 9, 10, 11)]
    )
    pinned = chat_page.locator("#recents .session-row:has([aria-pressed=true])")
    expect(pinned).to_have_count(2)
    expect(pinned.locator("svg")).to_have_count(2)
    expect(links.nth(2).locator("svg")).to_have_count(1)
    pin = pinned.first.locator("[aria-pressed=true]")
    expect(pin).to_have_css("opacity", "1")
    assert pin.evaluate(
        "p => p.getBoundingClientRect().right <= "
        "p.parentElement.querySelector('.session-link').getBoundingClientRect().left"
    )
    chat_page.get_by_role("button", name="View all").click()
    expect(chat_page.get_by_role("heading", name="Sessions", level=1)).to_be_visible()
    expect(
        chat_page.get_by_role("navigation", name="Dashboard pages").get_by_role(
            "button", name="Sessions"
        )
    ).to_have_attribute("aria-current", "page")
    chat_page.get_by_role("button", name="Back to chat").click()
    expect(chat_page.get_by_role("textbox", name="Message")).to_be_visible()


@pytest.mark.parametrize("launch_link", ["first_run"], indirect=True)
def test_first_chat(chat_page: Page):
    page = chat_page
    draft = page.get_by_label("Message", exact=True)
    picker = page.locator("#setupProvider")
    expect(picker).to_have_value("")
    picker.select_option("anthropic")
    expect(page.locator("#key")).to_be_focused()
    expect(page.locator("#newProvider")).to_be_visible()
    expect(page.locator("#modelSettings")).to_be_hidden()
    page.locator("#back").click()
    draft.fill("Keep my draft")
    expect(picker).to_have_value("")
    picker.select_option("chatgpt")
    page.locator("#applyConnection").click()
    expect(draft).to_be_focused()
    expect(draft).to_have_value("Keep my draft")
    expect(page.locator("#examplePrompt")).to_be_hidden()
    draft.fill("")
    page.locator("#examplePrompt").click()
    expect(draft).to_have_value("What can you help me with?")
    expect(page.locator("article")).to_be_empty()
    draft.press("Enter")
    expect(page.get_by_text("First reply", exact=True)).to_be_visible()
    page.locator("#newChat").click()
    expect(page.locator("#firstChat")).to_be_hidden()
