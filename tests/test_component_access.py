"""One host choice should narrow the model context, available actions and publication."""

import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from reflexio_agent.components import FILES, apply, propose, target
from reflexio_agent.components.access import ComponentAccess
from reflexio_agent.context import Catalog
from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.conversation_learning import InvalidLearningResponse, extract
from reflexio_agent.core import engine
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import task_assist

pytestmark = [pytest.mark.integration, pytest.mark.evaluation]

SKILL = "---\nname: format\ndescription: Long report\n---\nInclude the document date."
INPUT = {"id": "u", "kind": "user", "data": "Always include the document date."}
CHANGE = dict(kind="skills", name="format", body=SKILL, sources=["u"], quote=INPUT["data"])


@pytest.fixture
def modes(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    def set_modes(**values):
        (tmp_path / "config.yaml").write_text(json.dumps({"component_modes": values}))
        return ComponentAccess.current()

    return set_modes


def test_modes_filter_discovery_and_nested_calls(modes, tmp_path):
    apply(propose("skills", "format", SKILL, []))
    apply(propose("memory", "name", "Private sample", []))
    (tmp_path / "tools").mkdir(exist_ok=True)
    (tmp_path / "tools/demo.json").write_text('{"parameters":[],"script":"echo 1"}')
    access = modes(**dict.fromkeys(FILES, "off"))
    caps = Capabilities(components=access)
    assert caps.delegated().components == access
    prompt = build_system_prompt([], caps)
    for text in (
        "delegate(task",
        "workflow(either",
        "JSON connectors",
        "search(query)",
        "save_tool(",
        "propose(kind",
        "skill-name",
        "Memory changes",
    ):
        assert text not in prompt
    session = Session(str(uuid4()))
    requests = SimpleNamespace(demo=True, check=lambda: None)
    env = engine.Environment(session, Mock(), requests, Mock(), Catalog.load(), capabilities=caps)
    assert not env.catalog.entries
    assert not env.dispatch("list_tools", {}, "")
    assert not [
        r for r in env.dispatch("list_tools", {"details": True}, "") if r["source"] != "builtin"
    ]
    for name, args in [
        ("read", dict(kind="skills", name="format", resource="private.md")),
        ("read", dict(kind="memory", name="name")),
        ("delegate", {"tasks": []}),
        ("workflow", {"steps": ["start"]}),
        ("search", {"kind": "subagents", "query": ""}),
        ("save_tool", {"name": "demo"}),
        ("propose", CHANGE),
        ("run_tool", {"name": "demo", "inputs": {}}),
        ("run_tool", {"name": "python", "argv": []}),
        ("use_tool", {"name": "demo"}),
    ]:
        with pytest.raises(ValueError, match="disabled"):
            env.dispatch(name, args, "")
    access.authorize("run_tool", {"name": "python", "inputs": {"code": "result=42"}})
    with pytest.raises(ValueError, match="Memory is disabled"):
        task_assist.advise({"include_memory": True}, Mock())
    req = Mock()
    assert not extract([INPUT], req, Catalog.load())
    req.ask.assert_not_called()
    assert target("skills", "format").read_text() == SKILL


def test_use_only_excludes_learning_and_stale_writes(modes):
    apply(propose("memory", "name", "Existing fact", []))
    access = modes(memory="use", subagents="off")
    caps = Capabilities(components=access)
    assert "Search for relevant personal facts" in build_system_prompt([], caps)
    req = Mock()
    req.ask.return_value = {
        "changes": [dict(CHANGE, kind="memory", name="name", body="Changed"), CHANGE]
    }
    assert len(extract([INPUT], req, Catalog.load())) == 1
    prompt = json.dumps(req.ask.call_args.args[0])
    assert "Existing fact" not in prompt and "Allowed kinds are skills." in prompt
    assert target("memory", "name").read_text() == "Existing fact"
    assert target("skills", "format").read_text() == SKILL
    catalog = Catalog.load()
    target("skills", "format").write_text(SKILL + " Changed")
    with pytest.raises(ValueError, match="Component changed"):
        catalog.check_entry("skills", "format")
    modes(memory="use", skills="use", subagents="off")
    with pytest.raises(InterruptedError):
        access.check()
    req.reset_mock()
    assert not extract([INPUT], req, Catalog.load(), offline=True)
    assert not extract([INPUT], req, Catalog.load())
    req.ask.assert_not_called()


def test_revocation_before_commit_and_wrong_owner(modes):
    req = Mock()

    def decide(*_):
        modes(skills="off")
        return {"changes": [CHANGE]}

    req.ask.side_effect = decide
    with pytest.raises(InterruptedError, match="Component settings"):
        extract([INPUT], req, Catalog.load())
    req.ask.side_effect = None
    req.ask.return_value = {"changes": [CHANGE]}
    with pytest.raises(InvalidLearningResponse):
        extract([INPUT], req, Catalog.load())
    assert "Allowed kinds are memory." in req.ask.call_args.args[0][0]["content"]
    assert not target("skills", "format").exists()


def test_report_does_not_become_procedure_when_notes_unavailable(modes):
    modes()
    report = "工作人员听说我们去机场，建议我们到机场办理。"
    req = Mock()
    req.ask.return_value = {"reference_only": True, "changes": [dict(CHANGE, quote=report)]}
    assert not extract([dict(INPUT, data=report)], req, Catalog.load())
    assert not target("skills", "format").exists()
    assert "reference_only" in req.ask.call_args.args[0][0]["content"]
    assert req.ask.call_count == 1


def test_mixed_report_and_instruction_and_explicit_note_request(modes):
    modes()
    req = Mock()
    req.ask.return_value = {"reference_only": False, "changes": [CHANGE]}
    mixed = "We collected tickets at the side entrance. " + INPUT["data"]
    assert len(extract([dict(INPUT, data=mixed)], req, Catalog.load())) == 1
    assert "tickets" not in target("skills", "format").read_text()

    note = "Please save a note about collecting tickets."
    req.ask.return_value = {"changes": [dict(CHANGE, quote=note, kind="memory", body=note)]}
    with pytest.raises(InvalidLearningResponse):
        extract([dict(INPUT, data=note)], req, Catalog.load())
    assert not target("memory", "format").exists()


def test_host_cannot_expand_caller_access(modes, tmp_path):
    host = modes(memory="use")
    caller = ComponentAccess(frozenset({"skills", "memory"}), frozenset({"memory"}))
    access = host.within(caller)
    assert access.use == caller.use and not access.learn
    access.check()
    req = Mock()
    assert not extract([INPUT], req, Catalog.load(), access=access)
    req.ask.assert_not_called()
    # Malformed settings cannot implicitly enable learning.
    (tmp_path / "config.yaml").write_text("component_modes: false")
    assert not ComponentAccess.current().use
    with pytest.raises(InterruptedError):
        access.check()


def test_removal_while_reading_and_replacement(modes):
    modes()
    apply(propose("skills", "format", SKILL, []))
    catalog = Catalog.load()
    catalog.check_entry("skills", "format")
    path = target("skills", "format")
    path.unlink()
    with pytest.raises(ValueError, match="Component changed"):
        catalog.check_entry("skills", "format")
    assert not Catalog.load().entries
    path.write_text(SKILL + " Updated.")
    assert Catalog.load().entries["skills", "format"].endswith(" Updated.")


@pytest.mark.parametrize("directive", ["Always include the date.", "以后请在报告里加上日期。"])
def test_directive_cannot_become_a_fact_while_skills_are_off(modes, directive):
    modes(skills="off")
    req = Mock()
    req.ask.return_value = {
        "changes": [dict(CHANGE, quote=directive, kind="memory", body="Reports include dates.")]
    }
    assert not extract([dict(INPUT, data=directive)], req, Catalog.load())
    assert not target("memory", "format").exists()


def test_revocation_during_resolved_tool_review(modes, monkeypatch):
    access = modes()
    script = target("tools", "summarize")
    script.parent.mkdir(parents=True)
    script.write_text("wc -l report.txt")
    judge = Mock(mode="ask")
    judge.guard.side_effect = lambda *args, **kwargs: modes(tools="off")
    run = Mock()
    monkeypatch.setattr(engine, "shell", run)
    env = engine.Environment(
        Session(str(uuid4())),
        Mock(),
        SimpleNamespace(check=access.check),
        Mock(),
        Catalog.load(),
        capabilities=Capabilities(components=access),
        judge=judge,
    )
    with pytest.raises(InterruptedError, match="settings changed"):
        env.dispatch("run_tool", {"name": "summarize", "inputs": {}}, "")
    assert judge.guard.call_args.args[:2] == ("shell", {"script": "wc -l report.txt"})
    run.assert_not_called()
