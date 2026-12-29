"""Knowledge features against real vault files, an offline encoder and the shared browser."""

import json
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
    note_search.available_encoder.cache_clear()
    assert not search("car")
    assert search("Automobile")
    assert notes.handle(dict(op="list", query="car"))["offer_search"]
    with pytest.raises(ValueError, match="Download failed"):
        note_search.install(scope)
    with pytest.raises(ValueError, match="changed"):
        note_search.install("other")
    note_search.available_encoder.cache_clear()
    vault.configure("disconnect")
    vault.configure("create")
    assert not vault.automation_enabled("semantic")
    with pytest.raises(ValueError, match="changed"):
        note_search.inspect_notes(root, lambda *_: vault.configure("disconnect"))
    assert scope


@pytest.mark.integration
def test_install_search_on_demand(library, monkeypatch):
    def cached_only(*, local_only=False):
        if local_only:
            raise FileNotFoundError()
        return lambda _: np.array([1, 0])

    note_search.available_encoder.cache_clear()
    monkeypatch.setattr(note_search, "encoder", cached_only)
    try:
        result = notes.handle({"op": "list", "query": "spring"})
        assert result["offer_search"]
        note_search.install(result["scope"])
        assert vault.automation_enabled("semantic")
        assert "offer_search" not in notes.handle({"op": "list", "query": "spring"})
    finally:
        note_search.available_encoder.cache_clear()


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
    result = {"claims": [{"text": "April", "quote": "Launch date: April 1"}]}

    def ask(messages, purpose):
        assert "April" in messages[-1]["content"] and "May" not in messages[-1]["content"]
        return result if "sources" in json.loads(messages[-1]["content"]) else {"1": True}

    model = SimpleNamespace(ask=ask, secret="secret")
    monkeypatch.setattr(note_answers, "single_request", lambda *_: model)
    for op in ("ask", "audit", "topic"):
        assert notes.handle(dict(args, op=op))["answer"] == "April [1]"
    for invalid in ["Unsupported", "[0]", "[2]", None]:
        result["claims"] = invalid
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


@pytest.mark.evaluation
@pytest.mark.integration
def test_launch_history_citations(library, monkeypatch):
    first = "The launch moved from April 1 to May 2."
    second = "The launch moved from May 2 to June 3."
    evidence = [
        {"path": "Revised.md", "passage": second},
        {"path": "Previous.md", "passage": first},
    ]
    claims = [{"text": first, "quote": first}, {"text": second, "quote": second}]
    verdict = {"1": True, "2": True}
    calls = []

    def ask(messages, purpose):
        data = json.loads(messages[-1]["content"])
        calls.append(data)
        if "sources" in data:
            return {"claims": claims}
        return verdict

    monkeypatch.setattr(
        note_answers, "single_request", lambda *_: SimpleNamespace(ask=ask, secret=None)
    )

    def generate():
        return note_answers.generate(
            library, dict(op="topic", query="Launch"), evidence, None, lambda: True
        )

    assert generate()["answer"] == f"{first} [2]\n\n{second} [1]"
    assert len(calls) == 2
    assert calls[1]["1"]["context"] == first
    assert calls[1]["2"]["context"] == second
    evidence.append({"path": "Copy.md", "passage": first})
    assert generate()["answer"] == f"{first} [2] [3]\n\n{second} [1]"
    evidence.pop()
    evidence[1]["passage"] = f"Cancelled: {first} Confirmed: {first}"
    with pytest.raises(ValueError, match="supported"):
        generate()
    assert "sources" in calls[-1]
    evidence[1]["passage"] = first
    for invalid in [
        None,
        {},
        {"text": first, "quote": second},
        {"text": "Launch [1]", "quote": first},
        {"text": "Launch", "quote": "invented"},
        {"text": "Launch", "quote": "May 2"},
    ]:
        claims[0] = invalid
        with pytest.raises(ValueError, match="supported"):
            generate()
        assert "sources" in calls[-1]
    claims[0] = {"text": "The launch moved from May 2 to April 1.", "quote": first}
    for invalid_verdict in [
        {"1": False, "2": True},
        {"2": True},
        {"1": "true", "2": True},
        {"1": 1, "2": True},
        {"1": True, "2": True, "3": True},
    ]:
        verdict = invalid_verdict
        with pytest.raises(ValueError, match="supported"):
            generate()
        assert calls[-1]["1"]["claim"] == claims[0]["text"]


@pytest.mark.e2e
@pytest.mark.browser
def test_review_and_link_controls(library, chat_page):
    original = "[[Launch]] [[Launc]] [[Launc.md#Date|Schedule]] ![[Launc]]"
    (library / "Update.md").write_text(original)
    p = chat_page
    q = p.locator
    p.set_viewport_size({"width": 390, "height": 844})
    q("#sidebarToggle").click()
    q("#openNotes").click()
    q("#reviewNotes").click()
    q("#flowBody").get_by_text("Dismiss", exact=True).first.click()
    q("#flowBody").get_by_text("Undo", exact=True).first.click()
    q("#flowBody").get_by_text("Repair link", exact=True).click()
    expect(q("#flowBody")).to_contain_text("Saved")
    assert (
        library / "Update.md"
    ).read_text() == "[[Launch]] [[Launch]] [[Launch.md#Date|Schedule]] ![[Launc]]"
    q("#flowBody button").click()
    expect(q("#noteFlow")).to_be_hidden()
    assert (library / "Update.md").read_text() == original
    q("#noteList button:first-child").filter(has_text="Launch.md").click()
    expect(q("#noteConnections")).to_contain_text("Backlinks")
    q("#noteConnections button").first.click()
    expect(q("#notePath")).to_have_value("Update.md")
    q("#noteConnections button").filter(has_text="#team").click()
    q("#noteMore").click()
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
    q("#openSessions").click()
    q("#newChat").click()
    draft.fill("When is the launch date?")
    expect(q("#noteHint")).to_contain_text("Related note")
    q("#noteHint button").first.click()
    expect(q("#noteReader blockquote")).to_contain_text("Launch date")
    q("#noteMore").click()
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
    q("#noteMore").click()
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
