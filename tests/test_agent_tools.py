import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest

from reflexio_agent.components import apply, propose, target
from reflexio_agent.context import Catalog
from reflexio_agent.context.search import search_catalog
from reflexio_agent.core import engine
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import shared
from reflexio_agent.models import anthropic, chatgpt
from reflexio_agent.skills import metadata
from reflexio_agent.subagents import assignment
from reflexio_agent.workflows import steps


@pytest.mark.integration
def test_component_library_and_agent_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    skill = "---\nname: glossary\ndescription: Project terminology\n---\nRead terms.txt"
    entries = {
        "skills": ("glossary", skill),
        "workflows": ("weekly", '["Collect", "Summarize"]'),
        "memory": ("format", "Prefer short replies"),
        "tools": ("count", "wc -l"),
        "subagents": ("editor", "Edit for clarity"),
    }
    for kind, (name, body) in entries.items():
        identity = propose(kind, name, body, [])
        shared.send(session, "/show " + identity)
        assert json.loads(session.events()[-1]["data"])["body"] == body
        shared.send(session, "/candidates")
        assert f"{kind}/{name}" in session.events()[-1]["data"]
        shared.send(session, "/apply " + identity)
        assert target(kind, name).read_text() == body
    (tmp_path / "tools" / "generated.json").write_text('{"script":"pwd","parameters":[]}')
    shared.send(session, "/library")
    assert "skills/glossary" in session.events()[-1]["data"]
    assert "tools/generated.json" in session.events()[-1]["data"]
    shared.send(session, "/candidates")
    assert "tools/count" not in session.events()[-1]["data"]
    assert "workflows/weekly" not in session.events()[-1]["data"]
    target("skills", "glossary").with_name("terms.txt").write_text("Term definitions")
    catalog = Catalog.load()
    assert "Project terminology" in catalog.retrieve("glossary")
    requests = SimpleNamespace(
        config={"otlp_endpoint": ""}, check=lambda: None, image=None, demo=True, left=4
    )
    browser = Mock()
    browser.act.return_value = ("Example page", b"screen")
    env = engine.Environment(
        session, lambda kind, data: session.add("test", kind, data), requests, browser, catalog
    )

    def execute(tool, **args):
        return env.execute({"tool": tool, "args": args})["result"]

    assert (
        execute("read", kind="skills", name="glossary", resource="terms.txt") == "Term definitions"
    )
    assert "error" in execute("read", kind="skills", name="glossary", resource="missing")
    assert execute("read", kind="memory", name="format") == "Prefer short replies"
    assert "skills/glossary" in execute("search", query="glossary")
    result = execute("browser")
    assert isinstance(result, dict) and result["page"] == "Example page"
    assert requests.image == b"screen"
    # A failed navigation or click reaches the model as an observation, not a failed turn.
    from playwright.sync_api import Error as PlaywrightError

    browser.act.side_effect = PlaywrightError(
        "Page.goto: net::ERR_FAILED at http://127.0.0.1:1/\nCall log:\n  - navigating"
    )
    assert execute("browser") == {
        "error": "Browser action failed: Page.goto: net::ERR_FAILED at http://127.0.0.1:1/. "
        "Inspect the page before retrying."
    }
    browser.act.side_effect = None
    shell = Mock(return_value={"returncode": 0})
    monkeypatch.setattr(engine, "shell", shell)
    assert execute("run_tool", name="count") == {"returncode": 0}
    shell.assert_called_once_with(tmp_path / ".internal/workspaces" / session.id, "wc -l")
    monkeypatch.setattr(engine, "invoke", lambda child, task, context: task.splitlines()[0])
    assert execute("workflow", name="weekly") == ["Collect", "Summarize"]
    assert execute("delegate", name="editor", task="Proofread") == ["Proofread"]
    assert "error" in execute("unknown")


@pytest.mark.integration
@pytest.mark.parametrize(
    "tool,args",
    [
        ("delegate", {"instructions": "Summarize the file", "task": "Summarize"}),
        ("workflow", {"steps": ["Collect", "Summarize"]}),
    ],
)
def test_inline_assignments_copy_and_remove_workspace(tmp_path, monkeypatch, tool, args):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    env = engine.Environment(session, Mock(), Mock(left=3), Mock(), Catalog.load())
    source = env.workspace if tool == "delegate" else env.workspace.with_suffix(".previous")
    source.mkdir(parents=True)
    (source / "source.txt").write_text("original")
    children = []

    def invoke(child, task, context):
        assert child.requests.left == 2
        assert (child.workspace / "source.txt").read_text() == "original"
        if children:
            assert (child.workspace / "scratch.txt").read_text() == "temporary"
        (child.workspace / "scratch.txt").write_text("temporary")
        children.append(child)
        return task.splitlines()[0]

    monkeypatch.setattr(engine, "invoke", invoke)
    result = env.dispatch(tool, args, "")
    assert result == (["Summarize"] if tool == "delegate" else args["steps"])
    assert not children[0].workspace.exists()
    assert list(source.iterdir()) == [source / "source.txt"]


