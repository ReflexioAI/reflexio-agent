import base64
import json
import os
import re
from datetime import date, datetime, timedelta

import pytest
from playwright.sync_api import expect

from reflexio_agent.interfaces import notes, pages, workspace_files
from reflexio_agent.tools import notifications, tasks, vault


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    return root


@pytest.mark.integration
def test_library_scope_and_revisions(folder, sample_report, monkeypatch, tmp_path_factory):
    scope = vault.folder_scope(folder)

    def call(op, **args):
        return notes.handle(dict(op=op, scope=scope, **args))

    with pytest.raises(ValueError):
        call("files")
    with pytest.raises(ValueError):
        workspace_files.configure("wrong", True)
    workspace_files.configure(scope, True)
    (folder / ".hidden.txt").write_text("private")
    (folder / "private.txt").symlink_to(folder / ".hidden.txt")
    (folder / "alias.txt").hardlink_to(folder / ".hidden.txt")
    (folder / "nested").mkdir()
    os.mkfifo(folder / "pipe.csv")
    (folder / "nested" / "sheet.csv").write_text("a,b")
    (folder / "other.pdf").write_bytes(b"Broken PDF")
    call("import", path="Report.pdf", content=base64.b64encode(sample_report).decode())
    for path in (
        "../x.txt",
        "alias.txt",
        "../nested/sheet.csv",
        "private.txt",
        ".hidden.txt",
        "missing.sh",
        "pipe.csv",
    ):
        with pytest.raises((ValueError, OSError)):
            call("file", path=path)
    assert [i["path"] for i in call("contents", query="A,b")["items"]] == ["nested/sheet.csv"]
    assert not call("contents", query="private")["items"]
    assert not call("contents", query="Broken")["items"]
    with monkeypatch.context() as limited:
        limited.setattr(workspace_files, "SEARCH_BYTES", 1)
        assert call("contents", query="train")["truncated"]
    rows = {i["path"]: i["revision"] for i in call("files")["items"]}
    assert set(rows) == {"nested/sheet.csv", "Report.pdf", "other.pdf"}
    for path, revision in rows.items():
        data = call("file", path=path, revision=revision)
        if path == "Report.pdf":
            assert "Workshop" in data["text"]
        if path == "other.pdf":
            assert data["text"] == ""
        call("file_star", path=path, revision=revision, starred=True)
        call("file_star", path=path, revision=revision, starred=False)
    for path, content in (("Report.pdf", "YQ=="), ("x.txt", ""), ("x.txt", "-")):
        with pytest.raises(ValueError):
            call("import", path=path, content=content)
    with pytest.raises(ValueError):
        call("file", path="Report.pdf", revision="stale")
    monkeypatch.setattr(workspace_files, "LIMIT", 2)
    with pytest.raises(ValueError):
        call("file", path="Report.pdf", revision=rows["Report.pdf"])
    assert len(call("files", query="sheet nested")["items"]) == 1
    checks = iter([True, False])
    with pytest.raises(ValueError):
        notes.handle({"op": "files", "scope": scope}, check=lambda: next(checks))
    with pytest.raises(ValueError), vault.directory(folder, expected=folder.parent.stat()):
        pass
    monkeypatch.setattr(workspace_files, "MAX_ENTRIES", 1)
    assert call("files")["truncated"]
    workspace_files.configure(scope, False)
    with pytest.raises(ValueError):
        call("file", path="Report.pdf", revision=rows["Report.pdf"])
    workspace_files.configure(scope, True)
    other = tmp_path_factory.mktemp("another")
    vault.configure("connect", str(other))
    assert not workspace_files.enabled(scope)
    vault.configure("disconnect")
    assert not vault.folder_scope(None)
    assert not vault.folder_scope(other / "unknown")
    vault.configure("create")
    with pytest.raises(ValueError):
        call("files")


@pytest.mark.integration
def test_reminder_delivery_and_limits(folder):
    now = datetime(2031, 3, 2, 7, 30)
    with pytest.raises(ValueError):
        tasks.sidebar("create", "Missing date", fields={"reminder": "07:25"})
    uid = tasks.sidebar(
        "create", "Tea", fields={"due": "2031-03-02", "time": "08:40", "reminder": "07:25"}
    )["created"]
    tasks.sharing(True)
    assert "reminder" not in tasks.sidebar("read", paired=True)["items"][0]
    with pytest.raises(tasks.SharingDenied):
        tasks.sidebar("edit", item_id=uid, fields={"reminder": "08:10"}, paired=True)
    notifications.handle({"action": "save", "changes": {"checks": False, "brief": False}}, True)
    notifications.tick(now, True)
    assert not notifications.handle({"action": "read"}, True)["recent"]
    notifications.tick(now + timedelta(hours=1), True)
    notifications.tick(now + timedelta(hours=1, minutes=1), True)
    assert [
        alert["body"] for alert in notifications.handle({"action": "read"}, True)["recent"]
    ] == ["Tea"]


@pytest.mark.integration
def test_quiet_hours_backlog_fits_one_alert(folder):
    now = datetime(2031, 3, 2, 9, 30)
    items = [
        dict(id=str(i), title=f"Task {i}", due="2031-03-02", reminder="07:30") for i in range(31)
    ]
    state = {"recent": [], "pending": []}
    notifications.task_reminders(state, now, items)
    notifications.task_reminders(state, now + timedelta(minutes=1), items)
    (alert,) = state["pending"]
    assert alert["body"].startswith("31 reminders · Task 0")
    assert len(state["task_reminders"]) == len(items)


@pytest.mark.integration
@pytest.mark.parametrize("on_time", [True, False])
def test_matching_deadline_deduplicates_only_delivered_reminders(folder, on_time):
    now = datetime(2031, 3, 2, 9, 30)
    tasks.sidebar(
        "create", "Check in", fields={"due": "2031-03-02", "time": "09:30", "reminder": "09:30"}
    )
    notifications.handle({"action": "save", "changes": {"brief": False}}, True)
    if on_time:
        notifications.tick(now, True)
    notifications.tick(now + timedelta(days=1), True)
    (alert,) = notifications.handle({"action": "read"}, True)["recent"]
    assert alert["kind"] == ("reminder" if on_time else "check")
    assert "Check in" in alert["body"]


