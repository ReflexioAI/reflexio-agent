import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


def test_mac_scrollable_pages_stay_below_the_drag_strip(chat_page: Page):
    page = chat_page
    assert page.evaluate('getComputedStyle(document.body, "::before").webkitAppRegion !== "drag"')
    page.evaluate("document.documentElement.classList.add('mac-window')")
    for opener in ("openTasks", "openNotes", "sidebarSettings", "sidebarDashboard"):
        page.locator(f"#{opener}").click()
        pane = page.locator("main.settings-page:visible")
        expect(pane).to_be_visible()
        for width in (640, 1120):
            page.set_viewport_size({"width": width, "height": 560})
            assert pane.evaluate("""async pane => {
                await new Promise(requestAnimationFrame);
                const strip = getComputedStyle(document.body, "::before");
                return strip.webkitAppRegion === "drag" &&
                    pane.getBoundingClientRect().top >= parseFloat(strip.height);
            }"""), (opener, width)


def test_shared_page_width(chat_page: Page):
    page = chat_page

    def check(selector, limit=760):
        column = page.locator(selector)
        expect(column).to_be_visible()
        for width in (390, 1100, 1560):
            page.set_viewport_size({"width": width, "height": 850})
            available, overflow, size, left = column.evaluate(
                """async column => {
                  await new Promise(requestAnimationFrame);
                  const pane = column.closest("main");
                  const rect = column.getBoundingClientRect();
                  return [pane.clientWidth, pane.scrollWidth - pane.clientWidth,
                          rect.width, rect.left - pane.getBoundingClientRect().left];
                }"""
            )
            assert overflow <= 1, (selector, width)
            gutter = 12 if width <= 700 else max(available * 0.05, (available - 1100) / 2)
            expected = min(limit, available - 2 * gutter)
            assert abs(size - expected) < 1, (selector, width)
            assert abs(left - gutter) <= 1

    check("#chat form")
    page.get_by_label("Message", exact=True).fill("Hello")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.get_by_text("Offline demo: Hello", exact=True)).to_be_visible()
    check("#chat form")
    check("#chat article > section:first-child")
    page.locator("#openTasks").click()
    for layout in ("list", "calendar", "board"):
        page.locator(f"#taskLayouts button[data-layout={layout}]").click()
        expect(page.locator("#taskGroups")).to_have_attribute("data-layout", layout)
        check("#tasks .settings-content", 1100)
    page.locator("#openNotes").click()
    check("#notesPage .settings-content")
    page.locator("#sidebarSettings").click()
    check(".settings-pane:visible .settings-content")
    page.get_by_role("button", name="Back to Files").click()
    page.locator("#sidebarDashboard").click()
    check("#dashboardPage .dashboard-content", 1100)


def test_workspace_return(chat_page: Page):
    page = chat_page
    page.set_viewport_size({"width": 1680, "height": 920})
    message = page.get_by_role("textbox", name="Message", exact=True)
    message.fill("Keep this draft")
    tabs = page.locator("#workspaceTabs")
    expect(tabs).to_be_visible()
    page.locator("#openTasks").click()
    page.locator('#taskLayouts [data-layout="board"]').click()
    page.locator("#sidebarSettings").click()
    expect(tabs).to_be_hidden()
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator("#sidebarToggle")).to_have_attribute("aria-expanded", "false")
    page.set_viewport_size({"width": 1680, "height": 920})
    expect(page.locator("#sidebarToggle")).to_have_attribute("aria-expanded", "true")
    page.locator("#generalNav").click()
    page.locator("#sidebarDashboard").click()
    expect(tabs).to_be_hidden()
    page.locator("#dashboardBack").click()
    expect(page.locator("#taskGroups")).to_have_attribute("data-layout", "board")
    expect(tabs).to_be_visible()
    page.locator("#openSessions").click()
    expect(message).to_have_value("Keep this draft")
    page.locator("#sidebarSettings").click()
    expect(page.locator("#generalNav")).to_have_attribute("aria-current", "page")
    page.locator("#back").click()
    expect(message).to_be_visible()


def test_phone_utility_return(chat_page: Page):
    page = chat_page
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_viewport_size({"width": 390, "height": 844})
    for tab in ("Tasks", "Notes"):
        page.locator("#sidebarToggle").click()
        page.locator("#open" + tab).click()
        page.locator("#sidebarToggle").click()
        page.locator("#sidebarSettings").click()
        expect(page.locator("#workspaceTabs")).to_be_hidden()
        page.get_by_role("button", name="Back to " + ("Files" if tab == "Notes" else tab)).click()
        expect(page.locator("#open" + tab)).to_have_attribute("aria-current", "page")
        assert not errors
        expect(page.locator("#sidebarToggle")).to_be_focused()


def test_dashboard_returns_focus_when_sidebar_was_collapsed(chat_page: Page):
    page = chat_page
    page.locator("#sidebarToggle").click()
    page.keyboard.press("Control+k")
    page.locator("#searchQuery").fill("View all chats")
    page.locator("#searchQuery").press("Enter")
    expect(page.locator("#dashboardBack")).to_be_visible()
    page.locator("#dashboardBack").click()
    expect(page.locator("#sidebar")).to_be_hidden()
    expect(page.locator("#sidebarToggle")).to_be_focused()
