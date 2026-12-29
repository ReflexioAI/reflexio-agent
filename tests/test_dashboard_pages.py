import json
import os
import re
import time
import uuid
from datetime import datetime, timedelta

import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]
HOUR = 3600


def write_session(home, *, hours_ago, title=None, messages=1, tools=0, model="gpt-5.5"):
    """Write a session journal whose last event is `hours_ago` hours old."""
    identity = str(uuid.uuid4())
    folder = home / "sessions" / identity
    folder.mkdir(parents=True)
    end = time.time() - hours_ago * HOUR
    rows = []
    for turn in range(messages):
        run = f"run-{turn}"
        rows += [
            (run, "started", {"model": model, "components": {}}),
            (run, "user", f"{title or 'Chat'} question {turn + 1}"),
        ]
        rows += [(run, "tool_started", "weather")] * tools
        rows += [(run, "assistant", f"Answer {turn + 1}"), (run, "finished", "complete")]
    with (folder / "events.jsonl").open("w") as journal:
        for seq, (run, kind, data) in enumerate(rows, 1):
            moment = end - (len(rows) - seq)
            event = {
                "schema": 1,
                "seq": seq,
                "id": str(uuid.uuid4()),
                "run": run,
                "kind": kind,
                "data": data,
                "time": moment,
            }
            journal.write(json.dumps(event) + "\n")
    os.utime(folder / "events.jsonl", (end, end))
    if title:
        (folder / "title.txt").write_text(title)
    return identity


def choose_delete(page: Page, menu):
    """Open a chat's menu (a row's ⋯ or the drawer's Manage chat) and choose Delete."""
    menu.click()
    page.locator("#sessionOptions").get_by_role("button", name="Delete").click()


def confirm(page: Page, text: str):
    dialog = page.get_by_role("dialog", name="Confirm action")
    expect(dialog).to_contain_text(text)
    dialog.get_by_role("button", name="Delete").click()


def test_overview_cards_and_charts_summarize_recent_activity(chat_page: Page, tmp_path):
    page = chat_page
    now = datetime.now().astimezone()
    page.clock.set_fixed_time(now)
    noon = now.replace(hour=12, minute=0, second=0, microsecond=0, tzinfo=None)
    for day in range(3):
        end = (noon - timedelta(days=day)).timestamp()
        write_session(tmp_path, hours_ago=(time.time() - end) / HOUR, messages=2, tools=1)
    write_session(tmp_path, hours_ago=24 * 40, messages=1)  # Counts toward the previous period.
    (tmp_path / "skills" / "weekly").mkdir(parents=True)
    (tmp_path / "skills" / "weekly" / "SKILL.md").write_text("Review the week.")
    page.get_by_role("button", name="Open dashboard").click()
    expect(page.get_by_role("heading", name="Overview", level=1)).to_be_visible()
    cards = page.locator("#overviewCards .stat-card")
    expect(cards).to_have_count(4)
    expect(cards.nth(0)).to_contain_text("Sessions (30d)3+200% vs previous 30 days")
    expect(cards.nth(1)).to_contain_text("Messages (30d)6+500% vs previous 30 days")
    expect(cards.nth(2)).to_contain_text("Tool calls (30d)6New in the last 30 days")
    knowledge = page.locator("#overviewComponents .stat-card")
    expect(knowledge).to_have_count(5)
    expect(knowledge.nth(1)).to_contain_text("Skills11 updated in 30 days")

    chart = page.get_by_role("region", name="Messages")
    plot = chart.get_by_role("img")
    expect(plot).to_have_attribute("aria-label", re.compile(r"^Messages: 6 from "))
    plot.focus()
    plot.press("ArrowLeft")
    tip = chart.locator(".chart-tip")
    expect(tip).to_be_visible()
    plot.press("End")
    expect(tip.locator("strong")).to_have_text("2")
    plot.press("Home")
    plot.press("Escape")
    page.locator("#dashboardHeading").click()
    expect(tip).to_be_hidden()
    box = plot.bounding_box()
    assert box
    page.mouse.move(box["x"] + box["width"] - 20, box["y"] + box["height"] / 2)
    expect(tip.locator("strong")).to_have_text("2")
    page.mouse.move(0, 0)
    expect(tip).to_be_hidden()
    chart.get_by_text("Show as table").click()
    expect(chart.locator(".chart-table tbody tr")).to_have_count(30)
    chart.get_by_role("radio", name="Weekly").check()
    expect(chart.locator(".chart-table tbody tr")).to_have_count(12)
    chart.get_by_role("radio", name="Monthly").check()
    expect(chart.locator(".chart-table tbody tr")).to_have_count(12)
    current_month_messages = min(now.day, 3) * 2
    expect(chart.locator(".chart-table tbody tr").last.locator("td").last).to_have_text(
        str(current_month_messages)
    )

    write_session(tmp_path, hours_ago=0.5)
    page.locator("#dashboardRefresh").click()
    expect(cards.nth(0)).to_contain_text("Sessions (30d)4")
    knowledge.nth(1).click()
    expect(page.get_by_role("heading", name="Skills", level=1)).to_be_visible()
    page.get_by_role("navigation", name="Dashboard pages").get_by_role(
        "button", name="Overview"
    ).click()
    cards.nth(0).click()
    expect(page.get_by_role("heading", name="Sessions", level=1)).to_be_visible()