@pytest.mark.browser
@pytest.mark.e2e
def test_today_across_layouts(chat_page, folder):
    q = chat_page.locator
    today = date.today()

    def add(title, **fields):
        tasks.sidebar("create", title, fields=fields)

    yesterday = str(today - timedelta(days=1))
    add("Kyoto hotel", due=yesterday, planned=f"{yesterday}T15:00")
    add("Train tickets", due=yesterday, planned=f"{yesterday}T09:00")
    add("Phrases", target=100, progress=38, review_on=str(today), due=str(today))
    add("Study", repeat="daily", due=str(today))
    add("Later", due=str(today + timedelta(days=1)))
    q("#openTasks").click()
    expect(q("#taskKind")).to_be_hidden()
    q("[data-view=today]").click()
    for layout in ["list", "calendar", "board"]:
        q(f"[data-layout={layout}]").first.click()
        expect(q("#taskGroups")).to_contain_text("Kyoto hotel")
        expect(q("#taskGroups")).not_to_contain_text("Later")
        if layout == "list":
            expect(q("#taskGroups > ul > li")).to_contain_text(["Train tickets", "Kyoto hotel"])
    chat_page.get_by_role("button", name="Goals", exact=True).click()
    expect(q("#taskGroups")).not_to_contain_text("Study")
    q("#taskLayouts [data-layout=details]").click()
    expect(q("#taskGroups progress")).to_have_attribute("value", "38")
    q("#taskGroups input[type=number]").first.fill("39")
    chat_page.get_by_role("button", name="Update progress").click()
    expect(q("#taskGroups progress")).to_have_attribute("value", "39")
    chat_page.get_by_role("button", name="Add reminder").click()
    q("#taskPanel input[type=time]").fill("12:00")
    chat_page.get_by_role("button", name="Save reminder").click()
    chat_page.get_by_role("button", name="Reschedule reminder").click()
    chat_page.get_by_role("button", name="Remove reminder").click()
    expect(chat_page.get_by_role("button", name="Add reminder")).to_be_visible()
    q("#taskLayouts [data-layout=list]").click()
    q("#taskSidebar").get_by_text("Routines", exact=True).click()
    q("#taskLayouts [data-layout=details]").click()
    expect(q("#taskGroups")).to_contain_text("Daily")
    chat_page.get_by_role("button", name="Complete occurrence").click()
    expect(q("#taskGroups")).to_have_text("No tasks")
    records = {item["title"]: item for item in tasks.sidebar("read")["items"]}
    assert records["Study"]["due"] == str(today + timedelta(days=1))
    assert records["Phrases"]["progress"] == 39


@pytest.mark.browser
@pytest.mark.e2e
def test_touch_workspace_files(touch_page, folder):
    q = touch_page.locator
    for name in ["Kyoto", "Tokyo"]:
        (folder / f"{name}.gif").write_bytes(
            base64.b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==")
        )
    q("#sidebarToggle").tap()
    q("#openNotes").tap()
    q("[data-files=gallery]").tap()
    q("#allowFiles").tap()
    expect(q("#fileRows strong")).to_have_count(2)
    assert q("#fileRows > div").evaluate_all("rows => rows[0].offsetTop === rows[1].offsetTop")
    q("[data-files=notes]").tap()
    if not q("#newNote").is_visible():
        q("#sidebarToggle").tap()
    q("#newNote").tap()
    q("#noteTitle").fill("Trip")
    q(".note-tail").fill("Kyoto")
    expect(q("#notesTitle")).to_be_hidden()
    expect(q("#libraryBack")).to_have_text("Files")
    q("#libraryBack").tap()
    expect(q("#libraryBack")).to_be_hidden()
    expect(q("#notesTitle")).to_be_visible()
    q("#noteList button").filter(has_text="Trip").first.tap()
    expect(q("#noteReader")).to_contain_text("Kyoto")


@pytest.mark.browser
@pytest.mark.e2e
def test_touch_workspace_tasks(touch_page, folder):
    chat_page = touch_page
    today = date.today()
    uid = tasks.sidebar(
        "create", "Phrases", fields={"target": 100, "progress": 38, "due": str(today)}
    )["created"]
    tasks.sidebar("create", "Study", fields={"repeat": "daily", "due": str(today)})
    q = chat_page.locator
    q("#sidebarToggle").click()
    q("#openTasks").click()
    chat_page.get_by_label("Task type", exact=True).select_option("Goals")
    q("#taskLayouts [data-layout=board]").click()
    q("#taskGroups .task-body").click()
    expect(q("#taskBack")).to_be_visible()
    assert chat_page.evaluate("localStorage.taskLayout") == "board"
    q("#taskGroups").get_by_role("button", name="Edit", exact=True).click()
    expect(q("#taskEditor")).to_be_visible()
    q("#taskCancel").click()
    q("#taskGroups input[type=number]").first.fill("39")
    chat_page.get_by_role("button", name="Update progress").click()
    expect(q("#taskGroups progress")).to_have_attribute("value", "39")
    chat_page.get_by_role("button", name="Add desktop reminder").click()
    q("#taskPanel input[type=time]").fill("12:00")
    chat_page.get_by_role("button", name="Save reminder").click()
    expect(chat_page.get_by_role("button", name="Change desktop reminder")).to_be_visible()
    alert = q("#taskGroups [data-phone-alert]")
    if chat_page.evaluate("document.documentElement.hasAttribute('data-phone-alerts')"):
        assert json.loads(alert.get_attribute("data-phone-alert")) == {
            "kind": "reminder",
            "title": "Phrases",
            "at": f"{today}T12:00",
        }
    else:
        expect(alert).to_have_count(0)
    # The host can refresh the board after Back has already returned focus to the row.
    tasks.sidebar("edit", "Phrases revised", item_id=uid)
    q("#taskBack").click()
    expect(q("#taskGroups .task-body")).to_contain_text("Phrases revised")
    expect(q("#taskGroups")).to_have_attribute("data-layout", "board")
    expect(q("#taskKind")).to_have_value("Goals")
    expect(q("#taskGroups .task-body")).to_be_focused()
    for language, label in [("fr", "Objectifs"), ("en", "Goals")]:
        q("#interfaceLanguage").evaluate(
            """(picker, lang) => {
                picker.value = lang;
                picker.dispatchEvent(new Event("change"));
            }""",
            language,
        )
        expect(q("#taskKind option:checked")).to_have_text(label)
        expect(q("#taskKind")).to_have_value("Goals")
    q("#taskKind").select_option("With reminders")
    expect(q("#taskGroups .task-body")).to_contain_text("Phrases")
    q("#taskLayouts [data-layout=list]").click()
    q("[data-view=today]").click()
    q("#taskKind").select_option("Routines")
    q("#taskLayouts [data-layout=details]").click()
    expect(q("#taskGroups")).to_contain_text("Study")
    chat_page.get_by_role("button", name="Complete occurrence").click()
    expect(q("#taskBack")).to_be_hidden()
    expect(q("#taskGroups")).to_have_attribute("data-layout", "list")
    expect(q("#taskGroups")).to_have_text("No tasks")
    q("[data-view=suggested]").click()
    expect(q("#taskKind")).to_be_hidden()