@pytest.mark.unit
@pytest.mark.parametrize("body", ["", "---\nname: other\n---", "---\nname: glossary\n---"])
def test_skill_requires_matching_name_and_description(body):
    with pytest.raises(ValueError):
        metadata("glossary", body)


@pytest.mark.unit
@pytest.mark.parametrize("value", [[], [" "], "weekly", ["repeat"] * 21])
def test_invalid_workflow(value):
    with pytest.raises(ValueError, match="step instructions"):
        steps(json.dumps(value))


@pytest.mark.integration
def test_catalog_skips_incomplete_and_oversized_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    for name, body in [("pending", "No metadata yet"), ("large", "x" * 200001)]:
        path = target("skills", name)
        path.parent.mkdir(parents=True)
        path.write_text(body)
    assert Catalog.load().entries == {}
    with pytest.raises(ValueError, match="body"):
        propose("memory", "empty", "", [])
    with pytest.raises(ValueError, match="name"):
        target("unknown", "example")
    identity = propose("memory", "note", "Hello", [])
    apply(identity)
    apply(propose("memory", "note", None, []))
    assert not target("memory", "note").exists()


@pytest.mark.unit
def test_anthropic_multimodal_messages_and_stream_events():
    text = {"type": "text", "text": "Describe"}
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,YQ=="}}
    messages = [{"role": "user", "content": [text, image]}]
    blocks = anthropic.payload("test", messages)["messages"][0]["content"]
    assert blocks == [
        text,
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "YQ=="}},
    ]
    image["image_url"] = {"url": "https://example.org/image.png"}
    with pytest.raises(ValueError, match="inline image"):
        anthropic.payload("test", messages)
    assert anthropic.chunk(
        {"type": "message_start", "message": {"usage": {"input_tokens": 2}}}
    ) == ("", {"input_tokens": 2})
    assert anthropic.chunk({"type": "ping"}) == ("", {})
    with pytest.raises(RuntimeError, match="stream error"):
        anthropic.chunk({"type": "error"})
    with pytest.raises(ValueError, match="output limit"):
        anthropic.chunk({"type": "message_delta", "delta": {"stop_reason": "max_tokens"}})


@pytest.mark.unit
def test_chatgpt_multimodal_messages_and_failed_stream_events():
    text = {"type": "text", "text": "Describe"}
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,YQ=="}}
    messages = [
        {"role": "system", "content": "Be brief"},
        {"role": "user", "content": [text, image]},
    ]
    body = chatgpt.payload("test", messages, effort="low")
    assert body["instructions"] == "Be brief"
    assert body["reasoning"] == {"effort": "low"}
    assert body["input"] == [
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": "Describe"},
                {"type": "input_image", "image_url": "data:image/png;base64,YQ=="},
            ],
        }
    ]
    for kind in ("response.failed", "response.incomplete", "error"):
        with pytest.raises(RuntimeError, match="failed or was incomplete"):
            chatgpt.chunk({"type": kind})


@pytest.mark.unit
@pytest.mark.parametrize("task", ["", "   ", None, ["Proofread"]])
def test_delegation_requires_task_text(task):
    with pytest.raises(ValueError, match="needs instructions"):
        assignment("Proofread", task)
    assert assignment("Proofread", "Fix typos") == ("Proofread", ["Fix typos"])


