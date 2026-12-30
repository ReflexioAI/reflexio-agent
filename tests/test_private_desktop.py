"""Human-only screen controls and short, revocable display leases."""

from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.interfaces import private_desktop as desktop
from reflexio_agent.interfaces.devices import DevicePresence
from reflexio_agent.interfaces.owner import Owner
from reflexio_agent.secrets import NoKeychain, provider_lookup

pytestmark = pytest.mark.unit


@pytest.fixture
def mac(monkeypatch):
    agent = MagicMock()
    q = agent.quartz
    q.CGMainDisplayID.return_value = 7
    q.CGGetActiveDisplayList.return_value = (0, [7], 1)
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
        dict(kind="text", text="a" * 1001),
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


def test_extended_desktop(mac):
    def rect(x, y, w, h):
        return SimpleNamespace(
            origin=SimpleNamespace(x=x, y=y), size=SimpleNamespace(width=w, height=h)
        )

    screens = {7: rect(0, 0, 1352, 878), 8: rect(-3840, -202, 3840, 1080)}
    mac.CGGetActiveDisplayList.return_value = (0, [8, 7], 2)
    mac.CGDisplayBounds.side_effect = screens.get
    whole = rect(-3840, -202, 5192, 1080)
    mac.CGRectUnion.return_value = whole
    mac.CGRectContainsPoint.side_effect = lambda r, pt: (
        r.origin.x <= pt[0] < r.origin.x + r.size.width
        and r.origin.y <= pt[1] < r.origin.y + r.size.height
    )
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    control = desktop.PrivateDesktop()
    assert control.begin(owner, "phone", "grant")["displays"] == 2
    screen = control.screen
    assert screen is not None
    assert screen.capture() == b"frame"
    assert mac.CGWindowListCreateImage.call_args.args[0] == whole
    for x in (0.25, 0.875):
        screen.perform(dict(kind="tap", x=x, y=0.5))
        assert mac.CGEventCreateMouseEvent.call_args.args[2] == (-3840 + x * 5192, 338)
    # The top right is empty. Do not let Quartz snap a gesture to a screen edge.
    screen.perform(dict(kind="double", x=0.9, y=0.1))
    screen.perform(dict(kind="scroll", x=0.9, y=0.1, delta=40))
    assert mac.CGEventPost.call_count == 4
    mac.CGGetActiveDisplayList.return_value = (0, [7, 8], 2)
    screen.check()
    screens[8] = rect(-3840, 0, 3840, 1080)
    with pytest.raises(desktop.ControlStopped, match="display"):
        screen.check()
    control.close()
    control.begin(owner, "phone", "grant", setup_topic="calendar")
    assert control.screen is not None and control.screen.bounds == screens[7]


def test_combined_frame_detail(mac):
    screen = desktop.MacDisplay()
    screen.compact = screen.detail = True
    shared = SimpleNamespace(
        width=5200,
        height=1080,
        layout=[(0, 0, 3840, 1080), (3840, 200, 1360, 880)],
        snapshot=lambda: (1, b"pixels"),
    )
    mac.CGImageGetWidth.return_value = shared.width
    mac.CGImageGetHeight.return_value = shared.height
    for zoom, detail, limit in [(False, True, 2880), (True, True, 4096), (True, False, 960)]:
        screen.zoomed, screen.detail = zoom, detail
        assert screen.render_shared(shared) == (1, b"frame")
        assert mac.CGRectMake.call_args.args[2] == limit
    mac.CGWindowListCreateImage.assert_not_called()


