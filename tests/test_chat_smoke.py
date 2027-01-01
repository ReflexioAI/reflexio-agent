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


def test_touch_sidebar(touch_page):
    phone = touch_page
    sessions = [
        {"id": str(uuid4()), "title": title, "pinned": pin, "activity": state}
        for title, pin, state in [
            ("Pinned chat", True, ""),
            ("Review", True, "attention"),
            ("Recent chat", False, ""),
            ("Working", False, "working"),
        ]
    ]
    phone.route("**/sidebar", lambda route: route.fulfill(json=sessions))
    phone.reload()
    phone.locator("#sidebarToggle").tap()
    rows = phone.locator("#recents .session-row")
    expect(rows).to_have_count(4)
    tabs = phone.locator("#workspaceTabs button:visible")
    expect(tabs.first).to_be_visible()
    assert tabs.evaluate_all("tabs => tabs.every(t => t.offsetHeight >= 44 && t.offsetWidth >= 44)")
    assert rows.locator(".session-link").evaluate_all(
        "links => links.every(l => l.offsetHeight >= 44)"
    )
    icons = rows.locator("svg:visible")
    expect(icons).to_have_count(4)
    assert icons.evaluate_all("""icons => {
        const boxes = icons.map(icon => icon.getBoundingClientRect());
        return boxes.every(box => box.x === boxes[0].x && box.width === boxes[0].width);
    }""")
    assert rows.evaluate_all("""rows => {
        const starts = rows.map(row => {
            const text = document.createRange();
            text.selectNodeContents(row.querySelector(".session-link").lastChild);
            return text.getBoundingClientRect().left;
        });
        return starts.every(x => x === starts[0]) &&
            rows[0].querySelector("svg").getBoundingClientRect().right <= starts[0];
    }""")
    menu = rows.first.locator("[aria-controls]")
    assert menu.evaluate("b => b.offsetWidth >= 44 && b.offsetHeight >= 44")
    menu.tap()
    expect(phone.locator("#sessionOptions [data-action=pin]")).to_be_visible()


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
    # A transient error on launch should recover without a focus change or manual retry.
    chat_page.route("**/sidebar", lambda route: route.fulfill(status=503), times=1)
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


@pytest.mark.parametrize("launch_link", ["delegation"], indirect=True)
def test_activity_follows_a_pinned_chat_while_reading_another(chat_page: Page, tmp_path):
    page = chat_page
    page.emulate_media(reduced_motion="reduce")
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Plan a trip")
    draft.press("Enter")
    link = page.locator("#recents .session-link")
    expect(link).to_have_accessible_name("Plan a trip")
    expect(link).to_have_attribute("aria-description", "Waiting for reply…")
    expect(link.locator("svg")).to_have_css("animation-name", "none")
    link.hover()
    page.get_by_role("button", name="Pin Plan a trip").click()
    page.locator("#newChat").click()
    draft.fill("Keep this draft")
    expect(link).to_have_attribute("aria-current", "false")
    link.focus()
    revision = page.evaluate("titleRevision")
    sid = link.get_attribute("data-id")
    (tmp_path / "delegate").touch()
    expect(link).to_have_attribute("aria-description", "Pinned · Waiting for subagents")
    expect(link.locator("svg")).to_have_attribute("data-state", "delegating")
    # A transition is a small update to known rows, never another full history payload.
    assert page.evaluate("titleRevision") == revision
    poll = "async path => (await api(path)).json()"
    path = f"/sidebar?title_revision={revision}&watch="
    assert page.evaluate(poll, path + str(sid)) == {"activity": {sid: "delegating"}}
    assert page.evaluate(poll, path + str(uuid4())) == {"activity": {}}
    expect(link).to_be_focused()
    original = link.element_handle()
    (tmp_path / "finish").touch()
    expect(link).to_have_attribute("aria-description", "Pinned")
    assert original and original.evaluate("button => button.isConnected")
    expect(link).to_be_focused()
    expect(link.locator("svg")).to_have_count(0)
    expect(page.get_by_role("button", name="Unpin Plan a trip")).to_be_visible()
    expect(draft).to_have_value("Keep this draft")
    link.click()
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Plan complete")


