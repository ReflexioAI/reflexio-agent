from types import SimpleNamespace

import pytest

from reflexio_agent.interfaces import devices

pytestmark = pytest.mark.unit


def test_device_presence_updates_expires_and_bounds_entries(monkeypatch):
    clock = 1000
    elapsed = 0
    monkeypatch.setattr(
        devices, "time", SimpleNamespace(time=lambda: clock, monotonic=lambda: elapsed)
    )
    monkeypatch.setattr(devices, "MAX_CLIENTS", 2)
    presence = devices.DevicePresence()
    first = "a" * 32
    second = "b" * 32
    third = "c" * 32
    with pytest.raises(ValueError, match="identifier"):
        presence.observe("invalid", "", False)
    presence.observe(first, "Macintosh Electron/45 Chrome/143", True)
    presence.observe(first, "iPhone CriOS/1 Safari/1", False)
    assert presence.snapshot(first) == [
        {
            "client": "Chrome",
            "platform": "iOS",
            "local": False,
            "current": False,
            "active": True,
            "last_seen": clock,
        },
        {
            "client": "Reflexio desktop app",
            "platform": "macOS",
            "local": True,
            "current": True,
            "active": True,
            "last_seen": clock,
        },
    ]
    clock -= 60
    elapsed += devices.ACTIVE_SECONDS + 1
    presence.observe(first, "Macintosh Electron/45", True)
    assert [item["active"] for item in presence.snapshot(first)] == [True, False]
    presence.observe(second, "Linux unknown", False)
    assert [item["client"] for item in presence.snapshot(first)] == [
        "Web browser",
        "Reflexio desktop app",
    ]
    presence.observe(third, "Windows Chrome/1 Edg/1", False)
    assert [item["client"] for item in presence.snapshot(first)] == [
        "Microsoft Edge",
        "Web browser",
    ]
    presence.observe(third, "Macintosh Safari/1", False, ipad=True)
    assert presence.snapshot(first)[0]["platform"] == "iPadOS"
    presence.observe(third, "Android Chrome/1 SamsungBrowser/1", False)
    assert presence.snapshot(first)[0]["client"] == "Samsung Internet"


def test_workspace_grant_follows_only_approved_connection(monkeypatch):
    monkeypatch.setattr(devices, "MAX_CLIENTS", 2)
    presence = devices.DevicePresence()

    def connect(key=""):
        return presence.observe("a" * 32, "iPhone", False, scheme="https", connection=key)

    first = connect("client-chosen")
    key = first["connection"]
    second = connect()
    assert first["code"] != second["code"] and key != "client-chosen"
    presence.approve(first["code"], True)
    assert presence.access("https", key).workspace
    assert not presence.access("http", key).workspace
    assert not presence.access("https", second["connection"]).workspace
    assert not presence.access("https", first["code"]).workspace
    assert key not in str(presence.snapshot(None))
    assert connect(key) == {"code": first["code"], "workspace": True}
    presence.approve(first["code"], False)
    assert not presence.access("https", key).workspace
    presence.approve(first["code"], True)
    connect()
    connect()
    assert not presence.access("https", key).workspace
    with pytest.raises(ValueError):
        presence.approve(first["code"], True)


def test_notification_access_is_a_separate_revocable_grant():
    registry = devices.DevicePresence()
    bearer = registry.pair("https")
    device = registry.observe("a" * 32, "iPhone", False, scheme="https", bearer=bearer)
    code, key = device["code"], device["connection"]
    with pytest.raises(ValueError):
        registry.set_alert_settings(code, True)
    registry.approve(code, True)
    assert not registry.alert_grant("https", key, bearer)
    registry.set_alert_settings(code, True)
    grant = registry.alert_grant("https", key, bearer)
    assert grant and not registry.alert_grant("http", key, bearer)
    assert not registry.alert_grant("https", key, registry.pair("https"))
    assert registry.snapshot(None)[0]["alerts"] is True
    registry.set_alert_settings(code, False)
    assert not registry.alert_grant("https", key, bearer)
    registry.set_alert_settings(code, True)
    assert registry.alert_grant("https", key, bearer) != grant
    registry.approve(code, False)
    registry.approve(code, True)
    assert not registry.alert_grant("https", key, bearer)
    registry.set_alert_settings(code, True)
    registry.disconnect(code)
    assert not registry.alert_grant("https", key, bearer)
