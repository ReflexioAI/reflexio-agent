from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent.core import session_notes
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import notes
from reflexio_agent.tools import tasks, vault


@pytest.mark.integration
def test_notes_vault_switch_hidden_and_revision(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    assert notes.handle({"op": "list"}) == {"items": []}
    with pytest.raises(ValueError):
        notes.handle({"op": "read"})
    root = vault.configure("create")
    assert root
    (root / "bad.md").write_bytes(b"\xff")
    (root / ".hidden.md").write_text("hidden")
    (root / "linked.md").symlink_to(root / ".hidden.md")
    (root / "a.md").write_bytes(b"hello\r\n#tag")
    data = notes.handle({"op": "list"})
    assert [row["path"] for row in data["items"]] == ["a.md"]
    args = {"scope": data["scope"], "path": "a.md"}
    note = notes.handle(dict(args, op="read"))
    edit = dict(args, op="update", revision=note["revision"], content="hello\nworld")
    notes.handle(edit)
    assert (root / "a.md").read_bytes() == b"hello\r\nworld"
    with pytest.raises(ValueError, match="changed"):
        notes.handle(edit)
    with pytest.raises(ValueError, match="valid"):
        notes.handle(dict(args, op="bad", revision=vault.revision((root / "a.md").read_bytes())))
    with pytest.raises(ValueError):
        notes.handle(dict(args, op="read", path="../secret.md"))
    with pytest.raises(ValueError, match="folder changed"):
        notes.handle(dict(args, op="create", scope="old", path="b.md", content="test"))


@pytest.mark.e2e
@pytest.mark.browser
def test_notes_library(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    p = chat_page
    q = p.locator
    q("#openNotes").click()
    expect(q("#notesStatus")).to_contain_text("Choose a folder")
    root = vault.configure("create")
    assert root
    s = Session(str(uuid4()))
    s.add("turn", "user", "Meeting details")
    session_notes.save(s, root, "Meeting", "Agenda")
    q("#openNotes").click()
    q("#newNote").click()
    q("#notePath").fill("Trips/Paris")
    q("#noteText").fill("Café #travel")
    q("#noteApply").click()
    first = q("#noteList button:first-child").filter(has_text="Paris")
    expect(first).to_be_visible()
    q("#noteFilters button").nth(1).click()
    q("#noteFilter").click()
    q("#noteFolder").select_option("Trips")
    q("#noteTag").select_option("travel")
    p.keyboard.press("Escape")
    q("#noteList button[aria-pressed]").click()
    q("#noteFilters button").last.click()
    first.click()
    expect(q("#noteReader h1")).to_have_text("Paris")
    expect(q("#noteText")).to_be_hidden()
    paragraph = q("#noteReader p").first
    expect(paragraph).to_be_editable()
    paragraph.fill("中文 Café #travel")
    expect(q("#noteText")).to_have_value("中文 Café #travel")
    q("#noteMore").click()
    q("#noteEdit").click()
    q("#noteText").fill("中文 #travel")
    expect(q("#noteState")).to_have_text("Saved")
    assert (root / "Trips/Paris.md").read_text() == "中文 #travel"
    q("#noteMore").click()
    q("#noteRead").click()
    expect(q("#noteReader h1")).to_have_text("Paris")
    expect(q("#noteReader p")).to_have_text("中文 #travel")
    q("#noteMore").click()
    q("#noteEdit").click()
    expect(q("#noteText")).to_be_focused()
    q("#noteMore").click()
    q("#noteMove").click()
    q("#notePath").fill("Summer/Lyon.md")
    q("#noteApply").click()
    expect(q("#noteList")).to_contain_text("Lyon")
    assert not (root / "Trips/Paris.md").exists()
    q("#noteSearch").click()
    q("#findNotes").fill("中文")
    expect(q("#noteList")).to_contain_text("Lyon")
    q("#noteList button:first-child").click()
    expect(q("#noteText")).to_have_value("中文 #travel")
    (root / "Summer/Lyon.md").write_text("External edit")
    q("#noteReader p").first.fill("Conflict")
    q("#noteMore").click()
    q("#noteClose").click()
    expect(q("#noteState")).to_contain_text("changed")
    q("#noteMore").click()
    q("#noteDiscard").click()
    q("dialog[open] [value=accept]").click()
    expect(q("#notesStatus")).to_have_text("No notes found")
    assert (root / "Summer/Lyon.md").read_text() == "External edit"
    q("#findNotes").press("Escape")
    expect(q("#findNotes")).to_be_hidden()
    q("#noteFilter").click()
    q("#noteReset").click()
    q("#noteList button[aria-pressed]").click()
    expect(q("#notesStatus")).to_have_text("No notes found")
    q("#noteFilters button").first.click()
    q("#noteList button:first-child").filter(has_text="Lyon").click()
    q("#noteMore").click()
    q("#noteDelete").click()
    q("dialog[open] [value=accept]").click()
    expect(q("#noteList")).not_to_contain_text("Lyon")
    assert not (root / "Summer/Lyon.md").exists()
    p.set_viewport_size({"width": 390, "height": 844})
    page_more = q("#noteList .note-more")
    page_more.click()
    expect(q("#noteActions [data-action=move]")).to_be_hidden()
    p.keyboard.press("Escape")
    q("#noteList button:first-child").filter(has_text="Meeting").click()
    expect(q("#noteText")).to_have_value("\n# Meeting\n\nAgenda\n")
    expect(q("#noteReader p").first).to_be_editable()
    expect(q("#noteMove")).to_be_hidden()
    q("#noteReader p").first.fill("New agenda")
    assert q("#noteEditor").evaluate("e=>e.scrollWidth<=e.clientWidth")
    q("#noteMore").click()
    q("#noteSource").click()
    expect(q("article")).to_contain_text("Meeting details")
    q("#sessionNoteLink").click()
    expect(q("#noteReader")).to_contain_text("New agenda")


@pytest.mark.e2e
@pytest.mark.browser
def test_note_editor_cancels_and_recovers(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    (root / "Example.md").write_text("Stay")
    p = chat_page
    q = p.locator
    q("#openNotes").click()
    q("#newNote").click()
    q("#noteApply").click()
    expect(q("#notePath")).to_be_focused()
    p.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    expect(q("#newNote")).to_be_focused()
    q("#newNote").click()
    q("#notePath").fill("Example")
    q("#noteText").fill("Draft")
    q("#noteApply").click()
    expect(q("#noteState")).not_to_be_empty()
    assert (root / "Example.md").read_text() == "Stay"
    q("#noteMore").click()
    q("#noteClose").click()
    q(".message-popup [value=cancel]").click()
    expect(q("#noteText")).to_have_value("Draft")
    q("#noteMore").click()
    q("#noteClose").click()
    q(".message-popup [value=accept]").click()
    expect(q("#noteEditor")).to_be_hidden()
    q("#noteList button:first-child").click()
    expect(q("#noteText")).to_have_value("Stay")
    q("#noteMore").click()
    q("#noteDelete").click()
    q(".message-popup [value=cancel]").click()
    expect(q("#noteText")).to_be_enabled()
    p.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    q("#sidebarSettings").click()
    expect(q("#notesPage")).to_be_hidden()


@pytest.mark.integration
def test_read_formatted_note(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    folder = root / "Trip"
    folder.mkdir()
    image = folder / "map 1.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    (folder / "linked.png").symlink_to(image)
    (folder / "fake.jpg").write_text("text")
    (folder / "big.png").write_bytes(bytes(4 * 1024 * 1024 + 1))
    body = """# Plans

**Visit** the *park*. [Guide](https://example.com) [local](/settings)

|Day|Plan|
|---|---|
|Mon|Hike|

![Map](./map%201.png) ![[map 1.png]] `![[map 1.png]]`

![remote](https://example.com/photo.jpg) ![missing](linked.png)
![large](big.png) ![invalid](fake.jpg) ![other](file.svg) ![[unfinished

<script>alert(1)</script>
"""
    path = folder / "Plans.md"
    path.write_text(body)
    data = notes.handle({"op": "list"})
    assert "Visit the park." in data["items"][0]["preview"]
    entry = notes.handle({"op": "read", "scope": data["scope"], "path": "Trip/Plans.md"})
    draft = notes.handle(
        {"op": "read", "scope": data["scope"], "path": "Trip/Plans.md", "render": False}
    )
    assert draft == {**entry, "html": ""}
    html = entry["html"]
    assert "<strong>Visit</strong>" in html and "<em>park</em>" in html
    assert "<table>" in html and "<script>" not in html
    assert 'href="https://example.com"' in html and "/settings" not in html
    assert html.count("<img ") == html.count("data:image/png;base64,") == 2
    assert "photo.jpg" not in html and "<code>![[map 1.png]]</code>" in html
    assert entry["content"] == path.read_text() == body


@pytest.mark.e2e
@pytest.mark.browser
def test_note_row_actions(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    note = root / "Plans.md"
    note.write_text("# Saturday")
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    more = page.get_by_role("button", name="More options for Plans")
    menu = q("#noteActions")
    expect(more).to_have_css("opacity", "0")
    q("#noteList strong").hover()
    expect(more).to_have_css("opacity", "1")
    more.press("Enter")
    expect(menu.get_by_text("Read")).to_be_focused()
    page.keyboard.press("Enter")
    expect(q("#noteReader h1")).to_have_text("Saturday")
    page.keyboard.press("Escape")
    more.click()
    menu.get_by_text("Rename or move").click()
    expect(q("#notePath")).to_be_focused()
    q("#notePath").fill("Trip/Packing")
    q("#noteApply").click()
    more = page.get_by_role("button", name="More options for Packing")
    moved = root / "Trip/Packing.md"
    more.click()
    menu.get_by_text("Delete").click()
    expect(q(".message-popup")).to_contain_text("Trip/Packing.md")
    q(".message-popup [value=cancel]").click()
    assert moved.read_text() == "# Saturday"
    more.click()
    menu.get_by_text("Delete").click()
    moved.write_text("Other editor")
    q(".message-popup [value=accept]").click()
    expect(q("#notesStatus")).to_contain_text("changed")
    assert moved.read_text() == "Other editor"
    q("#openNotes").click()
    more.click()
    menu.get_by_text("Delete").click()
    q(".message-popup [value=accept]").click()
    expect(q("#notesStatus")).to_have_text("No notes found")
    assert not moved.exists()
    assert next((root / ".trash").glob("*/Packing.md")).read_text() == "Other editor"


@pytest.mark.e2e
@pytest.mark.browser
def test_live_markdown(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    path = root / "Draft.md"
    (root / "Plan.md").write_text("# Linked")
    original = (
        "# Draft 🌙\n\nSee [[Plan|the plan]] and **review** this.\n\n"
        "- [x] Finished\n- [ ] Pending\n\n```txt\n[[Plain]]\n```\n"
    )
    path.write_text(original)
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    item = q("#noteList strong").filter(has_text="Draft")
    item.click()
    expect(q("#noteReader h1")).to_have_text("Draft 🌙")
    expect(q("#noteReader a")).to_have_text("the plan")
    expect(q("#noteReader code")).to_have_text("[[Plain]]")
    expect(q("#noteNaming")).to_be_hidden()
    expect(q("#noteText")).to_be_hidden()
    expect(q("#noteReader .note-check").first).to_be_checked()
    page.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    assert path.read_text() == original
    item.click()
    q("#noteReader h1").fill("My draft")
    q("#noteReader strong span").fill("edit")
    q("#noteReader .note-check").first.uncheck()
    q("#noteReader .note-check").last.check()
    q("#noteReader .tight").last.fill("Ready")
    q("#noteReader a").click()
    expect(q("#noteReader h1")).to_have_text("Linked")
    assert path.read_text() == original.replace("Draft 🌙", "My draft").replace(
        "review", "edit"
    ).replace("[x] Finished", "[ ] Finished").replace("[ ] Pending", "[x] Ready")
    page.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()


@pytest.mark.e2e
@pytest.mark.browser
def test_notes_workspace(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    (root / "Trip.md").write_text("# Trip\n\nBy train")
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    expect(q("#noteSidebar #noteList")).to_contain_text("Trip", timeout=2500)
    q("#noteList strong").click()
    expect(q("#notesPage #noteReader h1")).to_have_text("Trip")
    expect(q("#noteEditor:modal")).to_have_count(0)
    q("#noteReader p").fill("By rail")
    q("#openTasks").click()
    expect(q("#noteEditor")).to_be_hidden()
    q("#openNotes").click()
    expect(q("#noteReader p")).to_have_text("By rail")
    expect(q("#noteState")).to_have_text("Saved")
    assert (root / "Trip.md").read_text() == "# Trip\n\nBy rail"
    q("#newNote").click()
    q("#notePath").fill("Draft")
    q("#noteText").fill("Keep this")
    q("#openTasks").click()
    q("#openNotes").click()
    expect(q("#noteText")).to_have_value("Keep this")
    q("#noteList strong").click()
    q(".message-popup [value=cancel]").click()
    expect(q("#noteText")).to_have_value("Keep this")
    q("#noteApply").click()
    expect(q("#noteList")).to_contain_text("Draft")
    assert (root / "Draft.md").read_text() == "Keep this"
    q("#noteList strong").filter(has_text="Draft").click()
    expect(q("#noteReader")).to_contain_text("Keep this")
    # Revocation must also clear the mounted (previously modal) note and sidebar.
    page.evaluate("workspace = false; notesView.access()")
    expect(q("#openNotes")).to_be_hidden()
    expect(q("#chat")).to_be_visible()
    expect(q("#noteReader")).to_be_empty()
    expect(q("#noteList")).to_be_empty()
    expect(q("#noteText")).to_have_value("")


@pytest.mark.browser
@pytest.mark.e2e
def test_sidebar_disambiguates_matching_note_titles(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    for folder in ("Train", "Hotels"):
        (root / folder).mkdir()
        (root / folder / "Info.md").write_text("# Info\n\nDetails")
    chat_page.locator("#openNotes").click()
    for folder in ("Train", "Hotels"):
        expect(chat_page.locator("#noteList").get_by_text(folder + "/Info.md")).to_be_visible()


@pytest.mark.browser
@pytest.mark.e2e
def test_notes_quick_search_and_drawer_escape(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    for name in ("Coffee", "Itinerary"):
        (root / f"{name}.md").write_text(f"# {name}")
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    expect(q("#noteReader h1")).to_have_text("Coffee")
    q("#noteSearch").click()
    q("#findNotes").fill("Coffee")
    q("#noteList strong").first.click()
    expect(q("#noteList strong")).to_have_count(1)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(q("#sidebar")).to_be_hidden()
    q("#sidebarToggle").click()
    page.keyboard.press("Escape")
    expect(q("#sidebar")).to_be_hidden()
    expect(q("#noteReader h1")).to_be_visible()


@pytest.mark.browser
@pytest.mark.e2e
def test_note_draft_survives_vault_switch(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    q = chat_page.locator
    q("#openNotes").click()
    q("#newNote").click()
    q("#notePath").fill("Plan")
    q("#noteText").fill("Private draft")
    q("#sidebarSettings").click()
    vault.configure("disconnect")
    q("#back").click()
    expect(q("#noteState")).to_contain_text("Notes folder changed")
    expect(q("#noteText")).to_have_value("Private draft")
    expect(q("#noteApply")).to_be_disabled()
    q("#openSessions").click()
    vault.configure("create")
    q("#openNotes").click()
    expect(q("#noteApply")).to_be_enabled()
    expect(q("#notePath")).to_have_value("Plan")
    assert not (root / "Plan.md").exists()
    q("#noteApply").click()
    expect(q("#noteList")).to_contain_text("Plan")
    assert (root / "Plan.md").read_text() == "Private draft"


@pytest.mark.e2e
@pytest.mark.browser
def test_note_table_and_related_link(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    title = "Reflexio Tasks — Adaptive planning roadmap"
    (root / f"{title}.md").write_text("# Linked\n\nDevice authorization verification")
    (root / "C# Guide.md").write_text("# Device authorization verification")
    source = root / "Verification.md"
    original = (
        "# Verification\n\nCase | Evidence | Result\n---|---|---\nDevice authorization | "
        + "Device authorization verification using a disposable profile. " * 8
        + "| Donaudampfschifffahrtskapitän\nLong | "
        + "x" * 480
        + " com.**company.platform**.configuration.SettingsManager | Passed\n"
    )
    source.write_text(original)
    p = chat_page
    q = p.locator
    q("#openNotes").click()
    item = q("#noteList strong").filter(has_text="Verification")
    item.click()
    cell = q("#noteReader th").first
    grip = cell.get_by_role("separator")
    expect(grip).to_be_visible()
    width = cell.bounding_box()["width"]
    assert width >= 120
    assert q("#noteReader table").bounding_box()["width"] < 1600
    expect(q("#noteReader td strong .note-long-token")).to_have_text("company.platform")
    grip.hover()
    p.mouse.down()
    p.mouse.move(grip.bounding_box()["x"] + 50, grip.bounding_box()["y"] + 10)
    p.mouse.up()
    assert cell.bounding_box()["width"] > width + 30
    grip.press("ArrowLeft")
    assert width < cell.bounding_box()["width"] < width + 30
    grip.press("Enter")
    assert cell.bounding_box()["width"] == width
    last = q(".note-resize").last
    # Start partway across a table that still overflows after reversing.
    for _ in range(10):
        last.press("ArrowRight")
    frame = q(".note-table")
    frame.evaluate("el => el.scrollLeft = 20")
    middle = q(".note-resize").nth(1)
    middle.hover()
    box = middle.bounding_box()
    start = frame.evaluate("el => el.scrollLeft")
    p.mouse.down()
    p.mouse.move(box["x"] + 350, box["y"] + 10)
    assert frame.evaluate("el => el.scrollLeft") > start
    assert (
        q("#noteReader tbody tr")
        .first.locator("td")
        .last.evaluate("""cell => {
        const range = document.createRange();
        range.selectNodeContents(cell);
        return range.getClientRects().length === 1 && cell.scrollWidth <= cell.clientWidth;
    }""")
    )
    p.mouse.move(box["x"] + 9, box["y"] + 10)
    p.mouse.up()
    assert frame.evaluate("el => el.scrollLeft") == start
    assert abs(middle.bounding_box()["x"] - box["x"]) <= 1
    last.press("Enter")
    for _ in range(6):
        last.press("ArrowRight")
    assert last.evaluate("""el => el.getBoundingClientRect().right <=
        el.closest('.note-table').getBoundingClientRect().right + 1""")
    last.press("Enter")
    assert source.read_text() == original
    links = q("#noteConnections")
    expect(links.get_by_role("button", name="C# Guide", exact=True)).to_be_visible()
    expect(links.get_by_role("button", name="Add link · C# Guide")).to_have_count(0)
    links.get_by_role("button", name=title, exact=True).click()
    expect(q("#noteReader h1")).to_have_text("Linked")
    item.click()
    links.get_by_role("button", name=f"Add link · {title}").click()
    expect(q("#noteText")).to_have_value(original + f"\n\n[[{title}]]")
    q("#noteMore").click()
    q("#noteRead").click()
    q("#noteReader a").filter(has_text=title).click()
    expect(q("#noteReader h1")).to_have_text("Linked")


@pytest.mark.e2e
@pytest.mark.browser
def test_direct_workspace_drafts(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    q = page.locator
    page.add_init_script(
        "Object.defineProperty(navigator, 'platform', {value: 'Linux'});"
        "window.reflexioShortcuts = {setDictation: async () => true, onDictation() {}}"
    )
    page.reload()
    draft = q("#chat textarea")
    draft.fill("Keep this")
    with page.expect_file_chooser() as picker:
        q(".attach-tool").click()
    picker.value.set_files({"name": "sample.txt", "mimeType": "text/plain", "buffer": b"hello"})
    expect(q("#attachment")).to_be_visible()
    q("#removeAttachment").click()

    def choose(name):
        page.keyboard.press("Control+k")
        q("#searchQuery").fill(name)
        page.get_by_role("option").filter(has_text=name).first.click()

    q("#dictate").click()
    expect(q("#finishRecording")).to_be_enabled()
    for key in ("Control+Shift+a", "Control+Shift+n"):
        page.keyboard.press(key)
        expect(q("#discardRecording")).to_be_visible()
        expect(q("#captureNotice")).to_be_visible()
    q("#discardRecording").click()
    expect(q("#captureNotice")).to_be_hidden()

    tasks.execute({"op": "create", "title": "Existing"})
    choose("Add task")
    expect(q("#taskName")).to_be_focused()
    page.keyboard.press("Escape")
    q("#openSessions").click()
    choose("New note")
    expect(q("#notesStatus")).to_contain_text("Choose a folder")
    expect(q("#noteEditor")).to_be_hidden()
    vault.configure("create")
    q("#openSessions").click()
    page.keyboard.press("Control+Shift+n")
    expect(q("#notePath")).to_be_focused()
    q("#notePath").fill("Unfinished")
    q("#noteText").fill("Keep the note too")
    q("[data-files=gallery]").click()
    expect(q("#noteEditor")).to_be_hidden()
    q("#openSessions").click()
    choose("New note")
    expect(q("#notePath")).to_be_focused()
    expect(q("#noteText")).to_have_value("Keep the note too")
    expect(q("#notePath")).to_have_value("Unfinished")
    page.keyboard.press("Control+Shift+a")
    expect(q("#taskName")).to_be_focused()
    page.keyboard.press("Escape")
    q("#openSessions").click()
    expect(draft).to_have_value("Keep this")
    q("#openTasks").click()
    q(".task-body").filter(has_text="Existing").click()
    q("#taskName").fill("Uncommitted edit")
    q("#openSessions").click()
    page.keyboard.press("Control+Shift+a")
    expect(page.get_by_text("Finish your draft first.", exact=False)).to_be_visible()
    expect(q("#chat")).to_be_visible()
    expect(q("#taskName")).to_have_value("Uncommitted edit")


@pytest.mark.e2e
@pytest.mark.browser
def test_creation_respects_later_navigation(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    vault.configure("create")
    p = chat_page
    q = p.locator
    for endpoint, label in (("tasks", "Add task"), ("notes", "New note")):
        pending = []
        q("#openSearch").click()
        q("#searchQuery").fill(label)
        q("[data-scope=actions]").click()
        p.route("**/" + endpoint, pending.append, times=1)
        with p.expect_request("**/" + endpoint):
            p.get_by_role("option").filter(has_text=label).first.click()
        if endpoint == "tasks":
            p.keyboard.press("Escape")
            q("#openTasks").click()
        else:
            q("[data-files=gallery]").click()
        pending[0].continue_()
        if endpoint == "tasks":
            expect(q("#taskStatus")).not_to_contain_text("Loading")
            expect(q("#taskEditor")).to_be_hidden()
            q("#openSessions").click()
        else:
            expect(q("#newNote")).to_be_enabled()
            expect(q("[data-files=gallery]")).to_have_attribute("aria-pressed", "true")
            expect(q("#noteEditor")).to_be_hidden()


@pytest.mark.browser
@pytest.mark.e2e
def test_add_task_joins_active_refresh(chat_page):
    p = chat_page
    q = p.locator
    pending = []
    p.route("**/tasks", pending.append, times=1)
    with p.expect_request("**/tasks"):
        q("#openTasks").click()
    q("#openSessions").click()
    q("#openSearch").click()
    q("[data-scope=actions]").click()
    p.get_by_role("option").filter(has_text="Add task").first.click()
    expect(q("#tasks")).to_be_visible()
    pending[0].continue_()
    expect(q("#taskName")).to_be_focused()
    expect(q("#taskName")).to_have_value("")


@pytest.mark.browser
@pytest.mark.e2e
def test_pending_creation_does_not_cover_search(chat_page):
    p = chat_page
    q = p.locator
    q("#openSearch").click()
    q("[data-scope=actions]").click()
    pending = []
    p.route("**/tasks", pending.append, times=1)
    with p.expect_request("**/tasks"):
        p.get_by_role("option").filter(has_text="Add task").first.click()
    q("#openSearch").click()
    q("#searchQuery").fill("something else")
    pending[0].continue_()
    expect(q("#taskStatus")).not_to_contain_text("Loading")
    expect(q("#searchQuery")).to_be_focused()
    expect(q("#taskEditor")).to_be_hidden()
