import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


def test_shared_page_width(chat_page: Page):
    page = chat_page

    def check(selector, limit=1120):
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
            expected = min(limit, available - (24 if width <= 700 else 32))
            assert size == expected, (selector, width)
            assert abs(left - (available - expected) / 2) <= 1

    check("#chat form", limit=656)
    page.get_by_label("Message", exact=True).fill("Hello")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.get_by_text("Offline demo: Hello", exact=True)).to_be_visible()
    check("#chat form", limit=656)
    check("#chat article > section:first-child")
    page.locator("#openTasks").click()
    for layout in ("list", "calendar", "board"):
        page.locator(f"#taskLayouts button[data-layout={layout}]").click()
        expect(page.locator("#taskGroups")).to_have_attribute("data-layout", layout)
        check("#tasks .settings-content")
    page.locator("#openNotes").click()
    check("#notesPage .settings-content")
    page.locator("#sidebarSettings").click()
    check(".settings-pane:visible .settings-content")
    page.get_by_role("button", name="Back to chat").click()
    page.locator("#sidebarDashboard").click()
    check("#dashboardPage .dashboard-content")
