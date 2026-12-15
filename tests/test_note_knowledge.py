"""Knowledge features against real vault files, an offline encoder and the shared browser."""

import os
from types import SimpleNamespace

import numpy as np
import pytest
from playwright.sync_api import expect

from reflexio_agent.interfaces import note_answers, notes
from reflexio_agent.tools import note_search, vault


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    (root / "Launch.md").write_text("# Year\n2025\n## Release\nLaunch date: April 1\n#team")
    (root / "Update.md").write_text("Launch date: May 2\n[[Launch]] [[Launc]]")
    return root


@pytest.mark.integration
def test_incremental_index(library, monkeypatch):
    root = library
    data = notes.handle({"op": "list"})
    scope = data["scope"]

    def search(query):
        return vault.execute(root, dict(op="search", query=query))["content"]

    assert "April" in search("release")[0]["passage"]
    assert search("team")[0]["path"] == "Launch.md"
    assert not search("unknown")
    assert notes.handle(dict(op="list", query="Launch"))["items"]
    assert notes.handle(dict(op="find", query="April"))["items"]
    with pytest.raises(ValueError):
        search("")
    path = root / "Launch.md"
    path.write_text("中文筆記")
    assert search("筆記")
    assert not search("April")
    path.unlink()
    assert not search("中文")
    (root / "Update.md").write_bytes(b"\xff")
    assert not search("May")
    path.write_text("Automobile")
    vault.set_automation("semantic", True)
    calls = []

    def embed(text):
        calls.append(text)
        return np.array([1, 0])

    monkeypatch.setattr(note_search, "encoder", lambda: embed)
    assert search("car")[0]["path"] == "Launch.md"
    assert search("car")[0]["path"] == "Launch.md"
    assert len(calls) == 3
    monkeypatch.setattr(note_search, "encoder", lambda: 1 / 0)
    with pytest.raises(ValueError, match="unavailable"):
        search("car")
    vault.configure("disconnect")
    vault.configure("create")
    assert not vault.automation_enabled("semantic")
    with pytest.raises(ValueError, match="changed"):
        note_search.inspect_notes(root, lambda *_: vault.configure("disconnect"))
    assert scope


@pytest.mark.unit
def test_local_encoder(tmp_path, monkeypatch):
    from safetensors.numpy import save_file
    from tokenizers import Tokenizer, models

    tokenizer = Tokenizer(models.WordLevel({"test": 0, "[UNK]": 1}, unk_token="[UNK]"))
    tokenizer.save(str(tmp_path / "tokenizer.json"))
    save_file({"embeddings": np.eye(2, dtype=np.float32)}, str(tmp_path / "model.safetensors"))
    monkeypatch.setattr(
        "huggingface_hub.hf_hub_download", lambda _, name, **kw: str(tmp_path / name)
    )
    try:
        assert note_search.encoder()("test").tolist() == [1, 0]
    finally:
        note_search.encoder.cache_clear()


@pytest.mark.integration
def test_review_and_suggestions(library):
    (library / "Projects").mkdir()
    (library / "Projects/Complete.md").write_text("Status: done")
    (library / "Copy.md").write_bytes((library / "Launch.md").read_bytes())
    (library / "Very old.md").write_text("repetition " * 12)
    os.utime(library / "Very old.md", (1, 1))
    (library / "Other.md").write_text("repetition " * 12 + "\n[[Projects/Complete]]")
    (library / "Single.md").write_text(("long text " * 12 + "\n") * 2 + "Color: blue\nColor: red")
    (library / "Archive").mkdir()
    (library / "Archive/Old.md").write_text("archived")
    scope = notes.handle({"op": "list"})["scope"]
    issues = notes.handle(dict(op="review", scope=scope))["items"]
    assert all(row["path"] != row["other"] for row in issues)
    assert {row["kind"] for row in issues} == {
        "Possible conflict",
        "Repeated passage",
        "Ready to archive",
        "Check freshness",
        "Duplicate",
        "Broken link",
        "Unlinked note",
    }
    info = notes.handle(dict(op="suggest", path="Launch.md", scope=scope))
    assert info["backlinks"] == ["Update.md"]
    assert "Update.md" in info["related"]
    assert "team" in notes.handle(dict(op="suggest", content="Launch date", scope=scope))["tags"]
    assert notes.handle(dict(op="suggest", content="zzz", scope=scope))["target"] == "Inbox/zzz.md"


