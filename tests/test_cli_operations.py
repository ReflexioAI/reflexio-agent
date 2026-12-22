import json
import os
import sys
from unittest.mock import Mock

import httpx
import pytest

from reflexio_agent import cli
from reflexio_agent.components import digest, target
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.interfaces import connection, setup, terminal
from reflexio_agent.secrets import chatgpt


@pytest.fixture
def command(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.delenv("REFLEXIO_PROVIDER", raising=False)
    monkeypatch.delenv("REFLEXIO_BASE_URL", raising=False)

    def invoke(*args):
        monkeypatch.setattr(sys, "argv", ["reflexio-agent", *args])
        original_mask = os.umask(0o077)
        try:
            cli.agent_main()
        finally:
            os.umask(original_mask)

    return invoke


@pytest.mark.integration
def test_component_bundle_round_trip(command, capsys, tmp_path):
    bundle = tmp_path / "bundle.json"
    body = "Use short answers"
    record = dict(kind="memory", name="answers", body=body, sha256=digest(body), contract=1)
    bundle.write_text(json.dumps(record))
    command("component", "import", str(bundle))
    identity = capsys.readouterr().out.strip()
    path = target("memory", "answers")
    assert not path.exists()
    command("component", "apply", identity)
    assert path.read_text() == body
    capsys.readouterr()
    command("component", "export", "memory", "answers")
    assert json.loads(capsys.readouterr().out) == record
    command("component", "undo", identity)
    assert not path.exists()
    bundle.write_text(json.dumps({**record, "body": "different"}))
    with pytest.raises(SystemExit):
        command("component", "import", str(bundle))
    assert "digest mismatch" in capsys.readouterr().err


@pytest.mark.unit
@pytest.mark.parametrize(
    ("exception", "message"),
    [
        (EOFError(), "cancelled"),
        (RuntimeError("unlock"), "unlock"),
        (OSError("internal"), "Setup failed"),
    ],
)
def test_setup_reports_actionable_failure(command, monkeypatch, capsys, exception, message):
    monkeypatch.setattr(setup, "wizard", Mock(side_effect=exception))
    with pytest.raises(SystemExit) as error:
        command("setup")
    assert error.value.code == 1
    assert message in capsys.readouterr().err


@pytest.mark.unit
def test_graphical_and_terminal_entry_points(command, monkeypatch):
    window, chat = Mock(), Mock()
    monkeypatch.setattr(connection, "open_client", window)
    monkeypatch.setattr(terminal, "chat", chat)
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: "one-run")
    command("desktop")
    command("chat", "--session-key")
    window.assert_called_once_with()
    chat.assert_called_once_with(None, False, ("https://api.openai.com/v1", "one-run"))


@pytest.mark.integration
def test_plan_subcommands(command, monkeypatch, capsys):
    sign_in = Mock(return_value=None)
    sign_out = Mock(return_value="Revoke in account settings")
    monkeypatch.setattr(chatgpt, "login", sign_in)
    monkeypatch.setattr(chatgpt, "logout", sign_out)
    monkeypatch.setattr(chatgpt, "access_token", lambda: "fixture")

    def models(url, headers):
        assert headers == {"Authorization": "Bearer fixture"}
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={
                "models": [
                    {"visibility": "list", "slug": "model-a", "display_name": "Model A"},
                    {"visibility": "hidden", "slug": "model-b"},
                ]
            },
        )

    monkeypatch.setattr(httpx, "get", models)
    command("chatgpt", "login")
    command("chatgpt", "models")
    assert capsys.readouterr().out.strip() == "model-a Model A"
    command("chatgpt", "logout")
    assert "Revoke" in capsys.readouterr().out
    sign_in.assert_called_once_with()
    sign_out.assert_called_once_with()


@pytest.mark.unit
def test_key_status_and_provider_mismatch(command, monkeypatch, capsys):
    saved = Mock(side_effect=["sample", ""])
    monkeypatch.setattr(cli, "credential", saved)
    command("key", "status")
    assert capsys.readouterr().out.strip() == "Configured"
    command("key", "status")
    assert capsys.readouterr().out.strip() == "Missing"
    monkeypatch.setenv("REFLEXIO_PROVIDER", "chatgpt")
    with pytest.raises(SystemExit):
        command("key", "set")
    assert "chatgpt login" in capsys.readouterr().err


@pytest.mark.integration
def test_failed_ask_prints_termination_and_exits(command, monkeypatch, capsys):
    def failed(session, *args, capabilities):
        assert capabilities == Capabilities(
            local_results=True, vault_access=True, chat_recall=True, manage_tools=True
        )
        session.add("run", "finished", "provider disconnected")

    monkeypatch.setattr(cli, "send", failed)
    with pytest.raises(SystemExit) as error:
        command("ask", "hello")
    assert error.value.code == 1
    assert capsys.readouterr().err.strip() == "provider disconnected"
    with pytest.raises(SystemExit):
        command("ask", " ")
    assert "non-empty" in capsys.readouterr().err


@pytest.mark.integration
def test_personal_instructions_starter(command, tmp_path):
    from reflexio_agent.configuration.instructions import personal_instructions

    assert personal_instructions() == ""
    path = tmp_path / "AGENTS.md"
    assert not path.exists()
    command("setup", "--instructions")
    assert "Personal instructions" in personal_instructions()
    path.write_text("My own rules.")
    command("setup", "--instructions")
    assert personal_instructions() == "My own rules."


@pytest.mark.unit
@pytest.mark.parametrize(("flags", "enabled"), [((), True), (("--no-host-commands",), False)])
def test_service_command_selects_host_policy(command, monkeypatch, flags, enabled):
    from reflexio_agent.interfaces import web

    serve = Mock(return_value=False)
    monkeypatch.setattr(web, "serve", serve)
    command("service", "start", *flags)
    assert serve.call_args.kwargs["host_commands"] is enabled


@pytest.mark.integration
def test_context_report(command, capsys):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    session = Session(str(uuid4()))
    session.add("a", "user", "sensitive prompt")
    session.add("a", "context", {"estimated": 123})
    session.add("a", "tool_result", {"tool": "search_chats", "result": {"sources": []}})
    session.add("a", "tool_result", {"tool": "shell", "result": "sensitive output"})
    command("context", session.id)
    output = capsys.readouterr().out
    assert "sensitive" not in output and "123" in output and "sources" in output
    for missing in ("bad", str(uuid4())):
        with pytest.raises(SystemExit):
            command("context", missing)


@pytest.mark.integration
def test_ask_local_report(command, monkeypatch, capsys):
    def deliver(session, *args, capabilities):
        file = session.artifact(b'{"text":"Local total 123"}', ".local")
        session.add("run", "local_result", file.stem)
        session.add("run", "finished", "complete")

    monkeypatch.setattr(cli, "send", deliver)
    command("ask", "report")
    assert "Local total 123" in capsys.readouterr().out
    command("ask", "report", "--json")
    output = capsys.readouterr().out
    assert "local_result" in output and "Local total" not in output