@pytest.mark.integration
def test_full_text_retrieval_by_name_and_body(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    note = tmp_path / "memory" / "food-preferences.md"
    note.parent.mkdir(parents=True)
    note.write_text("General preferences. " * 60 + "\n\nI like kimchi soup.")
    skill = "---\nname: cooking\ndescription: Kitchen procedures\n---\nFerment cabbage."
    apply(propose("skills", "cooking", skill, []))
    catalog = Catalog.load()
    assert "food-preferences" in catalog.retrieve("preferences")
    assert "kimchi soup" in catalog.retrieve("kimchi")
    assert "skills/cooking" in catalog.retrieve("fermenting")
    assert "skills/cooking" in catalog.retrieve("cabbage")
    assert catalog.retrieve("nonexistent") == ""


@pytest.mark.integration
def test_memory_extraction_preserves_newer_edits(tmp_path, monkeypatch):
    from reflexio_agent.components import digest, save_memory

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    save_memory("food", "Likes sushi.", None)
    base = digest("Likes sushi.")
    save_memory("food", "Likes sushi and tofu.", base)
    with pytest.raises(ValueError, match="changed"):
        save_memory("food", "Likes soup.", base)
    assert target("memory", "food").read_text() == "Likes sushi and tofu."
    assert base is not None
    assert (
        tmp_path / ".internal/history" / "memory" / "food" / (base + ".md")
    ).read_text() == "Likes sushi."


@pytest.mark.unit
def test_search_without_sqlite_fts(monkeypatch):
    import sqlite3

    db = Mock()
    db.execute.side_effect = sqlite3.OperationalError("no such module: fts5")
    monkeypatch.setattr(sqlite3, "connect", lambda _: db)
    catalog = Catalog({("memory", "food"): "Likes sushi."}, {})
    assert "Likes sushi" in catalog.retrieve("sushi")
    assert catalog.retrieve("unmatched") == ""


@pytest.mark.integration
def test_extraction_updates_only_visible_notes_with_user_evidence(tmp_path, monkeypatch):
    from reflexio_agent.conversation_learning import InvalidLearningResponse, extract

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    apply(propose("memory", "large", "A" * 19000, []))
    apply(propose("memory", "food", "Sushi", []))
    catalog = Catalog.load()
    evidence = [
        {"id": "u", "kind": "user", "data": "Forget sushi."},
        {"id": "t", "kind": "tool_result", "data": "Example"},
    ]
    requests = Mock()
    change = {"kind": "memory", "name": "food", "body": None, "sources": ["u"]}
    for invalid in ({**change, "sources": ["t"]}, {**change, "name": "large"}):
        requests.ask.return_value = {"changes": [invalid]}
        with pytest.raises(InvalidLearningResponse):
            extract(evidence, requests, catalog, offline=True)
    assert target("memory", "food").read_text() == "Sushi"
    requests.ask.return_value = {"changes": [change]}
    assert extract(evidence, requests, catalog, offline=True) == [
        {"memory": "food", "removed": True}
    ]
    assert not target("memory", "food").exists()
    assert (
        next((tmp_path / ".internal/history" / "memory" / "food").glob("*.md")).read_text()
        == "Sushi"
    )
    assert catalog.retrieve("!!!") == ""
    with pytest.raises(ValueError, match="text query"):
        catalog.retrieve(None)


@pytest.mark.unit
@pytest.mark.parametrize(
    "rewritten",
    [None, "", "x" * 301, httpx.ReadTimeout("test"), KeyError("delta"), AttributeError()],
)
def test_search_rewrite_falls_back_to_original(rewritten):
    catalog = Catalog({("memory", "preference"): "Use metric units."}, {})
    ask = Mock(return_value={"query": rewritten})
    if isinstance(rewritten, Exception):
        ask.side_effect = rewritten
    requests = Mock(demo=False, left=4, ask=ask)
    assert "Use metric units." in search_catalog(catalog, requests, "metric")
    ask.assert_called_once()
    ask.side_effect = InterruptedError("cancelled")
    with pytest.raises(InterruptedError):
        search_catalog(catalog, requests, "metric")


@pytest.mark.unit
def test_search_rewrite_skips_empty_inputs_and_reserves_a_reply():
    catalog = Catalog({("memory", "preference"): "Use metric units."}, {})
    requests = Mock(demo=False, left=4)
    assert search_catalog(Catalog({}, {}), requests, "metric") == ""
    assert search_catalog(catalog, requests, " ") == ""
    with pytest.raises(ValueError, match="text query"):
        search_catalog(catalog, requests, None)
    requests.left = 3
    assert "Use metric units." in search_catalog(catalog, requests, "metric")
    requests.ask.assert_not_called()


@pytest.mark.unit
def test_search_rewrite_retains_exact_matches():
    catalog = Catalog(
        {("skills", "glossary"): "Project terminology", ("skills", "dictionary"): "Word lookup"},
        {},
    )
    requests = Mock(demo=False, left=4)
    requests.ask.return_value = {"query": "dictionary " + " ".join(f"a{i}" for i in range(63))}
    assert search_catalog(catalog, requests, "skills/glossary").startswith("skills/glossary:")
    requests.ask.assert_not_called()
    assert {
        line.split(":")[0]
        for line in search_catalog(catalog, requests, "project terminology").splitlines()
    } == {
        "skills/dictionary",
        "skills/glossary",
    }


@pytest.mark.unit
def test_search_rewrite_keeps_the_excerpt_from_the_original_query():
    catalog = Catalog(
        {("memory", "orchard"): "Gate code 1234. " + "Trees. " * 200 + "Apples in September."},
        {},
    )
    requests = Mock(demo=False, left=4)
    requests.ask.return_value = {"query": "apples"}
    assert "Gate code 1234" in search_catalog(catalog, requests, "gate code")


@pytest.mark.integration
@pytest.mark.parametrize("spoken", [True, False])
def test_spoken_turn_retrieves_memory_without_an_extra_model_call(tmp_path, monkeypatch, spoken):
    from reflexio_agent.configuration import settings

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    config = settings({"provider": "openai", "base_url": "http://localhost:1234/v1"})
    path = target("memory", "project")
    path.parent.mkdir(exist_ok=True)
    path.write_text("My project codename is Buttercup.")
    purposes = []

    def ask(self, messages, purpose, **kwargs):
        if purpose == "extract":
            return {"changes": []}
        purposes.append(purpose)
        if purpose == "search_rewrite":
            return {"query": "project codename"}
        assert "Buttercup" in str(messages)
        return {"reply": "Buttercup"}

    monkeypatch.setattr(engine.Requests, "ask", ask)
    session = Session(str(uuid4()))
    engine.run(
        session,
        "What's my project codename?",
        secret="test-secret",
        config=config,
        capabilities=Capabilities(spoken_reply=spoken),
    )
    assert purposes == (["chat"] if spoken else ["search_rewrite", "chat"])
    assert any(e["kind"] == "assistant" and e["data"] == "Buttercup" for e in session.events())


@pytest.mark.integration
@pytest.mark.evaluation
def test_home_location_learned_from_followup_is_recalled_in_new_chat(tmp_path, monkeypatch):
    import json
    from concurrent.futures import ThreadPoolExecutor

    from reflexio_agent.configuration import settings

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    config = settings({"provider": "openai", "base_url": "http://localhost:1234/v1"})
    question = "What's the weather now?"
    followup = "when will the sun raise"
    clarification = "More background. " * 50 + "What city or ZIP code should I check?"
    address = "My home address is 123 Example Street, Bellingham, WA 98225."
    answer = "Bellingham is mostly clear."
    note = "Home location for local weather: Bellingham, WA 98225."
    replies = []

    def invoke(env, message, context):
        reply = (
            "Checking sunrise for Bellingham, WA 98225."
            if message == followup and note in context.knowledge
            else clarification
            if message == question
            else answer
        )
        replies.append(reply)
        return reply

    def ask(self, messages, purpose, **kwargs):
        if purpose == "search_rewrite":
            assert json.loads(messages[1]["content"])["request"] == followup
            return {"query": "home location"}
        assert purpose == "extract"
        prompt = messages[0]["content"]
        data = messages[1]["content"]
        evidence = json.loads(data.split("\nCurrent catalog:\n")[0])
        if not any(row["data"] == address for row in evidence):
            return {"changes": []}
        assert "Extract durable explicit user facts" in prompt
        assert "Home location for local weather" in prompt
        context = data.split("from the evidence above, not from this context:\n")[1]
        assert json.loads(context) == [["user", question], ["assistant", clarification[-700:]]]
        assert [row["data"] for row in evidence] == [address, answer]
        return {
            "changes": [
                {
                    "kind": "memory",
                    "name": "home-location",
                    "body": note,
                    "sources": [evidence[0]["id"]],
                }
            ]
        }

    monkeypatch.setattr(engine, "invoke", invoke)
    monkeypatch.setattr(engine.Requests, "ask", ask)
    session = Session(str(uuid4()))
    with ThreadPoolExecutor(max_workers=1) as worker:
        for text in (question, address):
            engine.run(session, text, secret="test-secret", config=config, learning_worker=worker)

    assert target("memory", "home-location").read_text() == note
    assert any(event["kind"] == "memory_updated" for event in session.events())
    assert note not in Catalog.load().retrieve(followup)
    engine.run(Session(str(uuid4())), followup, secret="test-secret", config=config)
    assert replies == [clarification, answer, "Checking sunrise for Bellingham, WA 98225."]


@pytest.mark.integration
@pytest.mark.parametrize("invocation", ["/weekly-review Plan Monday", "/skill:weekly-review"])
def test_explicit_skill_supplies_installed_instructions(tmp_path, monkeypatch, invocation):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = tmp_path / "skills/weekly-review"
    folder.mkdir(parents=True)
    body = "---\nname: weekly-review\ndescription: Review progress.\n---\nGroup tasks by project."
    (folder / "SKILL.md").write_text(body)
    captured = []

    def reply(env, message, context):
        captured.append((message, context.selected))
        return "Reviewed"

    monkeypatch.setattr(engine, "invoke", reply)
    engine.run(Session(str(uuid4())), invocation, demo=True)
    assert captured[0][0] == invocation
    assert f"User-selected skill: skills/weekly-review\n{body}" in captured[0][1]


@pytest.mark.integration
def test_personal_instructions_per_turn_and_delegation(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    path = tmp_path / "AGENTS.md"
    path.write_text("First personal preference")
    apply(propose("subagents", "editor", "Proofread", []))
    session = Session(str(uuid4()))
    seen = []
    ask = engine.Requests.ask

    def inspect(self, messages, purpose):
        if purpose == "host_review":
            assert "personal preference" not in json.dumps(messages)
            return {"decision": "allow"}
        seen.append((purpose, json.dumps(messages)))
        reply = ask(self, messages, purpose)
        if len(seen) == 1:
            path.write_text("Updated personal preference")
            return {"tool": "delegate", "args": {"name": "editor", "task": "Check spelling"}}
        return reply

    monkeypatch.setattr(engine.Requests, "ask", inspect)
    engine.run(session, "Check this", demo=True)
    assert [purpose for purpose, _ in seen] == ["chat", "chat", "chat", "extract"]
    assert all("First personal preference" in text for _, text in seen[:3])
    assert "First personal preference" not in seen[-1][1]
    engine.run(session, "Next message", demo=True)
    assert "Updated personal preference" in seen[-2][1]
    assert "First personal preference" not in seen[-2][1]
    assert "Updated personal preference" not in seen[-1][1]
    engine.run(session, "", tune=True, demo=True)
    assert all(
        "Updated personal preference" not in msg for purpose, msg in seen if purpose == "tune"
    )
    assert seen[-1][0] == "extract"  # Demo did not rate an assignment.


@pytest.mark.unit
def test_personal_instruction_file_validation(tmp_path, monkeypatch):
    from reflexio_agent.configuration.instructions import MAX_BYTES, personal_instructions

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    path = tmp_path / "AGENTS.md"
    path.write_bytes(b" \n")
    assert personal_instructions() == ""
    path.write_bytes(b"x" * (MAX_BYTES + 1))
    with pytest.raises(ValueError, match="16 KiB"):
        personal_instructions()
    path.write_bytes(b"\xff")
    with pytest.raises(ValueError, match="UTF-8"):
        personal_instructions()
    path.unlink()
    path.symlink_to(tmp_path / "other")
    with pytest.raises(ValueError, match="local text file"):
        personal_instructions()


@pytest.mark.integration
def test_named_memory_show_and_undo(tmp_path, monkeypatch):
    from reflexio_agent.components import digest, save_memory, undo

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    path = target("memory", "food-preferences")
    name = "memory/food-preferences"
    save_memory("food-preferences", "Sushi", None)
    shared.send(session, "/show " + name)
    assert session.events()[-1]["data"] == "Sushi"
    shared.send(session, "/undo " + name)
    assert not path.exists()
    shared.send(session, "/undo " + name)
    assert "No recorded" in session.events()[-1]["data"]
    path.write_text("Soup")
    save_memory("food-preferences", "Tofu", digest("Soup"))
    path.write_text("Hand edit")
    with pytest.raises(ValueError, match="changed"):
        undo(name)
    assert path.read_text() == "Hand edit"
    path.write_text("Tofu")
    undo(name)
    assert path.read_text() == "Soup"
    save_memory("food-preferences", None, digest("Soup"))
    undo(name)
    assert path.read_text() == "Soup"
    assert not (tmp_path / ".internal/learning").exists()


@pytest.mark.parametrize("installed", [False, True])
def test_interrupted_memory_write_keeps_last_successful_undo(tmp_path, monkeypatch, installed):
    from reflexio_agent import components

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    save = components.save_memory
    save("topic", "A", None)
    save("topic", "B", components.digest("A"))
    note = target("memory", "topic")
    interrupted = tmp_path / ".internal/history/memory/topic/latest.json" if installed else note
    replace = components.os.replace

    def interrupt(source, destination):
        if destination == interrupted:
            raise OSError("interrupted")
        return replace(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(components.os, "replace", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            save("topic", "C", components.digest("B"))

    assert note.read_text() == ("C" if installed else "B")
    components.undo("memory/topic")
    assert note.read_text() == ("B" if installed else "A")


def approve(*_):
    return None


# One capability enabled at a time, with text that its tool contract adds to the prompt.
CAPABILITY_CONTRACTS = [
    ("html_preview", True, "fenced rich-html"),
    ("browser_prompt", approve, "Open a URL to request host permission for a new origin."),
    ("paired_chrome", object(), "task tab in the host's signed-in Chrome profile"),
    ("host_prompt", approve, '"tool":"host_command"'),
    ("app_access", True, '"tool":"open_app"'),
    ("vault_access", True, "selected in Settings → Files"),
]


@pytest.mark.unit
@pytest.mark.parametrize(
    "field,origins",
    [
        (None, set()),
        (None, {"https://example.org"}),
        *((field, set()) for field, _, _ in CAPABILITY_CONTRACTS),
        ("browser_prompt", {"https://example.org"}),
        ("paired_chrome", {"https://example.org"}),
    ],
)
def test_tool_instructions_reflect_client_capabilities(field, origins):
    ask = Mock(return_value={"reply": "Done"})
    capabilities = Capabilities(**{k: v for k, v, _ in CAPABILITY_CONTRACTS if k == field})
    env = SimpleNamespace(
        instructions="",
        requests=SimpleNamespace(ask=ask, image=None),
        browser=SimpleNamespace(origins=origins),
        catalog=Catalog({}, {}),
        capabilities=capabilities,
        attachment=None,
    )
    assert engine.invoke(env, "Look up a page", "") == "Done"
    messages, purpose = ask.call_args.args
    assert purpose == "chat"
    assert [message["role"] for message in messages] == ["system", "user", "user"]
    assert messages[-1]["content"] == "Look up a page"
    text = messages[0]["content"]
    for name, _, contract in CAPABILITY_CONTRACTS:
        assert (contract in text) == (name == field), name
    assert "without network access" in text
    assert ("HTML preview is unavailable" in text) == (field != "html_preview")
    assert ("unavailable in this execution context" in text) == (field != "host_prompt")
    browsing = bool(origins) or field in {"browser_prompt", "paired_chrome"}
    assert ("browser(op=" in text) == browsing
    assert ("Browsing is disabled" in text) != browsing
    assert ("https://example.org" in text) == (bool(origins) and field != "paired_chrome")


@pytest.mark.unit
def test_delegated_capabilities_keep_client_formats_browser_and_notes_only():
    chrome = Mock()
    turn = Capabilities(
        html_preview=True,
        browser_prompt=approve,
        paired_chrome=chrome,
        host_prompt=approve,
        review_host=True,
        app_access=True,
        vault_access=True,
    )
    assert turn.delegated() == Capabilities(
        html_preview=True, browser_prompt=approve, paired_chrome=chrome, vault_access=True
    )
    assert Capabilities().delegated() == Capabilities()


@pytest.mark.unit
@pytest.mark.parametrize("allowed", [False, True])
def test_delegated_environment_derives_child_capabilities(tmp_path, monkeypatch, allowed):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    turn = Capabilities(
        html_preview=allowed,
        browser_prompt=approve if allowed else None,
        host_prompt=approve if allowed else None,
        review_host=allowed,
        app_access=allowed,
        vault_access=allowed,
    )
    attachment = (b"image", "Attached image")
    env = engine.Environment(
        Session(str(uuid4())),
        Mock(),
        Mock(left=2),
        Mock(),
        Catalog.load(),
        capabilities=turn,
        host_review="Review this turn",
        attachment=attachment,
        vault_root=tmp_path / "notes",
    )
    assert env.host_review == ("Review this turn" if allowed else None)
    assert env.vault_root == (tmp_path / "notes" if allowed else None)
    children = []

    def invoke(child, task, context):
        children.append(child)
        return "Done"

    monkeypatch.setattr(engine, "invoke", invoke)
    assert env.dispatch("workflow", {"steps": ["Collect"]}, "") == ["Done"]
    assert env.requests.left == 2
    [child] = children
    assert child.depth == 1
    assert child.capabilities == turn.delegated()
    assert child.host_review is None
    assert child.attachment == attachment
    assert child.vault_root == env.vault_root
    with pytest.raises(ValueError, match="Unknown tool"):
        child.dispatch("host_command", {"commands": [["uname"]]}, "")
    with pytest.raises(ValueError, match="Unknown tool"):
        child.dispatch("open_app", {"name": "Calculator"}, "")


@pytest.mark.unit
def test_large_tool_result_preserves_memory_evidence_ids():
    from reflexio_agent.conversation_learning import extract

    events = [
        {"id": "question", "kind": "user", "data": "What's the weather?"},
        {"id": "weather", "kind": "tool_result", "data": {"forecast": "x" * 40000}},
        {"id": "reply", "kind": "assistant", "data": "Clear skies."},
    ]
    requests = Mock()
    requests.ask.return_value = {"changes": []}
    assert extract(events, requests, Catalog({}, {})) == []
    prompt = requests.ask.call_args.args[0][1]["content"].split("\nCurrent catalog:")[0]
    assert len(prompt) <= 24000
    assert [row["id"] for row in json.loads(prompt)] == ["question", "weather", "reply"]


@pytest.mark.unit
def test_subagent_rejects_empty_delegated_task():
    from reflexio_agent.subagents import assignment

    with pytest.raises(ValueError, match="needs instructions"):
        assignment("Use local information", " ")


@pytest.mark.unit
def test_inline_subagent_rejects_missing_instructions():
    from reflexio_agent.subagents import assignment

    with pytest.raises(ValueError, match="assignment instructions"):
        assignment(" ", "Review changes", inline=True)


@pytest.mark.unit
def test_turn_corrections_replace_stale_actions_and_validate_location():
    from reflexio_agent.core.capabilities import Steering

    steering = Steering()
    steering.run = "this"
    assert not steering.offer("old", "stale")
    assert not steering.offer("this", " ")
    assert not steering.offer("this", "x" * 2001)
    assert steering.offer("this", "Look at the screenshot")
    caps = Capabilities(steering=steering, html_preview=True)
    assert caps.delegated().steering is None

    def ask(messages, purpose):
        if messages[-1]["content"] == "Look at the screenshot":
            assert steering.offer("this", "Just point")
            return {"tool": "open_app", "args": {}}
        assert messages[-1]["content"] == "Just point"
        return {"reply": "Here", "point": [75, 25]}

    env = SimpleNamespace(
        depth=0,
        instructions="",
        requests=SimpleNamespace(ask=ask, image=None, left=3),
        browser=SimpleNamespace(origins=set()),
        catalog=Catalog({}, {}),
        capabilities=caps,
        attachment=(b"\x89PNG\r\n\x1a\n", "Selection"),
        event=Mock(),
        session=Mock(),
        host_review="Help me",
    )
    assert engine.invoke(env, "Help me", "") == "Here"
    assert env.event.call_args_list[-1].args == ("guide", [75, 25])
    assert env.host_review.endswith("Just point")
    env.requests.ask = lambda *_: {"reply": "Table 3", "box": [100, 200, 600, 400]}
    assert engine.invoke(env, "Circle it", "") == "Table 3"
    assert env.event.call_args_list[-1].args == ("guide", [35, 30, 50, 20])
    for invalid in ([1, 2, 1, 4], [False, 1, 4, 9], [1, 1, 1010, 12], "1234", [3, 4]):
        assert engine.guidance({"box": invalid}) is None
    assert not steering.offer("this", "late")
    env.requests.ask = lambda *_: {"reply": "Unknown", "point": [-1, True]}
    env.event.reset_mock()
    assert engine.invoke(env, "Where?", "") == "Unknown"
    env.event.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize("view", ["browser", "drag", "scroll"])
def test_corrected_decision_keeps_tool_frame_until_accepted(view):
    from reflexio_agent.core.capabilities import Steering

    steering = Steering()
    steering.run = "run"
    frames = []

    def ask(messages, purpose):
        frames.append([m["content"] for m in messages if isinstance(m["content"], list)])
        if len(frames) == 2:
            assert steering.offer("run", "Describe the right side instead")
        if len(frames) == 3:
            assert messages[-1]["content"] == "Describe the right side instead"
        return (
            {"reply": "Done"}
            if len(frames) == 4
            else {"tool": "browser" if view == "browser" else "computer", "args": {}}
        )

    def execute(action):
        if len(frames) == 1:
            env.requests.image = b"\x89PNG\r\n\x1a\n" if view == "browser" else env.computer.image
        return "window"

    env = SimpleNamespace(
        depth=0,
        instructions="",
        requests=SimpleNamespace(ask=ask, image=None, left=6),
        browser=SimpleNamespace(origins=set()),
        catalog=Catalog({}, {}),
        capabilities=Capabilities(steering=steering, app_access=True),
        computer=SimpleNamespace(
            image=b"\x89PNG\r\n\x1a\nsource",
            frame=Mock(),
            drop_target=(
                SimpleNamespace(
                    frame=SimpleNamespace(token="dest", image=b"\x89PNG\r\n\x1a\ndestination")
                )
                if view == "drag"
                else None
            ),
            before_scroll=b"\x89PNG\r\n\x1a\nprevious",
        ),
        attachment=None,
        event=Mock(),
        session=Mock(),
        host_review=None,
        execute=execute,
    )
    assert engine.invoke(env, "Look", "") == "Done"
    assert frames[1] == frames[2]
    assert frames[2][0][0]["text"].startswith("Tool observation:")
    assert frames[2][0][1]["type"] == "image_url"
    assert len(frames[2][0]) == (2 if view == "browser" else 4)
    if view == "drag":
        assert "to_frame=dest" in frames[2][0][2]["text"]
        assert frames[2][0][3] == engine.image_part(env.computer.drop_target.frame.image)
    if view == "scroll":
        assert "comparison only" in frames[2][0][2]["text"]
        assert frames[2][0][1] == engine.image_part(env.computer.image)
        assert frames[2][0][3] == engine.image_part(env.computer.before_scroll)
    assert not frames[3]


@pytest.mark.unit
def test_redirect_reserves_budget_for_invalid_response_recovery(monkeypatch):
    from reflexio_agent.core.capabilities import Steering
    from reflexio_agent.models import InvalidProviderReply, Requests

    steering = Steering()
    steering.run = "current"
    assert steering.offer("current", "Already queued")
    requests = Requests({"provider": "openai", "base_url": "", "calls": 2}, Mock(), Mock())

    def ask_once(messages, purpose, **kwargs):
        requests.left -= 1
        assert not steering.offer("current", "Too late")
        if requests.left:
            assert messages[-1]["content"] == "Already queued"
            raise InvalidProviderReply()
        return {"reply": "Recovered"}

    monkeypatch.setattr(requests, "_ask_once", ask_once)
    env = SimpleNamespace(
        depth=0,
        instructions="",
        requests=requests,
        browser=SimpleNamespace(origins=set()),
        catalog=Catalog({}, {}),
        capabilities=Capabilities(steering=steering),
        attachment=None,
        event=Mock(),
        session=Mock(),
        host_review=None,
    )
    assert engine.invoke(env, "Question", "") == "Recovered"
    assert requests.left == 0


@pytest.mark.unit
def test_live_companion_refreshes_each_decision():
    turn = Mock()
    turn.share.app = "TextEdit"
    turn.tracking.return_value = nullcontext()
    png = b"\x89PNG\r\n\x1a\n"
    turn.views.side_effect = [[(300, png + b"0"), (0, png + b"1")], [(0, png + b"2")]]
    ask = Mock(side_effect=[{"tool": "computer", "args": {}}, {"reply": "Here", "point": [20, 30]}])
    env = SimpleNamespace(
        depth=0,
        instructions="",
        requests=SimpleNamespace(ask=ask, image=None, left=6),
        browser=SimpleNamespace(origins=set()),
        catalog=Catalog({}, {}),
        capabilities=Capabilities(html_preview=True, live=turn),
        computer=Mock(frame=None),
        attachment=None,
        event=Mock(),
        session=Mock(),
        host_review=None,
        execute=Mock(return_value="window"),
    )
    assert env.capabilities.delegated().live is None
    assert engine.invoke(env, "Look", "") == "Here"
    frames = [
        [m["content"] for m in call.args[0] if isinstance(m["content"], list)]
        for call in ask.call_args_list
    ]
    assert list(map(len, frames)) == [1, 1]
    assert "300 ms ago" in frames[0][0][0]["text"]
    assert "Current" in frames[0][0][2]["text"]
    assert len(frames[1][0]) == 3
    assert '"box"' in frames[1][0][-1]["text"]
    assert frames[0] != frames[1]
    turn.mark.assert_called_once_with([20, 30])
    assert all(call.args[0] != "guide" for call in env.event.call_args_list)


@pytest.mark.unit
def test_browser_control_replaces_pending_click_and_forces_fresh_decision():
    from reflexio_agent.interfaces.browser_requests import BrowserRequests

    offers = BrowserRequests()
    caps = Capabilities(
        remote_browser=True, browser_offer=lambda site: offers.offer("chat", "phone", site)
    )

    def ask(messages, purpose):
        if "fresh observation" in str(messages[-1]):
            return {"reply": "Already done"}
        item = offers.available("chat", "phone")
        assert item and offers.take("chat", "phone", item["token"])
        return {"tool": "browser", "args": {"op": "click", "ref": "e2"}}

    env = SimpleNamespace(
        depth=0,
        instructions="",
        requests=SimpleNamespace(ask=ask, image=None, left=3),
        browser=SimpleNamespace(origins=set(), target=SimpleNamespace(site="https://example.org")),
        judge=SimpleNamespace(mode="standard"),
        catalog=Catalog({}, {}),
        capabilities=caps,
        attachment=None,
        event=Mock(),
        session=Mock(),
        host_review=None,
        execute=Mock(return_value={"result": {"page": "fresh observation"}}),
    )
    assert engine.invoke(env, "Add one sample", "") == "Already done"
    env.execute.assert_called_once_with({"tool": "browser", "args": {"op": "verify"}})
    assert offers.available("chat", "phone") is None


@pytest.mark.integration
def test_correction_after_action_selected_blocks_pending_write(tmp_path, monkeypatch):
    from reflexio_agent.core.capabilities import Steering
    from reflexio_agent.tools import vault

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root is not None
    steering = Steering()
    steering.run = "turn"

    def event(kind, data):
        if kind == "tool_started":
            assert steering.offer("turn", "Wait, cancel that.")
        return {"id": str(uuid4())}

    requests = SimpleNamespace(check=steering.check_action, config={"otlp_endpoint": ""})
    env = engine.Environment(
        Session(str(uuid4())),
        event,
        requests,
        SimpleNamespace(origins=set()),
        Catalog({}, {}),
        vault_root=root,
        capabilities=Capabilities(steering=steering, vault_access=True),
    )
    env.execute(
        {"tool": "vault", "args": {"op": "create", "path": "Friday.md", "content": "Friday"}}
    )
    assert not (root / "Friday.md").exists()
    assert steering.take() == ["Wait, cancel that."]
    assert not steering.executing
