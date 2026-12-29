from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.context.working import WorkingContext
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import Environment
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import desktop_wait
from reflexio_agent.tools import tasks, vault

pytestmark = pytest.mark.unit


@pytest.fixture
def companion(monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    def build(page, **fields):
        caps = Capabilities(
            companion=Mock(),
            task_access=True,
            chat_recall=True,
            vault_access=True,
            html_preview=True,
            working_context={"page": page, **fields},
        )
        return Environment(
            Session(str(uuid4())),
            Mock(),
            Mock(),
            Mock(),
            Mock(),
            capabilities=caps,
            vault_root=vault.selected(),
            workspace=tmp_path,
        )

    return build


def test_linked_evidence_and_scoped_task_changes(companion):
    def create(reason):
        chat = Session(str(uuid4()))
        chat.add("turn", "started", {})
        chat.add("turn", "user", "Choose Kyoto hotel for " + reason)
        chat.add("turn", "finished", "complete")
        return tasks.execute({"op": "create", "title": "Kyoto hotel"}, session=chat.id)["created"]

    first = create("the garden")
    second = create("lower prices")
    item = next(t for t in tasks.execute({"op": "list"})["items"] if t["id"] == first)
    ref = dict(id=first, revision=item["revision"])
    env = companion("tasks", **ref)
    assert "search_chats" in build_system_prompt([], env.capabilities)
    assert not env.capabilities.delegated().working_context
    assert "Kyoto hotel" in env.working.describe(Mock())
    matches = env.dispatch("search_chats", {"query": "Kyoto hotel", "scope": "all"}, "")
    assert [m["excerpt"] for m in matches] == ["Choose Kyoto hotel for the garden"]
    private = WorkingContext(replace(env.capabilities, chat_recall=False), None)
    assert "linked" not in private.describe(Mock())
    with pytest.raises(ValueError):
        private.check("search_chats", {})
    for tool, args in [
        ("computer", {"op": "apps"}),
        ("tasks", {"op": "edit", "id": second, "title": "Other"}),
        ("tasks", {"op": "edit", "fields": {"due": "2027-01-03"}}),
        ("tasks", {"op": "edit", "owner": "reflexio"}),
        ("tasks", {"op": "approve"}),
    ]:
        with pytest.raises(ValueError):
            env.dispatch(tool, args, "")
    with pytest.raises(ValueError, match="Finish editing"):
        companion("tasks", dirty=True, **ref).working.check("tasks", {"op": "delete"})
    linked = env.working.linked
    env.working.linked = "unrelated"
    with pytest.raises(InterruptedError, match="linked chat"):
        env.dispatch("search_chats", {"query": "Kyoto hotel"}, "")
    env.working.linked = linked
    env.dispatch("tasks", {"op": "edit", "due": "2027-01-03"}, "")
    assert env.dispatch("search_chats", {"query": "Kyoto hotel"}, "") == matches
    assert env.capabilities.working_context["revision"] == ref["revision"]
    with pytest.raises(ValueError, match="exact selected"):
        env.dispatch("tasks", {"op": "complete", **ref}, "")
    items = {t["id"]: t for t in tasks.execute({"op": "list"})["items"]}
    assert items[first]["due"] == "2027-01-03" and not items[second]["due"]
    external = tasks.execute({"op": "edit", "id": first, "due": "2027-01-05"})
    with pytest.raises(InterruptedError, match="task changed"):
        env.dispatch("search_chats", {"query": "Kyoto hotel"}, "")
    with pytest.raises(ValueError):
        env.dispatch("tasks", {"op": "delete"}, "")
    current = companion("tasks", id=first, revision=external["revision"])
    current.dispatch("tasks", {"op": "delete"}, "")
    assert [t["id"] for t in tasks.execute({"op": "list"})["items"]] == [second]


def test_note_updates_are_bound_to_the_open_saved_version(companion):
    root = vault.configure("create")
    assert root
    path = "Trip.md"
    original = vault.execute(root, dict(op="create", path=path, content="Draft"))
    ref = dict(path=path, scope=vault.folder_scope(root), revision=original["revision"])
    env = companion("files", **ref)
    assert "vault" in build_system_prompt([], env.capabilities)
    assert path in env.working.describe(Mock())
    assert env.dispatch("vault", dict(op="read", path=path), "")["content"] == "Draft"
    args = dict(op="update", path=path, revision=original["revision"], content="New")
    with pytest.raises(ValueError, match="Finish editing"):
        companion("files", dirty=True, **ref).working.check("vault", args)
    with pytest.raises(ValueError):
        env.dispatch("vault", {**args, "path": "Other.md"}, "")
    saved = env.dispatch("vault", args, "")
    with pytest.raises(ValueError):
        env.dispatch("vault", args, "")
    env.dispatch("vault", dict(op="create", path="Extra.md", content="Extra"), "")
    second = dict(args, revision=saved["revision"], content="Revised")
    result = env.dispatch("vault", second, "")
    assert (root / path).read_text() == "Revised"
    assert env.capabilities.working_context == {"page": "files", **ref}
    vault.execute(root, dict(args, revision=result["revision"], content="External"))
    current = env.dispatch("vault", dict(op="read", path=path), "")
    with pytest.raises(ValueError):
        env.dispatch("vault", dict(args, revision=current["revision"]), "")
    with pytest.raises(ValueError):
        env.dispatch("vault", dict(args, revision=result["revision"]), "")
    assert (root / path).read_text() == "External"
    vault.configure("disconnect")
    with pytest.raises(InterruptedError):
        env.working.check("vault", args)


def test_context_is_data_not_authority(companion):
    for page in ("settings", "dashboard"):
        env = companion(page, view="overview", summary="12 tools", password="do not include")
        context = env.working.describe(Mock())
        assert "12 tools" in context and "do not include" not in context
        assert ("/settings" in build_system_prompt([], env.capabilities)) == (page == "settings")
        with pytest.raises(ValueError):
            env.working.check("computer", {"op": "inspect"})
    with pytest.raises(ValueError, match="locked"):
        WorkingContext(replace(env.capabilities, locked_voice=True), None).check("computer", {})


def test_voice_targets_cannot_silently_follow_a_changed_document(monkeypatch):
    monkeypatch.setattr(desktop_wait, "desktop_state", lambda: "unlocked")
    call = desktop_wait.CompanionCall(SimpleNamespace(read=dict))
    key = call.request("voice-start")["key"]
    assert isinstance(key, str)
    target = SimpleNamespace(pid=10, window=23, document=b"first")
    call.target(key, target)
    call.target(key, target)
    target.document = b"next"
    with pytest.raises(InterruptedError, match="focused document"):
        call.target(key, target)
    call.target(key, target)
    with pytest.raises(InterruptedError):
        call.target(key, None)
    call.request("voice-end", key)
    assert call.document is None
