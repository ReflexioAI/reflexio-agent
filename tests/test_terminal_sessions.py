"""Interactive session navigation, attachment errors, streaming, and cancellation."""

from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import terminal

pytestmark = pytest.mark.integration


def test_terminal_navigation_and_attachment_feedback(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    original = Session(str(uuid4()))
    original.add("earlier", "assistant", "Previous answer")
    original.add("earlier", "usage", {"internal": "usage metadata"})
    missing = tmp_path / "missing.txt"
    commands = iter(
        [
            "",
            "/jobs",
            "/stop-job missing",
            "/sessions",
            "/revoke",
            "/new",
            "/resume " + original.id,
            "/attach",
            "/attach " + str(missing),
            "/detach",
        ]
    )

    def prompt(*args, **kwargs):
        try:
            return next(commands)
        except StopIteration as exc:
            raise EOFError from exc

    monkeypatch.setattr(terminal, "prompt", prompt)
    terminal.chat(original.id, True, "")
    output = capsys.readouterr().out
    assert "Host command approval reset." in output
    assert output.count("Previous answer") == 2
    assert "usage metadata" not in output
    assert "Choose a regular file" in output and "Attachment cleared." in output
    assert len(list((tmp_path / "sessions").iterdir())) == 2


def test_terminal_stream_and_error_are_visible(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    commands = iter(["hello", "/quit"])
    monkeypatch.setattr(terminal, "prompt", lambda *a, **kw: next(commands))
    console = Mock()
    seen = Event()

    def print_message(first, *args, **kwargs):
        if first == "working…":
            seen.set()

    console.print.side_effect = print_message
    monkeypatch.setattr(terminal, "Console", lambda: console)

    def send(session, text, *args, **kwargs):
        session.add("run", "notice", "started")
        (session.path / "partial.txt").write_text("working…")
        if not seen.wait(5):
            raise RuntimeError("partial text never rendered")
        raise ValueError("provider unavailable")

    monkeypatch.setattr(terminal, "send", send)
    terminal.chat(None, True, "")
    assert seen.is_set()
    console.print.assert_any_call("notice", "started", markup=False)
    console.print.assert_any_call("ValueError", "provider unavailable", markup=False)


def test_paste_plain_text_and_attachment_toolbar(tmp_path, monkeypatch):
    from prompt_toolkit.keys import Keys

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    document = tmp_path / "draft.txt"
    document.write_text("draft")
    buffer = Mock()

    def prompt(*args, key_bindings, bottom_toolbar):
        paste = key_bindings.get_bindings_for_keys((Keys.BracketedPaste,))[0].handler
        assert bottom_toolbar() == ""
        paste(SimpleNamespace(data="plain\r\ntext", current_buffer=buffer))
        buffer.insert_text.assert_called_once_with("plain\ntext")
        paste(SimpleNamespace(data=str(document), current_buffer=buffer))
        assert "Attached: draft.txt" in bottom_toolbar()
        paste(SimpleNamespace(data="/attach file://remote/draft.txt", current_buffer=buffer))
        assert "local file" in bottom_toolbar()
        return "/quit"

    monkeypatch.setattr(terminal, "prompt", prompt)
    terminal.chat(None, True, "")


def test_attachment_path_and_size_errors(tmp_path, monkeypatch):
    assert terminal.dropped_path("file://otherhost/notes") is None
    assert terminal.dropped_path("'unclosed") is None
    with pytest.raises(ValueError, match="one local file"):
        terminal.dropped_path("/attach two paths")
    path = tmp_path / "large.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(1_000_000))
    with pytest.raises(ValueError, match="up to 1 MB"):
        terminal.read_attachment(path)

    def unavailable(path):
        raise OSError("unavailable")

    monkeypatch.setattr(type(path), "is_file", unavailable)
    assert terminal.dropped_path(str(path)) is None
    with pytest.raises(OSError, match="unavailable"):
        terminal.dropped_path("/attach " + str(path))