def test_sessions_table_filters_pages_and_shows_details(chat_page: Page, tmp_path):
    page = chat_page
    first = write_session(
        tmp_path, hours_ago=0.2, title="Kyoto trip", messages=2, tools=1, model="claude"
    )
    for index in range(55):
        write_session(tmp_path, hours_ago=index + 1, title=f"Chat {index:02}")
    old = write_session(tmp_path, hours_ago=24 * 10, title="Budget review")
    archived = write_session(tmp_path, hours_ago=2.5, title="Archived plan")
    (tmp_path / "sessions" / archived / "archived").touch()
    (tmp_path / ".internal/state/pins").mkdir()
    (tmp_path / ".internal/state/pins" / old).touch()

    page.get_by_role("button", name="Open dashboard").click()
    page.get_by_role("navigation", name="Dashboard pages").get_by_role(
        "button", name="Sessions"
    ).click()
    stats = page.locator("#dashboardStats .stat-card")
    expect(stats.nth(0)).to_contain_text("Sessions58")
    expect(stats.nth(1)).to_contain_text("Messages59")
    expect(stats.nth(2)).to_contain_text("Tool calls2")
    rows = page.locator("#dashboardTable tbody tr")
    expect(rows).to_have_count(50)
    status = page.locator("#dashboardStatus")
    expect(status).to_have_text("Showing 50 of 57")
    expect(rows.first).to_contain_text("Kyoto trip")
    expect(rows.first).to_contain_text("claude")
    page.get_by_role("button", name="Load more").click()
    expect(rows).to_have_count(57)
    page.locator("#dashboardBack").click()
    page.locator("#sidebarDashboard").click()
    expect(page.locator("#dashboardPage")).not_to_have_class(re.compile("is-loading"))
    expect(rows).to_have_count(57)
    expect(page.get_by_role("button", name="Load more")).to_be_hidden()
    expect(page.get_by_role("button", name=re.compile("^Delete filtered"))).to_be_hidden()

    search = page.get_by_role("searchbox", name="Search")
    search.fill(first[:13])
    expect(rows).to_have_count(1)
    delete_filtered = page.get_by_role("button", name="Delete filtered (1)")
    expect(delete_filtered).to_be_enabled()
    # Until the next result arrives, the shown count no longer describes the filters.
    # Hold the response so even slow browser runs observe the pending state.
    pending = []
    route_pattern = "**/dashboard?kind=sessions*"
    page.route(route_pattern, lambda route: pending.append(route), times=1)
    with page.expect_request(route_pattern):
        search.fill(first[:13] + "x")
    expect(delete_filtered).to_be_disabled()
    pending.pop().continue_()
    expect(rows).to_have_count(0)
    search.fill(first[:13])
    expect(delete_filtered).to_be_enabled()
    search.fill("Kyoto trip question 2")  # Later messages are searchable too.
    expect(rows).to_have_count(1)
    search.fill("no such chat")
    expect(status).to_have_text("No matching items.")
    expect(page.locator("#dashboardTable")).to_be_hidden()
    search.fill("")
    expect(rows).to_have_count(50)

    week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    page.get_by_label("To", exact=True).fill(week_ago)
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("Budget review")
    page.get_by_label("To", exact=True).fill("")
    recent_start = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d")
    page.get_by_label("From", exact=True).fill(recent_start)
    expect(status).to_have_text("Showing 50 of 56")

    page.get_by_role("button", name="More filters").click()
    page.get_by_role("button", name="Clear filters").click()
    show = page.get_by_label("Show", exact=True)
    show.select_option("archived")
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("Archived plan")
    show.select_option("pinned")
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("Budget review")
    show.select_option("all")
    expect(status).to_have_text("Showing 50 of 58")
    page.get_by_label("Model", exact=True).select_option("claude")
    expect(rows).to_have_count(1)
    page.get_by_label("Model", exact=True).select_option("")
    page.get_by_label("Sort", exact=True).select_option("oldest")
    expect(rows.first).to_contain_text("Budget review")
    page.get_by_label("Sort", exact=True).select_option("turns")
    expect(rows.first).to_contain_text("Kyoto trip")
    page.get_by_label("Sort", exact=True).select_option("name")
    expect(rows.first).to_contain_text("Archived plan")
    page.get_by_role("button", name="Clear filters").click()
    page.get_by_role("button", name="More filters").click()
    expect(page.locator("#dashboardExtraFilters")).to_be_hidden()

    rows.first.click()
    drawer = page.get_by_role("dialog", name="Kyoto trip")
    expect(drawer).to_contain_text("2 messages")
    expect(drawer).to_contain_text(first)
    expect(drawer.locator(".transcript h3")).to_have_text("Transcript · 4")
    expect(drawer.locator(".transcript-tool")).to_have_count(2)
    expect(drawer.locator(".transcript-message.user").first).to_contain_text(
        "Kyoto trip question 1"
    )
    drawer.get_by_role("button", name="Close details").click()
    expect(drawer).to_be_hidden()
    expect(rows.first).to_be_focused()
    rows.first.press("Enter")
    expect(drawer).to_be_visible()
    page.keyboard.press("Escape")
    expect(drawer).to_be_hidden()
    # Move to the next result before the browser dispatches the queued close event.
    rows.first.press("Enter")
    drawer.evaluate("""dialog => new Promise(resolve => {
        dialog.addEventListener("close", () => resolve(true), {once: true});
        dialog.close();
        document.querySelectorAll("#dashboardTable tbody tr")[1].focus();
    })""")
    expect(rows.nth(1)).to_be_focused()
    rows.nth(1).press(" ")
    expect(page.get_by_role("dialog", name="Chat 00")).to_be_visible()
    page.mouse.click(10, 400)  # The backdrop closes the drawer.
    expect(page.get_by_role("dialog", name="Chat 00")).to_be_hidden()
    rows.first.click()
    drawer.get_by_role("button", name="Open in chat").click()
    expect(page.locator("#chat article")).to_contain_text("Answer 2")
    page.get_by_role("button", name="Open dashboard").click()
    page.get_by_role("navigation", name="Dashboard pages").get_by_role(
        "button", name="Sessions"
    ).click()
    page.get_by_role("button", name="Open Chat 01 in chat").click()
    expect(page.locator("#chat article")).to_contain_text("Chat 01 question 1")


