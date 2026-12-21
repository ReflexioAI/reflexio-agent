"""Human-only screen controls and short, revocable display leases."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.interfaces import private_desktop as desktop
from reflexio_agent.interfaces.devices import DevicePresence
from reflexio_agent.interfaces.owner import Owner

pytestmark = pytest.mark.unit


@pytest.fixture
def mac(monkeypatch):
    agent = MagicMock()
    q = agent.quartz
    q.CGMainDisplayID.return_value = 7
    q.CGDisplayBounds.return_value = SimpleNamespace(
        origin=SimpleNamespace(x=0, y=0), size=SimpleNamespace(width=800, height=600)
    )
    image = agent.kit.NSBitmapImageRep.alloc().initWithCGImage_.return_value
    image.representationUsingType_properties_.return_value = b"frame"
    monkeypatch.setattr(desktop.mac_control, "Mac", lambda: agent)
    monkeypatch.setattr(desktop.mac_control, "desktop_locked", lambda: False)
    monkeypatch.setattr(
        desktop.mac_control, "access", lambda: dict(accessibility=True, capture=True)
    )
    monkeypatch.setattr(desktop, "inputs", lambda mac: 1)
    return q


def test_display(mac, monkeypatch):
    display = desktop.MacDisplay()
    display.check()
    assert display.capture() == b"frame"
    display.perform(dict(kind="double", x=0.25, y=0.5))
    assert mac.CGEventCreateMouseEvent.call_count == 4
    assert mac.CGEventCreateMouseEvent.call_args.args[2] == (200, 300)
    display.perform(dict(kind="scroll", x=0.25, y=0.5, delta=-200))
    assert mac.CGEventSetLocation.call_args.args[1] == (200, 300)
    display.perform(dict(kind="text", text="👍"))
    assert mac.CGEventKeyboardSetUnicodeString.call_args.args[1:] == (2, "👍")
    display.perform(dict(kind="return"))
    assert mac.CGEventCreateKeyboardEvent.call_args.args[1:] == (36, False)
    assert mac.CGEventPost.call_count == 9
    for command in [
        dict(kind="tap", x=1, y=0),
        dict(kind="scroll", x=0, y=0, delta=601),
        dict(kind="text", text="a" * 11),
        dict(kind="text", text="\n"),
        dict(kind="shell"),
    ]:
        with pytest.raises(ValueError):
            display.perform(command)
    assert mac.CGEventPost.call_count == 9
    mac.CGWindowListCreateImage.return_value = None
    with pytest.raises(InterruptedError):
        display.capture()
    monkeypatch.setattr(desktop, "inputs", lambda mac: 2)
    with pytest.raises(InterruptedError):
        display.check()


def test_grant_is_persistent_and_device_specific(tmp_path):
    path = tmp_path / "owner.json"
    owner = Owner(path, "https://example.test", DevicePresence())
    owner.save(devices={s: {"name": "Phone", "seen": 1} for s in ("one", "two")})
    owner.set_desktop("one", True)
    owner = Owner(path, owner.origin, DevicePresence())
    assert not owner.desktop_grant("old")
    for identity in ("one", "two"):
        owner.sessions[identity] = (identity, float("inf"))
        owner.viewers[identity] = owner.devices.owner_session()
    grant = owner.desktop_grant("one")
    assert grant and not owner.desktop_grant("two")
    assert grant not in str(owner.status())
    owner.set_desktop("one", False)
    assert not owner.desktop_grant("one")
    owner.set_desktop("one", True)
    assert owner.desktop_grant("one") != grant
    owner.remove("one")
    assert not owner.desktop_grant("one")


def test_lease(mac, monkeypatch):
    now = 100
    monkeypatch.setattr(desktop, "time", SimpleNamespace(monotonic=lambda: now))
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    control = desktop.PrivateDesktop()

    def start():
        return control.begin(owner, "device", "grant")

    def frame(sequence, **fields):
        return control.update(
            owner, "device", dict(lease=lease, action="frame", sequence=sequence, **fields)
        )

    with pytest.raises(PermissionError):
        control.begin(owner, "device", "previous")
    permissions = {}
    monkeypatch.setattr(desktop.mac_control, "access", lambda: permissions)
    assert start()["state"] == "accessibility"
    permissions["accessibility"] = True
    assert start()["state"] == "capture"
    permissions["capture"] = True
    locked = True
    monkeypatch.setattr(desktop.mac_control, "desktop_locked", lambda: locked)
    assert start()["state"] == "locked"
    locked = False
    lease = start()["lease"]
    assert control.begin(owner, "other", "grant")["state"] == "busy"
    abandoned = lease
    lease = start()["lease"]
    assert lease != abandoned
    assert control.update(owner, "device", dict(lease=abandoned, action="end"))["state"] == "ended"
    assert control.update(owner, "other", dict(lease=lease, action="end"))["state"] == "ended"
    assert frame(0)["image"]
    assert start()["state"] == "busy"
    assert not frame(1, input=dict(kind="tap", x=0, y=0))["image"]
    assert frame(1, input=dict(kind="tap", x=0, y=0))["state"] == "interrupted"
    assert mac.CGEventPost.call_count == 2
    lease = start()["lease"]
    assert frame(0, input={"kind": "return"})["state"] == "interrupted"
    lease = start()["lease"]
    frame(0)
    now += 4
    assert frame(1, input={"kind": "return"})["state"] == "interrupted"
    assert mac.CGEventPost.call_count == 2
    lease = start()["lease"]
    now += 15
    assert frame(0)["image"]
    now += 12
    assert frame(1)["state"] == "ended"
    lease = start()["lease"]
    locked = True
    assert frame(0)["state"] == "locked"
    locked = False
    lease = start()["lease"]
    with monkeypatch.context() as context:
        context.setattr(mac.CGMainDisplayID, "return_value", 8)
        assert frame(0)["state"] == "display"
        assert not control.active(owner)
    lease = start()["lease"]
    with monkeypatch.context() as context:
        context.setattr(desktop, "inputs", lambda mac: 2)
        assert frame(0, refresh=True)["state"] == "local"
        assert not control.active(owner)
    lease = start()["lease"]
    assert control.update(owner, "device", dict(lease=lease, action="end"))["state"] == "ended"
    assert not control.active(owner)
    lease = start()["lease"]
    for i in range(30):
        assert frame(i)["state"] == "connected"
        now += 10
    assert frame(30)["state"] == "ended"
    lease = start()["lease"]
    owner.desktop_grant.return_value = None
    assert frame(0)["state"] == "ended"
    assert not control.screen


def test_refresh_recovers_only_an_unacknowledged_read(mac):
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    control = desktop.PrivateDesktop()

    def frame(sequence, **fields):
        return control.update(
            owner, "phone", dict(lease=lease, action="frame", sequence=sequence, **fields)
        )

    lease = control.begin(owner, "phone", "grant")["lease"]
    first = frame(0)
    assert first["image"]
    # The first image never reached the phone. The digest is unchanged.
    assert frame(0, refresh=True)["image"] == first["image"]
    assert not frame(2)["image"]
    assert frame(3, refresh=True)["image"] == first["image"]
    assert frame(2, refresh=True)["state"] == "interrupted"
    lease = control.begin(owner, "phone", "grant")["lease"]
    assert frame(0)["image"]
    tap = dict(kind="tap", x=0.5, y=0.5)
    assert frame(1, refresh=True, input=tap)["state"] == "interrupted"
    mac.CGEventPost.assert_not_called()
    lease = control.begin(owner, "phone", "grant")["lease"]
    assert frame(0)["image"]
    assert frame(1, input=tap)["state"] == "connected"
    assert frame(1, refresh=True)["state"] == "interrupted"
    assert mac.CGEventPost.call_count == 2


def test_capture_aborted_on_lock(mac, monkeypatch):
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    controller = desktop.PrivateDesktop()
    lease = controller.begin(owner, "device", "grant")["lease"]
    mac.CGWindowListCreateImage.side_effect = lambda *args: (
        monkeypatch.setattr(desktop.mac_control, "desktop_locked", lambda: True) or True
    )
    assert controller.update(owner, "device", dict(action="frame", sequence=0, lease=lease)) == {
        "state": "interrupted"
    }


def test_desktop_setup_is_guidance_only():
    status = Capabilities(desktop_access="device needs Mac approval")
    assert "/remote" in build_system_prompt([], status)
    assert not status.delegated().desktop_access
