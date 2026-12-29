from uuid import uuid4

import pytest

from reflexio_agent import memory
from reflexio_agent.components import digest, save_memory, target
from reflexio_agent.context import Catalog
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import run
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import profile
from reflexio_agent.models import Requests

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))


@pytest.mark.evaluation
def test_learning_projects_personal_topics_across_chats(monkeypatch):
    prompts = []

    def ask(self, messages, purpose):
        if purpose == "chat":
            prompts.append(messages[1]["content"])
            return {"reply": "Thanks."}
        if purpose == "extract":
            if "garden" in messages[1]["content"] and len(prompts) == 1:
                return {
                    "changes": [
                        {
                            "kind": "memory",
                            "name": "garden",
                            "sources": ["e1"],
                            "body": "# Interests\nI grow garden herbs.",
                        }
                    ]
                }
        return {"changes": []}

    monkeypatch.setattr(Requests, "ask", ask)
    session = Session(str(uuid4()))
    run(session, "I grow garden herbs.", demo=True)
    (item,) = profile.read()["records"]
    assert item["sessions"] == [session.id]
    assert item["section"] == "Interests" and item["text"] == "I grow garden herbs."
    profile.update(dict(action="identity", name="Mira", revision="absent"))
    run(Session(str(uuid4())), "Hello", demo=True)
    assert "Mira" not in prompts[-1] and "herbs" not in prompts[-1]
    run(Session(str(uuid4())), "What herbs grow in my garden?", demo=True)
    assert "garden herbs" in prompts[-1] and "# Interests" not in prompts[-1]
    erased = profile.update(dict(action="forget", key="garden", revision=item["revision"]))
    restored = profile.update(dict(action="undo", **erased["undo"]))
    assert restored["records"][0]["sessions"] == [session.id]
    (session.path / "deleted").touch()
    assert profile.read()["records"][0]["sessions"] == []


def test_profile_view_is_disposable_and_edits_are_reversible(tmp_path):
    assert profile.read(badge=True)["name"] == ""
    data = profile.update({"action": "identity", "name": "Linh", "revision": "absent"})
    assert profile.read(badge=True)["name"] == "Linh"
    assert target("memory", "display-name").read_text() == "Linh"
    with pytest.raises(profile.Conflict):
        profile.update({"action": "identity", "name": "Stale", "revision": "absent"})
    data = profile.update({"action": "identity", "name": "", "revision": data["revision"]})
    profile.update({"action": "undo", **data["undo"]})
    assert profile.read()["name"] == "Linh"
    result = profile.update(dict(action="add", section="Work", text="I teach English."))
    (record,) = result["records"]
    path = target("memory", record["key"])
    assert path.read_text() == "# Work\n\nI teach English."
    original = path.read_bytes()
    hidden = profile.update(dict(action="hide", **result["undo"]))
    assert not hidden["records"][0]["visible"] and path.read_bytes() == original
    assert "English" not in (tmp_path / ".internal/state/profile-view.json").read_text()
    assert profile.update(dict(action="show", **result["undo"]))["records"][0]["visible"]
    (tmp_path / ".internal/state/profile-view.json").unlink()
    edited = profile.update(
        dict(action="edit", section="Work", text="I teach Spanish.", **result["undo"])
    )
    assert "Spanish" in Catalog.load().entries["memory", record["key"]]
    restored = profile.update(dict(action="undo", **edited["undo"]))
    assert path.read_bytes() == original
    with pytest.raises(profile.Conflict):
        profile.update(dict(action="forget", **result["undo"]))
    forgotten = profile.update(
        dict(action="forget", key=record["key"], revision=restored["records"][0]["revision"])
    )
    assert not path.exists()
    assert not forgotten["records"]
    assert (
        profile.update(dict(action="undo", **forgotten["undo"]))["records"][0]["text"]
        == record["text"]
    )


def test_unclassified_memory_and_invalid_changes():
    save_memory("port", "The local port is 8000.", None)
    (item,) = profile.read()["records"]
    assert not item["visible"]
    assert profile.update(dict(action="show", key="port", revision=item["revision"]))["records"][0][
        "visible"
    ]
    for args in (
        dict(action="hide", key="../bad"),
        dict(action="edit", key="port", text="ok"),
        dict(action="add", section="A\nB", text="x"),
        dict(action="add", text=" "),
        dict(action="identity", name="A\nB"),
        dict(action="hide", key="missing"),
        dict(action="add", section="Test", text="x" * 50000),
        dict(action="unknown"),
    ):
        with pytest.raises(ValueError):
            profile.update(args)
    save_memory("port", "Port changed", digest("The local port is 8000."))
    with pytest.raises(profile.Conflict):
        profile.update(dict(action="undo", key="port", revision=item["revision"]))
    with pytest.raises(profile.Conflict):
        profile.update(dict(action="show", key="port", revision=item["revision"]))
    assert target("memory", "port").read_text() == "Port changed"


def test_photo_change_checks_the_viewed_photo_before_changing_the_name():
    image = "data:image/png;base64,iVBORw0KGgo="
    before = profile.read()["photoRevision"]
    profile.update(dict(action="identity", avatar=image, photoRevision=before))
    with pytest.raises(profile.Conflict):
        profile.update(
            dict(action="identity", avatar="", photoRevision=before, name="Ada", revision="absent")
        )
    assert profile.read()["name"] == ""
    with pytest.raises(ValueError):
        profile.update(dict(action="identity", avatar="x"))
    save_memory("project", "x" * 200, None)
    assert len(profile.read()["records"][0]["text"]) == 180


