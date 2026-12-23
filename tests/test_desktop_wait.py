from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import Environment
from reflexio_agent.interfaces import desktop_wait
from reflexio_agent.interfaces.devices import DevicePresence
from reflexio_agent.tools import mac_control

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("end", ["unlock", "expired", "revoke", "missing", "stop", "idle"])
def test_active_voice_call_cannot_expand_on_lock(tmp_path, monkeypatch, end):
    from reflexio_agent.configuration.permissions import PermissionRules

    state = Mock(return_value="unlocked")
    clock = Mock(return_value=0)
    monkeypatch.setattr(desktop_wait, "desktop_state", state)
    monkeypatch.setattr(desktop_wait, "time", SimpleNamespace(monotonic=clock))
    permissions = PermissionRules(tmp_path)
    call = desktop_wait.CompanionCall(permissions)
    initial = call.request("voice-start")["key"]
    assert isinstance(initial, str)
    state.return_value = "locked"
    with pytest.raises(InterruptedError):
        call.request("voice-check", initial)
    with pytest.raises(ValueError):
        call.request("voice-start")
    state.return_value = "unlocked"
    permissions.configure_mac("mac_voice_locked", True)
    key = call.request("voice-start", "chat")["key"]
    assert isinstance(key, str)
    before = call.bind(key, "chat", False)
    state.return_value = "locked"
    with pytest.raises(InterruptedError):
        before()
    with pytest.raises(InterruptedError):
        call.bind(key, "other", True)
    during = call.bind(key, "chat", True)
    assert call.request("voice-check", key) == {"locked": True}
    if end == "unlock":
        state.return_value = "unlocked"
    elif end == "revoke":
        permissions.configure_mac("mac_voice_locked", False)
        permissions.configure_mac("mac_voice_locked", True)
    elif end == "missing":
        state.return_value = "unavailable"
    elif end == "idle":
        clock.return_value = 7
    elif end == "stop":
        call.request("voice-end", key)
    else:
        for tick in range(5, 900, 5):
            clock.return_value = tick
            call.request("voice-check", key)
        clock.return_value = 900
    with pytest.raises(InterruptedError):
        during()
    with pytest.raises(InterruptedError):
        call.request("voice-check", key)


def test_computer_consent_requires_https_workspace_and_matching_owner():
    registry = DevicePresence()
    for scheme in ("http", "https"):
        owner = registry.pair(scheme)
        connection = registry.observe("d" * 32, "iPhone", False, scheme=scheme, bearer=owner)
        code, key = connection["code"], connection["connection"]
        with pytest.raises(ValueError):
            registry.set_computer(code, True)
        registry.approve(code, True)
        if scheme == "http":
            with pytest.raises(ValueError):
                registry.set_computer(code, True)
            continue
        registry.set_computer(code, True)
        grant = registry.computer_grant(scheme, key, owner)
        assert grant and registry.snapshot(None)[0]["computer"]
        assert registry.observe(
            "d" * 32, "iPhone", False, scheme=scheme, connection=key, bearer=owner
        )["computer"]
        assert not registry.computer_grant("http", key, owner)
        assert not registry.computer_grant(scheme, key, registry.pair(scheme))
        assert not registry.computer_grant(scheme, "other", owner)
        registry.set_computer(code, False)
        assert not registry.computer_grant(scheme, key, owner)
        registry.set_computer(code, True)
        assert registry.computer_grant(scheme, key, owner) is not grant
        registry.approve(code, False)
        assert not registry.computer_grant(scheme, key, owner)
        registry.approve(code, True)
        registry.set_computer(code, True)
        registry.disconnect(code)
        assert not registry.computer_grant(scheme, key, owner)


@pytest.mark.parametrize("reason", ["unlock", "timeout", "stop", "revoke"])
def test_cancellable_wait(monkeypatch, reason):
    events = []
    wait = desktop_wait.DesktopWait(lambda: reason != "revoke" or not events, events.append)
    locked = Mock(side_effect=[True, True, False])
    monkeypatch.setattr(desktop_wait, "desktop_locked", locked)
    monkeypatch.setattr(desktop_wait.time, "sleep", lambda _: None)

    def check():
        if events and reason == "stop":
            raise InterruptedError("Stop")

    if reason == "unlock":
        assert wait.before(check)
    else:
        if reason == "timeout":
            wait.remaining = 0
        with pytest.raises(InterruptedError):
            wait.before(check)
    assert events == [True, False]


