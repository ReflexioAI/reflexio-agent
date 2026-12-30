"""Program mediation, bounds and workflow recovery with real disposable data."""

import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from reflexio_agent.components import target
from reflexio_agent.context import Catalog
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import Environment
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import program, vault
from reflexio_agent.workflows import steps

PROGRAMS = [
    {
        "code": """page = call('vault', op='list', path='Batch')
assert page['next_offset'] is None, 'Folder requires pagination'
entries = page['entries']
notes = [e['name'] for e in entries if e['type'] == 'note']
values = [int(call('vault', op='read', path='Batch/'+n)['content']) for n in notes]
result = dict(count=len(values), total=sum(values))""",
        "expect": {"count": 3},
    },
    {
        "code": """total = previous['total']
expected = int(call('vault', op='read', path='Expected.md')['content'])
result = dict(matches=total==expected, total=total)""",
        "expect": {"matches": True},
    },
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    folder = root / "Batch"
    folder.mkdir()
    (folder / "Archive").mkdir()
    (folder / "ignored.txt").write_text("99")
    for name, value in zip("ABC", [17, 29, 8], strict=True):
        (folder / f"{name}.md").write_text(str(value))
    (root / "Expected.md").write_text("55")
    path = target("workflows", "audit-batch")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(PROGRAMS))
    session = Session(str(uuid4()))
    return Environment(
        session,
        lambda kind, data: session.add("test", kind, data),
        SimpleNamespace(config={"otlp_endpoint": ""}, check=lambda: None),
        Mock(),
        Catalog.load(),
        capabilities=Capabilities(vault_access=True),
        vault_root=root,
    )


def act(env, tool="workflow", **args):
    return env.execute({"tool": tool, "args": args})["result"]


@pytest.mark.docker
@pytest.mark.integration
def test_real_program_workflow(env):
    args = {"name": "audit-batch"}
    assert act(env, **args) == {"error": "Verification failed at step 2.", "verified": 1}
    assert [
        e["data"]["verified"] for e in env.session.events() if e["kind"] == "workflow_checkpoint"
    ] == [0, 1]
    (env.vault_root / "Expected.md").write_text("54")
    env.session = Session(env.session.id)
    assert act(env, **args, resume=True) == {
        "verified": 2,
        "resumed_from": 1,
        "output": {"matches": True, "total": 54},
    }
    before = len(env.session.events())
    assert act(env, **args, resume=True)["resumed_from"] == 2
    assert not any(e["kind"] == "step" for e in env.session.events()[before:])
    vault.configure("disconnect")
    assert "folder changed" in act(env, **args, resume=True)["error"]
    env.vault_root = None
    assert "No matching" in act(env, **args, resume=True)["error"]


@pytest.mark.integration
@pytest.mark.docker
def test_program_reads_and_isolation(env):
    value = act(env, "run_code", code=PROGRAMS[0]["code"])
    assert value == {"output": {"count": 3, "total": 54}}
    events = [e["data"] for e in env.session.events() if e["kind"] == "tool_result"]
    assert [e["tool"] for e in events] == ["vault"] * 4 + ["run_code"]
    assert all("content" not in e["result"] for e in events)
    assert events[-1]["result"] == {"status": "completed"}
    assert not env.workspace.exists()
    assert act(
        env,
        "run_code",
        code="result=call('vault',op='search',query='Expected')['content'][0]['path']",
    ) == {"output": "Expected.md"}
    env.vault_root = None
    assert "error" in act(env, "run_code", code=PROGRAMS[0]["code"])


@pytest.mark.docker
@pytest.mark.integration
@pytest.mark.parametrize(
    ("code", "error"),
    [
        ("result=call('vault',op='delete',path='Expected.md')", "only read"),
        ("result=1/0", "ZeroDivisionError"),
        ("result='x'*20000", "16 KiB"),
        ("result=[call('list_tools') for _ in range(17)]", "16 tool calls"),
        ("import sys; print('[]',file=sys.__stdout__)", "Invalid program response"),
    ],
)
def test_guest_failures(env, code, error):
    assert error in act(env, "run_code", code=code)["error"]
    assert (env.vault_root / "Expected.md").read_text() == "55"


@pytest.mark.unit
@pytest.mark.parametrize(
    "tool", ["run_code", "host_command", "shell", "delegate", "workflow", "tasks"]
)
def test_nested_actions_are_allowlisted(monkeypatch, tool):
    monkeypatch.setattr(program, "exchange", lambda *_: {"tool": tool, "args": {}})
    execute = Mock()
    with pytest.raises(ValueError, match="only read"):
        program.drive(None, "pass", None, lambda: None, execute)
    execute.assert_not_called()