@pytest.mark.browser
@pytest.mark.e2e
def test_files_recover_when_folder_returns(chat_page, folder):
    q = chat_page.locator
    (folder / "Receipt.txt").write_text("paid")
    offline = folder.rename(folder.with_name("offline"))
    q("#openNotes").click()
    q("[data-files=documents]").click()
    expect(q("#fileStatus")).to_contain_text("Could not open or save that notes folder.")
    expect(q("#allowFiles")).to_be_hidden()
    offline.rename(folder)
    q("#fileStatus button").click()
    expect(q("#fileAccessPath")).to_have_text(str(folder))
    expect(q("#fileRows")).to_be_empty()
    q("#allowFiles").click()
    expect(q("#fileRows")).to_contain_text("Receipt.txt")


@pytest.mark.browser
@pytest.mark.e2e
def test_workspace_files(chat_page, folder):
    page = chat_page
    q = page.locator
    (folder / "Trip.md").write_text("Trip")
    (folder / "Photos").mkdir()
    (folder / "Photos" / "Kyoto.gif").write_bytes(
        base64.b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==")
    )
    (folder / "Voice.m4a").write_bytes(b"audio")
    q("#openNotes").click()
    expect(q("#fileViews")).to_be_visible()
    expect(q("#openNotes")).to_have_text("Files")
    q("[data-files=gallery]").click()
    expect(q("#fileRows")).to_be_empty()
    expect(q("#fileTools")).to_be_hidden()
    expect(q("#fileAccessPath")).to_have_text(str(folder))
    page.route(
        "**/vault",
        lambda route: route.fulfill(status=409, json={"error": "Folder changed"}),
        times=1,
    )
    q("#allowFiles").click()
    expect(q("#fileStatus")).to_have_text("Folder changed")
    expect(q("#fileRows")).to_be_empty()
    q("#allowFiles").click()
    expect(q("#fileRows strong")).to_have_text("Kyoto.gif")
    q("[data-files=notes]").click()
    q("#newNote").click()
    q("#noteTitle").fill("My draft")
    q(".note-tail").fill("Do not lose")
    q("[data-files=gallery]").click()
    expect(q("#fileRows img")).to_have_attribute("src", re.compile("^data:image/gif"))
    q("#fileRows strong").click()
    expect(q("#workspaceContent img")).to_be_visible()
    page.keyboard.press("Escape")
    q("#fileRows button[aria-pressed]").click()
    q("#fileSort").select_option(index=2)
    q("#fileFolder").select_option("Photos")
    q("#fileQuery").fill("absent")
    expect(q("#fileStatus")).to_have_text("No matching files")
    q("#fileFolder").select_option("")
    q("#fileQuery").clear()
    q("[data-files=documents]").click()
    sample = {"name": "Ticket.txt", "mimeType": "text/plain", "buffer": b"Kyoto 2027"}
    q("#fileInput").set_input_files(sample)
    expect(q("#fileRows [data-format=TXT]").filter(has_text="Ticket.txt")).to_have_text(
        "Ticket.txt"
    )
    assert (folder / "Ticket.txt").read_bytes() == sample["buffer"]
    q("#fileInput").set_input_files(sample)
    expect(q("#fileStatus")).to_contain_text("already exists")
    refresh = q("#fileTools").get_by_role("button", name="Refresh")
    expect(refresh.locator("svg")).to_be_visible()
    refresh.click()
    q("#fileRows strong").filter(has_text="Voice").click()
    expect(q("#workspaceContent audio")).to_be_visible()
    q("#workspacePreview").get_by_role("button", name="Close").click()
    q("[data-files=notes]").click()
    expect(q("#noteText")).to_have_value("Do not lose")
    q("#openSearch").click()
    q("#searchQuery").fill("Ticket")
    q("#searchResults").get_by_text("Ticket.txt", exact=True).first.click()
    expect(q("#workspaceContent")).to_contain_text("Kyoto 2027")
    q("#workspacePreview").get_by_role("button", name="Close").click()
    page.set_viewport_size({"width": 390, "height": 844})
    q("[data-files=documents]").click()
    expect(q("#fileRows")).to_contain_text("Ticket.txt")
    expect(q("#fileRows strong")).to_have_count(1)
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    q("#fileRows strong").click()
    expect(q("#workspaceContent")).to_contain_text("Kyoto 2027")
    q("#workspacePreview").get_by_role("button", name="Close").click()
    page.set_viewport_size({"width": 1280, "height": 840})
    q("#sidebarSettings").click()
    q("#vaultNav").click()
    q("#vaultManage").click()
    q("#vaultOptions summary").click()
    q("#limitFiles").click()
    expect(q("#vaultDialog")).to_be_hidden()
    expect(q("#openNotes")).to_have_text("Files")
    expect(q("#fileRows")).to_be_empty()
    assert (folder / "Ticket.txt").exists()
    workspace_files.configure(vault.folder_scope(folder), True)
    page.route("**/device-presence", lambda route: route.abort(), times=1)
    page.reload()
    expect(q("#openNotes")).to_have_text("Files")
    q("#openNotes").click()
    q("[data-files=gallery]").click()
    expect(q("#fileRows")).to_contain_text("Kyoto.gif")


