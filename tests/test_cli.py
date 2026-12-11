import json
import sys

import pytest

from reflexio_agent import cli


@pytest.mark.unit
def test_first_launch_offers_setup_and_respects_cancel(monkeypatch):
    from reflexio_agent.configuration import setup
    from reflexio_agent.interfaces import terminal

    monkeypatch.setattr(sys, "argv", ["reflexio-agent"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(
        setup, "overview", lambda: {"provider": "openai", "connections": {"openai": "Not set up"}}
    )
    monkeypatch.setattr(cli, "setup", lambda parser: False)
    monkeypatch.setattr(
        terminal, "chat", lambda *args: pytest.fail("Chat started after cancellation")
    )
    cli.agent_main()


@pytest.mark.integration
def test_one_shot_demo_prints_reply(tmp_path, monkeypatch, capsys):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    abandoned = Session(str(uuid4())).path / "scratch" / "task"
    abandoned.mkdir(parents=True)
    (abandoned / "draft.txt").write_text("interrupted")
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", "ask", "Hi", "--demo"])
    cli.agent_main()
    assert capsys.readouterr().out.strip() == "Offline demo: Hi"
    assert not abandoned.exists()


@pytest.mark.integration
def test_ask_json_preserves_machine_output(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", "ask", "Hi", "--demo", "--json"])
    cli.agent_main()
    reply = json.loads(capsys.readouterr().out)
    assert reply["session"] and reply["events"][-1]["kind"] == "finished"


@pytest.mark.unit
@pytest.mark.parametrize(
    "args", [["web"], ["serve"], ["--ask", "Hi"], ["desktop", "--lan"], ["key"]]
)
def test_removed_aliases_and_misplaced_options_are_rejected(args, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", *args])
    with pytest.raises(SystemExit) as error:
        cli.agent_main()
    assert error.value.code == 2