@pytest.mark.evaluation
def test_header_is_not_evidence_for_a_fact():
    evidence = {
        "u": dict(kind="user", data="I like hiking."),
        "r": dict(kind="assistant", data="I swim."),
    }
    for name, body in [
        ("display-name", "Ada"),
        ("sports", "# Hiking\nI swim."),
        ("activity", "# Hiking"),
    ]:
        assert not memory.save_change(name, body, ["u"], evidence, {})
    assert not profile.read()["records"]
    assert memory.asks_to_forget("Forget I like hiking.", "sports", "# Interests\nI like hiking.")


@pytest.mark.evaluation
def test_display_name_accepts_a_heading_but_only_uses_the_users_words():
    from unittest.mock import Mock

    from reflexio_agent.conversation_learning import extract

    model = Mock()
    model.ask.return_value = {
        "changes": [
            dict(kind="memory", name="display-name", sources=["u"], body="# About you\nKai")
        ]
    }
    extract([dict(kind="user", id="u", data="My name is Kai.")], model, Catalog.load())
    assert profile.read(badge=True)["name"] == "Kai"


def test_transient_index_failure_preserves_undo_without_repeating_the_write(monkeypatch):
    from reflexio_agent.components import revisions

    original = revisions.observe
    failed = False

    def observe(kind, name, body, **options):
        nonlocal failed
        if body and not failed and options.get("origin") == "manual":
            failed = True
            raise OSError("Temporary indexing failure")
        return original(kind, name, body, **options)

    monkeypatch.setattr(revisions, "observe", observe)
    result = profile.update(dict(action="add", section="Travel", text="I take the train."))
    assert failed
    (item,) = result["records"]
    assert item["revision"] == result["undo"]["revision"]
    noop = profile.update(
        dict(action="edit", **result["undo"], section="Travel", text=item["text"])
    )
    assert noop["undo"] is None
    assert not profile.update(dict(action="undo", **result["undo"]))["records"]


def test_queued_profile_changes_recheck_access_under_each_lock():
    saved = profile.update(dict(action="add", text="Keep this memory.", section="Work"))
    original = profile.read()
    for action in ("hide", "forget", "undo"):
        for allowed_calls in (0, 1):

            def authorize():
                nonlocal allowed_calls
                if not allowed_calls:
                    raise PermissionError
                allowed_calls -= 1

            with pytest.raises(PermissionError):
                profile.update(dict(action=action, **saved["undo"]), authorize=authorize)
            assert profile.read() == original


def test_name_in_workspace_chat_uses_only_current_memory(monkeypatch, tmp_path):
    prompts = []

    def ask(self, messages, purpose):
        if purpose == "chat":
            prompts.append(messages[1]["content"])
            return {"reply": "Hello"}
        return {"changes": []}

    monkeypatch.setattr(Requests, "ask", ask)
    phone = Capabilities(remote_browser=True, workspace_interfaces=True)
    host = Capabilities(local_results=True)

    def chat(capabilities, text="Hello"):
        run(Session(str(uuid4())), text, demo=True, capabilities=capabilities)
        return prompts[-1]

    first = profile.update(dict(action="identity", name="Avery Lin", revision="absent"))
    assert "Avery Lin" in chat(phone)
    assert chat(host, "display-name").count("Avery Lin") == 1
    assert "Avery Lin" not in chat(Capabilities(remote_browser=True))
    changed = profile.update(dict(action="identity", name="Jo", revision=first["revision"]))
    message = chat(phone)
    assert "Avery Lin" not in message and '"Jo"' in message
    config = tmp_path / "config.yaml"
    config.write_text("component_modes: {memory: off}\n")
    assert '"Jo"' not in chat(host)
    config.unlink()
    profile.update(dict(action="identity", name="", revision=changed["revision"]))
    assert "memory/display-name" not in chat(phone)


def test_profile_translation_only_projects_visible_memories(monkeypatch, tmp_path):
    import json
    import subprocess

    tool = tmp_path / "translate"
    monkeypatch.setattr(profile, "_TRANSLATOR", tool)
    items = [
        dict(visible=True, section="Travel", text="I prefer trains."),
        dict(visible=False, section="Secret", text="Hidden"),
    ]
    assert profile.translations(items, "zh-Hans") == {}
    tool.touch()
    assert profile.translations(items, "unknown") == {}
    assert profile.translations([], "zh-Hans") == {}

    def run_tool(args, **options):
        assert args == [tool, "zh-Hans"]
        assert json.loads(options["input"]) == ["Travel", "I prefer trains."]
        return subprocess.CompletedProcess(args, 0, stdout='{"Travel":"旅行"}')

    monkeypatch.setattr(profile.subprocess, "run", run_tool)
    assert profile.translations(items, "zh-Hans") == {"Travel": "旅行"}
    assert items[0]["section"] == "Travel"

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("translation", 30)

    monkeypatch.setattr(profile.subprocess, "run", timeout)
    assert profile.translations(items, "zh-Hans") == {}
    assert not profile._translating.locked()