@pytest.mark.browser
@pytest.mark.e2e
def test_search_without_workspace_pages(chat_page, folder):
    tasks.sidebar("create", "Check boarding")
    (folder / "Ticket.md").write_text("Airport lounge")
    for name in ["tasks", "notes"]:
        pages.change("remove", name)
    chat_page.reload()
    q = chat_page.locator
    expect(q("#openNotes")).to_have_count(0)
    for query, result in (("Check boarding", "Check boarding"), ("Ticket", "Airport lounge")):
        q("#openSearch").click()
        q("#searchQuery").fill(query)
        q("#searchResults [role=option]").filter(has_text=query).first.click()
        expect(q(".message-popup")).to_contain_text(result)
        q(".message-popup [value=accept]").click()
    for name in ["tasks", "notes"]:
        pages.change("restore", name)
    chat_page.reload()
    q("#openNotes").click()
    expect(q("#noteList")).to_contain_text("Ticket")


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_search_apps_preserves_a_draft(chat_page, folder, launch_link):
    from reflexio_agent.configuration.permissions import PermissionRules

    PermissionRules(folder.parent).set("apps", "Notes", "block")
    q = chat_page.locator
    chat_page.route("**/access-rules", lambda route: route.fulfill(status=503), times=1)
    q("#openSearch").click()
    q("[data-scope=apps]").click()
    expect(q("#searchStatus")).to_contain_text("Could not load this page.")
    q("#searchQuery").fill("Calc")
    expect(q("#searchResults")).to_contain_text("Calculator", timeout=15_000)
    q("#searchQuery").clear()
    expect(q("#searchResults")).to_contain_text("Calculator")
    expect(q("#searchResults")).not_to_contain_text("Notes")
    q("#searchQuery").fill("Calculator")
    # An offline demo can discover simulated apps but must never launch them.
    q("#searchResults [role=option]").first.click()
    expect(q("#searchStatus")).to_contain_text("Unavailable")
    q("#closeSearch").click()
    expect(q("#chat textarea")).to_have_value("")
    expect(q("#chat article [data-kind=user]")).to_have_count(0)


@pytest.mark.unit
def test_fresh_files_and_scoped_modes(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create", initial=True)
    assert root
    scope = vault.folder_scope(root)
    assert workspace_files.enabled(scope)
    assert vault.note_mode(root) == "suggest"
    for mode in vault.NOTE_MODES:
        vault.set_note_mode(scope, mode)
        assert vault.note_mode(root) == mode
    with pytest.raises(ValueError):
        vault.set_note_mode(scope, "unknown")
    workspace_files.configure(scope, False)
    vault.configure("create", initial=True)
    assert not workspace_files.enabled(scope)
    other = tmp_path.parent / (tmp_path.name + "-files")
    other.mkdir()
    vault.configure("connect", str(other), include_files=True)
    assert workspace_files.enabled(vault.folder_scope(other))
    with pytest.raises(ValueError, match="changed"):
        vault.set_note_mode(scope, "follow")
    with pytest.raises(ValueError, match="changed"):
        vault.set_automation("topics", True, scope=scope)
    assert not vault.automation_enabled("auto_update")
    vault.configure("disconnect")
    assert vault.configure("create", initial=True) is None


@pytest.mark.browser
@pytest.mark.e2e
def test_files_search_without_download(chat_page, folder):
    (folder / "Trail.md").write_text("Hiking")
    vault.set_automation("semantic", False)
    q = chat_page.locator
    q("#openNotes").click()
    q("#noteSearch").click()
    q("#findNotes").fill("mountain")
    expect(q("#installSearch")).to_be_visible()
    chat_page.route(
        "**/vault", lambda route: route.fulfill(status=503, json={"error": "Offline"}), times=1
    )
    q("#installSearch").click()
    expect(q("#notesStatus")).to_have_text("Offline")
    q("#findNotes").fill("Hiking")
    expect(q("#noteList")).to_contain_text("Trail")
    q("#findNotes").clear()
    expect(q("#relatedSearch")).to_be_hidden()


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["first_run"], indirect=True)
def test_launcher_files_and_chat(chat_page, folder):
    page = chat_page
    q = page.locator
    scope = vault.folder_scope(folder)
    workspace_files.configure(scope, True)
    (folder / "Trip").mkdir()
    (folder / "Trip/Itinerary.txt").write_text("Valencia train tickets")
    (folder / "Trip/行程.md").write_text("Tea garden in Kyoto")
    q("#setupProvider").select_option("chatgpt")
    q("#applyConnection").click()
    expect(q("#examplePrompt")).to_be_visible()
    key = page.keyboard.press
    query = q("#searchQuery")
    key("Control+Alt+k")
    expect(query).to_be_focused()
    expect(q("#searchResults")).to_be_hidden()
    query.fill("find me a restaurant")
    expect(q("#searchResults [aria-selected=true]")).to_contain_text("Ask Reflexio")
    key("Escape")
    expect(query).to_have_value("")
    key("Tab")
    expect(q("[data-id='mode:find']")).to_be_visible()
    q("[data-id='mode:in']").click()
    query.fill("Valencia")
    expect(q("#searchResults")).to_contain_text("Itinerary.txt")
    key("Escape")
    key("Backspace")
    query.fill("find Itinrary")
    key("Tab")
    expect(query).to_have_value("Itinrary")
    expect(q("#searchResults")).to_contain_text("Itinerary.txt")
    key("Enter")
    expect(q("#fileFolder")).to_have_value("Trip")
    expect(q("#fileRows [data-path='Trip/Itinerary.txt']")).to_be_focused()

    key("Control+Alt+k")
    query.fill("open 行程")
    key("Tab")
    expect(q("#searchResults")).to_contain_text("行程")
    key("Enter")
    expect(q("#notesPage")).to_contain_text("Tea garden in Kyoto")
    expect(q("#chat article [data-kind=user]")).to_have_count(0)
    key("Control+Alt+k")
    query.fill("What should I bring?")
    key("Enter")
    expect(q("#quickBar")).to_be_visible()
    expect(q("#chat article")).to_contain_text("First reply")
    q("#chat textarea").fill("And for rain?")
    key("Enter")
    expect(q("#chat article [data-kind=user]")).to_have_count(2)
    key("Control+Enter")
    expect(q("#quickBar")).to_be_hidden()
    expect(q("#chat article")).to_contain_text("And for rain?")


@pytest.mark.browser
@pytest.mark.e2e
def test_launcher_long_question_preserves_last_instruction(chat_page, folder):
    q = chat_page.locator
    key = chat_page.keyboard.press
    question = "Summarize " + "this paragraph " * 20 + "without sharing it."
    key("Control+Alt+k")
    q("#searchQuery").fill("chat")
    key("Tab")
    chat_page.keyboard.insert_text(question)
    expect(q("#searchStatus")).to_contain_text("256 characters")
    expect(q("#searchResults [role=option]")).to_have_count(0)
    key("Tab")
    expect(q("#searchQuery")).to_have_value(question)
    key("Enter")
    expect(q("#chat article [data-kind=user]")).to_contain_text(question)
    key("Control+k")
    expect(q("#searchQuery")).to_have_attribute("maxlength", "256")


