import errno
import os
import sys

import pytest

from reflexio_agent.interfaces import mac_privacy

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("executable", "name"),
    [
        ("/Applications/Wave.app/Contents/MacOS/Wave", "Wave"),
        (
            "/Applications/Visual Studio Code.app/Contents/Frameworks/"
            "Code Helper.app/Contents/MacOS/Code Helper",
            "Visual Studio Code",
        ),
        ("/opt/homebrew/bin/python3.12", "python3.12"),
    ],
)
def test_app_name_is_the_outermost_bundle_system_settings_lists(executable, name):
    assert mac_privacy.app_name(executable) == name


@pytest.mark.skipif(sys.platform != "darwin", reason="Uses the macOS responsibility API")
def test_responsible_app_names_a_running_process():
    assert mac_privacy.responsible_app()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads files without permission")
def test_full_disk_access_reads_the_privacy_database_without_prompting(tmp_path):
    database, missing = tmp_path / "TCC.db", tmp_path / "missing.db"
    database.write_bytes(b"SQLite")
    # The first database that exists decides, as recent macOS has no per-user copy.
    assert mac_privacy.full_disk_access([missing, database]) == "granted"
    database.chmod(0)
    assert mac_privacy.full_disk_access([missing, database]) == "denied"
    assert mac_privacy.full_disk_access([missing]) == "unknown"


@pytest.mark.parametrize(
    ("result", "status"),
    [
        ({"returncode": 0, "output": "0"}, "granted"),
        ({"returncode": 0, "output": "-1743"}, "denied"),
        ({"returncode": 0, "output": "-1744"}, "not-determined"),
        # Reminders is closed, so macOS cannot say.
        ({"returncode": 0, "output": "-600"}, "unknown"),
        ({"returncode": 0, "output": "not json"}, "unknown"),
        ({"returncode": 1, "output": ""}, "unknown"),
    ],
)
def test_automation_status_maps_apple_event_results(monkeypatch, result, status):
    seen = []

    def command(args, **kwargs):
        seen.append(kwargs["stdin"])
        return result

    monkeypatch.setattr(mac_privacy, "command", command)
    assert mac_privacy.automation() == status
    # Reading the status passes askUserIfNeeded = false.
    assert "0x2a2a2a2a, false)" in seen[0]


def test_computer_setup_only_checks_window_permissions(monkeypatch):
    monkeypatch.setattr(mac_privacy, "responsible_app", lambda: "Wave")
    monkeypatch.setattr(mac_privacy, "automation", lambda: pytest.fail("asked Reminders"))
    monkeypatch.setattr(mac_privacy, "full_disk_access", lambda: pytest.fail("checked files"))
    monkeypatch.setattr(
        mac_privacy.mac_control, "access", lambda: dict(accessibility=True, capture=False)
    )
    assert mac_privacy.computer_status() == dict(
        app="Wave", accessibility="granted", capture="denied"
    )


def test_status_skips_reminders_when_mac_apps_are_off(monkeypatch):
    monkeypatch.setattr(mac_privacy, "automation", lambda: pytest.fail("asked Reminders"))
    monkeypatch.setattr(mac_privacy, "responsible_app", lambda: "Wave")
    monkeypatch.setattr(mac_privacy, "full_disk_access", lambda: "granted")
    monkeypatch.setattr(mac_privacy, "local_network_privacy", lambda: True)
    assert mac_privacy.status(reminders=False) == {
        "app": "Wave",
        "automation": "unsupported",
        "files": "granted",
        "local_network": "unknown",
    }


def test_requesting_reminders_prompts_once_then_opens_settings_after_denial(monkeypatch):
    from reflexio_agent.tools import reminders

    statuses = iter(["not-determined", "denied"])
    events = []
    monkeypatch.setattr(mac_privacy, "automation", lambda: next(statuses))
    monkeypatch.setattr(reminders, "authorize", lambda: events.append("prompt"))
    monkeypatch.setattr(mac_privacy, "open_settings", events.append)
    assert mac_privacy.request("automation") is True
    assert events == ["prompt", "automation"]

    # A denial cannot be asked again, so go straight to System Settings.
    events.clear()
    monkeypatch.setattr(mac_privacy, "automation", lambda: "denied")
    assert mac_privacy.request("automation") is True
    assert events == ["automation"]


def test_reminders_request_reports_a_failed_apple_event_without_a_decision(monkeypatch):
    from reflexio_agent.tools import reminders

    def unreachable():
        raise ValueError("Check Apple Reminders access and refresh before retrying.")

    monkeypatch.setattr(reminders, "authorize", unreachable)
    monkeypatch.setattr(mac_privacy, "automation", lambda: "unknown")
    with pytest.raises(mac_privacy.RequestFailed, match="Could not reach Reminders"):
        mac_privacy.request("automation")
    # macOS can record the decision even when the event itself times out.
    monkeypatch.setattr(mac_privacy, "automation", lambda: "granted")
    assert mac_privacy.request("automation") is False