def test_locked_guard_and_stale_input(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop_wait, "desktop_locked", Mock(side_effect=[True, False, False]))
    gate = desktop_wait.DesktopWait(lambda: True, Mock())
    with pytest.raises(ValueError, match="locked"):
        gate.guard()
    capabilities = Capabilities(app_access=True, before_mac=gate.before)
    assert capabilities.delegated().before_mac is None
    env = Environment(
        SimpleNamespace(path=tmp_path, id="test"),
        Mock(),
        Mock(),
        Mock(),
        Mock(),
        capabilities=capabilities,
        workspace=tmp_path,
    )
    old = env.computer
    with pytest.raises(ValueError, match="Inspect"):
        env.dispatch("computer", {"op": "click", "frame": "old"}, "")
    assert env.computer is not old
    gate.guard()


def test_console_state(monkeypatch):
    quartz = Mock()
    quartz.CGSessionCopyCurrentDictionary.side_effect = [
        None,
        {},
        {"CGSSessionScreenIsLocked": True},
        {"kCGSSessionOnConsoleKey": False},
        {"kCGSSessionOnConsoleKey": True},
    ]
    monkeypatch.setattr(mac_control, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(mac_control, "importlib", SimpleNamespace(import_module=lambda _: quartz))
    assert [mac_control.desktop_locked() for _ in range(5)] == [True, True, True, True, False]
    quartz.CGSessionCopyCurrentDictionary.side_effect = [
        {"kCGSSessionOnConsoleKey": True, "CGSSessionScreenIsLocked": True},
        OSError(),
    ]
    assert mac_control.desktop_state() == "locked"
    assert mac_control.desktop_state() == "unavailable"


def test_locked_reply_uses_message_roles_even_after_file_only_turn(tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core import engine
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    tag = "0123456789abcdef"
    session.add("file", "started", {})
    session.add(
        "file", "user", f"[Attached file {tag}: a.md]\nPrivate\n[End of attached file {tag}]"
    )
    session.add("file", "assistant", "Short summary")
    session.add("file", "finished", "complete")
    request = Mock(return_value={"reply": "Four."})
    monkeypatch.setattr(engine.Requests, "ask", request)
    engine.run(session, "Two plus two?", demo=True, capabilities=Capabilities(locked_voice=True))
    payload = request.call_args.args[0]
    assert [row["role"] for row in payload] == ["system", "user", "assistant", "user"]
    assert "Private" not in str(payload)


def test_locked_messages_do_not_become_instructions(tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.context.related import eligible
    from reflexio_agent.core import engine, session_notes
    from reflexio_agent.core.sessions import Session
    from reflexio_agent.tools import task_assist

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    seen = []

    def ask(self, messages, purpose, **kwargs):
        if purpose == "chat":
            seen.append(str(messages))
            if len(seen) == 1:
                return {"tool": "open_app", "args": {"name": "Calculator"}}
        return {"reply": "All done."}

    monkeypatch.setattr(engine.Requests, "ask", ask)
    engine.run(
        session, "Ambient voice sample", demo=True, capabilities=Capabilities(locked_voice=True)
    )
    rows = session.events()
    assert [e["data"] for e in rows if e["kind"] == "assistant"] == [
        "Unlock your Mac to use actions."
    ]
    assert not list(eligible(rows))
    assert not session_notes.review_inputs(rows, 0, 0, True)
    assert not session_notes.review_media(rows, 0, 0)[0]
    assert not task_assist.sources({"scan": "chats"})
    engine.run(session, "Next request", demo=True)
    assert len(seen) == 2 and "Ambient voice sample" not in seen[1]
    [(_, text)] = task_assist.sources({"scan": "chats"})
    assert text == "Next request\nAll done."
    summary = Mock(return_value={"title": "Example", "content": "Summary"})
    monkeypatch.setattr(session_notes.vault, "selected", lambda: tmp_path)
    monkeypatch.setattr(session_notes, "ask_summary", summary)
    monkeypatch.setattr(session_notes, "save", Mock())
    session_notes.summarize(session, "", {})
    assert "Next request" in str(summary.call_args.args[1])
    assert "Ambient voice sample" not in str(summary.call_args.args[1])
