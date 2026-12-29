from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent.core import session_notes
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import notes, workspace_files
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
    (root / "Trips").mkdir()
    seed = root / "Trips/Route.md"
    seed.write_text("Route")
    q("#openNotes").click()
    q("#noteFilter").click()
    q("#noteFolder").select_option("Trips")
    p.keyboard.press("Escape")
    seed.unlink()
    q("#newNote").click()
    q("#noteTitle").fill("Paris")
    q(".note-tail").fill("Café #travel")
    expect(q("#noteState")).to_have_text("Saved")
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
    expect(q("#noteText")).to_have_value("# Paris\n\n中文 Café #travel")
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
    expect(q("#noteEditor")).to_be_hidden()
    expect(q("#notesStatus")).to_have_text("No notes found")
    assert (root / "Summer/Lyon.md").read_text() == "External edit"
    q("#findNotes").click()
    expect(q("#findNotes")).to_be_focused()
    p.keyboard.press("Escape")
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
    expect(q("#noteSave")).to_have_count(0)
    expect(q(".note-tail")).to_be_focused()
    p.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    expect(q("#newNote")).to_be_focused()
    q("#newNote").click()
    q(".note-tail").fill("   ")
    p.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    assert list(root.glob("*.md")) == [root / "Example.md"]
    q("#newNote").click()

    def fail_create(route):
        if route.request.post_data_json["op"] == "create":
            route.fulfill(status=409, json={"error": "Check connection"})
        else:
            route.continue_()

    p.route("**/notes", fail_create)
    q("#noteTitle").fill("Example")
    q(".note-tail").fill("Draft")
    expect(q("#noteState")).to_contain_text("Check connection")
    q("#noteList strong").click()
    expect(q("#noteState button")).to_be_enabled()
    expect(q("#noteText")).to_have_value("Draft")
    p.unroute("**/notes", fail_create)
    q(".note-tail").focus()
    expect(q("#noteTools")).to_be_visible()
    q("#noteState button").click()
    expect(q("#noteState")).to_have_text("Saved")
    expect(q(".note-tail")).to_be_focused()
    assert (root / "Example.md").read_text() == "Stay"
    assert (root / "Example (2).md").read_text() == "# Example\n\nDraft"
    q('[data-path="Example.md"]').click()
    expect(q("#noteText")).to_have_value("Stay")
    q("#noteMore").click()
    q("#noteDelete").click()
    q(".message-popup [value=cancel]").click()
    expect(q("#noteText")).to_be_enabled()
    p.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    q("#sidebarSettings").click()
    expect(q("#notesPage")).to_be_hidden()


