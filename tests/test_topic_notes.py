from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent.core import session_notes
from reflexio_agent.core import topic_notes as topic
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import notes
from reflexio_agent.tools import vault


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    vault.set_automation("topics", True)
    session = Session(str(uuid4()))
    return session, root


def start(session, run, root):
    session.add(run, "started", {"topic_scope": topic.review_scope(topic.settings(), root)})


def propose(session, root, monkeypatch, *, file=None, **kwargs):
    run = str(uuid4())
    start(session, run, root)
    session.add(run, "user", "Plan our family trip to Japan.")
    if file:
        session.add(
            run,
            "document_attachment",
            {"name": "Booking.pdf", "original": session.artifact(file, ".pdf").name},
        )
    session.add(run, "finished", "complete")

    def model(*args, **fields):
        if fields["topic"].get("pending"):
            assert set(fields["topic"]) == {"pending", "candidates"}
        else:
            assert "feedback" in fields["topic"]
        return dict(
            {
                "title": "Japan",
                "content": "## Trip\nTokyo",
                "save": True,
                "category": "project",
                "files": [1],
            },
            **kwargs,
        )

    monkeypatch.setattr(session_notes, "ask_summary", model)
    session_notes.capture(session, root, 0, "", lambda: None)
    return topic.status(session, root)["pending"]


def action(session, root, item, op="topic_save", content=None):
    return notes.handle(
        dict(
            session=session.id,
            scope=topic.scope(root),
            op=op,
            revision=item["id"],
            content=content or item.get("content"),
        )
    )


@pytest.mark.integration
def test_review_reuses_topic_protects_manual_edits_and_tracks_feedback(library, monkeypatch):
    session, root = library
    assert not propose(session, root, monkeypatch, save=False)
    item = propose(session, root, monkeypatch)
    path = root / item["path"]
    assert not path.exists()
    action(session, root, item)
    original = path.read_text()
    assert original.startswith("# Japan")
    vault.set_automation("auto_update", True)
    assert not propose(
        session, root, monkeypatch, target=1, automatic=True, content="Flights booked"
    )
    assert "Flights booked" in path.read_text()
    event = topic.status(session, root)["history"][-1]
    action(session, root, event, "topic_undo")
    assert path.read_text() == original
    with pytest.raises(ValueError):
        action(session, root, event, "topic_undo")
    new = Session(str(uuid4()))
    update = propose(new, root, monkeypatch, target=1, automatic=True, content="Kyoto")
    assert update["path"] == item["path"]
    path.write_text(original + "My edit")
    with pytest.raises(ValueError, match="changed"):
        action(new, root, update)
    action(new, root, update, "topic_dismiss")
    assert propose(new, root, monkeypatch, target=1) is None
    update = propose(new, root, monkeypatch, title="Reservations", target=1, content="Hotel")
    action(new, root, update, content="Maple")
    assert "My edit" in path.read_text() and "Maple" in path.read_text()
    assert len(topic.sources(root, item["path"])) == 2
    assert topic.feedback(root)["project"] == dict(accepted=1, dismissed=1, corrected=1)
    path.write_text("External")
    with pytest.raises(ValueError):
        action(new, root, update, "topic_undo")
    assert path.read_text() == "External"


@pytest.mark.integration
def test_attachments_survive_chat_and_reject_changed_files(library, monkeypatch, sample_report):
    session, root = library
    item = propose(session, root, monkeypatch, file=sample_report)
    action(session, root, item)
    path = root / item["path"]
    file = next(path.parent.rglob("*.pdf"))
    assert file.read_bytes() == sample_report
    update = propose(session, root, monkeypatch, file=sample_report, target=1)
    action(session, root, update)
    assert list(path.parent.rglob("*.pdf")) == [file]
    name = file.relative_to(path.parent).as_posix()
    (session.path / "deleted").touch()
    assert "Workshop" in topic.document_preview(root, item["path"], name)["text"]
    assert not topic.sources(root, item["path"])
    file.write_bytes(b"changed")
    with pytest.raises(ValueError):
        topic.document_preview(root, item["path"], name)
    with pytest.raises(ValueError):
        topic.document_preview(root, item["path"], "../private.pdf")


