from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import Environment
from reflexio_agent.interfaces import desktop_wait
from reflexio_agent.interfaces.devices import DevicePresence
from reflexio_agent.tools import mac_control

pytestmark = pytest.mark.unit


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