@pytest.mark.unit
def test_validation_and_recovery_scope(env, monkeypatch):
    for invalid in [
        [{}],
        [{"code": "", "expect": {"ok": True}}],
        [{"code": "pass", "expect": {}}],
        [PROGRAMS[0], "text"],
    ]:
        with pytest.raises(ValueError):
            steps(invalid)
    assert "error" in act(env, steps=PROGRAMS)
    assert "error" in act(env, steps=["print"], resume=True)
    args = {"name": "audit-batch"}
    assert "error" in act(env, **args, resume="true")
    assert "No matching" in act(env, **args, resume=True)["error"]
    fake = Mock(side_effect=[{"count": 3}, InterruptedError(), {"matches": 1}])
    monkeypatch.setattr(program, "run", fake)
    with pytest.raises(InterruptedError):
        act(env, **args)
    assert act(env, **args, resume=True)["verified"] == 1
    assert fake.call_args.args[1] == {"count": 3}
    env.catalog.entries["workflows", "audit-batch"] = json.dumps(PROGRAMS[:1])
    assert "No matching" in act(env, **args, resume=True)["error"]


@pytest.mark.unit
def test_program_deadline():
    import os

    reader, writer = os.pipe()
    with os.fdopen(reader, "rb"), os.fdopen(writer, "wb") as sink:
        with pytest.raises(ValueError, match="timed out"):
            program.exchange(SimpleNamespace(stdin=sink), {}, lambda: None, 0)


@pytest.mark.integration
@pytest.mark.parametrize("value", ["fixture-private", [{"nested-fixture-private-key": 0}]])
def test_checkpoint_redaction_stops_before_persisting(env, monkeypatch, value):
    from reflexio_agent.core import engine

    monkeypatch.setattr(engine.Judge, "decide", lambda *_: "allow")

    def invoke(child, *_):
        return act(child, name="audit-batch")["error"]

    monkeypatch.setattr(engine, "invoke", invoke)
    monkeypatch.setattr(program, "run", lambda *_: {"count": 3, "total": value})
    engine.run(env.session, "Run the audit", demo=True, secret="fixture-private")
    events = env.session.events()
    assert [e["data"]["verified"] for e in events if e["kind"] == "workflow_checkpoint"] == [0]
    assert any("requires redaction" in e["data"] for e in events if e["kind"] == "assistant")
    assert "fixture-private" not in env.session.log.read_text()


@pytest.mark.integration
def test_cli_keeps_workflow_state_local(env, monkeypatch, capsys):
    import sys

    from reflexio_agent import cli

    def send(session, *_args, **_kwargs):
        session.add("test", "workflow_checkpoint", {"previous": "private result"})

    monkeypatch.setattr(cli, "send", send)
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", "ask", "Test", "--demo", "--json"])
    cli.agent_main()
    reply = json.loads(capsys.readouterr().out)
    assert reply["events"][0]["data"] is None
    assert "private result" in Session(reply["session"]).log.read_text()


@pytest.mark.docker
@pytest.mark.integration
def test_workflow_runs_standalone_tool_without_workspace(env):
    path = env.session.path.parent.parent / "tools" / "upper"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        "#!/usr/bin/env python3\nimport sys,os\n"
        "assert not os.listdir('.')\nprint(sys.argv[1].upper())\n"
    )
    path.chmod(0o700)
    env.workspace.mkdir(parents=True, exist_ok=True)
    (env.workspace / "private").write_text("private")
    assert act(env, "run_tool", name="upper", argv=["$(date)"])["output"] == "$(DATE)\n"
    code = 'result=dict(value=call("run_tool",name="upper",argv=["how are you"])["output"].strip())'
    env.catalog.entries["workflows", "upper-test"] = json.dumps(
        [dict(code=code, expect={"value": "HOW ARE YOU"})]
    )
    assert act(env, name="upper-test")["verified"] == 1
    path.write_text("#!/bin/sh\nexit 3")
    assert "Standalone tool failed" in act(env, "run_code", code=code)["error"]
    assert (
        "only read" in act(env, "run_code", code="result=call('run_tool', name='upper')")["error"]
    )


@pytest.mark.integration
@pytest.mark.docker
def test_unified_program_is_restricted_and_redacted(env):
    def run(code):
        return act(env, "run_tool", name="python", inputs={"code": code})

    assert run("result=7*6") == {"output": 42}
    assert json.loads(env.session.log.read_text().splitlines()[-1])["data"]["result"] == {
        "status": "completed"
    }
    assert (
        "only read" in run('result=call("run_tool",name="bash",inputs={"script":"pwd"})')["error"]
    )
    path = target("tools", "upper").parent
    path.parent.mkdir(exist_ok=True)
    path.write_text("#!/bin/sh\necho $1")
    path.chmod(0o700)
    assert run('result=call("run_tool",name="upper",inputs={"argv":["yes"]})["output"]') == {
        "output": "yes\n"
    }