@pytest.mark.integration
def test_decision_guards(library, monkeypatch):
    session, root = library
    with pytest.raises(ValueError):
        propose(session, root, monkeypatch, target=2)
    with pytest.raises(ValueError):
        propose(session, root, monkeypatch, save=None)
    item = propose(session, root, monkeypatch)
    assert propose(session, root, monkeypatch) == item
    with pytest.raises(ValueError):
        action(session, root, item, content=" ")
    with pytest.raises(ValueError):
        action(session, root, dict(id="stale"))
    action(session, root, item)
    action(session, root, item, "topic_undo")
    assert not (root / item["path"]).exists()
    assert not topic.status(session, root)["links"]
    assert topic.attachment(session, {"kind": "document_attachment", "data": {}}) is None
    vault.configure("disconnect")
    assert not vault.automation_enabled("topics")


@pytest.mark.e2e
@pytest.mark.browser
def test_topic_review_editor_and_undo(chat_page, library, monkeypatch, sample_report):
    _, root = library
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Plan our trip to Japan.")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Offline demo")
    # The note reviewer needs the session lock after the reply streams.
    expect(page.locator("#runActivity")).to_have_js_property("hidden", True)
    session = Session(page.evaluate("localStorage.session"))
    damaged = root / session_notes.note_path(session)
    damaged.parent.mkdir(exist_ok=True)
    damaged.write_text("Missing session front matter")
    propose(session, root, monkeypatch, file=sample_report)
    page.locator("#topicBar button").first.click(timeout=5000)
    flow = page.locator("#topicFlow")
    expect(page.locator("#reviewContext")).to_contain_text("Booking.pdf")
    expect(page.locator("#noteReader h2")).to_have_text("Trip")
    page.locator("#reviewSave").click()
    expect(page.locator("#noteReader h1")).to_have_text("Japan")
    reader = page.locator("#noteReader")
    expect(reader).to_contain_text("Tokyo")
    reader.get_by_text("Booking.pdf").click(timeout=3000)
    expect(page.locator(".document-preview")).to_contain_text("Workshop", timeout=20000)
    page.locator(".document-preview button").click()
    page.locator("#noteMore").click()
    page.locator("#noteSource").click()
    page.locator("#sidebarDashboard").click()
    page.locator('#dashboardSidebar [data-collection="sessions"]').click()
    page.locator("#dashboardTable tbody tr").first.click()
    page.locator("#drawerBody").get_by_role("button", name="Japan").click(timeout=4000)
    expect(reader).to_contain_text("Tokyo")
    page.locator("#noteMore").click()
    page.locator("#noteSource").click()
    page.locator("#topicBar").get_by_role("button", name="Note history").click(timeout=3000)
    flow.get_by_role("button", name="Undo").click()
    expect(page.locator("#topicBar button")).to_have_count(0)
    assert not (root / "Topics" / "Japan.md").exists()