@pytest.mark.browser
@pytest.mark.e2e
def test_launcher_explicit_modes_and_drafts(chat_page, folder):
    page = chat_page
    q = page.locator
    key = page.keyboard.press
    query = q("#searchQuery")
    draft = q("#chat textarea")
    draft.fill("Keep my draft")
    key("Control+Alt+k")
    query.fill("ask something")
    key("Enter")
    expect(q("#searchVoice")).to_be_visible()
    key("Escape")
    key("Escape")
    expect(draft).to_have_value("Keep my draft")
    draft.clear()
    key("Control+Alt+k")
    query.fill("alias")
    key("Tab")
    query.fill("搜 = web")
    key("Enter")
    expect(q("#searchResults")).to_contain_text("搜 → web")
    key("Escape")
    query.fill("learn")
    key("Tab")
    key("Enter")
    key("Escape")
    page.reload()
    expect(draft).to_be_visible()
    key("Control+Alt+k")
    query.fill("搜 trains")
    key("Tab")
    expect(q("#searchMode")).to_contain_text("搜")
    expect(query).to_have_value("trains")
    expect(q("#searchResults")).to_contain_text("Search the web")
    key("Escape")
    key("Escape")
    query.fill("learn")
    key("Tab")
    expect(q("#searchResults")).to_contain_text("Stop learning")
    key("Enter")
    query.fill("alias")
    key("Tab")
    key("Enter")
    expect(q("#searchResults")).not_to_contain_text("搜 → web")
    prefs = page.evaluate("JSON.parse(localStorage.launcherPreferences)")
    assert prefs == {"aliases": {}, "counts": {}, "learning": False}
    expect(q("#chat article [data-kind=user]")).to_have_count(0)


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["first_run"], indirect=True)
def test_launcher_connected_source_waits_for_submission(chat_page, folder):
    page = chat_page
    q = page.locator
    tool = folder.parent / "tools" / "lookup"
    tool.mkdir(parents=True)
    (tool / "tool.sh").write_text("#!/bin/sh\necho private-description\n")
    q("#setupProvider").select_option("chatgpt")
    q("#applyConnection").click()
    expect(q("#examplePrompt")).to_be_visible()
    with page.expect_response("**/launcher-sources") as loading:
        page.keyboard.press("Control+Alt+k")
    assert {"kind": "tools", "name": "lookup"} in loading.value.json()
    assert "private-description" not in loading.value.text()
    q("#searchQuery").fill("lookup trains")
    expect(q("[data-id='mode:lookup']")).to_contain_text("tools")
    page.keyboard.press("Tab")
    expect(q("#searchMode")).to_contain_text("lookup")
    expect(q("#chat article [data-kind=user]")).to_have_count(0)
    page.keyboard.press("Control+Enter")
    expect(q("#quickBar")).to_be_hidden()
    expect(q("#chat article")).to_contain_text("tools/lookup")
    expect(q("#chat article")).to_contain_text("First reply")


@pytest.mark.browser
@pytest.mark.e2e
def test_launcher_keeps_query_and_only_learns_explicit_actions(chat_page):
    page = chat_page
    q = page.locator
    key = page.keyboard.press
    query = q("#searchQuery")
    key("Control+Alt+k")
    query.fill("voice")
    q("#searchTools").click()
    q("[data-id='mode:settings']").click()
    expect(query).to_have_value("voice")
    expect(q("#searchResults")).to_contain_text("Dictation")
    key("Escape")
    key("Escape")
    query.fill("learn")
    key("Tab")
    key("Enter")
    query.fill("theme")
    q("[data-id='action:theme-light']").click()
    counts = page.evaluate("JSON.parse(localStorage.launcherPreferences).counts")
    assert counts == {"action:theme-light": 1}
    key("Control+Alt+k")
    query.fill("theme")
    expect(q("#searchResults .palette-row").nth(1)).to_have_attribute(
        "data-id", "action:theme-light"
    )
    query.dispatch_event("keydown", {"key": "Enter", "isComposing": True})
    expect(query).to_be_visible()
    key("Control+k")
    expect(query).to_have_value("")
    expect(q("#searchSwitch")).to_be_visible()
    q("#searchSwitch").click()
    query.fill("learn")
    key("Tab")
    key("Enter")
    assert page.evaluate("JSON.parse(localStorage.launcherPreferences).counts") == {}


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("switch_view", [False, True])
def test_launcher_demo_reveal_respects_newer_navigation(chat_page, folder, switch_view):
    page = chat_page
    q = page.locator
    workspace_files.configure(vault.folder_scope(folder), True)
    (folder / "Trip").mkdir()
    (folder / "Trip/Rail.txt").write_text("Valencia")
    (folder / "Music.txt").write_text("Playlist")
    page.keyboard.press("Control+Alt+k")
    q("#searchQuery").fill("in Valencia")
    page.keyboard.press("Tab")
    expect(q("#searchResults")).to_contain_text("Rail.txt")
    page.keyboard.press("Escape")
    page.keyboard.press("Backspace")
    q("#searchQuery").fill("find Rail")
    page.keyboard.press("Tab")
    expect(q("#searchResults")).to_contain_text("Rail.txt")

    pending = []

    def intercept(route):
        if not pending and route.request.post_data_json["op"] == "files":
            pending.append(route)
        else:
            route.continue_()

    page.route("**/notes", intercept)
    page.keyboard.press("Enter")
    expect(q("#fileQuery")).to_be_visible()
    expect(q("#fileStatus")).to_contain_text("Loading")
    if switch_view:
        q("[data-files=gallery]").click()
    q("#fileQuery").fill("Music")
    with page.expect_response(lambda response: response.request == pending[0].request):
        pending[0].continue_()
    if switch_view:
        expect(q("[data-files=gallery]")).to_have_attribute("aria-pressed", "true")
        expect(q("#fileStatus")).to_contain_text("No matching files")
    else:
        expect(q("#fileRows")).to_contain_text("Music.txt")
    expect(q("#fileQuery")).to_have_value("Music")
    expect(q("#fileFolder")).to_have_value("")