@pytest.mark.integration
@pytest.mark.evaluation
@pytest.mark.docker
def test_local_pipeline(env):
    from reflexio_agent.tools.delivery import view

    env.capabilities = Capabilities(vault_access=True, local_results=True)
    note = env.vault_root / "Expected.md"
    note.write_text("private-983")

    def run(code, mode="user", **kw):
        return act(env, "run_tool", name="python", inputs={"code": code, "delivery": mode, **kw})

    read = "call('vault',op='read',path='Expected.md')['content']"
    held = run("result = " + read, "hold")
    assert set(held) == {"held"}
    ref = held["held"]
    assert run("result = {'report': previous}", previous=ref) == {"delivered": True}
    events = env.session.events()
    result = next(e["data"] for e in events if e["kind"] == "local_result")
    assert json.loads(view(env.session, result)) == {"report": "private-983"}
    assert "private-983" not in str(events)
    assert "error" in run("raise ValueError(" + read + ")")
    assert "error" in run("result = call('list_tools')")
    assert "private-983" not in str(env.session.events())
    note.write_text("changed")
    assert "error" in run("result = previous", previous=ref)
    assert "error" in run("result = previous", previous="unknown")
    assert act(env, "run_tool", name="python", inputs={"code": "result = " + read}) == {
        "output": "changed"
    }


@pytest.mark.integration
def test_local_handoff(env, monkeypatch):
    from reflexio_agent.interfaces.terminal import local_text
    from reflexio_agent.tools import delivery

    args = dict(op="read", path="Expected.md", delivery="user")
    assert "error" in act(env, "vault", **args)
    inputs = dict(delivery="user", code="result = 42")

    def run(**kw):
        return act(env, "run_tool", name="python", inputs={**inputs, **kw})

    assert "error" in run()
    env.capabilities = Capabilities(vault_access=True, local_results=True)
    assert "error" in run(delivery="unknown")
    assert "error" in act(
        env, "run_tool", name="python", inputs={"code": "result=1"}, delivery="user"
    )
    assert "error" in act(env, "vault", op="delete", delivery="user", path="Expected.md")
    assert act(env, "vault", **args) == {"delivered": 1}
    assert act(env, "vault", op="search", query="Expected", delivery="user")["delivered"] >= 1
    for query, count in [("Expected.md", 1), ("Missing.md", 0)]:
        assert act(env, "vault", op="search", query=query, delivery="user") == {"delivered": count}
    session = env.session
    assert sum(e["kind"] == "local_result" for e in session.events()) == 1
    ref = next(e["data"] for e in session.events() if e["kind"] == "local_result")
    assert delivery.view(session, ref) == "Expected.md\n\n55"
    assert local_text(session, ref) == str(env.vault_root / "Expected.md")
    assert delivery.view(session, uuid4().hex) is None
    assert delivery.view(session, "invalid") is None
    monkeypatch.setattr(program, "run", lambda *args: {"note": "Expected.md"})
    assert run() == {"delivered": True}
    monkeypatch.setattr(program, "run", lambda *args: " ")
    assert "error" in run()
    (env.vault_root / "Expected.md").write_text("new")
    assert delivery.view(session, ref) is None
    file = session.path / "artifacts" / (ref + ".local")
    file.unlink()
    file.symlink_to(env.vault_root / "Expected.md")
    assert delivery.view(session, ref) is None
    before = set(file.parent.iterdir())
    with pytest.raises(InterruptedError):
        delivery.publish(env, {"text": "private"}, Mock(side_effect=InterruptedError))
    assert set(file.parent.iterdir()) == before


@pytest.mark.integration
@pytest.mark.evaluation
def test_handoff_finishes_without_a_model_guess(env):
    from reflexio_agent.core import engine

    env.capabilities = Capabilities(local_results=True, vault_access=True)
    env.browser.origins = set()
    env.requests.left = 3
    env.requests.image = None
    env.requests.ask = Mock(
        side_effect=[
            {"tool": "vault", "args": {"op": "read", "path": "Expected.md", "delivery": "user"}}
        ]
    )
    assert engine.invoke(env, "Hand me the note", "") == "Delivered locally on the agent host."
    env.requests.ask.assert_called_once()


@pytest.mark.integration
def test_disconnect_during_handoff(env, monkeypatch):
    env.capabilities = Capabilities(local_results=True, vault_access=True, steering=Mock())
    execute = vault.execute

    def disconnect(*args, **kwargs):
        result = execute(*args, **kwargs)
        monkeypatch.setattr(vault, "selected", lambda: None)
        return result

    monkeypatch.setattr(vault, "execute", disconnect)
    assert "error" in act(env, "vault", op="read", path="Expected.md", delivery="user")
    assert not any(e["kind"] == "local_result" for e in env.session.events())