@pytest.mark.e2e
@pytest.mark.browser
def test_compact_chat_notes_and_return(touch_page, library, monkeypatch):
    _, root = library
    page = touch_page
    page.set_viewport_size({"width": 390, "height": 490})
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Plan a trip")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Offline demo")
    expect(page.locator("#runActivity")).to_be_hidden()
    draft.fill("/summarize")
    draft.press("Enter")
    bar = page.locator("#topicBar")
    expect(bar.get_by_role("button", name="View session note")).to_be_visible()
    session = Session(page.evaluate("localStorage.session"))
    names = [f"旅行计划与出发前需要再次确认的各地交通和住宿事项 {i}" for i in range(8)]
    for name in names:
        (root / f"{name}.md").write_text(f"# {name}\n\nTrain")
    data = topic.read(session, root)
    data["links"] = [f"{name}.md" for name in names]
    topic.write(session, root, data)
    draft.fill("Keep this draft")
    more = bar.get_by_role("button", name="Linked notes")
    expect(more).to_have_text("+8")
    primary = bar.get_by_role("button", name=names[-1])
    expect(primary).to_be_visible()
    assert bar.evaluate("e => e.scrollWidth <= e.clientWidth && e.offsetHeight === 44")
    primary.click()
    expect(page.locator("#noteReader h1")).to_have_text(names[-1])
    back = page.get_by_role("button", name="Back to chat", exact=True)
    expect(page.locator("#libraryBack")).to_be_hidden()
    back.click()
    expect(primary).to_be_focused()
    propose(session, root, monkeypatch, title="Travel checklist")
    expect(more).to_have_text("+9")
    review = bar.get_by_role("button", name="Review note")
    review.click()
    suggestion = page.locator("#noteReader p")
    suggestion.fill("Edited travel checklist")
    data = topic.read(session, root)
    data["history"] = [
        {
            "action": "automatic",
            "category": "project",
            "before": 1,
            "date": "2026-12-26",
            "path": f"{names[0]}.md",
        }
    ]
    topic.write(session, root, data)
    page.keyboard.press("Escape")
    history = bar.get_by_role("button", name="Note updated · Undo")
    history.click(timeout=5000)
    dialog = page.get_by_role("dialog", name="Note history")
    expect(dialog).to_contain_text(names[0])
    assert dialog.get_by_role("button", name="Undo").evaluate("""button => {
        const text = document.createRange();
        text.selectNodeContents(button);
        return text.getClientRects().length === 1 && button.scrollWidth <= button.clientWidth;
    }""")
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    page.keyboard.press("Escape")
    review.click()
    expect(suggestion).to_have_text("Edited travel checklist")
    page.keyboard.press("Escape")
    assert bar.evaluate("e => e.scrollWidth <= e.clientWidth && e.offsetHeight === 44")
    more.click()
    chooser = page.get_by_role("dialog", name="Linked notes")
    expect(chooser.get_by_role("button", name="View session note")).to_be_visible()
    chooser.get_by_role("button", name=names[0]).click()
    expect(page.locator("#noteReader h1")).to_have_text(names[0])
    page.locator("#noteReader p").fill("By rail")
    back.click()
    expect(more).to_be_focused()
    expect(draft).to_have_value("Keep this draft")
    note = root / f"{names[0]}.md"
    assert "By rail" in note.read_text()
    more.click()
    chooser.get_by_role("button", name=names[0]).click()
    expect(page.locator("#noteReader p")).to_have_text("By rail")
    note.write_text("External edit")
    page.locator("#noteReader p").fill("Keep this edit")
    back.click()
    expect(page.locator("#noteState")).to_contain_text("changed")
    expect(page.locator("#noteReader p")).to_have_text("Keep this edit")
    assert note.read_text() == "External edit"


@pytest.mark.integration
def test_image_is_durable_and_unrelated_files_are_ignored(library, monkeypatch):
    session, root = library
    run = str(uuid4())
    image = b"\x89PNG\r\n\x1a\n" + b"picture"
    name = session.artifact(image, ".png").name
    start(session, run, root)
    session.add(run, "user", "Save the itinerary photo")
    session.add(run, "attachment", {"artifact": name})
    session.add(run, "finished", "complete")
    item = propose(session, root, monkeypatch)
    assert "Save the itinerary photo" in item["names"][0]
    action(session, root, item)
    path = root / item["path"]
    (session.path / "artifacts" / name).unlink()
    assert "data:image/png" in notes.render_note(root, item["path"], path.read_text())
    with pytest.raises(ValueError):
        topic.preserve(session, item["files"])
    with pytest.raises(ValueError):
        topic.preserve(session, {"missing": "gone"})
    session_notes.capture(session, root, 0, "", lambda: None)
    assert not topic.status(session, root)["pending"]


@pytest.mark.integration
def test_review_loses_access_on_setting_change(library, monkeypatch):
    session, root = library

    def stop():
        vault.set_automation("topics", False)

    run = str(uuid4())
    start(session, run, root)
    session.add(run, "user", "Keep the itinerary")
    session.add(run, "finished", "complete")
    with pytest.raises(InterruptedError):
        session_notes.capture(session, root, 0, "", stop)
    assert not topic.status(session, root)["links"]


@pytest.mark.integration
def test_manual_edit_forces_review(library, monkeypatch):
    session, root = library
    first = propose(session, root, monkeypatch)
    action(session, root, first)
    vault.set_automation("auto_update", True)
    path = root / first["path"]
    path.write_text("Japan trip. My own edits.")
    pending = propose(session, root, monkeypatch, target=1, automatic=True, content="extra")
    assert pending and path.read_text() == "Japan trip. My own edits."


