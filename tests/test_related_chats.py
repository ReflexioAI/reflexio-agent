import json
from uuid import uuid4

import pytest

from reflexio_agent.configuration import settings
from reflexio_agent.context import related
from reflexio_agent.core import engine
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.sessions import Session, change_session
from reflexio_agent.interfaces.terminal import read_attachment

pytestmark = pytest.mark.unit


@pytest.fixture
def chat(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    return Session(str(uuid4()))


def turn(s, message, *, status="complete", recall=True):
    run = str(uuid4())
    s.add(run, "started", {} if recall else {"command": "/tune"})
    event = s.add(run, "user", message)
    s.add(run, "assistant", "Japan trip assistant guess")
    s.add(run, "finished", status)
    return event


def test_new_correction_beats_full_set_of_pins(chat):
    source = Session(str(uuid4()))
    pins = []
    for i in range(4):
        row = turn(source, f"Acorn old decision {i}")
        pins.append([source.id, row["id"], related.digest(row["data"])])
    latest = turn(source, "Correction. Acorn retries take 365 days.")
    selected = related.related(chat, "Acorn retries", pinned=pins)
    assert len(selected) == 4 and selected[0]["message"] == latest["id"]


def test_passages_and_lifetime(chat):
    source = Session(str(uuid4()))
    turn(source, "Japan trip failed", status="cancelled")
    turn(source, "Japan trip excluded", recall=False)
    turn(source, "Work spec: Copper Finch")
    msg = turn(source, "Draft specs. For my Japan trip choose hotels near Kyoto station.")
    turn(chat, "Japan trip current")
    prompt = "Japan trip hotels"
    result = json.dumps(related.related(chat, prompt))
    assert str(msg["id"]) in result and source.id in result and "Kyoto" in result
    for other in ["failed", "excluded", "guess", "Copper", "specs", "current"]:
        assert other not in result

    assert related.related(chat, "hotels")
    change_session(source.id, "archive")
    assert "Kyoto" not in str(related.related(chat, prompt))
    change_session(source.id, "unarchive")
    assert "Kyoto" in str(related.related(chat, prompt))
    change_session(source.id, "delete")
    assert "Kyoto" not in str(related.related(chat, prompt))


def test_exclude_inline_files_and_questions(chat, tmp_path):
    source = Session(str(uuid4()))
    path = tmp_path / "notes"
    path.write_text("Japan trip hotel near Kyoto station")
    body, _ = read_attachment(path)
    turn(source, "Review these notes" + body)
    turn(source, "Japan trip hotel in Tokyo?")
    turn(source, "東京旅行？大阪旅行。")
    assert not related.related(chat, "Japan trip")
    assert not related.related(chat, "東京")
    assert related.related(chat, "大阪")[0]["excerpt"] == "大阪旅行。"


def test_bounded_matching(chat, monkeypatch):
    source = Session(str(uuid4()))
    turn(source, "東京旅行" + "x" * 600)
    for i in range(6):
        turn(source, f"東京旅行 Hotel {i}")
    turn(source, "東京旅行 Hotel 5")
    with source.log.open("ab") as stream:
        stream.write(b"partial")
    monkeypatch.setattr(related, "TAIL", source.log.stat().st_size - 10)
    (chat.path.parent / "unrelated").mkdir()
    bad = Session(str(uuid4()))
    bad.log.write_text("bad json\n")
    link = Session(str(uuid4()))
    link.log.symlink_to(source.log)
    result = json.dumps(related.related(chat, "東京旅行 hotel"))
    assert result.count("Hotel") == 4 and result.count("Hotel 5") == 1
    assert "Hotel 0" not in result and link.id not in result
    assert not related.related(chat, "other topic")


@pytest.mark.integration
def test_run_recall_is_scoped(chat, monkeypatch):
    captured = []

    def ask(self, messages, purpose, **kwargs):
        if purpose == "chat":
            captured.append(str(messages))
            if len(messages) == 3 and "hotel" in messages[-1]["content"]:
                return {"tool": "search_chats", "args": {"query": "Japan trip"}}
        return {"reply": "ok"}

    monkeypatch.setattr(engine.Requests, "ask", ask)
    access = Capabilities(chat_recall=True)

    def request(s, text, caps=access, enabled=True, **extra):
        s.set_title("test")
        engine.run(
            s,
            text,
            secret="local-placeholder",
            config=settings({"calls": 2, "chat_recall": enabled}),
            capabilities=caps,
            **extra,
        )
        assert s.events()[-1]["data"] == "complete"
        return captured[-1]

    def fresh():
        return Session(str(uuid4()))

    request(chat, "Japan trip work document", document="plan.txt", document_size=8)
    request(chat, "Japan trip to Kyoto")
    query = "Which hotel did I prefer?"
    assert "Kyoto" not in request(fresh(), query, access.delegated())
    assert "Kyoto" not in request(fresh(), query, enabled=False)
    assert "Kyoto" not in request(fresh(), "What about the Japan trip?")
    current = fresh()
    context = request(current, query)
    assert "Kyoto" in context and "work document" not in context
    assert "Kyoto" not in current.log.read_text() and chat.id in current.log.read_text()
    with pytest.raises(ValueError):
        related.related(current, "the")


def test_recall_prefers_correction_and_excludes_attachment_turns(chat):
    source = Session(str(uuid4()))
    for run in ["plain", "file"]:
        source.add(run, "started", {})
        source.add(run, "user", "The orchard meeting is on Monday.")
        if run == "file":
            source.add(run, "document_attachment", {"name": "agenda.md"})
        source.add(run, "direction", "The orchard meeting is on Tuesday.")
        source.add(run, "direction", "Actually Wednesday.")
        source.add(run, "direction", "Use Lyon as the venue.")
        source.add(run, "finished", "complete")
    assert len(list(related.messages(source.log))) == 1
    for query in ("orchard Tuesday", "Lyon venue", "orchard Monday"):
        [result] = related.related(chat, query)
        assert "Actually Wednesday." in result["excerpt"]
        assert "Use Lyon as the venue." in result["excerpt"]
        assert len(result["excerpt"]) <= 500

    source.add("long", "started", {})
    source.add("long", "user", "Superseded Boston plan. " + "x" * 500)
    source.add("long", "direction", "Visit Paris.")
    source.add("long", "finished", "complete")
    assert not related.related(chat, "Boston")
    assert related.related(chat, "Paris")[0]["excerpt"] == "Visit Paris."