def test_long_keyboard_edit(mac, monkeypatch):
    display = desktop.MacDisplay()
    text = "123456789👍中文测试 Additional text!"
    display.perform(dict(kind="text", text=text))
    writes = [call.args[1:] for call in mac.CGEventKeyboardSetUnicodeString.call_args_list]
    assert writes[::2] == writes[1::2]
    assert all(units == len(chunk.encode("utf-16-le")) // 2 <= 20 for units, chunk in writes)
    assert "".join(chunk for _, chunk in writes[::2]) == text
    mac.reset_mock()
    monkeypatch.setattr(desktop, "inputs", lambda mac: 2)
    with pytest.raises(desktop.ControlStopped, match="local"):
        display.perform(dict(kind="text", text=text))
    assert mac.CGEventPost.call_count == 2


@pytest.mark.parametrize("cause", ["revocation", "lock", "stale", "complete"])
def test_recheck_long_edit_before_more_input(mac, monkeypatch, cause):
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    control = desktop.PrivateDesktop()
    lease = control.begin(owner, "phone", "grant")["lease"]
    control.update(owner, "phone", dict(action="frame", lease=lease, sequence=0))

    def interrupt(*args):
        if mac.CGEventPost.call_count == 2:
            if cause == "revocation":
                owner.desktop_grant.return_value = None
            if cause == "lock":
                monkeypatch.setattr(desktop.mac_control, "desktop_locked", lambda: True)
            if cause == "stale":
                monkeypatch.setattr(
                    desktop, "time", SimpleNamespace(monotonic=lambda: control.last_frame + 4)
                )

    mac.CGEventPost.side_effect = interrupt
    edit = dict(kind="text", text="a" * 30)
    result = control.update(
        owner, "phone", dict(action="input", frame=1, lease=lease, sequence=1, input=edit)
    )
    if cause == "complete":
        assert result["state"] == "connected"
        assert mac.CGEventPost.call_count == 6
    else:
        assert result["state"] == "interrupted"
        assert not control.active(owner)
        assert mac.CGEventPost.call_count == 2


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
    viewer = owner.viewers["one"][0]
    assert owner.keeps_desktop(viewer, grant)
    assert grant not in str(owner.status())
    owner.set_desktop("one", False)
    assert not owner.desktop_grant("one")
    owner.set_desktop("one", True)
    assert owner.desktop_grant("one") != grant
    assert not owner.keeps_desktop(viewer, grant)
    owner.remove("one")
    assert not owner.desktop_grant("one")


@pytest.mark.parametrize("reason", ["expired", "revoked", "replaced", "closed"])
def test_setup_receipt_is_bound_to_live_grant(mac, reason):
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    control = desktop.PrivateDesktop()
    start = control.begin(owner, "device", "grant")
    receipt = "r" * 36
    control.remember_reply(start["lease"], receipt, start)
    assert control.progress(owner, "device", receipt) == start
    if reason == "expired":
        control.expires = 0
    elif reason == "revoked":
        owner.desktop_grant.return_value = "another"
    elif reason == "replaced":
        control.begin(owner, "device", "grant")
        control.remember_reply(start["lease"], receipt, start)
    else:
        control.close()
    assert control.progress(owner, "device", receipt) == {"state": "ended"}


def test_input_receipt_never_replays_or_renews(mac):
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    control = desktop.PrivateDesktop()
    lease = control.begin(owner, "phone", "grant")["lease"]
    control.update(owner, "phone", dict(action="frame", lease=lease, sequence=0))
    expires = control.expires
    receipt = "a" * 36
    command = dict(kind="text", text="sample")
    result = control.update(
        owner,
        "phone",
        dict(action="input", lease=lease, sequence=1, frame=1, input=command, receipt=receipt),
    )
    assert result == {"state": "connected", "sequence": 2}
    assert control.checkpoint == (receipt, result)
    assert control.progress(owner, "other", receipt) == {"state": "ended"}
    assert control.progress(owner, "phone", "b" * 36) == {"state": "ended"}
    assert control.progress(owner, "phone", receipt) == result
    assert control.progress(owner, "phone", receipt) == result
    assert control.expires == expires
    assert mac.CGEventPost.call_count == 2
    control.update(owner, "phone", dict(action="frame", lease=lease, sequence=2, refresh=True))
    assert control.progress(owner, "phone", receipt) == {"state": "ended"}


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


@pytest.mark.parametrize(
    "ending", ["wake", "revoke", "expired", "lock", "physical", "end", "invalid"]
)
def test_pause_only_same_viewer_without_input(mac, monkeypatch, ending):
    now = 100
    monkeypatch.setattr(desktop, "time", SimpleNamespace(monotonic=lambda: now))
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    control = desktop.PrivateDesktop()
    lease = control.begin(owner, "phone", "grant")["lease"]

    def act(action, **args):
        return control.update(owner, "phone", dict(lease=lease, action=action, **args))

    assert act("frame", sequence=0)["image"]
    if ending == "invalid":
        assert act("pause", seconds=301)["state"] == "interrupted"
        assert not control.active(owner)
        return
    assert act("pause", seconds=180) == {"state": "paused", "remaining": 180}
    now += 90
    assert act("input", sequence=1, input={"kind": "return"})["state"] == "paused"
    assert act("frame", sequence=1)["state"] == "paused"
    assert act("pause", seconds=300)["state"] == "paused"
    assert control.expires == 280
    assert control.update(owner, "other", dict(action="wake", lease=lease))["state"] == "ended"
    assert (
        control.update(owner, "phone", dict(action="wake", lease=lease), busy=True)["state"]
        == "busy"
    )
    assert control.paused
    if ending == "wake":
        assert act("wake")["state"] == "connected"
        assert not control.frame_times
        assert act("frame", sequence=1, refresh=True)["image"]
        assert act("input", sequence=2, frame=1, input={"kind": "return"})["state"] == "interrupted"
    elif ending == "revoke":
        owner.desktop_grant.return_value = "replacement"
    elif ending == "expired":
        now += 90
    elif ending == "lock":
        monkeypatch.setattr(desktop.mac_control, "desktop_locked", lambda: True)
    elif ending == "physical":
        monkeypatch.setattr(desktop, "inputs", lambda mac: 2)
    else:
        assert act("end")["state"] == "ended"
    assert not control.active(owner)
    assert act("wake")["state"] == "ended"
    mac.CGEventPost.assert_not_called()


@pytest.mark.parametrize(
    "case",
    [
        "tap",
        "double",
        "changed",
        "returned",
        "late",
        "expired",
        "revoked",
        "local",
        "return",
        "scroll",
    ],
)
def test_delayed_tap_rechecks_original_view(mac, monkeypatch, case):
    now = 100.0
    monkeypatch.setattr(desktop, "time", SimpleNamespace(monotonic=lambda: now))
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    control = desktop.PrivateDesktop()
    lease = control.begin(owner, "device", "grant")["lease"]

    def send(action, sequence, **fields):
        return control.update(
            owner, "device", dict(lease=lease, action=action, sequence=sequence, **fields)
        )

    assert send("frame", 0)["image"]
    screen = control.screen
    assert screen
    screen.perform = MagicMock()
    now += 2
    if case == "returned":
        screen.capture = lambda: b"other"
    send("frame", 1)
    now += 6.1 if case == "expired" else 2

    def recapture():
        nonlocal now
        if case == "revoked":
            owner.desktop_grant.return_value = None
        if case == "local":
            monkeypatch.setattr(desktop, "inputs", lambda mac: 2)
        if case == "late" and now == 104:
            now += 5
        return b"new" if case == "changed" else b"frame"

    screen.capture = MagicMock(side_effect=recapture)
    kind = case if case in ("double", "return", "scroll") else "tap"
    tap = dict(kind=kind, x=0.5, y=0.5)
    args = dict(input=tap, frame=1, reportStale=True, verifyTap=True)
    result = send("input", 2, **args)
    if case in ("tap", "double"):
        assert result == {"state": "connected", "sequence": 3}
        screen.capture.assert_called_once()
        # A new sequence cannot renew the same old tap.
        assert send("input", 3, **args)["state"] == "stale"
        assert send("input", 2, **args)["state"] == "interrupted"
        screen.perform.assert_called_once_with(tap)
    else:
        screen.perform.assert_not_called()
        assert result["state"] == {"revoked": "interrupted", "local": "local"}.get(case, "stale")
        if case in ("expired", "returned", "return", "scroll"):
            screen.capture.assert_not_called()
        if result["state"] == "stale":
            assert send("frame", 3)["image"]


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


def test_adaptive_capture_and_input_without_screen_read(mac, monkeypatch):
    control = desktop.PrivateDesktop()
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    lease = control.begin(owner, "phone", "grant")["lease"]

    def update(action, seq, **kwargs):
        return control.update(
            owner, "phone", dict(action=action, lease=lease, sequence=seq, **kwargs)
        )

    mac.CGImageGetWidth.return_value = 1600
    mac.CGImageGetHeight.return_value = 1200
    assert update("frame", 0, binary=True, compact=True)["image"] == b"frame"
    mac.CGRectMake.assert_called_once_with(0, 0, 960, 720)
    original = control.last_frame
    assert update("input", 1, frame=1, input={"kind": "text", "text": "sample"})["sequence"] == 2
    assert mac.CGWindowListCreateImage.call_count == 1
    monkeypatch.setattr(desktop.time, "monotonic", lambda: original + 1.5)
    assert update("frame", 2, binary=True)["image"] == b""
    # A queued key targeted frame 1. Frame 3 is recent but cannot renew it.
    monkeypatch.setattr(desktop.time, "monotonic", lambda: original + 3.5)
    assert update("input", 3, frame=1, input={"kind": "return"})["state"] == "interrupted"
    assert mac.CGEventPost.call_count == 2


@pytest.mark.parametrize("changed", [False, True])
def test_tap_during_bandwidth_change(mac, monkeypatch, changed):
    now = 100
    monkeypatch.setattr(desktop, "time", SimpleNamespace(monotonic=lambda: now))
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    control = desktop.PrivateDesktop()
    lease = control.begin(owner, "phone", "grant")["lease"]
    pixels = b"button"
    mock = MagicMock(side_effect=lambda image, limit, quality: pixels + str(limit).encode())
    monkeypatch.setattr(desktop.MacDisplay, "encode", mock)

    def send(action, seq, **kwargs):
        return control.update(
            owner, "phone", dict(action=action, lease=lease, sequence=seq, **kwargs)
        )

    assert send("frame", 0, binary=True, compact=True, detail=True)["image"] == b"button1440"
    now += 3
    if changed:
        pixels = b"replacement"
    assert send("frame", 1, binary=True, compact=True)["image"] == pixels + b"960"
    assert mock.call_count == 3
    now += 2
    result = send(
        "input", 2, input=dict(kind="tap", x=0, y=0), frame=1, reportStale=True, verifyTap=True
    )
    assert result["state"] == ("stale" if changed else "connected")
    assert mac.CGEventPost.call_count == (0 if changed else 2)


def test_phone_text_detail(mac):
    control = desktop.PrivateDesktop()
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    lease = control.begin(owner, "phone", "grant")["lease"]
    mac.CGImageGetWidth.return_value = 3200
    mac.CGImageGetHeight.return_value = 2000

    def capture(**options):
        result = control.update(
            owner, "phone", dict(action="frame", lease=lease, sequence=control.sequence, **options)
        )
        assert result["state"] == "connected"
        return mac.CGWindowListCreateImage.call_args.args[-1]

    assert capture(compact=True, detail=True) == mac.kCGWindowImageNominalResolution
    mac.CGRectMake.assert_called_once_with(0, 0, 1440, 900)
    mac.CGContextSetInterpolationQuality.assert_called_with(
        mac.CGBitmapContextCreate.return_value, mac.kCGInterpolationHigh
    )
    assert capture(zoomed=True, compact=True, detail=True) == mac.kCGWindowImageBestResolution
    mac.CGRectMake.assert_called_with(0, 0, 2048, 1280)
    assert capture(zoomed=True) == mac.kCGWindowImageBestResolution
    # At a transition we also render the previous size for tap validation.
    assert mac.CGRectMake.call_count == 4
    assert capture(zoomed=True, compact=True) == mac.kCGWindowImageNominalResolution
    mac.CGRectMake.assert_called_with(0, 0, 960, 600)


def test_only_intended_phone_can_resume(mac):
    control = desktop.PrivateDesktop()
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    pending = desktop.ProviderWait("phone", "grant")
    control.waiting["chat"] = pending
    assert control.provider_status("chat", "other") == (True, None)
    assert control.provider_status("chat", "phone") == (True, pending.ticket)

    def connect(ticket=pending.ticket, viewer="phone", chats=("chat",)):
        return control.begin(owner, "access", "grant", chats=chats, ticket=ticket, viewer=viewer)

    assert connect(viewer="other")["state"] == "busy"
    assert connect(ticket="stale")["state"] == "busy"
    assert connect(chats=("chat", "another"))["state"] == "busy"
    assert connect(chats=())["state"] == "busy"
    assert control.begin(owner, "access", "grant", chats=("chat",))["state"] == "busy"
    lease = connect()["lease"]

    def step(action, n, **kwargs):
        return control.update(
            owner, "access", dict(lease=lease, action=action, sequence=n, **kwargs)
        )

    assert not step("frame", 0)["ready"]
    assert step("resume", 1)["state"] == "interrupted"
    assert pending.held and not pending.resumed
    pending.ready = True
    lease = connect()["lease"]
    assert step("frame", 0)["ready"]
    assert step("input", 1, frame=1, input={"kind": "return"})["sequence"] == 2
    assert step("resume", 2)["state"] == "interrupted"
    lease = connect()["lease"]
    assert step("frame", 0)["ready"]
    assert step("resume", 1)["state"] == "resumed"
    assert pending.resumed and not control.active(owner)
    assert step("resume", 1)["state"] == "ended"
    assert connect()["state"] == "busy"


@pytest.mark.parametrize("outcome", ["cancel", "expired", "revoked", "completed"])
def test_wait_cleanup(mac, outcome):
    control = desktop.PrivateDesktop()
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    owner.keeps_desktop.return_value = outcome != "revoked"
    control.duration = 0 if outcome == "expired" else 300

    started, released = Event(), Event()

    def notify():
        started.set()
        released.wait(2)
        released.set()

    def check():
        if started.is_set():
            assert outcome == "cancel" and not released.is_set()
            control.begin(
                owner,
                "device",
                "grant",
                chats={"s"},
                ticket=control.provider_status("s", "phone")[1],
                viewer="phone",
            )
            assert control.active(owner)
            raise InterruptedError("cancel")

    def assist():
        try:
            wait = control.provider_wait(owner, "s", "phone", "grant", notify)
            wait(check, lambda: outcome != "cancel")
        finally:
            released.set()
        assert not started.is_set()

    if outcome == "completed":
        assist()
    else:
        with pytest.raises(NoKeychain if outcome == "expired" else InterruptedError):
            assist()
    assert not control.waiting and not control.lease


def test_second_provider_prompt_shares_the_first_deadline(monkeypatch):
    control = desktop.PrivateDesktop()
    now = 0
    monkeypatch.setattr(desktop.time, "monotonic", lambda: now)
    wait = control.provider_wait(MagicMock(), "chat", "phone", "grant", None)

    def finish():
        nonlocal now
        now = control.duration - 1
        return True

    wait(lambda: None, finish)

    def late_result():
        nonlocal now
        now += 2
        return "expired"

    with pytest.raises(NoKeychain, match="timed out"):
        provider_lookup("chat", lambda: None, wait, late_result)
    lookup = MagicMock()
    with pytest.raises(NoKeychain, match="timed out"):
        provider_lookup("chat", lambda: None, wait, lookup)
    lookup.assert_not_called()
    assert control.provider_status("chat", "phone") == (False, None)


def test_explicit_sign_in_grant(tmp_path):
    owner = Owner(tmp_path / "owner", "https://example.com", DevicePresence())
    owner.save(devices={"phone": {"name": "Phone", "seen": 0}})
    owner.sessions["key"] = ("phone", float("inf"))
    owner.viewers["phone"] = owner.devices.owner_session()
    with pytest.raises(PermissionError):
        owner.set_desktop("phone", True, sign_in=True)
    owner.set_desktop("phone", True)
    first = owner.desktop_grant("key")
    # The authentication-only preview did not authorize using Apple's display.
    owner.record["devices"]["phone"]["signIn"] = first
    assert not owner.allows_sign_in("key")
    owner.set_desktop("phone", True, sign_in=True)
    assert owner.allows_sign_in("key") and owner.desktop_grant("key") != first
    owner.set_desktop("phone", False)
    owner.set_desktop("phone", True)
    assert not owner.allows_sign_in("key")


@pytest.mark.parametrize(
    "ending",
    [
        "end",
        "expiry",
        "revoke",
        "takeover",
        "error",
        "resume",
        "relocked",
        "locked",
        "lost",
        "stale",
        "expired_key",
        "slow_tap",
        "missing_view",
        "unsupported_text",
    ],
)
def test_sign_in_lifetime(mac, monkeypatch, ending):
    sharing = desktop.screen_sharing
    state = "locked"
    monkeypatch.setattr(desktop.mac_control, "desktop_state", lambda: state)
    monkeypatch.setattr(desktop.mac_control, "desktop_locked", lambda: state == "locked")
    login = MagicMock(offer="sample", submitted=False)

    def accept(packet):
        nonlocal state
        assert packet == "sample"
        if ending not in ("locked", "lost"):
            state = "unlocked"
        login.submitted = True
        return True

    login.submit.side_effect = accept
    login.poll.return_value = True
    display = login.open_display.return_value
    captured = desktop.time.monotonic()
    display.snapshot.side_effect = [None, (captured, b"pixels"), (captured, b"pixels")]
    monkeypatch.setattr(sharing, "SignIn", lambda: login)
    owner = MagicMock()
    owner.desktop_grant.return_value = "grant"
    control = desktop.PrivateDesktop()
    owner.allows_sign_in.return_value = False
    with pytest.raises(PermissionError):
        control.begin(owner, "device", "grant", sign_in=True)
    assert control.begin(owner, "device", "grant") == {"state": "locked"}
    owner.allows_sign_in.return_value = True
    begin = control.begin(owner, "device", "grant", sign_in=True)
    assert control.open_login(owner, begin["lease"])["offer"] == "sample"

    def update(action, sequence, **fields):
        return control.update(
            owner, "device", dict(lease=begin["lease"], action=action, sequence=sequence, **fields)
        )

    lease = begin["lease"]
    assert control.phone_login(owner, "other", lease) == {"state": "ended"}
    assert control.phone_login(owner, "device", lease)["offer"] == "sample"
    assert update("pause", 0, seconds=180)["remaining"] > 150
    assert control.phone_login(owner, "device", lease) == {"state": "ended"}
    assert update("wake", 0)["state"] == "connected"
    assert update("sign-in", 0)["state"] == "waiting"
    receipt = "x" * 36
    opening = update("sign-in", 1, response="sample", receipt=receipt)
    assert opening["state"] == "opening"
    expiry = control.expires
    assert control.progress(owner, "other", receipt)["state"] == "ended"
    assert control.progress(owner, "device", "wrong")["state"] == "ended"
    assert control.progress(owner, "device", receipt) == opening
    assert control.expires == expiry
    assert update("sign-in", 2)["state"] == "connected"
    assert control.progress(owner, "device", receipt)["state"] == "ended"
    if ending in ("stale", "expired_key"):
        now = captured + 2.9
        monkeypatch.setattr(desktop, "time", SimpleNamespace(monotonic=lambda: now))
    picture = update("frame", 3)
    assert picture["image"]
    if ending in ("stale", "expired_key"):
        assert 2899 <= picture["ageMs"] <= 2900
    assert control.frame_times[4] == captured
    if ending == "expiry":
        control.expires = 0
    elif ending == "relocked":
        state = "locked"
        assert update("frame", 4) == {"state": "locked"}
    elif ending == "locked":
        tap = {"kind": "tap", "x": 0.5, "y": 0.25}
        assert update("input", 4, input=tap, frame=4)["state"] == "connected"
        display.perform.assert_called_once_with(tap)
        # A lost reply must never replay the touch.
        assert update("input", 4, input=tap, frame=4) == {"state": "interrupted"}
        display.perform.assert_called_once()
    elif ending == "lost":
        now = captured + 0.8
        monkeypatch.setattr(desktop, "time", SimpleNamespace(monotonic=lambda: now))
        display.snapshot.side_effect = [None] + [(captured + 0.2, b"pixels")] * 2
        assert update("frame", 4) == {"state": "refreshing"}
        assert update("frame", 4, refresh=True)["image"]
        assert update("frame", 5, refresh=True, freshView=1) == {"state": "refreshing"}
        display.snapshot.side_effect = [(now + 0.1, b"pixels")]
        now += 0.2
        assert update("frame", 5, refresh=True, freshView=1)["image"]
        display.snapshot.side_effect = ConnectionError
        assert update("frame", 6)["state"] == "interrupted"
    elif ending == "unsupported_text":
        key = {"kind": "text", "text": "x\u0378"}
        assert update("input", 4, input=key, frame=4, reportStale=True) == {
            "state": "stale",
            "reason": "unsupportedText",
            "sequence": 5,
        }
        display.perform.assert_not_called()
        display.snapshot.side_effect = [(captured, b"pixels")]
        assert update("frame", 5)["image"]
        assert update("end", 6)["state"] == "ended"
    elif ending in ("slow_tap", "missing_view"):
        now = captured + 5
        monkeypatch.setattr(desktop, "time", SimpleNamespace(monotonic=lambda: now))
        display.snapshot.side_effect = [None if ending == "missing_view" else (now, b"pixels")]
        tap = {"kind": "tap", "x": 0.5, "y": 0.25}
        result = update("input", 4, input=tap, frame=4, reportStale=True, verifyTap=True)
        if ending == "slow_tap":
            assert result["state"] == "connected"
            display.perform.assert_called_once_with(tap)
        else:
            assert result["state"] == "stale"
            display.perform.assert_not_called()
        assert update("end", 5)["state"] == "ended"
    elif ending == "expired_key":
        # The phone requested the picture only 200ms ago, but the Mac captured it earlier.
        now = captured + 3.1
        display.snapshot.side_effect = [(now, b"pixels")] * 2
        # An in-flight refresh completes ahead of the queued key.
        assert not update("frame", 4)["image"]
        key = {"kind": "return"}
        assert update("input", 5, input=key, frame=4, reportStale=True) == {
            "state": "stale",
            "sequence": 6,
        }
        display.perform.assert_not_called()
        assert update("frame", 6)["image"]
        assert update("input", 7, input=key, frame=7)["state"] == "connected"
        display.perform.assert_called_once_with(key)
        assert update("end", 8)["state"] == "ended"
    elif ending == "stale":
        # A new picture at the server cannot refresh the one still on the phone.
        now = captured + 5.8
        display.snapshot.side_effect = [(now, b"new")]
        tap = {"kind": "tap", "x": 0.5, "y": 0.25}
        assert update("input", 4, input=tap, frame=4) == {"state": "interrupted"}
        display.perform.assert_not_called()
    elif ending == "revoke":
        owner.desktop_grant.return_value = "replacement"
    elif ending == "takeover":
        monkeypatch.setattr(desktop, "inputs", lambda mac: 2)
        assert update("frame", 4)["state"] == "local"
    elif ending == "error":
        assert update("sign-in", 4, response="sample")["state"] == "interrupted"
    elif ending == "resume":
        control.intervention = desktop.ProviderWait("device", "grant", ready=True)
        assert update("resume", 4)["state"] == "resumed"
    else:
        assert update("end", 4)["state"] == "ended"
    assert not control.active(owner)
    control.close()
    assert update("frame", 4) == {"state": "ended"}
    mac.CGWindowListCreateImage.assert_not_called()
    mac.CGEventPost.assert_not_called()
    login.open_display.assert_called_once()
    display.close.assert_called_once()
    login.submit.assert_called_once()
    login.close.assert_called_once()


@pytest.mark.parametrize(
    "failure",
    [
        "no_pixels",
        "partial",
        "partial_closed",
        "wrong_action",
        "local_unlock",
        "expired",
        "verifying",
    ],
)
def test_no_control_before_shared_display(mac, monkeypatch, failure):
    sharing = desktop.screen_sharing
    monkeypatch.setattr(desktop, "time", SimpleNamespace(monotonic=lambda: 1, sleep=lambda _: None))
    monkeypatch.setattr(desktop.mac_control, "desktop_state", lambda: "locked")
    monkeypatch.setattr(desktop.mac_control, "desktop_locked", lambda: True)
    login = MagicMock(offer="offer", submitted=False)

    def accept(response):
        login.submitted = True
        if failure == "expired":
            control.expires = 0
        return True

    login.submit.side_effect = accept
    login.poll.return_value = None if failure == "verifying" else True
    login.open_display.return_value.snapshot.return_value = None
    login.open_display.return_value.partial = failure in ("partial", "partial_closed")
    if failure == "partial_closed":
        login.open_display.return_value.snapshot.side_effect = ConnectionError
    create = MagicMock(return_value=login)
    monkeypatch.setattr(sharing, "SignIn", create)
    owner = MagicMock()
    owner.desktop_grant.return_value = "scope"
    control = desktop.PrivateDesktop()
    start = control.begin(owner, "phone", "scope", sign_in=True)
    assert control.open_login(owner, start["lease"])["offer"] == "offer"
    if failure == "local_unlock":
        monkeypatch.setattr(desktop.mac_control, "desktop_state", lambda: "unlocked")
        monkeypatch.setattr(desktop.mac_control, "desktop_locked", lambda: False)
    result = control.update(
        owner,
        "phone",
        dict(
            action="frame" if failure == "wrong_action" else "sign-in",
            lease=start["lease"],
            sequence=0,
            response="sample",
        ),
    )
    if failure in ("no_pixels", "partial", "verifying"):
        assert result["state"] == ("verifying" if failure == "verifying" else "opening")
        if failure != "verifying":
            assert control.login_deadline == 13
            desktop.time.monotonic = lambda: 13
            control.expires = 30
        else:
            desktop.time.monotonic = lambda: 26
            control.expires = 30
        result = control.update(
            owner, "phone", dict(action="sign-in", lease=start["lease"], sequence=1)
        )
    expected = {
        "no_pixels": "displayTimeout",
        "partial": "displayIncomplete",
        "partial_closed": "displayIncomplete",
        "verifying": "signInTimeout",
    }
    assert result == {"state": expected.get(failure, "interrupted")}
    mac.quartz.CGWindowListCreateImage.assert_not_called()
    login.close.assert_called_once()
    assert not control.active(owner)


@pytest.mark.parametrize(
    "failure,expected",
    [
        (desktop.screen_sharing.ServiceUnavailable, "sharing"),
        (TimeoutError, "sharingTimeout"),
        (ConnectionError, "sharingClosed"),
        ("revoked", "ended"),
        ("replaced", "ended"),
        ("unlocked", "interrupted"),
    ],
)
def test_mac_sign_in_startup(mac, monkeypatch, failure, expected):
    monkeypatch.setattr(desktop.mac_control, "desktop_state", lambda: "locked")
    monkeypatch.setattr(desktop.mac_control, "desktop_locked", lambda: True)
    owner = MagicMock()
    owner.desktop_grant.return_value = "scope"
    control = desktop.PrivateDesktop()
    lease = control.begin(owner, "phone", "scope", sign_in=True)["lease"]
    login = MagicMock()

    def opening():
        if failure == "revoked":
            owner.desktop_grant.return_value = None
        elif failure == "replaced":
            control.begin(owner, "phone", "scope", sign_in=True)
        elif failure == "unlocked":
            monkeypatch.setattr(desktop.mac_control, "desktop_state", lambda: "unlocked")
        else:
            raise failure
        return login

    monkeypatch.setattr(desktop.screen_sharing, "SignIn", opening)
    assert control.open_login(owner, lease) == {"state": expected}
    assert control.active(owner) == (failure == "replaced")
    assert not control.login
    if isinstance(failure, str):
        login.close.assert_called_once()
    mac.quartz.CGWindowListCreateImage.assert_not_called()