@pytest.mark.evaluation
@pytest.mark.integration
def test_answers_only_use_selected_revisions(library, monkeypatch):
    data = notes.handle({"op": "list"})
    selected = data["items"][0]
    args = dict(
        op="ask",
        query="Launch date",
        scope=data["scope"],
        sources={selected["path"]: selected["revision"]},
    )
    result = {"answer": "April [1]"}

    def ask(messages, purpose):
        assert "April" in messages[-1]["content"] and "May" not in messages[-1]["content"]
        return result

    model = SimpleNamespace(ask=ask, secret="secret")
    monkeypatch.setattr(note_answers, "single_request", lambda *_: model)
    for op in ("ask", "audit", "topic"):
        assert notes.handle(dict(args, op=op))["answer"] == "April [1]"
    for invalid in ["Unsupported", "[0]", "[2]", None]:
        result["answer"] = invalid
        with pytest.raises(ValueError, match="supported"):
            notes.handle(args)
    with pytest.raises(ValueError, match="Reopen"):
        notes.handle(args, check=lambda: False)
    monkeypatch.setattr(note_answers, "single_request", lambda *_: 1 / 0)
    with pytest.raises(ValueError, match="provider"):
        notes.handle(args)
    (library / "Launch.md").write_text("later edit")
    with pytest.raises(ValueError, match="eight"):
        notes.handle(args)


@pytest.mark.e2e
@pytest.mark.browser
def test_review_and_link_controls(library, chat_page):
    original = "[[Launch]] [[Launc]] [[Launc.md#Date|Schedule]] ![[Launc]]"
    (library / "Update.md").write_text(original)
    p = chat_page
    q = p.locator
    q("#openNotes").click()
    p.set_viewport_size({"width": 390, "height": 844})
    q("#reviewNotes").click()
    p.get_by_text("Dismiss", exact=True).first.click()
    p.get_by_text("Undo", exact=True).first.click()
    p.get_by_text("Repair link", exact=True).click()
    expect(q("#flowBody")).to_contain_text("Saved")
    assert (
        library / "Update.md"
    ).read_text() == "[[Launch]] [[Launch]] [[Launch.md#Date|Schedule]] ![[Launc]]"
    q("#flowBody button").click()
    expect(q("#noteFlow")).to_be_hidden()
    assert (library / "Update.md").read_text() == original
    q("#noteList button:first-child").filter(has_text="Launch.md").click()
    q("#noteRead").click()
    expect(q("#noteConnections")).to_contain_text("Backlinks")
    q("#noteConnections button").first.click()
    expect(q("#notePath")).to_have_value("Update.md")
    q("#noteConnections button").filter(has_text="#team").click()
    q("#noteClose").click()
    expect(q("#noteEditor")).to_be_hidden()
    assert "#team" in (library / "Update.md").read_text()
    q("#askNotes").click()
    q("#flowBody input:not([type=checkbox])").fill("When?")
    q(".note-sources input").first.check()
    q("#flowBody > button").click()
    expect(q("#flowState")).to_contain_text("Reopen")
    q("#flowClose").click()