def test_older_sessions_can_be_pinned_renamed_archived_and_unarchived(chat_page: Page, tmp_path):
    page = chat_page
    old = write_session(tmp_path, hours_ago=48, title="Old notes")
    for index in range(10):
        write_session(tmp_path, hours_ago=index + 1, title=f"Recent {index}")
    page.reload()
    sidebar = page.locator("#history")
    expect(sidebar).not_to_contain_text("Old notes")  # Outside the ten most recent chats.
    page.get_by_role("button", name="Open dashboard").click()
    page.get_by_role("navigation", name="Dashboard pages").get_by_role(
        "button", name="Sessions"
    ).click()
    rows = page.locator("#dashboardTable tbody tr")
    expect(rows).to_have_count(11)
    menu = page.get_by_role("button", name="More options for Old notes")

    menu.click()
    page.locator("#sessionOptions").get_by_role("button", name="Pin").click()
    links = sidebar.locator(".session-link")
    expect(links).to_have_count(11)
    expect(links.first).to_have_text("Old notes")
    assert (tmp_path / ".internal/state/pins" / old).exists()

    menu.click()
    page.locator("#sessionOptions").get_by_role("button", name="Rename").click()
    rename = page.get_by_role("dialog", name="Rename chat")
    rename.get_by_label("Chat name").fill("Trip notes")
    rename.get_by_role("button", name="Save").click()
    expect(rows.filter(has_text="Trip notes")).to_have_count(1)
    expect(sidebar).to_contain_text("Trip notes")

    # The drawer offers the same actions and follows the chat's state.
    rows.filter(has_text="Trip notes").click()
    drawer = page.locator("#dashboardDrawer")
    expect(drawer.get_by_role("heading", name="Trip notes")).to_be_visible()
    expect(drawer).to_contain_text("Pinned")
    options = page.locator("#sessionOptions")
    drawer.get_by_role("button", name="Manage chat").click()
    options.get_by_role("button", name="Unpin").click()
    expect(drawer).to_contain_text("Active")
    expect(links).to_have_count(10)
    expect(sidebar).not_to_contain_text("Trip notes")
    assert not (tmp_path / ".internal/state/pins" / old).exists()
    drawer.get_by_role("button", name="Manage chat").click()
    expect(options.get_by_role("button", name="Pin")).to_be_visible()
    options.get_by_role("button", name="Archive").click()
    # Archived chats leave the active list, so the drawer closes.
    expect(drawer).to_be_hidden()
    expect(rows).to_have_count(10)
    assert (tmp_path / "sessions" / old / "archived").exists()

    page.locator("#dashboardMoreFilters").click()
    page.locator("#dashboardShow").select_option("archived")
    expect(rows).to_have_count(1)
    menu = page.get_by_role("button", name="More options for Trip notes")
    menu.click()
    expect(options.get_by_role("button", name="Pin")).to_be_hidden()
    options.get_by_role("button", name="Unarchive").click()
    expect(page.locator("#dashboardStatus")).to_have_text("No matching items.")
    assert not (tmp_path / "sessions" / old / "archived").exists()
    page.locator("#dashboardShow").select_option("active")
    expect(rows).to_have_count(11)

    # Deleting from the menu goes through the dashboard's confirmation.
    choose_delete(page, page.get_by_role("button", name="More options for Trip notes"))
    confirm(page, "Trip notes")
    expect(rows).to_have_count(10)