@pytest.mark.parametrize(
    ("code", "outcome"),
    [
        (None, False),
        (errno.EHOSTUNREACH, False),
        (errno.ENETUNREACH, "Connect to a network"),
        (errno.ENOBUFS, "Could not send"),
    ],
)
def test_local_network_request_sends_one_multicast_dns_packet(monkeypatch, code, outcome):
    sent = []
    monkeypatch.setattr(mac_privacy, "local_network_privacy", lambda: True)

    class Probe:
        def __init__(self, *args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def settimeout(self, value):
            pass

        def sendto(self, data, address):
            sent.append((data, address))
            if code:
                raise OSError(code, os.strerror(code))

    monkeypatch.setattr(mac_privacy.socket, "socket", Probe)
    if isinstance(outcome, str):
        # Without a sent packet there is no prompt to wait for.
        with pytest.raises(mac_privacy.RequestFailed, match=outcome):
            mac_privacy.request("local_network")
    else:
        # macOS reports no route to host while it asks, so the request still counts as sent.
        assert mac_privacy.request("local_network") is outcome
    assert sent == [(b"\0", ("224.0.0.251", 5353))]


@pytest.mark.parametrize(("version", "supported"), [("15.0", True), ("14.7.1", False), ("", False)])
def test_local_network_permission_exists_from_macos_15(monkeypatch, version, supported):
    monkeypatch.setattr(mac_privacy.platform, "mac_ver", lambda: (version, ("", "", ""), ""))
    monkeypatch.setattr(mac_privacy, "responsible_app", lambda: "Wave")
    monkeypatch.setattr(mac_privacy, "automation", lambda: "granted")
    monkeypatch.setattr(mac_privacy, "full_disk_access", lambda: "granted")
    assert mac_privacy.local_network_privacy() is supported
    assert mac_privacy.status()["local_network"] == ("unknown" if supported else "unsupported")
    if not supported:
        with pytest.raises(ValueError):
            mac_privacy.request("local_network")


def test_responsible_app_handles_missing_or_failed_lookups(monkeypatch):
    class Function:
        # ctypes sets restype and argtypes on the looked-up function.
        def __init__(self, pid):
            self.pid = pid

        def __call__(self, pid):
            return self.pid

    class Library:
        def __init__(self, pid=7, length=20, path=b"/Applications/Wave.app/Contents/MacOS/Wave"):
            self.responsibility_get_pid_responsible_for_pid = Function(pid)
            self.length, self.path = length, path

        def proc_pidpath(self, pid, buffer, size):
            buffer.value = self.path
            return self.length

    def libraries(**options):
        library = Library(**options)
        return lambda name: library

    monkeypatch.setattr(mac_privacy.ctypes, "CDLL", libraries())
    assert mac_privacy.responsible_app() == "Wave"
    monkeypatch.setattr(mac_privacy.ctypes, "CDLL", libraries(pid=0))
    assert mac_privacy.responsible_app() is None
    monkeypatch.setattr(mac_privacy.ctypes, "CDLL", libraries(length=0))
    assert mac_privacy.responsible_app() is None

    def missing(name):
        raise OSError("not macOS")

    monkeypatch.setattr(mac_privacy.ctypes, "CDLL", missing)
    assert mac_privacy.responsible_app() is None


def test_requesting_granted_reminders_access_reports_no_settings(monkeypatch):
    from reflexio_agent.tools import reminders

    monkeypatch.setattr(reminders, "authorize", lambda: None)
    monkeypatch.setattr(mac_privacy, "automation", lambda: "granted")
    assert mac_privacy.request("automation") is False


def test_open_settings_runs_the_system_settings_url(monkeypatch):
    calls = []
    monkeypatch.setattr(mac_privacy.subprocess, "run", lambda args, **kwargs: calls.append(kwargs))
    mac_privacy.open_settings("notifications")
    assert calls == [{"check": True, "timeout": 10}]


def test_requests_and_settings_accept_only_known_permissions(monkeypatch):
    opened = []
    monkeypatch.setattr(mac_privacy.subprocess, "run", lambda args, **kwargs: opened.append(args))
    for kind in ("files", "camera"):
        with pytest.raises(ValueError):
            mac_privacy.request(kind)
    with pytest.raises(ValueError):
        mac_privacy.request("automation", reminders=False)
    with pytest.raises(ValueError):
        mac_privacy.open_settings("camera")
    mac_privacy.open_settings("local_network")
    assert opened == [
        [
            "/usr/bin/open",
            "x-apple.systempreferences:"
            "com.apple.settings.PrivacySecurity.extension?Privacy_LocalNetwork",
        ]
    ]


def test_approved_action_waits_for_only_its_missing_permission(monkeypatch):
    opened = []
    granted = {"accessibility": True}
    monkeypatch.setattr(mac_privacy.mac_control, "access", lambda: granted)
    monkeypatch.setattr(mac_privacy, "open_settings", opened.append)
    monkeypatch.setattr(mac_privacy.time, "sleep", lambda _: granted.update(capture=True))
    mac_privacy.wait_for_access("accessibility", lambda: None)
    assert not opened
    mac_privacy.wait_for_access("capture", lambda: None)
    assert opened == ["capture"]
    with pytest.raises(ValueError, match="Computer Use"):
        mac_privacy.wait_for_access("files", lambda: None)
    assert opened == ["capture"]


def test_wait_stops_on_revocation_or_timeout(monkeypatch):
    opened = []
    monkeypatch.setattr(mac_privacy.mac_control, "access", lambda: {})
    monkeypatch.setattr(mac_privacy, "open_settings", opened.append)

    def guard():
        if opened:
            raise InterruptedError("Revoked")

    with pytest.raises(InterruptedError, match="Revoked"):
        mac_privacy.wait_for_access("capture", guard)
    with pytest.raises(ValueError, match="Accessibility access is still missing"):
        mac_privacy.wait_for_access("accessibility", lambda: None, timeout=0)
    assert opened == ["capture", "accessibility"]
    with pytest.raises(ValueError, match="restart the service"):
        mac_privacy.wait_for_access("capture", lambda: None, timeout=0)
    # The pane can grant access even at the deadline.
    monkeypatch.setattr(mac_privacy.mac_control, "access", iter([{}, {"capture": True}]).__next__)
    mac_privacy.wait_for_access("capture", lambda: None, timeout=0)