@pytest.mark.browser
@pytest.mark.e2e
def test_launcher_reveal_respects_reset(chat_page, folder):
    (folder / "Trip").mkdir()
    (folder / "Trip/Rail.md").write_text("Valencia")
    (folder / "Music.md").write_text("Playlist")
    q = chat_page.locator
    key = chat_page.keyboard.press
    key("Control+Alt+k")
    q("#searchQuery").fill("find Rail")
    key("Tab")
    expect(q("#searchResults")).to_contain_text("Rail")
    pending = []

    def intercept(route):
        if route.request.post_data_json["op"] == "list":
            pending.append(route)
            chat_page.evaluate("window.notesListPending = true")
        else:
            route.continue_()

    chat_page.route("**/notes", intercept)
    key("Enter")
    expect(q("#notesStatus")).to_contain_text("Loading")
    # Loading can render before the network interception callback runs.
    chat_page.wait_for_function("window.notesListPending")
    q("#noteFilter").click()
    q("#noteReset").click()
    pending[0].continue_()
    expect(q("#newNote")).to_be_enabled()
    expect(q("#noteList")).to_contain_text("Music")
    expect(q("#noteFolder")).to_have_value("")


@pytest.mark.browser
@pytest.mark.e2e
def test_search_settings_share_aliases_and_browser_keys_with_launcher(chat_page, folder):
    page = chat_page
    q, key = page.locator, page.keyboard.press
    (folder / "Travel.md").write_text("Cyan lanterns in Kyoto")
    page.add_init_script("Object.defineProperty(navigator, 'platform', {value:'Linux x86_64'})")
    page.reload()
    expect(q("#chat textarea")).to_be_visible()
    key("Control+k")
    query = q("#searchQuery")
    query.fill("aliases")
    q("[data-id='settings:search']").click()
    expect(q("#searchSettingsPage")).to_be_visible()
    expect(q("#searchBindings .shortcut-row:visible")).to_have_count(2)
    expect(q("#searchBindings")).to_contain_text("Open in this tab.")
    q("#searchShortcut").click()
    key("Control+Shift+j")
    q("#launcherShortcut").click()
    key("Control+Shift+j")
    expect(q("#dictationShortcutStatus")).to_have_text("Shortcut already in use.")
    q("#launcherShortcut").click()
    key("Control+Alt+j")
    expect(q("#launcherShortcut")).to_contain_text("J")

    def alias(label):
        return page.get_by_role("button", name=label, exact=True)

    field = q(".alias-editor input")
    alias("Add alias · in").click()
    for invalid in ["open", "two words", "__proto__", "a" * 33]:
        field.fill(invalid)
        field.press("Enter")
        expect(q(".alias-editor [role=alert]")).to_be_visible()
    page.evaluate("""() => {
      const set = Storage.prototype.setItem;
      Storage.prototype.setItem = function(key, value) {
        if (key === "launcherPreferences") {
          Storage.prototype.setItem = set;
          throw Error("Storage full");
        }
        set.call(this, key, value);
      };
    }""")
    field.fill("Text")
    field.press("Enter")
    expect(q(".alias-editor [role=alert]")).to_have_text("Could not save changes.")
    field.press("Enter")
    alias("Edit alias · text").click()
    field.fill("内容")
    field.press("Enter")
    page.reload()
    expect(q("#chat textarea")).to_be_visible()
    key("Control+Shift+j")
    expect(query).to_be_focused()
    key("Escape")
    key("Control+Alt+j")
    query.fill("内容")
    key("Tab")
    expect(q("#searchMode")).to_contain_text("内容")
    query.fill("Cyan lanterns")
    expect(q("#searchResults")).to_contain_text("Travel")
    for _ in range(3):
        key("Escape")
    page.get_by_role("button", name="Open settings", exact=True).click()
    q("#searchSettingsNav").click()
    page.set_viewport_size({"width": 375, "height": 812})
    alias("Edit alias · 内容").click()
    assert q("#searchSettingsPage").evaluate("n => n.scrollWidth === n.clientWidth")
    field.press("Escape")
    expect(field).to_have_count(0)
    alias("Edit alias · 内容").click()
    q(".alias-editor button").last.click()
    expect(alias("Edit alias · 内容")).to_have_count(0)
    assert page.evaluate("JSON.parse(localStorage.launcherPreferences)") == {
        "aliases": {},
        "learning": False,
        "counts": {},
    }
    expect(q("#chat article [data-kind=user]")).to_have_count(0)