def test_load_more_waits_for_results_of_changed_filters(chat_page: Page, tmp_path):
    page = chat_page
    for index in range(55):
        write_session(tmp_path, hours_ago=index + 1, title=f"Chat {index:02}")
    page.get_by_role("button", name="Open dashboard").click()
    page.get_by_role("navigation", name="Dashboard pages").get_by_role(
        "button", name="Sessions"
    ).click()
    rows = page.locator("#dashboardTable tbody tr")
    expect(rows).to_have_count(50)
    load_more = page.get_by_role("button", name="Load more")
    expect(load_more).to_be_enabled()
    # The next page would continue the old result, so it waits for the new one.
    pending = []
    route_pattern = "**/dashboard?kind=sessions*"
    page.route(route_pattern, lambda route: pending.append(route), times=1)
    with page.expect_request(route_pattern):
        page.get_by_role("searchbox", name="Search").fill("Chat 07")
    expect(load_more).to_be_disabled()
    page.evaluate("document.getElementById('dashboardLoadMore').click()")
    pending.pop().continue_()
    expect(rows).to_have_count(1)
    expect(page.locator("#dashboardStatus")).to_have_text("Showing 1 of 1")


def test_sessions_can_be_deleted_one_by_one_by_filter_or_all_at_once(chat_page: Page, tmp_path):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Keep me open")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_be_visible()
    for index in range(3):
        write_session(tmp_path, hours_ago=index + 1, title=f"Groceries {index}")
    write_session(tmp_path, hours_ago=5, title="Taxes")
    page.get_by_role("button", name="Open dashboard").click()
    page.get_by_role("navigation", name="Dashboard pages").get_by_role(
        "button", name="Sessions"
    ).click()
    rows = page.locator("#dashboardTable tbody tr")
    expect(rows).to_have_count(5)

    choose_delete(page, page.get_by_role("button", name="More options for Taxes"))
    page.get_by_role("dialog", name="Confirm action").get_by_role("button", name="Cancel").click()
    expect(rows).to_have_count(5)
    choose_delete(page, page.get_by_role("button", name="More options for Taxes"))
    confirm(page, "“Taxes”, with attachments and workspace files")
    expect(rows).to_have_count(4)
    expect(page.locator("#dashboardStatus")).to_have_text("Deleted 1 item.")

    page.get_by_role("searchbox").fill("groceries")
    expect(rows).to_have_count(3)
    write_session(tmp_path, hours_ago=4, title="Groceries late")  # Not in the confirmed count.
    page.get_by_role("button", name="Delete filtered (3)").click()
    confirm(page, "3 sessions")
    expect(page.locator("#dashboardStatus")).to_have_text(
        "The list changed. Review it and try again."
    )
    page.locator("#dashboardRefresh").click()
    page.get_by_role("button", name="Delete filtered (4)").click()
    confirm(page, "4 sessions")
    expect(page.locator("#dashboardStatus")).to_have_text("Deleted 4 items.")
    page.get_by_role("searchbox").fill("")
    expect(rows).to_have_count(1)

    rows.first.click()
    drawer = page.get_by_role("dialog", name="Keep me open")
    choose_delete(page, drawer.get_by_role("button", name="Manage chat"))
    # Exercise the race where the transcript poll sees the deletion before
    # the dashboard receives its confirmation. Keep the dashboard mounted.
    held = []
    page.route("**/dashboard-delete", lambda route: held.append((route, route.fetch())), times=1)
    confirm(page, "Keep me open")
    page.wait_for_function("localStorage.session === ''", timeout=10000)
    expect(page.locator("#dashboardRefresh")).to_be_visible()
    route, response = held.pop()
    route.fulfill(response=response)
    expect(drawer).to_be_hidden()
    expect(page.locator("#dashboardEmpty")).to_contain_text("No saved sessions yet.")
    expect(page.locator("#recents .session-link")).to_have_count(0)

    write_session(tmp_path, hours_ago=1, title="Fresh")
    archived = write_session(tmp_path, hours_ago=2, title="Old archive")
    (tmp_path / "sessions" / archived / "archived").touch()
    page.locator("#dashboardRefresh").click()
    expect(rows).to_have_count(1)
    page.get_by_role("button", name="More actions").click()
    page.get_by_role("button", name="Delete all").click()
    confirm(page, "2 sessions")
    expect(page.locator("#dashboardEmpty")).to_be_visible()
    assert not [p for p in (tmp_path / "sessions").iterdir() if not (p / "deleted").exists()]
    page.get_by_role("button", name="Back to chat").click()
    expect(page.get_by_role("textbox", name="Message")).to_be_visible()