@pytest.mark.e2e
@pytest.mark.browser
def test_optional_notes_never_leaks_proposal_into_chat(chat_page, library, monkeypatch):
    from reflexio_agent.interfaces import pages

    _, root = library
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Our Kyoto trip")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Offline demo")
    # The note reviewer needs the session lock after the reply streams.
    expect(page.locator("#runActivity")).to_have_js_property("hidden", True)
    session = Session(page.evaluate("localStorage.session"))
    propose(session, root, monkeypatch)
    expect(page.locator("#topicBar button")).to_have_count(1)
    pages.change("remove", "notes")
    page.reload()
    expect(page.get_by_role("region", name="Assistant reply")).to_be_visible()
    expect(page.locator("#openNotes")).to_have_count(0)
    expect(page.locator("article")).not_to_contain_text("topic_notes", timeout=1500)
    bar = page.locator("#topicBar")
    flow = page.locator("#topicFlow")
    bar.get_by_text("Review note", exact=False).click(timeout=5000)
    expect(flow.locator("textarea")).to_have_value("## Trip\nTokyo")
    flow.get_by_text("Dismiss", exact=True).click()
    expect(bar.locator("button")).to_have_count(0)
    assert topic.status(session, root)["pending"] is None
    propose(session, root, monkeypatch, title="Kyoto")
    bar.get_by_text("Review note", exact=False).click(timeout=5000)
    flow.locator("textarea").fill("Kyoto plans")
    page.keyboard.press("Escape")
    bar.get_by_text("Review note", exact=False).click()
    expect(flow.locator("textarea")).to_have_value("Kyoto plans")
    flow.get_by_role("button", name="Create note").click()
    bar.get_by_role("button", name="Note history").click(timeout=5000)
    assert "Kyoto plans" in (root / "Topics/Kyoto.md").read_text()
    flow.get_by_role("button", name="Undo").click()
    expect(bar.locator("button")).to_have_count(0)
    assert not (root / "Topics/Kyoto.md").exists()


@pytest.mark.integration
def test_deleted_session_is_not_sent_to_provider(library, monkeypatch):
    session, root = library

    def deleted(*args):
        (session.path / "deleted").touch()
        return {}

    monkeypatch.setattr(topic, "candidates", deleted)
    sent = []
    monkeypatch.setattr(
        session_notes, "ask_summary", lambda *a, **kw: sent.append(True) or {"save": False}
    )
    start(session, "x", root)
    session.add("x", "user", "Plan our trip")
    session.add("x", "finished", "complete")
    with pytest.raises(FileNotFoundError):
        session_notes.capture(session, root, 0, "", lambda: None)
    assert sent == []


@pytest.mark.integration
def test_protected_topic_links_and_deletion(library, monkeypatch):
    session, root = library
    item = propose(session, root, monkeypatch)
    action(session, root, item)
    args = dict(scope=topic.scope(root), path=item["path"])
    note = notes.handle(dict(op="read", **args))
    assert note["linked"]
    assert notes.handle({"op": "list"})["items"][0]["linked"]
    with pytest.raises(ValueError):
        notes.handle(dict(op="move", target="New.md", revision=note["revision"], **args))
    notes.handle(dict(op="delete", revision=note["revision"], **args))
    assert not topic.status(session, root)["links"]


@pytest.mark.e2e
@pytest.mark.browser
@pytest.mark.parametrize("turn", [0, 1])
def test_pdf_original_retained_on_retry(chat_page, library, sample_report, turn):
    page = chat_page
    picker = page.get_by_label("Attach file")
    picker.set_input_files(
        {"name": "Workshop.pdf", "mimeType": "application/pdf", "buffer": sample_report}
    )
    draft = page.get_by_role("textbox", name="Message")
    for i in range(turn + 1):
        draft.fill("Workshop project " + str(i))
        draft.press("Enter")
        expect(page.get_by_role("region", name="Assistant reply")).to_have_count(
            i + 1, timeout=20000
        )
    before = page.evaluate("localStorage.session")
    with page.expect_response("**/retry"):
        page.get_by_role("button", name="Retry in a new chat").nth(turn).click()
    page.wait_for_function("id=>localStorage.session!==id", arg=before, timeout=5000)
    expect(page.get_by_role("region", name="Assistant reply")).to_have_count(
        turn + 1, timeout=20000
    )
    session = Session(page.evaluate("localStorage.session"))
    doc = next(row for row in session.events() if row["kind"] == "document_attachment")
    assert topic.attachment(session, doc) == (sample_report, ".pdf")