@pytest.mark.browser
@pytest.mark.e2e
def test_search_settings_desktop_shared_recorder_and_command_lifecycle(chat_page, folder):
    page = chat_page
    q, key = page.locator, page.keyboard.press
    page.add_init_script("""(() => {
      Object.defineProperty(navigator, "platform", {value:"MacIntel"});
      window.reflexioShortcuts = {
        setLauncher: async key => {window.registered = key; return true;},
        onLauncher: callback => {window.launch = callback;},
        setDictation: async () => true, onDictation() {}
      };
    })()""")
    page.route(
        "**/launcher-sources", lambda r: r.fulfill(json=[{"kind": "tools", "name": "lookup"}])
    )
    page.reload()
    page.get_by_role("button", name="Open settings", exact=True).click()
    q("#searchSettingsNav").click()
    expect(q("#searchBindings")).to_contain_text("Open from any app.")
    q("#launcherShortcut").click()
    key("Meta+Alt+j")
    expect(q("#launcherShortcut")).to_contain_text("J")
    assert page.evaluate("window.registered") == "CommandOrControl+Alt+J"
    q("#shortcutsNav").click()
    expect(q("#shortcutsPage #launcherShortcut")).to_contain_text("J")
    q("#shortcutsPage .shortcut-row").filter(has_text="Ask Reflexio or search").get_by_text(
        "Reset to default"
    ).click()
    expect(q("#launcherShortcut")).to_contain_text("K")
    q("#searchSettingsNav").click()
    expect(q("#searchBindings #launcherShortcut")).to_contain_text("K")
    assert page.evaluate("window.registered") == "CommandOrControl+Alt+K"
    q("#sourceKeywords summary").click()
    page.get_by_role("button", name="Add alias · lookup", exact=True).click()
    q(".alias-editor input").fill("look")
    q(".alias-editor button[type=submit]").click()
    page.evaluate("window.launch()")
    query = q("#searchQuery")
    query.fill("look trains")
    expect(q("[data-id='mode:look']")).to_be_visible()
    key("Tab")
    expect(q("#searchResults")).to_contain_text("tools / lookup")
    key("Escape")
    key("Escape")
    query.fill("alias")
    key("Tab")
    query.fill("w = web")
    page.route("**/launcher-sources", lambda r: r.fulfill(json=[]))
    key("Enter")
    expect(q("#searchResults")).to_contain_text("w → web")
    key("Escape")
    key("Escape")
    expect(page.get_by_role("button", name="Edit alias · w", exact=True)).to_be_visible()
    page.get_by_role("button", name="Edit alias · look", exact=True).click()
    expect(q(".alias-editor button[type=submit]")).to_be_hidden()
    q(".alias-editor button").last.click()
    assert page.evaluate("JSON.parse(localStorage.launcherPreferences).aliases") == {"w": "web"}


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["launcher"], indirect=True)
def test_launcher_local_actions_and_recovery(chat_page, folder):
    from reflexio_agent.configuration.permissions import PermissionRules

    page = chat_page
    q, key = page.locator, page.keyboard.press
    query = q("#searchQuery")
    selected = q("#searchResults [aria-selected=true]")
    opened = folder.parent / "opened"
    q("#chat textarea").fill("keep this")
    key("Control+Alt+k")
    query.fill("Passwoards")
    expect(selected).to_have_attribute("data-id", "app:Passwords")
    key("Enter")
    expect(query).to_be_hidden()
    assert opened.read_text() == "app Passwords"
    expect(q("#chat textarea")).to_have_value("keep this")
    key("Control+Alt+k")
    query.fill("calc")
    expect(selected).to_have_attribute("data-id", "app:Calculator")
    PermissionRules(folder.parent).set("apps", "Calculator", "block")
    key("Enter")
    expect(q("#searchStatus")).to_contain_text("Unavailable")
    assert opened.read_text() == "app Passwords"
    query.fill("find Report")
    key("Tab")
    expect(selected).to_contain_text("Report.txt")
    key("ArrowRight")
    expect(q('[data-id="do:preview"]')).to_be_visible()
    key("Escape")
    expect(selected).to_contain_text("Report.txt")
    key("ArrowRight")
    q('[data-id="do:preview"]').click()
    expect(query).to_be_hidden()
    assert opened.read_text() == "preview result"
    key("Control+Alt+k")
    query.fill("in inside")
    key("Tab")
    expect(selected).to_contain_text("Report.txt")
    selected.locator("button").click()
    expect(q(".palette-back")).to_contain_text("Report.txt")
    expect(q("#searchResults .palette-detail")).to_have_count(0)
    q(".palette-back").click()
    expect(selected).to_contain_text("Report.txt")
    key("ArrowRight")
    q('[data-id="do:reveal"]').click()
    expect(query).to_be_hidden()
    assert opened.read_text() == "reveal result"
    key("Control+Alt+k")
    query.fill("open gone")
    key("Tab")
    expect(selected).to_contain_text("Report.txt")
    key("Enter")
    expect(q("#searchStatus")).to_contain_text("Unavailable")
    query.fill("Report")
    expect(selected).to_contain_text("Report.txt")
    key("Tab")
    expect(q("#searchMode")).to_contain_text("Report.txt")
    query.fill("Check this")
    key("Enter")
    expect(q("#searchVoice")).to_contain_text("Finish this draft")
    key("Escape")
    key("Escape")
    key("Escape")
    expect(q("#chat textarea")).to_have_value("keep this")
    key("Control+k")
    query.fill("aliases")
    q("[data-id='settings:search']").click()
    q("#systemSearch").uncheck()
    key("Control+Alt+k")
    query.fill("open Report")
    key("Tab")
    expect(q("#searchStatus")).to_contain_text("No results")
    expect(q("#chat article [data-kind=user]")).to_have_count(0)


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["launcher"], indirect=True)
def test_launcher_semantic_learning_calculator_and_delegate(chat_page, folder):
    page = chat_page
    q, key = page.locator, page.keyboard.press
    query = q("#searchQuery")
    selected = q("#searchResults [aria-selected=true]")
    (folder / "Travel.md").write_text("Book hotels")
    key("Control+Alt+k")
    query.fill("旅行")
    note = q('[data-id="note:Travel.md"]')
    expect(note).to_be_visible()
    note.locator("button").click()
    q('[data-id="do:delegate"]').click()
    expect(q("#searchMode")).to_contain_text("Travel")
    query.fill("Summarize this note")
    expect(selected).to_contain_text("Assign to Reflexio")
    key("Escape")
    key("Escape")
    assert not tasks.sidebar("read")["items"]
    query.fill("learn")
    key("Tab")
    key("Enter")
    query.fill("ca")
    q('[data-id="app:Calendar"]').click()
    expect(query).to_be_hidden()
    page.reload()
    expect(q("#chat textarea")).to_be_visible()
    key("Control+Alt+k")
    query.fill("ca")
    expect(selected).to_have_attribute("data-id", "app:Calendar")
    saved = page.evaluate("JSON.parse(localStorage.launcherPreferences)")
    assert set(saved["pins"][0]) == {"id", "length", "until"}
    query.fill("learn")
    key("Tab")
    key("Enter")
    assert "pins" not in page.evaluate("JSON.parse(localStorage.launcherPreferences)")
    query.fill("(10 + 2) × 3.5 - 4/2")
    expect(selected).to_contain_text("40")
    for term in ["2/0", "2 +", "2*(3", "(1);fetch()", "-1"]:
        query.fill(term)
        expect(q('[data-id="answer"]')).to_have_count(0)
    query.fill("delegate")
    key("Tab")
    query.fill("Summarize my reading")
    expect(selected).to_contain_text("Assign to Reflexio")
    # Observe submission without starting a real scheduled job in the test profile.
    page.route("**/tasks", lambda route: route.fulfill(json={"created": "synthetic"}))
    with page.expect_request("**/tasks") as submitted:
        key("Enter")
    assert submitted.value.post_data_json["fields"]["owner"] == "reflexio"
    expect(q("#searchStatus")).to_contain_text("Assigned to Reflexio")


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["launcher"], indirect=True)
def test_launcher_keeps_selection_on_late_results_and_explicit_open(chat_page, folder):
    page = chat_page
    q, key = page.locator, page.keyboard.press
    query = q("#searchQuery")
    selected = q("#searchResults [aria-selected=true]")
    page.evaluate("""
    () => {
      const prior = window.fetch;
      window.fetch = async (url, opts) => {
        if (String(url).endsWith("/launcher") && JSON.parse(opts.body).action === "files") {
          await new Promise(resolve => { window.finishFiles = resolve; });
          return Response.json(Array.from({length: 12}, (_,i) =>
            ({title:"calc" + i, path:"/Downloads/calc" + i,token:"result"})));
        }
        return prior(url,opts);
      };
    }
    """)
    key("Control+Alt+k")
    query.fill("calc")
    expect(selected).to_have_attribute("data-id", "app:Calculator")
    key("ArrowDown")
    expect(selected).to_have_attribute("data-id", "ask")
    page.wait_for_function("!!window.finishFiles")
    page.evaluate("window.finishFiles()")
    expect(q('[data-id="system:/Downloads/calc0"]')).to_be_visible()
    expect(selected).to_have_attribute("data-id", "ask")
    query.fill("open Calendar")
    key("Tab")
    expect(selected).to_have_attribute("data-id", "app:Calendar")
    key("ArrowRight")
    expect(selected).to_have_attribute("data-id", "do:open")
    key("Enter")
    expect(query).to_be_hidden()
    assert (folder.parent / "opened").read_text() == "app Calendar"


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["launcher"], indirect=True)
def test_quick_app_destinations_and_artwork(chat_page, folder):
    from reflexio_agent.configuration.permissions import PermissionRules

    page = chat_page
    q, key = page.locator, page.keyboard.press
    query = q("#searchQuery")
    rows = q("#searchResults .palette-row")
    selected = q("#searchResults [aria-selected=true]")
    requests = []
    page.on(
        "request",
        lambda req: requests.append(req.post_data_json) if req.url.endswith("/launcher") else None,
    )
    key("Control+Alt+k")
    query.fill("setting")
    expect(selected).to_have_attribute("data-id", "app:System Settings")
    expect(selected.locator("img")).to_be_visible()
    assert rows.evaluate_all("r=>r.map(e=>e.dataset.id)") == [
        "app:System Settings",
        "action:settings",
        "ask",
    ]
    expect(rows.nth(1)).to_contain_text("Reflexio")
    assert rows.evaluate_all("""rows => {
      const right = rows.map(r => r.querySelector('kbd').getBoundingClientRect().right);
      const first = rows[0];
      const box = selector => first.querySelector(selector).getBoundingClientRect();
      return new Set(right).size === 1 && box('img').height > box('strong').height &&
        box('strong').bottom <= box('small').top;
    }""")
    assert all(req["action"] == "icons" for req in requests)
    query.fill("settings")
    key("Tab")
    expect(q("#searchMode")).to_contain_text("settings")
    query.fill("terminal")
    expect(q("[data-id='settings:terminal']")).to_be_visible()
    key("Escape")
    key("Escape")
    query.fill("apple")
    expect(q("[data-id='app:Numbers'] img")).to_be_visible()
    query.fill("apple music")
    expect(selected).to_have_attribute("data-id", "app:Music")
    expect(selected.locator(".palette-icon")).to_be_visible()
    query.fill("What are system settings?")
    expect(selected).to_have_attribute("data-id", "ask")
    query.fill("/settings")
    expect(selected).to_have_attribute("data-id", "command:/settings")
    query.fill("System Settings")
    expect(selected).to_have_attribute("data-id", "app:System Settings")
    key("Enter")
    expect(query).to_be_hidden()
    assert (folder.parent / "opened").read_text() == "app System Settings"
    # Use a built-in app to update the real profile even on non-Mac runners.
    PermissionRules(folder.parent).set("apps", "Calculator", "block")
    assert (
        page.evaluate("""() => post('/launcher',{action:'icons', target:'',
      titles:['Calculator','/Applications/Numbers.app','unknown']})""")
        == {}
    )
    key("Control+Alt+k")
    query.fill("apple")
    expect(q("[data-id='app:Numbers']")).to_be_visible()
    expect(q("[data-id='app:Calculator']")).to_have_count(0)


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["launcher"], indirect=True)
def test_quick_mac_file_search_retry(chat_page):
    page = chat_page
    q, key = page.locator, page.keyboard.press
    query = q("#searchQuery")
    attempts = []

    def respond(route):
        data = route.request.post_data_json
        if data["action"] != "files":
            return route.continue_()
        attempts.append(data["target"])
        if len(attempts) in {1, 3, 4}:
            return route.fulfill(status=409, json={})
        return route.fulfill(json=[dict(title="Found.txt", path="/Found.txt", token="fake")])

    page.route("**/launcher", respond)
    key("Control+Alt+k")
    query.fill("Found")
    expect(q("[data-id='system:/Found.txt']")).to_be_visible()
    assert attempts == ["Found"] * 2
    query.fill("calc")
    expect(q("[data-id='app:Calculator']")).to_be_visible()
    expect(q("#searchStatus")).to_contain_text("Check Spotlight in System Settings")
    q("#searchStatus button").click()
    expect(query).to_have_value("calc")
    expect(q("[data-id='system:/Found.txt']")).to_be_visible()
    expect(q("#searchStatus")).to_be_empty()
    assert attempts == ["Found"] * 2 + ["calc"] * 3


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["launcher"], indirect=True)
def test_quick_keyword_precedence_and_early_return(chat_page, folder):
    page = chat_page
    q, key = page.locator, page.keyboard.press
    query = q("#searchQuery")
    page.evaluate("""() => {
      const prior = window.fetch;
      window.fetch = async (url, opts) => {
        if (String(url).endsWith("/access-rules") && JSON.parse(opts.body).catalog) {
          await new Promise(resolve => { window.finishApps = resolve; });
        }
        return prior(url, opts);
      };
    }""")
    key("Control+Alt+k")
    query.fill("setting")
    page.wait_for_function("!!window.finishApps")
    key("Enter")
    query.fill("calc")
    page.evaluate("window.finishApps()")
    expect(q("[data-id='app:Calculator']")).to_be_visible()
    assert not (folder.parent / "opened").exists()
    query.fill("alias")
    key("Tab")
    query.fill("music = in")
    key("Enter")
    expect(q("#searchResults")).to_contain_text("music → in")
    key("Escape")
    query.fill("music")
    expect(q("[data-id='app:Music']")).to_be_visible()
    key("Tab")
    expect(q("#searchMode")).to_contain_text("music")
    key("Escape")
    # Reopen in the same event loop turn, before the queued close event.
    # The new window must start its own discovery and retain it while typing.
    page.evaluate("""() => {
      document.querySelector("#chatSearch").close();
      window.finishApps = null;
      document.dispatchEvent(new KeyboardEvent("keydown", {
        key:"k", code:"KeyK", ctrlKey:true, altKey:true, bubbles:true
      }));
    }""")
    expect(query).to_be_visible()
    page.wait_for_function("!!window.finishApps", timeout=5000)
    query.fill("settings")
    key("Enter")
    page.evaluate("window.finishApps()")
    expect(query).to_be_hidden()
    assert (folder.parent / "opened").read_text() == "app System Settings"
