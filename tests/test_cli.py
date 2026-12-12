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


@pytest.mark.integration
def test_plain_ask_reports_learning_changes_on_stderr(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    def send(session, message, *args, **kwargs):
        session.add("r", "assistant", "Done.")
        session.add(
            "r", "skill_updated", {"skill": "answer-first", "removed": False, "change": "c1"}
        )
        session.add("r", "memory_updated", {"memory": "home", "removed": True})
        session.add("r", "finished", "complete")

    monkeypatch.setattr(cli, "send", send)
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", "ask", "Hi", "--demo"])
    cli.agent_main()
    output = capsys.readouterr()
    assert output.out.strip() == "Done."
    assert "Saved skill answer-first · /undo c1" in output.err
    assert "Removed memory home" in output.err


@pytest.mark.integration
def test_plain_ask_sends_learning_warnings_to_stderr(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    def send(session, message, *args, **kwargs):
        session.add("r", "assistant", "Done.")
        session.add("r", "learning_warning", "These standing rules no longer fit: x")
        session.add("r", "finished", "complete")

    monkeypatch.setattr(cli, "send", send)
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", "ask", "Hi", "--demo"])
    cli.agent_main()
    output = capsys.readouterr()
    assert output.out.strip() == "Done." and "no longer fit" in output.err