@pytest.mark.integration
def test_failed_write_leaves_no_new_files(library, monkeypatch, sample_report):
    session, root = library
    proposal = propose(session, root, monkeypatch, file=sample_report)
    with pytest.raises(ValueError):
        action(session, root, proposal, content="x" * vault.MAX_NOTE_BYTES)
    assert not list(root.rglob("*.pdf"))


@pytest.mark.integration
def test_vault_tool_delete_breaks_association(library, monkeypatch):
    session, root = library
    item = propose(session, root, monkeypatch)
    action(session, root, item)
    note = vault.execute(root, {"op": "read", "path": item["path"]})
    vault.execute(root, {"op": "delete", "path": item["path"], "revision": note["revision"]})
    assert not topic.status(session, root)["links"]


@pytest.mark.integration
def test_folder_swap_during_review(library, monkeypatch):
    session, root = library

    def swap(*args, **kwargs):
        root.rename(root.with_name("old"))
        root.mkdir()
        return {"save": True, "title": "Book", "content": "New"}

    start(session, "q", root)
    session.add("q", "user", "Book plan")
    session.add("q", "finished", "complete")
    monkeypatch.setattr(session_notes, "ask_summary", swap)
    with pytest.raises(InterruptedError):
        session_notes.capture(session, root, 0, "", lambda: None)
    assert not topic.status(session, root)["pending"]


@pytest.mark.integration
def test_changing_candidate_retries_negative_decision(library, monkeypatch):
    session, root = library
    item = propose(session, root, monkeypatch)
    action(session, root, item)
    cursor = topic.read(session, root)["cursor"]

    def change(*args, **kwargs):
        (root / item["path"]).write_text("Replacement")
        return {"save": False}

    start(session, "q", root)
    session.add("q", "user", "Japan plan")
    session.add("q", "finished", "complete")
    monkeypatch.setattr(session_notes, "ask_summary", change)
    session_notes.capture(session, root, 0, "", lambda: None)
    assert topic.read(session, root)["cursor"] == cursor


@pytest.mark.integration
def test_approval_rejects_replaced_pdf(library, monkeypatch, sample_report):
    session, root = library
    item = propose(session, root, monkeypatch, file=sample_report)
    next((session.path / "artifacts").glob("*.pdf")).write_bytes(b"different")
    with pytest.raises(ValueError, match="changed"):
        action(session, root, item)
    assert not list(root.rglob("*.pdf"))


@pytest.mark.integration
def test_unrelated_corrupt_state(library, monkeypatch):
    session, root = library
    other = Session(str(uuid4()))
    (other.path / ("topics-" + topic.scope(root))).write_text("{")
    item = propose(session, root, monkeypatch)
    action(session, root, item)
    assert notes.handle({"op": "list"})["items"][0]["linked"]
    assert topic.sources(root, item["path"])


@pytest.mark.integration
def test_destination_title(library, monkeypatch):
    session, root = library
    session_notes.save(session, root, "Japan trip", "Tokyo itinerary")
    item = propose(session, root, monkeypatch, title="Payment", target=1)
    assert item["destination"] == "Japan trip"


@pytest.mark.integration
def test_archive_hidden_for_linked_projects(library, monkeypatch):
    session, root = library
    vault.execute(
        root, dict(op="create", path="Projects/Trip.md", content="status: done\nJapan trip")
    )
    action(session, root, propose(session, root, monkeypatch, target=1))
    issues = notes.handle({"op": "review", "scope": topic.scope(root)})["items"]
    assert not any(i["kind"] == "Ready to archive" for i in issues)