def test_settings_page_intros_match_navigation(chat_page: Page):
    page = chat_page
    page.locator("#sidebarSettings").click()
    for button in page.locator("#settingsSidebar nav button[aria-controls]").all():
        pane = page.locator("#" + str(button.get_attribute("aria-controls")))
        expect(pane.locator("h1")).to_have_text(button.text_content() or "")
        for description in pane.locator(".page-intro p").all():
            expect(description).to_have_text(re.compile(r"\S"))
    expect(page.locator("#profilePage .page-intro p")).to_have_count(0)
    page.locator("#generalNav").click()
    page.locator("#interfaceLanguage").select_option("es")
    expect(page.locator("#generalPage .page-intro p")).to_have_count(0)
    expect(page.locator('label[for="interfaceLanguage"]')).to_have_text("Idioma")
    page.locator("#profileNav").click()
    expect(page.get_by_role("heading", level=1, name="Perfil")).to_be_visible()


def test_component_pages_share_the_table_filters_and_drawer(chat_page: Page, tmp_path):
    page = chat_page
    components = [
        ("Tools", "tools/weather.json", '{"endpoint":"https://example.org","parameters":[]}'),
        ("Skills", "skills/weekly/SKILL.md", "Review the week."),
        ("Memories", "memory/preferences.md", "<b>Vegetarian</b>"),
        ("Subagents", "subagents/editor/instructions.md", "Edit for clarity."),
        ("Workflows", "workflows/report/workflow.json", "[]"),
    ]
    page.get_by_role("button", name="Open dashboard").click()
    nav = page.get_by_role("navigation", name="Dashboard pages")
    nav.get_by_role("button", name="Tools", exact=True).click()
    expect(page.locator("#dashboardPage > header, #sessionNotePage > header")).to_have_count(0)
    expect(page.locator("#dashboardHeading")).to_have_text("Tools")
    expect(page.locator("#dashboardLead")).to_have_text(
        "Actions the agent created or installed to work for you."
    )
    expect(page.locator("#dashboardEmpty")).to_contain_text("No saved tools yet.")
    expect(page.locator("#dashboardHint")).to_have_text(
        "Reflexio saves tools here as it learns from your chats."
    )
    expect(page.get_by_role("button", name="More actions")).to_be_visible()
    page.get_by_role("button", name="More actions").click()
    expect(page.get_by_role("button", name="Delete all")).to_be_disabled()
    page.keyboard.press("Escape")
    rows = page.locator("#dashboardTable tbody tr")
    for title, filename, body in components:
        path = tmp_path / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        nav.get_by_role("button", name=title, exact=True).click()
        expect(rows).to_have_count(1)
        expect(page.locator("#dashboardStats .stat-card").first).to_contain_text(f"{title}1")
        expect(rows.first.locator("time")).to_have_text(re.compile(r"^(now|\d+ seconds? ago)$"))
        if title == "Tools":
            expect(rows.first.locator(".dashboard-tag")).to_have_text("Generated tool")
        rows.first.click()
        displayed = json.dumps(json.loads(body), indent=2) if title == "Tools" else body
        expect(page.locator("#drawerBody pre")).to_have_text(displayed)
        page.get_by_role("button", name="Close details").click()

    installed = tmp_path / "tools" / "lookup" / "tool.sh"
    installed.parent.mkdir()
    installed.write_text("echo hi")
    nav.get_by_role("button", name="Tools", exact=True).click()
    expect(rows).to_have_count(2)
    page.get_by_role("button", name="More filters").click()
    page.get_by_label("Source", exact=True).select_option("generated")
    expect(rows).to_have_count(1)
    page.get_by_role("button", name="Delete filtered (1)").click()
    confirm(page, "1 item")
    expect(rows).to_have_count(0)
    assert not (tmp_path / "tools" / "weather.json").exists()
    page.get_by_label("Source", exact=True).select_option("all")
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("Installed tool")

    nav.get_by_role("button", name="Workflows", exact=True).click()
    search = page.get_by_role("searchbox", name="Search")
    search.fill("no such workflow")
    expect(page.locator("#dashboardStatus")).to_have_text("No matching items.")
    search.fill("")
    workflow = tmp_path / "workflows/report/workflow.json"
    workflow.write_text('{"updated":true}')
    page.locator("#dashboardRefresh").click()
    rows.first.click()
    expect(page.locator("#drawerBody pre")).to_have_text('{"updated":true}')
    page.get_by_role("button", name="Close details").click()
    workflow.unlink()
    rows.first.click()
    expect(page.locator("#drawerStatus")).to_have_text("This item is no longer available.")
    page.get_by_role("button", name="Close details").click()

    nav.get_by_role("button", name="Memories", exact=True).click()
    page.get_by_role("button", name="Delete preferences").click()
    confirm(page, "“preferences”")
    expect(page.locator("#dashboardEmpty")).to_be_visible()
    assert (tmp_path / ".internal/history" / "memory" / "preferences" / "latest.json").is_file()

    nav.get_by_role("button", name="Skills", exact=True).click()
    page.get_by_role("button", name="More actions").click()
    page.get_by_role("button", name="Delete all").click()
    confirm(page, "1 item")
    expect(page.locator("#dashboardEmpty")).to_be_visible()
    assert not (tmp_path / "skills" / "weekly").exists()

    page.get_by_role("button", name="Back to chat").click()
    expect(page.get_by_role("button", name="Open dashboard")).to_be_focused()
    assert page.request.get(page.url + "dashboard?kind=memory").status == 403
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_role("button", name="Show sidebar").click()
    page.get_by_role("button", name="Open dashboard").click()
    nav.get_by_role("button", name="Sessions", exact=True).click()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    page.get_by_role("button", name="Back to chat").click()
    expect(page.get_by_role("button", name="Show sidebar")).to_be_focused()