@pytest.mark.e2e
@pytest.mark.browser
def test_resurface_capture_and_topic(library, chat_page):
    p = chat_page
    q = p.locator
    draft = q("#chat form textarea")
    q("#openNotes").click()
    q("#noteFilter").click()
    q("#suggestDraft").check()
    p.keyboard.press("Escape")
    q("#newChat").click()
    draft.fill("When is the launch date?")
    expect(q("#noteHint")).to_contain_text("Related note")
    q("#noteHint button").first.click()
    expect(q("#noteReader blockquote")).to_contain_text("Launch date")
    q("#noteClose").click()
    q("#noteHint button").last.click()
    draft.fill("")
    draft.fill("Tell me the launch date")
    q("#noteHint button").nth(1).click()
    expect(q("#noteHint")).to_be_empty()
    assert "[[" in draft.input_value()
    draft.press("Enter")
    q("[data-save-note]").first.click()
    q("#flowBody button.primary").click()
    expect(q("#flowBody")).to_contain_text("Saved")
    assert "launch date" in next((library / "Inbox").glob("*.md")).read_text()
    q("#flowClose").click()
    q("[data-save-note]").first.click()
    q("#flowBody select").select_option("Launch.md")
    q("#flowBody textarea").fill("Added text")
    q("#flowBody button.primary").click()
    expect(q("#flowBody")).to_contain_text("Saved")
    assert "Added text" in (library / "Launch.md").read_text()
    q("#flowClose").click()
    q("#openNotes").click()
    q("#noteCollections button").first.click()
    expect(q("#noteList > div")).to_have_count(1)
    q("#noteCollections button").first.click()

    def fulfill(route):
        payload = route.request.post_data_json
        if payload["op"] not in {"ask", "topic"}:
            return route.continue_()
        route.fulfill(
            json={"answer": "April [1]", "sources": [{"path": "Launch.md", "passage": "April"}]}
        )

    p.route("**/notes", fulfill)
    q("#askNotes").click()
    q("#flowBody input:not([type=checkbox])").fill("Launch")
    p.get_by_label("Launch", exact=True).check()
    p.get_by_label("Launch", exact=True).uncheck()
    expect(q("#flowBody > button")).to_be_disabled()
    p.get_by_label("Launch", exact=True).check()
    q("#flowBody > button").click()
    q("#flowBody p button").click()
    expect(q("#noteReader blockquote")).to_have_text("April")
    q("#noteClose").click()
    q("#flowBody select").select_option("topic")
    q("#flowBody > button").click()
    p.get_by_text("Create topic", exact=True).click()
    expect(q("#flowBody")).to_contain_text("Saved")
    assert "[[Launch]]" in (library / "Topics/Launch.md").read_text()
    q("#flowClose").click()
    q("#reviewNotes").click()
    q("#flowBody").get_by_text("Check for conflicts", exact=True).click()
    expect(q("#flowBody select")).to_have_value("audit")
    q("#flowBody select").select_option("ask")
    q("#flowBody input:not([type=checkbox])").fill("When?")
    q('.note-sources input[value="Launch.md"]').check()
    q("#flowBody > button").click()
    q("#flowBody").get_by_text("Save to Notes", exact=True).click()
    q("#flowBody select").select_option("new")
    q("#flowBody input").fill("Evidence.md")
    q("#flowBody button.primary").click()
    expect(q("#flowBody")).to_contain_text("Saved")
    assert "April [1]" in (library / "Evidence.md").read_text()


@pytest.mark.e2e
@pytest.mark.browser
def test_review_refresh_and_archive(library, chat_page):
    root = library
    (root / "Projects").mkdir()
    (root / "Projects/Project.md").write_text("Status: done")
    (root / "Topics/Team").mkdir(parents=True)
    topic = root / "Topics/Team/Schedule (2026).md"
    topic.write_text("Keep my changes\n[[Launch]]")
    os.utime(topic, (1, 1))
    p = chat_page
    q = p.locator
    q("#openNotes").click()
    q("#reviewNotes").click()
    p.get_by_text("Archive", exact=True).filter(visible=True).click()
    expect(q("#flowBody")).to_contain_text("Archive/Projects/Project.md")
    assert (root / "Archive/Projects/Project.md").exists()
    q("#flowBody").get_by_text("Undo", exact=True).click()
    expect(q("#noteFlow")).to_be_hidden()
    assert (root / "Projects/Project.md").exists()
    q("#noteSearch").click()
    q("#findNotes").fill("Project")
    expect(q("#noteList > div")).to_have_count(1)
    q("#reviewNotes").click()
    p.get_by_text("Review merge", exact=True).first.click()
    expect(q(".note-sources input:checked")).to_have_count(2)
    q("#flowClose").click()
    q("#reviewNotes").click()
    p.get_by_text("Update a topic", exact=True).first.click()
    expect(q(".note-sources input:checked")).to_have_count(2)
    expect(q("#flowBody select")).to_have_value("topic")

    def generate(route):
        if route.request.post_data_json["op"] == "topic":
            route.fulfill(json={"answer": "April [1]", "sources": [{"path": "Launch.md"}]})
        else:
            route.continue_()

    p.route("**/notes", generate)
    q("#flowBody > button").click()
    p.get_by_text("Append update", exact=True).click()
    expect(q("#flowBody")).to_contain_text("Saved")
    assert topic.read_text().startswith("Keep my changes")
    assert "April [1]" in topic.read_text()
    q("#flowClose").click()
    q("#reviewNotes").click()
    p.get_by_text("Repair link", exact=True).wait_for()
    (root / "Update.md").write_text("Newer edit [[Launc]]")
    p.get_by_text("Repair link", exact=True).click()
    expect(q("#flowState")).to_contain_text("changed")
    assert (root / "Update.md").read_text() == "Newer edit [[Launc]]"