@pytest.mark.integration
def test_failed_state_publication_keeps_decisions_retryable(library, monkeypatch):
    session, root = library
    item = propose(session, root, monkeypatch)
    path = root / item["path"]

    def fail(*args):
        raise OSError("full disk")

    with monkeypatch.context() as patch:
        patch.setattr(topic, "write", fail)
        with pytest.raises(OSError):
            action(session, root, item)
        assert not path.exists()
    action(session, root, item)
    original = path.read_bytes()
    update = propose(session, root, monkeypatch, target=1, content="Hotel")
    with monkeypatch.context() as patch:
        patch.setattr(topic, "write", fail)
        with pytest.raises(OSError):
            action(session, root, update)
        assert path.read_bytes() == original
        with pytest.raises(OSError):
            action(session, root, item, "topic_undo")
        assert path.read_bytes() == original
    action(session, root, update)
    changed = path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(topic, "write", fail)
        with pytest.raises(OSError):
            action(session, root, update, "topic_undo")
        assert path.read_bytes() == changed
    action(session, root, update, "topic_undo")
    assert path.read_bytes() == original


@pytest.mark.integration
def test_background_suggestions_without_setup_or_automatic_save(tmp_path, monkeypatch):
    from threading import Event

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    calls = []

    def review(*args, **kwargs):
        calls.append(kwargs["topic"])
        return {"title": "Kyoto", "save": True, "category": "project", "content": "Trip plan"}

    def scan():
        stop = Event()
        monkeypatch.setattr(stop, "wait", lambda _: stop.set())
        session_notes.review_recent("", stop)

    monkeypatch.setattr(session_notes, "ask_summary", review)
    session = Session(str(uuid4()))
    scan()
    root = tmp_path / "notes"
    assert vault.selected() == root
    start(session, "chat", root)
    session.add("chat", "user", "Plan a Kyoto trip.")
    session.add("chat", "finished", "complete")
    scan()
    assert len(calls) == 1
    assert topic.status(session, root)["pending"]["title"] == "Kyoto"
    assert not list(root.rglob("*.md"))
    assert not vault.automation_enabled("auto_update")
    vault.set_automation("topics", False)
    other = Session(str(uuid4()))
    start(other, "chat", root)
    other.add("chat", "user", "Plan a trip to Seoul.")
    other.add("chat", "finished", "complete")
    scan()
    assert len(calls) == 1
    vault.configure("disconnect")
    scan()
    assert vault.selected() is None
    vault.configure("create")
    assert not vault.automation_enabled("topics")