def test_tool_drawer_highlights_source_with_the_chat_theme(chat_page: Page, tmp_path):
    page = chat_page
    folder = tmp_path / "tools"
    installed = folder / "lookup"
    installed.mkdir(parents=True)
    definition = {
        "parameters": ["latitude", "longitude"],
        "endpoint": "https://example.org/" + "x" * 100,
        "literal": "<img src=x onerror=alert(1)>",
    }
    (folder / "weather.json").write_text(json.dumps(definition, separators=(",", ":")))
    incomplete = '{"parameters": ["latitude"'
    (folder / "incomplete.json").write_text(incomplete)
    script = '#!/bin/bash\nif true; then\n  printf "%s" "<b>text</b>"\nfi\n'
    (installed / "tool.sh").write_text(script)
    windows = folder / "windows"
    windows.mkdir()
    crlf = "#!/bin/bash\r\nprintf '%s' 'A\rB'\r\n"
    (windows / "tool.sh").write_bytes(crlf.encode())
    binary = folder / "with-null"
    binary.mkdir()
    with_null = "printf 'A\0B'"
    (binary / "tool.sh").write_bytes(with_null.encode())
    page.get_by_role("button", name="Open dashboard").click()
    page.get_by_role("navigation", name="Dashboard pages").get_by_role(
        "button", name="Tools", exact=True
    ).click()
    rows = page.locator("#dashboardTable tbody tr")
    rows.filter(has_text="weather").click()
    source = page.locator("#drawerBody .tool-source")
    expect(source.locator("code .nt").first).to_have_text('"parameters"')
    assert source.text_content() == json.dumps(definition, indent=2)
    expect(source.locator("img")).to_have_count(0)
    expect(source).to_have_css("white-space", "pre")
    colors = {}
    for theme in ("light", "dark"):
        page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
        colors[theme] = source.evaluate(
            """pre => ['.nt', '.s2'].map(selector => {
              const span = pre.querySelector(selector);
              return getComputedStyle(span).color;
            })"""
        )
        assert len(set(colors[theme])) == 2
    assert colors["light"] != colors["dark"]
    page.set_viewport_size({"width": 390, "height": 844})
    assert source.evaluate("pre => pre.scrollWidth > pre.clientWidth")
    assert page.locator("#drawerBody").evaluate("body => body.scrollWidth === body.clientWidth")
    page.get_by_role("button", name="Close details").click()
    rows.filter(has_text="lookup").click()
    expect(source.locator(".k").first).to_have_text("if")
    assert source.text_content() == script
    expect(source.locator("b")).to_have_count(0)
    page.get_by_role("button", name="Close details").click()
    rows.filter(has_text="windows").click()
    expect(source.locator("code")).to_be_visible()
    selected_text = source.evaluate(
        """pre => {
          const range = new Range();
          range.selectNodeContents(pre);
          window.getSelection().removeAllRanges();
          window.getSelection().addRange(range);
          return window.getSelection().getRangeAt(0).toString();
        }"""
    )
    assert selected_text == crlf
    page.get_by_role("button", name="Close details").click()
    rows.filter(has_text="with-null").click()
    expect(source.locator("code")).to_be_visible()
    assert source.text_content() == with_null
    page.get_by_role("button", name="Close details").click()
    rows.filter(has_text="incomplete").click()
    expect(source).to_have_text(incomplete)


