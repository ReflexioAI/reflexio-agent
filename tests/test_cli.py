import sys

import pytest

from reflexio_agent import cli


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


def test_one_shot_demo_prints_reply(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", "--ask", "Hi", "--demo"])
    cli.agent_main()
    assert capsys.readouterr().out.strip() == "Offline demo: Hi"