@pytest.mark.browser
@pytest.mark.e2e
def test_note_autosaves_in_place_during_slow_create(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    q("#newNote").click()
    pending = []

    def hold_create(route):
        if route.request.post_data_json["op"] == "create":
            pending.append(route)
        else:
            route.continue_()

    page.route("**/notes", hold_create)
    with page.expect_request(
        lambda r: r.url.endswith("/notes") and r.post_data_json["op"] == "create"
    ):
        q("#noteTitle").fill("Weekend")
    q("#noteTitle").fill("Weekend plans")
    q(".note-tail").fill("By train")
    pending[0].continue_()
    expect(q("#noteState")).to_have_text("Saved")
    expect(q(".note-tail")).to_be_focused()
    expect(q("#noteTitle")).to_have_value("Weekend plans")
    assert len(pending) == 1
    note = root / "Weekend.md"
    assert note.read_text() == "# Weekend plans\n\nBy train"
    q("#noteTitle").fill("Final plans")
    q(".note-tail").fill("By bike")
    expect(q("#noteState")).to_have_text("Saved")
    assert note.read_text() == "# Final plans\n\nBy bike"
    expect(q("#noteList strong")).to_have_text("Final plans")
    page.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    q("#noteList strong").click()
    expect(q("#noteReader h1")).to_have_text("Final plans")
    q("#noteReader p").fill("On foot")
    expect(q("#noteState")).to_have_text("Saved")
    assert note.read_text() == "# Final plans\n\nOn foot"
    assert list(root.glob("*.md")) == [note]


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("outcome", ["revise", "clear", "never sent"])
def test_note_retry_after_lost_create_response(chat_page, tmp_path, monkeypatch, outcome):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    q("#newNote").click()

    def lose_response(route):
        if route.request.post_data_json["op"] == "create":
            if outcome != "never sent":
                assert route.fetch().ok
            route.abort()
        else:
            route.continue_()

    page.route("**/notes", lose_response)
    q(".note-tail").fill("First")
    expect(q("#noteState button")).to_be_visible()
    if outcome != "never sent":
        assert (root / "First.md").read_text() == "First"
    page.unroute("**/notes", lose_response)
    if outcome == "revise":
        q("#noteTitle").fill("Revised")
    else:
        q(".note-tail").fill("")
    page.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    if outcome == "never sent":
        assert not list(root.glob("*.md"))
    else:
        (note,) = root.glob("*.md")
        assert note.read_text() == ("# Revised\n\nFirst" if outcome == "revise" else "")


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
    more = page.get_by_role("button", name="More options for Saturday")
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
    expect(q('#noteList [data-path="Trip/Packing.md"] strong')).to_have_text("Saturday")
    moved = root / "Trip/Packing.md"
    assert not note.exists()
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
    # Without a heading, the row falls back to the new filename.
    expect(q("#notesStatus")).to_have_text("")
    more = page.get_by_role("button", name="More options for Packing")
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
    q("#noteTitle").fill("Draft")
    q(".note-tail").fill("Keep this")
    q("#openTasks").click()
    q("#openNotes").click()
    expect(q("#noteText")).to_have_value("Keep this")
    q('[data-path="Trip.md"]').click()
    expect(q("#noteReader p")).to_have_text("By rail")
    expect(q("#noteList")).to_contain_text("Draft")
    assert (root / "Draft.md").read_text() == "# Draft\n\nKeep this"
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

    # Keep an unsaved edit while the folder changes, even on slow devices.
    def offline(route):
        if route.request.post_data_json["op"] == "create":
            route.abort()
        else:
            route.continue_()

    chat_page.route("**/notes", offline)
    q("#noteTitle").fill("Plan")
    q(".note-tail").fill("Private draft")
    q("#sidebarSettings").click()
    vault.configure("disconnect")
    q("#back").click()
    expect(q("#noteState")).to_contain_text("Notes folder changed")
    expect(q("#noteText")).to_have_value("Private draft")
    expect(q("#noteSave")).to_have_count(0)
    q("#openSessions").click()
    vault.configure("create")
    q("#openNotes").click()
    chat_page.unroute("**/notes", offline)
    expect(q("#noteState button")).to_be_enabled()
    expect(q("#noteTitle")).to_have_value("Plan")
    assert not (root / "Plan.md").exists()
    q("#noteState button").click()
    expect(q("#noteList")).to_contain_text("Plan")
    assert (root / "Plan.md").read_text() == "# Plan\n\nPrivate draft"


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
    item = q('#noteList [data-path="Verification.md"]')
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
    root = vault.configure("create")
    assert root
    q("#openSessions").click()
    page.keyboard.press("Control+Shift+n")
    expect(q(".note-tail")).to_be_focused()
    q("#noteTitle").fill("Unfinished")
    q(".note-tail").fill("Keep the note too")
    q("[data-files=gallery]").click()
    expect(q("#noteEditor")).to_be_hidden()
    q("#openSessions").click()
    choose("New note")
    expect(q(".note-tail")).to_be_focused()
    expect(q("#noteText")).to_have_value("")
    expect(q("#noteTitle")).to_have_value("")
    expect(q("#noteList")).to_contain_text("Unfinished")
    assert (root / "Unfinished.md").read_text() == "# Unfinished\n\nKeep the note too"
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


@pytest.mark.integration
def test_draft_names_are_safe_and_exclusive(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    opts = {
        "op": "create",
        "scope": vault.folder_scope(root),
        "folder": "Work",
        "content": "**Ideas**\n\nMore",
    }

    def create(title):
        return notes.handle(dict(opts, title=title))["created"]

    assert create("") == "Work/Ideas.md"
    assert create("../Ideas.md") == "Work/Ideas (2).md"
    assert (root / "Work/Ideas.md").read_text() == opts["content"]
    assert (root / "Work/Ideas (2).md").read_text() == "# ../Ideas.md\n\n" + opts["content"]
    assert create(" 生活 / Ideas: \n2027") == "Work/生活 Ideas 2027.md"
    assert create("...") == "Work/Note.md"
    path = create("💜" * 140)
    assert len(path.encode()) < 210 and (root / path).is_file()
    with pytest.raises(ValueError):
        notes.handle(dict(opts, title=" ", content="\n"))
    with pytest.raises(ValueError):
        notes.handle(dict(opts, title="Escape", folder="../outside"))
    with pytest.raises(ValueError, match="256 KB"):
        notes.handle(dict(opts, op="render", path="x.md", content="a" * 256001))


def paste_note(page, plain="", html=""):
    page.evaluate(
        """([plain,html]) => {
        const data = new DataTransfer();
        data.setData('text/plain',plain);
        if (html) data.setData('text/html',html);
        document.activeElement.dispatchEvent(new ClipboardEvent('paste',{
            clipboardData:data,bubbles:true,cancelable:true}));
    }""",
        [plain, html],
    )


@pytest.mark.browser
@pytest.mark.e2e
def test_note_rich_paste_and_source(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = vault.configure("create")
    assert folder
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    q("#newNote").click()
    expect(q("#notePath")).to_be_hidden()
    expect(q("#noteText")).to_be_hidden()
    expect(q("#noteTools > [data-tool=photo]")).to_be_hidden()
    q("#noteTitle").focus()
    paste_note(
        page,
        html="""
      <h1>Road map</h1><p>Read <b>today</b> and <em>tomorrow</em> <a href="https://example.org">online</a>.</p>
      <h2>Next</h2><ul><li><input type="checkbox" checked>First</li>
       <li>Second<ul><li>Detail</li></ul></li></ul>
      <blockquote>Review <code>v1</code></blockquote><ol><li>Go</li></ol>
      <table><tr><th>Col</th></tr><tr><td>Cell</td></tr></table>
      <script>window.pwned=1</script><img src="https://example.org/pixel" onerror="window.pwned=1">
      <a href="javascript:void(0)">Label</a><pre>print()\n\n\nprint('```')</pre>
    """,
    )
    expect(q("#noteTitle")).to_have_value("Road map")
    expect(q("#noteReader h2")).to_have_text("Next")
    expect(q("#noteReader img, #noteReader script")).to_have_count(0)
    expect(q("#noteReader a")).to_have_attribute("href", "https://example.org")
    expect(q("#noteReader li ul li")).to_have_text("Detail")
    expect(q("#noteReader .note-check")).to_be_checked()
    expect(q("#noteReader td")).to_have_text("Cell")
    q("#noteReader .note-check").uncheck()
    q("#noteReader strong span").fill("tonight")
    q("#noteMore").click()
    q("#noteEdit").click()
    expect(q("#noteText")).to_be_focused()
    q("#noteMore").click()
    q("#noteRead").click()
    expect(q("#noteReader strong")).to_have_text("tonight")
    expect(q("#noteState")).to_have_text("Saved")
    expect(q("#noteList")).to_contain_text("Road map")
    saved = (folder / "Road map.md").read_text()
    assert saved.startswith("# Road map\n\nRead **tonight** and *tomorrow*")
    assert "````\nprint()\n\n\nprint('```')\n````" in saved
    assert "- [ ] First" in saved and "javascript:" not in saved and "pixel" not in saved
    q("#newNote").click()
    paste_note(page, "# Road map\n\n## Launch\n\n**Plan**")
    expect(q("#noteReader strong")).to_have_text("Plan")
    expect(q("#noteState")).to_have_text("Saved")
    expect(q("#noteList")).to_contain_text("Road map (2)")
    assert (folder / "Road map (2).md").read_text() == "# Road map\n\n## Launch\n\n**Plan**"
    assert (folder / "Road map.md").read_text() == saved


@pytest.mark.browser
@pytest.mark.e2e
def test_note_toolbar_and_attachments(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = vault.configure("create")
    assert folder
    scope = vault.folder_scope(folder)
    workspace_files.configure(scope, True)
    page = chat_page
    page.set_default_timeout(4000)
    q = page.locator
    q("#openNotes").click()
    q("#newNote").click()
    q("#noteTitle").fill("Plan")
    q("#noteTitle").press("Enter")
    expect(q("#noteTools")).to_be_visible()

    def tap(command):
        q(f"[data-tool={command}]").click()

    def select(control, start, end):
        q(control).evaluate(
            """(el,[i,j])=>{el.focus();
            getSelection().setBaseAndExtent(el.firstChild,i,el.firstChild,j)}""",
            [start, end],
        )

    q(".note-tail").fill("Look here")
    select(".note-tail", 5, 9)
    tap("bold")
    expect(q("#noteReader strong")).to_have_text("here")
    tap("italic")
    expect(q("#noteReader em strong")).to_have_text("here")
    tap("italic")
    expect(q("#noteReader em")).to_have_count(0)
    tap("link")
    q("#noteLink input[type=url]").fill("https://example.org")
    q("#noteLink .primary").click()
    expect(q("#noteReader a")).to_have_text("here")
    q(".note-tail").fill("Call")
    tap("check")
    expect(q("#noteReader .note-check")).to_be_visible()
    q(".note-tail").focus()
    tap("more")
    menu = q("#noteInsert")
    expect(menu.locator(".note-media button")).to_have_text(["Take photo", "Gallery", "Add file"])
    icons = menu.locator("button").evaluate_all(
        """buttons => buttons.map(button => getComputedStyle(button, '::before').maskImage)"""
    )
    assert len(set(icons)) == 9 and "none" not in icons
    with page.expect_file_chooser() as request:
        tap("file")
    request.value.set_files(
        {"name": "List.txt", "mimeType": "text/plain", "buffer": b"Fresh fruit"}
    )
    expect(q("#noteReader [data-file]")).to_have_text("List.txt")
    q(".note-tail").focus()
    expect(q("#noteTools > [data-tool=photo]")).to_be_visible()
    tap("more")
    with page.expect_file_chooser() as request:
        menu.get_by_role("button", name="Gallery").click()
    assert request.value.element.get_attribute("id") == "notePhoto"
    request.value.set_files(
        {"name": "photo.png", "mimeType": "image/png", "buffer": b"\x89PNG\r\n\x1a\nphoto"}
    )
    expect(q("#noteReader img")).to_have_attribute("alt", "photo.png")
    tap("dismiss")
    expect(q("#noteTools")).to_be_hidden()
    expect(q("#noteState")).to_have_text("Saved")
    expect(q("#noteList")).to_contain_text("Plan")
    saved = (folder / "Plan.md").read_text()
    assert "- [ ] Call" in saved and "![photo.png]" in saved
    q("#noteList strong").click()
    q("#noteReader [data-file]").click()
    expect(q("#workspaceContent")).to_contain_text("Fresh fruit")
    page.keyboard.press("Escape")
    workspace_files.configure(scope, False)
    q("#noteReader [data-file]").click()
    expect(q("#noteState")).to_contain_text("File access changed")


@pytest.mark.e2e
@pytest.mark.browser
def test_note_toolbar_multiline_and_rapid_typing(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = vault.configure("create")
    assert folder
    page = chat_page
    page.set_default_timeout(4000)
    q = page.locator
    page.set_viewport_size({"width": 360, "height": 410})
    q("#sidebarToggle").click()
    q("#openNotes").click()
    q("#newNote").click()
    tools = q("#noteTools")
    expect(tools).to_be_visible()
    box = tools.bounding_box()
    assert box and box["y"] + box["height"] <= 410 and box["width"] <= 360
    q("[data-tool=more]").click()
    expect(q("#noteInsert .note-media")).to_be_hidden()
    expect(q("#noteInsert button:visible")).to_have_count(6)
    menu = q("#noteInsert").bounding_box()
    assert menu and menu["y"] >= 60 and menu["y"] + menu["height"] <= box["y"]
    q("[data-tool=more]").click()
    q("[data-tool=bold]").click()
    page.keyboard.type("Home")
    expect(q("#noteReader strong")).to_have_text("Home")
    tail = q(".note-tail")
    tail.focus()
    q("[data-tool=check]").click()
    page.keyboard.type("Water plants")
    expect(q("#noteReader .tight")).to_have_text("Water plants")
    tail.evaluate("""el => {
        el.focus();
        el.innerHTML = "First<div>Second</div><div>Third</div>";
        el.dispatchEvent(new Event('input',{bubbles:true}));
        getSelection().selectAllChildren(el);
        getSelection().collapseToEnd();
    }""")
    # A second keystroke can arrive while the first paste is being rendered.
    page.evaluate("""() => {
        const data = new DataTransfer();
        data.setData("text/plain", " **four**");
        document.activeElement.dispatchEvent(new ClipboardEvent("paste",
            {clipboardData:data,bubbles:true,cancelable:true}));
        document.execCommand("insertText",false," five");
    }""")
    expect(q("#noteReader strong").last).to_have_text("four")
    expect(q("#noteText")).to_have_value(
        "**Home**\n\n- [ ] Water plants\n\nFirst\nSecond\nThird **four** five"
    )
    page.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    assert (folder / "Home.md").read_text().endswith("Third **four** five")


@pytest.mark.browser
@pytest.mark.e2e
def test_note_autosaves_checklist_across_preview_between_words(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    q = chat_page.locator
    q("#openNotes").click()
    q("#newNote").click()
    q("#noteTitle").fill("Garden")
    q(".note-tail").focus()
    q("[data-tool=check]").click()
    # Force the preview to arrive just after a space, before the next keystroke.
    chat_page.keyboard.insert_text("Water ")
    expect(q("#noteReader .tight")).to_be_focused()
    expect(q("#noteState")).to_have_text("Saved")
    chat_page.keyboard.type("plants")
    expect(q("#noteState")).to_have_text("Saved")
    expect(q("#noteReader .tight")).to_have_text("Water plants")
    assert (root / "Garden.md").read_text() == "# Garden\n\n- [ ] Water plants"


@pytest.mark.e2e
@pytest.mark.browser
def test_format_block_during_edit(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = vault.configure("create")
    assert folder
    note = folder / "Format.md"
    note.write_text("**Bold** and plain\n\n- [x] Done")
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    q("#noteList strong").click()
    q("#noteReader p > span").click()
    q("[data-tool=more]").click()
    pending = []
    page.route("**/notes", pending.append, times=1)
    with page.expect_request("**/notes"):
        q("[data-tool=heading]").click()
    # Editing the first run while a later run changes the block must not
    # replace the heading marker or corrupt the text outside the first run.
    q("#noteReader strong span").fill("Bolder")
    pending[0].continue_()
    expect(q("#noteReader h2")).to_have_text("Bolder and plain")
    q("#noteReader .tight").click()
    q("[data-tool=more]").click()
    q("[data-tool=quote]").click()
    expect(q("#noteReader blockquote")).to_have_text("Done")
    expect(q("#noteReader .note-check")).to_have_count(0)
    q("#noteMore").click()
    q("#noteClose").click()
    expect(q("#noteEditor")).to_be_hidden()
    assert note.read_text() == "## **Bolder** and plain\n\n> Done"


@pytest.mark.e2e
@pytest.mark.browser
def test_note_link_during_preview(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = vault.configure("create")
    assert folder
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    q("#newNote").click()
    q(".note-tail").fill("See here")
    q(".note-tail").evaluate(
        "el => getSelection().setBaseAndExtent(el.firstChild,4,el.firstChild,8)"
    )
    pending = []
    page.route("**/notes", pending.append, times=1)
    with page.expect_request("**/notes"):
        q("[data-tool=bold]").click()
    q("[data-tool=link]").click()
    expect(q("#noteLink input").first).to_have_value("here")
    pending[0].continue_()
    expect(q("#noteReader strong")).to_have_text("here")
    q("#noteLink input[type=url]").fill("https://example.org")
    q("#noteLink .primary").click()
    expect(q("#noteReader strong a")).to_have_text("here")
    expect(q("#noteText")).to_have_value("See **[here](<https://example.org>)**")


@pytest.mark.e2e
@pytest.mark.browser
def test_note_photo_input_and_large_paste(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = vault.configure("create")
    assert folder
    workspace_files.configure(vault.folder_scope(folder), True)
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    q("#newNote").click()
    q(".note-tail").fill("Keep this text")
    q("[data-tool=more]").click()
    with page.expect_file_chooser() as picker:
        q("[data-tool=camera]").click()
    expect(q("#noteCamera")).to_have_attribute("capture", "environment")
    picker.value.set_files({"name": "empty.jpg", "mimeType": "image/jpeg", "buffer": b""})
    expect(q("#noteState")).to_contain_text("non-empty file")
    expect(q("#noteText")).to_have_value("Keep this text")
    expect(q("#noteMore")).to_be_enabled()
    # Generate a decodable image and pad it past the photo resize threshold.
    page.evaluate("""async () => {
        const el = document.querySelector('.note-tail');
        el.focus();
        getSelection().selectAllChildren(el);
        getSelection().collapseToEnd();
        const canvas = document.createElement('canvas');
        canvas.width = 2560;
        canvas.height = 120;
        const png = await new Promise(resolve => canvas.toBlob(resolve));
        const data = new DataTransfer();
        data.items.add(new File([png,new Uint8Array(4000000)],'wide.png',{type:'image/png'}));
        el.dispatchEvent(new ClipboardEvent('paste',{
            clipboardData:data,bubbles:true,cancelable:true
        }));
    }""")
    image = q("#noteReader img")
    expect(image).to_have_attribute("alt", "Photo.jpg")
    expect(image).to_have_js_property("naturalWidth", 2048)
    page.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    (photo,) = folder.glob("note-*.jpeg")
    assert photo.read_bytes().startswith(b"\xff\xd8")
    (saved,) = folder.glob("*.md")
    assert saved.read_text() == f"Keep this text![Photo.jpg](<{photo.name}>)"
    q("#noteList strong").click()
    expect(image).to_have_js_property("naturalWidth", 2048)


@pytest.mark.e2e
@pytest.mark.browser
def test_note_composition_and_inline_code(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = vault.configure("create")
    assert folder
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    q("#newNote").click()
    q("[data-tool=bold]").click()
    cdp = page.context.new_cdp_session(page)
    cdp.send("Input.imeSetComposition", {"text": "biji", "selectionStart": 4, "selectionEnd": 4})
    expect(q("#noteText")).to_have_value("biji")
    cdp.send("Input.insertText", {"text": "笔记"})
    expect(q("#noteReader strong")).to_have_text("笔记")
    q(".note-tail").focus()
    paste_note(page, html="<p>Use <code>a`b</code> and <code>`x`</code>.</p>")
    expect(q("#noteReader code")).to_have_text(["a`b", "`x`"])
    page.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    (saved,) = folder.glob("*.md")
    assert saved.read_text() == "**笔记**\n\nUse ``a`b`` and `` `x` ``."


@pytest.mark.browser
@pytest.mark.e2e
def test_note_keyboard_format_after_preview(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = vault.configure("create")
    assert folder
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    q("#newNote").click()
    tail = q(".note-tail")
    tail.fill("Word")
    tail.evaluate("el => getSelection().selectAllChildren(el)")
    pending = []
    page.route("**/notes", pending.append, times=1)
    with page.expect_request("**/notes"):
        q("[data-tool=bold]").click()
    page.keyboard.press("Tab")
    more = q("[data-tool=more]")
    expect(more).to_be_focused()
    pending[0].continue_()
    expect(q("#noteReader strong")).to_have_text("Word")
    more.press("Enter")
    q("[data-tool=heading]").press("Enter")
    expect(q("#noteReader h2 strong")).to_have_text("Word")
    tail.focus()
    paste_note(page, html="<p><strong>Pattern</strong>: *foo* [bar] &amp; _baz_</p>")
    expect(q("#noteReader p")).to_have_text("Pattern: *foo* [bar] & _baz_")
    expect(q("#noteReader em")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    (saved,) = folder.glob("*.md")
    assert saved.read_text() == "## **Word**\n\n" + r"**Pattern**: \*foo\* \[bar\] & \_baz\_"


@pytest.mark.e2e
@pytest.mark.browser
def test_note_code_toolbar_round_trip(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = vault.configure("create")
    assert folder
    page = chat_page
    q = page.locator
    q("#openNotes").click()
    q("#newNote").click()

    def toggle():
        q("[data-tool=more]").click()
        q("[data-tool=code]").click()

    tail = q(".note-tail")
    tail.fill("a`b")
    tail.evaluate("el => getSelection().selectAllChildren(el)")
    toggle()
    expect(q("#noteReader code")).to_have_text("a`b")
    expect(q("#noteText")).to_have_value("``a`b``")
    toggle()
    expect(q("#noteReader code")).to_have_count(0)
    expect(q("#noteText")).to_have_value("a`b")
    toggle()
    expect(q("#noteReader code")).to_have_text("a`b")
    page.keyboard.press("Escape")
    expect(q("#noteEditor")).to_be_hidden()
    (saved,) = folder.glob("*.md")
    assert saved.read_text() == "``a`b``"