def test_dashboard_reports_load_and_delete_failures(chat_page: Page, tmp_path):
    page = chat_page
    fragile = write_session(tmp_path, hours_ago=1, title="Fragile")
    page.route("**/dashboard?kind=overview", lambda route: route.fulfill(status=500, json={}))
    page.get_by_role("button", name="Open dashboard").click()
    expect(page.locator("#overviewStatus")).to_have_text("Could not load this page.")
    page.unroute("**/dashboard?kind=overview")
    page.route(
        "**/dashboard?kind=sessions*", lambda route: route.fulfill(status=500, json={"error": "x"})
    )
    nav = page.get_by_role("navigation", name="Dashboard pages")
    nav.get_by_role("button", name="Sessions").click()
    expect(page.locator("#dashboardStatus")).to_have_text("Could not load this page.")
    page.unroute("**/dashboard?kind=sessions*")
    page.locator("#dashboardRefresh").click()
    rows = page.locator("#dashboardTable tbody tr")
    expect(rows).to_have_count(1)
    page.route(
        "**/dashboard-delete",
        lambda route: route.fulfill(status=409, json={"error": "Busy right now."}),
    )
    choose_delete(page, page.get_by_role("button", name="More options for Fragile"))
    confirm(page, "Fragile")
    expect(page.locator("#dashboardStatus")).to_have_text("Busy right now.")
    page.unroute("**/dashboard-delete")
    page.route(
        "**/dashboard-delete", lambda route: route.fulfill(json={"deleted": [], "skipped": ["x"]})
    )
    rows.first.click()
    choose_delete(
        page, page.get_by_role("dialog", name="Fragile").get_by_role("button", name="Manage chat")
    )
    confirm(page, "Fragile")
    expect(page.locator("#dashboardStatus")).to_have_text(
        "Deleted 0 items. 1 item is in use and was kept."
    )
    page.unroute("**/dashboard-delete")
    page.get_by_role("button", name="Close details").click()
    page.route(f"**/{fragile}", lambda route: route.fulfill(status=500, json={}))
    rows.first.click()
    expect(page.locator("#drawerStatus")).to_have_text("Could not load this item.")


def test_specialist_management(chat_page, tmp_path):
    page = chat_page
    path = tmp_path / "subagents" / "auditor" / "instructions.md"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"Review totals\r\nCheck tax")
    page.get_by_role("button", name="Open dashboard").click()
    page.locator('[data-collection="subagents"]').click()
    page.locator("#dashboardTable tbody tr").filter(has_text="auditor").click()
    drawer = page.locator("#dashboardDrawer")

    def click(name):
        drawer.get_by_role("button", name=name, exact=True).click()

    for action in ("Retire", "Restore", "Retire"):
        expect(
            drawer.locator("details summary").filter(has_text="Manage specialist")
        ).to_be_visible()
        expect(drawer.get_by_role("button", name=action, include_hidden=True)).to_be_hidden()
        drawer.get_by_text("Manage specialist").click()
        click(action)
        expect(drawer.locator("#drawerActions details[open]")).to_have_count(0)
    click("Edit")
    click("Cancel")
    click("Edit")
    drawer.get_by_role("textbox").fill("Check dates")
    page.keyboard.press("Escape")
    confirm_dialog = page.get_by_role("dialog", name="Confirm action")
    confirm_dialog.get_by_role("button", name="Cancel").click()
    expect(drawer.get_by_role("textbox")).to_have_value("Check dates")
    click("Save")
    expect(drawer.locator("pre")).to_have_text("Check dates")
    assert path.read_text() == "Check dates"
    click("Edit")
    path.write_text("External edit")
    drawer.get_by_role("textbox").fill("Overwrite")
    click("Save")
    expect(drawer.get_by_role("status")).to_contain_text("changed")
    assert path.read_text() == "External edit"
    click("Close details")
    confirm_dialog.get_by_role("button", name="Discard").click()
    expect(drawer).to_be_hidden()