@pytest.mark.unit
def test_older_profiles_and_folder_scope(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    vault.write_config({"vault_path": str(root)})
    assert vault.automation_enabled("topics", root)
    assert not vault.automation_enabled("topics", tmp_path)
    for mode in ("notes_auto_update", "notes_auto_capture"):
        vault.write_config({"vault_path": str(root), mode: True})
        assert not vault.automation_enabled("topics", root)
        vault.set_automation("topics", True)
        assert vault.automation_enabled("topics", root)
    vault.write_config({"vault_path": str(root), "notes_topics": "bad"})
    assert not vault.automation_enabled("topics")


@pytest.mark.unit
def test_first_launch_leaves_unconnected_notes_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = tmp_path / "notes"
    root.mkdir()
    (root / "Personal.md").write_text("Private")
    assert vault.configure("create", initial=True) is None
    assert not vault.automation_enabled("topics")
    assert vault.configure("create") == root
    vault.set_automation("auto_update", True)
    assert vault.automation_enabled("topics", root)
    vault.set_automation("topics", False)
    other = tmp_path.with_name(tmp_path.name + "-other")
    other.mkdir()
    vault.configure("connect", str(other))
    assert not vault.automation_enabled("topics", other)


@pytest.mark.integration
def test_automatic_review_ignores_unmarked_and_other_provider_turns(library, monkeypatch):
    session, root = library
    for name, data in [
        ("original", {}),
        ("demo", {"model": "fixture"}),
        ("different", {"topic_scope": "other"}),
    ]:
        session.add(name, "started", data)
        session.add(name, "user", "Private earlier chat")
        session.add(name, "finished", "complete")
    monkeypatch.setattr(session_notes, "ask_summary", lambda *a, **kw: pytest.fail("Sent chat"))
    session_notes.capture(session, root, 0, "", lambda: None)


@pytest.mark.unit
def test_retry_initialization_after_configuration_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    with monkeypatch.context() as patch:
        patch.setattr(vault, "write_config", lambda _: (_ for _ in ()).throw(OSError()))
        with pytest.raises(OSError):
            vault.configure("create", initial=True)
    assert vault.configure("create", initial=True) == tmp_path / "notes"


@pytest.mark.unit
def test_upgrade_without_connected_folder_does_not_reverse_disconnect(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    assert vault.configure("create", initial=True) is None
    assert not (tmp_path / "notes").exists()
    root = vault.configure("create")
    vault.write_config({"vault_path": str(root), "notes_auto_capture": False})
    vault.configure("disconnect")
    vault.configure("create")
    assert not vault.automation_enabled("topics")


@pytest.mark.integration
def test_review_uses_relevant_passage_and_skips_exact_repeat(library, monkeypatch):
    session, root = library
    body = "# Research\n" + "Introduction. " * 300 + "\n\n## Japan\nTokyo\n\n" + "Other. " * 400
    vault.execute(root, dict(op="create", path="Research.md", content=body))
    docs = topic.candidates(root, [{"kind": "user", "data": "Tokyo"}], [])
    assert "Tokyo" in docs["Research.md"]["excerpt"]
    assert len(docs["Research.md"]["excerpt"]) <= 2400
    assert propose(session, root, monkeypatch, target=1, content="## Japan\nTokyo") is None
    assert (root / "Research.md").read_text() == body


@pytest.mark.unit
def test_format_feedback_uses_markdown_structure():
    example = "## Section\n\n| Place |\n| --- |\n| Tokyo |\n\n- [x] Book"
    assert topic.formats(example) == {"headings", "table", "checklist"}
    assert not topic.formats(f"```markdown\n{example}\n```")
    assert not topic.formats("    # Comment\n\n[x] Plain text")


@pytest.mark.integration
def test_undo_requires_review_and_format_feedback_is_local(library, monkeypatch):
    session, root = library
    first = propose(session, root, monkeypatch)
    action(session, root, first)
    vault.set_automation("auto_update", True)
    assert not propose(session, root, monkeypatch, target=1, automatic=True, content="By rail")
    event = topic.status(session, root)["history"][-1]
    action(session, root, event, "topic_undo")
    proposal = propose(session, root, monkeypatch, target=1, automatic=True, content="By rail")
    assert proposal and "By rail" not in (root / first["path"]).read_text()
    action(session, root, proposal, content="- [ ] Buy tickets")
    assert topic.feedback(root)["project"]["added_checklist"] == 1
    assert "tickets" not in str(topic.feedback(root))
    action(session, root, topic.status(session, root)["history"][-1], "topic_undo")
    assert "added_checklist" not in topic.feedback(root)["project"]


@pytest.mark.browser
@pytest.mark.e2e
def test_review_update_in_context_and_conflict(chat_page, library, monkeypatch):
    _, root = library
    page = chat_page
    page.set_viewport_size({"width": 375, "height": 740})
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Japan trip")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Offline demo")
    expect(page.locator("#runActivity")).to_have_js_property("hidden", True)
    session = Session(page.evaluate("localStorage.session"))
    first = propose(session, root, monkeypatch)
    action(session, root, first)
    note = root / first["path"]
    propose(session, root, monkeypatch, target=1, title="New stop", content="## Day 2\nKyoto")
    draft.fill("Keep this")
    page.locator("#topicBar").get_by_role("button", name="Review note").click(timeout=6000)
    page.locator("#reviewContext summary").click()
    expect(page.locator("#reviewContext .markdown")).to_contain_text("Tokyo")
    page.locator("#noteReader p").fill("Osaka")
    note.write_text("External edit")
    page.locator("#reviewSave").click()
    expect(page.locator("#noteState")).to_contain_text("changed")
    expect(page.locator("#noteReader p")).to_have_text("Osaka")
    assert note.read_text() == "External edit"
    page.locator("#noteMore").click()
    page.locator("#reviewDismiss").click()
    expect(page.locator("#notePreview")).to_be_hidden()
    expect(draft).to_have_value("Keep this")


@pytest.mark.integration
def test_pending_draft_follows_corrections_without_saving(library, monkeypatch, sample_report):
    session, root = library
    item = propose(session, root, monkeypatch, file=sample_report)
    vault.set_automation("auto_update", True)
    original = item["content"]
    updated = propose(
        session,
        root,
        monkeypatch,
        target=1,
        automatic=True,
        content="Staff directed us to the airport.",
    )
    assert updated["id"] != item["id"] and updated["path"] == item["path"]
    assert updated["content"] == original + "\n\nStaff directed us to the airport."
    assert updated["files"] == item["files"] and updated["names"] == item["names"]
    assert not (root / item["path"]).exists()
    with pytest.raises(ValueError, match="Suggestion changed"):
        action(session, root, item)
    assert propose(session, root, monkeypatch, save=False) == updated
    assert (
        propose(session, root, monkeypatch, target=1, content="Staff directed us to the airport.")
        == updated
    )
    with pytest.raises(ValueError, match="Invalid draft"):
        propose(session, root, monkeypatch, target=2, content="Unrelated draft")
    action(session, root, updated)
    assert (root / item["path"]).read_text().count("directed") == 1


@pytest.mark.integration
def test_pending_draft_scope_and_concurrent_decision(library, monkeypatch):
    session, root = library
    item = propose(session, root, monkeypatch)
    start(session, "later", root)
    session.add("later", "user", "Actually the staff recommended that.")
    session.add("later", "finished", "complete")

    def dismiss(*args, **fields):
        evidence = fields["topic"]
        assert evidence["pending"] and item["content"] in evidence["candidates"][0]["text"]
        assert item["path"] not in str(evidence)
        action(session, root, item, "topic_dismiss")
        return {"save": True, "target": 1, "content": "late"}

    monkeypatch.setattr(session_notes, "ask_summary", dismiss)
    with monkeypatch.context() as patch:
        patch.setattr(topic, "review_scope", lambda *args: "another account")
        session_notes.capture(session, root, 0, "", lambda: None)
        assert topic.status(session, root)["pending"] == item
    session_notes.capture(session, root, 0, "", lambda: None)
    assert not topic.status(session, root)["pending"]
    assert not (root / item["path"]).exists()


@pytest.mark.e2e
@pytest.mark.browser
@pytest.mark.parametrize("without_editor", [False, True])
def test_followup_during_draft_edit(chat_page, library, monkeypatch, without_editor):
    from reflexio_agent.interfaces import pages

    _, root = library
    page = chat_page
    page.set_viewport_size({"width": 375, "height": 740})
    msg = page.get_by_role("textbox", name="Message")
    msg.fill("Japan trip")
    msg.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Offline demo")
    expect(page.locator("#runActivity")).to_have_js_property("hidden", True)
    session = Session(page.evaluate("localStorage.session"))
    original = propose(session, root, monkeypatch)
    if without_editor:
        pages.change("remove", "notes")
        page.reload()
    page.locator("#topicBar").get_by_role("button", name="Review note").click(timeout=6000)
    field = page.locator("#topicFlow textarea" if without_editor else "#noteReader p").first
    field.fill("Osaka")
    propose(session, root, monkeypatch, target=1, content="Train confirmed.")
    if without_editor:
        expect(field).to_have_value("Osaka\n\nTrain confirmed.", timeout=7000)
        page.locator("#topicFlow").get_by_role("button", name="Create note").click()
    else:
        expect(page.locator("#noteReader")).to_contain_text("Train confirmed.", timeout=7000)
        expect(field).to_have_text("Osaka")
        page.locator("#reviewSave").click()
        expect(page.locator("#noteReader h1")).to_have_text("Japan")
    expect(page.locator("#topicFlow")).to_be_hidden()
    saved = (root / original["path"]).read_text()
    assert "Osaka" in saved and "Tokyo" not in saved and saved.count("Train confirmed.") == 1


@pytest.mark.integration
def test_followup_uses_user_evidence_excluding_assistant_inferences(library, monkeypatch):
    import json
    from unittest.mock import Mock

    session, root = library
    with monkeypatch.context() as patch:
        propose(session, root, patch)
    start(session, "visit", root)
    session.add("visit", "user", "We picked up tickets at the east gate.")
    session.add("visit", "assistant", "You visited the second floor too.")
    session.add("visit", "finished", "complete")
    model = Mock(secret="")
    model.ask.return_value = {"save": False}
    monkeypatch.setattr(session_notes, "single_request", lambda *args: model)
    session_notes.capture(session, root, 0, "", lambda: None)
    messages, purpose = model.ask.call_args.args
    assert purpose == "session_note"
    payload = json.loads(messages[1]["content"])
    assert payload["conversation"] == [
        {"role": "user", "text": "We picked up tickets at the east gate."}
    ]