@pytest.mark.parametrize("launch_link", ["delegation"], indirect=True)
def test_activity_recovers_after_language_refresh_fails(chat_page: Page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Plan a trip")
    draft.press("Enter")
    link = page.locator("#recents .session-link")
    expect(link).to_have_attribute("aria-description", "Waiting for reply…")
    page.locator("#sidebarSettings").click()
    page.locator("#generalNav").click()
    page.route("**/sidebar", lambda route: route.fulfill(status=503), times=1)
    with page.expect_response("**/sidebar") as failed:
        page.locator("#interfaceLanguage").select_option("es")
    assert failed.value.status == 503
    expect(link).to_have_attribute("aria-description", "Esperando respuesta…")


@pytest.mark.parametrize("launch_link", ["delegation"], indirect=True)
def test_background_completion_reorders_recents(chat_page: Page, tmp_path):
    page = chat_page
    (tmp_path / "delegate").touch()
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Plan a trip")
    draft.press("Enter")
    expect(page.locator("#recents [data-state=delegating]")).to_be_visible()
    # Delegation begins before the worker writes its startup events. Let those
    # settle before comparing the two journals' latest modification times.
    page.wait_for_function("""async () => (await (await api("/" + localStorage.session)).json())
        .some(row => row.kind === "specialist" && row.data.status === "running")""")
    page.locator("#newChat").click()
    draft.fill("Pack my bags")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Ready to go")
    page.locator("#newChat").click()
    links = page.locator("#recents .session-link")
    expect(links).to_have_text(["Pack my bags", "Plan a trip"])
    draft.fill("Keep this draft")
    links.first.hover()
    page.get_by_role("button", name="More options for Pack my bags").click()
    revision = page.evaluate("titleRevision")
    (tmp_path / "finish").touch()
    page.wait_for_function("previous => titleRevision !== previous", arg=revision, timeout=8000)
    expect(page.locator("#sessionOptions")).to_be_visible()
    expect(links).to_have_text(["Pack my bags", "Plan a trip"])
    # Apply the received ordering on close even if the next refresh fails.
    page.route("**/sidebar*", lambda route: route.fulfill(status=503))
    page.keyboard.press("Escape")
    expect(links).to_have_text(["Plan a trip", "Pack my bags"])
    expect(page.get_by_role("button", name="More options for Pack my bags")).to_be_focused()
    expect(draft).to_have_value("Keep this draft")


@pytest.mark.parametrize("launch_link", ["first_run"], indirect=True)
def test_first_chat(chat_page: Page):
    page = chat_page
    draft = page.get_by_label("Message", exact=True)
    picker = page.locator("#setupProvider")
    expect(picker).to_have_value("")
    expect(page.locator("#setupChat .review-notice")).to_contain_text("your AI provider")
    expect(page.locator("#startSetup")).to_be_hidden()
    picker.select_option("anthropic")
    expect(page.locator("#key")).to_be_focused()
    expect(page.get_by_label("Add provider", exact=True)).to_be_visible()
    controls = page.locator("#newProvider, #key, #applyConnection, #cancelConnection")
    assert controls.evaluate_all("""controls => {
        const centers = controls.map(control => {
            const box = control.getBoundingClientRect();
            return box.top + box.height / 2;
        });
        return centers.length === 4 && Math.max(...centers) - Math.min(...centers) < 2;
    }""")
    expect(page.locator("#modelSettings")).to_be_hidden()
    page.locator("#back").click()
    draft.fill("Keep my draft")
    expect(picker).to_have_value("")
    picker.select_option("chatgpt")
    page.locator("#applyConnection").click()
    expect(draft).to_be_focused()
    expect(draft).to_have_value("Keep my draft")
    expect(page.locator("#examplePrompt")).to_be_hidden()
    expect(page.locator("#startSetup")).to_be_hidden()
    draft.fill("")
    page.locator("#startSetup").click()
    page.locator("#starterGuide").get_by_text("Done").click()
    page.locator("#examplePrompt").click()
    expect(draft).to_have_value("What can you help me with?")
    expect(page.locator("article")).to_be_empty()
    draft.press("Enter")
    expect(page.get_by_text("First reply", exact=True)).to_be_visible()
    page.locator("#newChat").click()
    expect(page.locator("#firstChat")).to_be_hidden()