def test_dashboard_reopens_filtered_collection_at_reading_position(chat_page: Page, tmp_path):
    page = chat_page
    for index in range(20):
        write_session(tmp_path, hours_ago=index + 1, title=f"Travel {index}")
    write_session(tmp_path, hours_ago=21, title="Engineering")

    page.locator("#sidebarDashboard").click()
    page.locator('#dashboardSidebar [data-collection="sessions"]').click()
    page.locator("#dashboardSearch").fill("Travel")
    rows = page.locator("#dashboardTable tbody tr")
    expect(rows).to_have_count(20)
    pane = page.locator("#dashboardPage")
    pane.evaluate("el => el.scrollTop = 130")
    page.locator("#dashboardBack").click()
    page.locator("#sidebarDashboard").click()

    expect(page.locator("#dashboardHeading")).to_have_text("Sessions")
    expect(page.locator("#dashboardSearch")).to_have_value("Travel")
    expect(rows).to_have_count(20)
    expect(pane).not_to_have_class(re.compile("is-loading"))
    assert pane.evaluate("el => el.scrollTop") == 130


def test_settings_saves_name_on_exit_and_restores_profile(chat_page: Page, tmp_path):
    page = chat_page
    page.set_viewport_size({"width": 1100, "height": 470})
    folder = tmp_path / "memory"
    folder.mkdir(exist_ok=True)
    for n in range(15):
        (folder / f"hobby-{n}.md").write_text(f"# Hobbies\nInterest {n}")
    page.locator("#sidebarSettings").click()
    page.locator("#profileNav").click()
    page.locator("#profileName").fill("Avery Lane")
    pane = page.locator("#profilePage")
    pane.evaluate("el => el.scrollTop = 90")
    page.locator("#back").click()
    page.locator("#sidebarSettings").click()

    expect(pane).to_be_visible()
    expect(page.locator("#profileName")).to_have_value("Avery Lane")
    expect(page.get_by_role("button", name="Save profile")).to_be_hidden()
    assert (folder / "display-name.md").read_text() == "Avery Lane"
    assert pane.evaluate("el => el.scrollTop") == 90


def test_generated_tool_variants(chat_page: Page, tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir(exist_ok=True)
    for name, fields in (("current", ["now"]), ("daily", ["day", "unit"])):
        (tools / f"local-{name}.json").write_text(
            json.dumps(dict(endpoint="https://example.org/v1", parameters=["id", *fields]))
        )
    page = chat_page
    page.get_by_role("button", name="Open dashboard").click()
    page.get_by_role("navigation", name="Dashboard pages").get_by_role(
        "button", name="Tools", exact=True
    ).click()
    rows = page.locator("#dashboardTable tbody tr")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("2 variants")
    page.set_viewport_size({"width": 390, "height": 820})
    assert page.locator("#dashboardTable").evaluate("t=>t.scrollWidth<=t.parentElement.clientWidth")
    expect(page.locator("#dashboardMenuButton")).to_be_hidden()
    page.locator("#dashboardSearch").fill("local-daily")
    expect(page.locator("#dashboardDeleteFiltered")).to_be_hidden()
    rows.first.press("Enter")
    expect(page.locator("#drawerActions button")).to_have_count(0)
    page.get_by_role("button", name="local-daily", exact=True).click()
    expect(page.locator("#drawerBody pre")).to_contain_text("unit")
    page.locator("#drawerActions button").first.click()
    page.get_by_role("button", name="local-current", exact=True).click()
    expect(page.locator("#drawerBody pre")).to_contain_text("now")
    expect(page.locator("#drawerActions .danger")).to_have_count(1)


def test_overview_shows_provider_recovery_before_charts(chat_page: Page, tmp_path):
    folder = tmp_path / ".internal" / "learning" / "jobs" / "title"
    folder.mkdir(parents=True, exist_ok=True)
    for state in ("waiting", "credentials", "uncertain"):
        run = str(uuid.uuid4())
        (folder / f"{run}.json").write_text(
            json.dumps(
                dict(
                    run=run,
                    session=str(uuid.uuid4()),
                    attempts=1,
                    due=time.time() + 3600,
                    scope="test",
                    state=state,
                )
            )
        )
    page = chat_page
    page.get_by_role("button", name="Open dashboard").click()
    status = page.locator("#overviewStatus")
    expect(status).to_contain_text("Background work will retry automatically (1)")
    expect(status).to_contain_text("Check provider access (1)")
    expect(status).to_contain_text("Background work stopped for review (1)")
    page.set_viewport_size({"width": 390, "height": 844})
    expect(status).to_be_in_viewport()
    assert status.evaluate("el => el.scrollWidth <= el.clientWidth")
