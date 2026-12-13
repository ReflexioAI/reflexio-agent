from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import Environment
from reflexio_agent.tools import mac_control
from reflexio_agent.tools.computer import Computer

pytestmark = pytest.mark.unit


@pytest.fixture
def desktop(monkeypatch):
    mac = Mock()
    mac.running.return_value = {"TextEdit": 10}
    mac.windows.return_value = ["editor"]
    attributes = {
        "editor": {"Title": "Example", "Role": "AXWindow", "Children": ["field", "secret"]},
        "field": {"Window": "editor", "Role": "AXTextArea", "Value": "before"},
        "secret": {"Subrole": "AXSecureTextField", "Value": "private"},
    }
    mac.get.side_effect = lambda item, key: attributes[item].get(key)
    mac.capture.return_value = b"image"
    monkeypatch.setattr(mac_control, "Mac", lambda: mac)
    monkeypatch.setattr(mac_control, "access", lambda: dict(accessibility=True, capture=True))
    computer = Computer()
    approve = Mock()

    def run(op, **kwargs):
        args = {"op": op, "snapshot": computer.snapshot, **kwargs}
        return computer.execute(args, approve, Mock())

    return run, mac, attributes, approve


def test_observe_change_and_verify(desktop):
    run, mac, attrs, approve = desktop
    assert "set_value" in run("help")["guide"]
    approve.assert_not_called()
    assert run("apps")["apps"] == ["TextEdit"]
    (window,) = run("windows", app="TextEdit")["windows"]
    state = run("inspect", app="TextEdit", window=window)
    assert "private" not in str(state)
    assert run("screenshot") == {"captured": "Example"}
    assert run("wait", query="before")["matched"]

    def write(item, op, value):
        attrs[item]["Value"] = value

    mac.act.side_effect = write
    result = run("set_value", element=2, value="after")
    assert result["verification"] == "verified"
    assert result["changes"][2]["Value"] == "after"
    assert approve.call_args.args[1]["value"] == "after"
    with pytest.raises(ValueError):
        run("press", element=2, snapshot=state["snapshot"])
    mac.act.side_effect = None
    assert run("set_value", element=2, value="wrong")["verification"] == "value_mismatch"
    assert run("raise")["verification"] == "unverified"


def test_revalidate_after_prompt(desktop, monkeypatch):
    run, mac, attrs, approve = desktop
    for op, args in [("inspect", {"app": "Terminal"}), ("bad", {}), ("raise", {})]:
        with pytest.raises(ValueError):
            run(op, **args)
    run("inspect", app="TextEdit")
    for op, args in [
        ("wait", {}),
        ("press", {"element": 77}),
        ("insert_text", {"element": 2, "value": 3}),
    ]:
        with pytest.raises(ValueError):
            run(op, **args)

    def change(*args):
        attrs["field"]["Value"] = "user edit"

    approve.side_effect = change
    with pytest.raises(ValueError, match="changed"):
        run("set_value", element=2, value="replace")
    mac.windows.return_value = ["other"]
    with pytest.raises(ValueError, match="changed"):
        run("raise")
    with pytest.raises(ValueError, match="List windows"):
        run("inspect", app="TextEdit", window="unknown")
    mac.running.return_value = {}
    with pytest.raises(ValueError, match="unavailable"):
        run("windows", app="TextEdit")
    mac.act.assert_not_called()
    monkeypatch.setattr(mac_control, "access", lambda: {})
    with pytest.raises(ValueError, match="Accessibility"):
        run("apps")


def test_local_only_and_private_results(desktop, tmp_path):
    event = Mock(return_value={"id": "test"})
    env = Environment(
        Mock(path=tmp_path),
        event,
        Mock(config={"otlp_endpoint": ""}),
        Mock(),
        Mock(),
        workspace=tmp_path,
        capabilities=Capabilities(app_access=True),
    )
    action = {"tool": "computer", "args": {"op": "inspect", "app": "TextEdit"}}
    assert "before" in str(env.execute(action))
    assert "before" not in str(event.call_args_list)
    env.execute(
        {"tool": "computer", "args": {"op": "screenshot", "snapshot": env.computer.snapshot}}
    )
    assert env.requests.image == b"image"
    env.capabilities = env.capabilities.delegated()
    assert "error" in env.execute(action)["result"]


def test_mac_provider(monkeypatch):
    monkeypatch.setattr(mac_control, "sys", SimpleNamespace(platform="linux"))
    assert not mac_control.access()
    mac_control.sys.platform = "darwin"
    api = Mock()
    monkeypatch.setattr(mac_control, "importlib", SimpleNamespace(import_module=lambda name: api))
    assert mac_control.access()["capture"]
    mac = mac_control.Mac()
    app = Mock()
    app.bundleURL.return_value.path.return_value = "/System/Applications/TextEdit.app"
    app.processIdentifier.return_value = 10
    api.NSRunningApplication.runningApplicationsWithBundleIdentifier_.return_value = [app]
    assert mac.running() == {"TextEdit": 10}
    api.AXUIElementCopyAttributeValue.return_value = (0, ["editor"])
    assert mac.windows(10) == ["editor"]
    api.AXUIElementSetAttributeValue.return_value = 0
    mac.act("field", "insert_text", "abc")
    mac.act("field", "set_value", "abc")
    with pytest.raises(ValueError, match="AX error"):
        mac.act("button", "press", None)
    api.AXValueGetValue.return_value = (True, SimpleNamespace(x=1, y=2, width=3, height=4))
    api.CGWindowListCopyWindowInfo.return_value = []
    with pytest.raises(ValueError, match="unique"):
        mac.capture(10, "editor")
    api.CGWindowListCopyWindowInfo.return_value = [
        dict(
            kCGWindowNumber=77,
            kCGWindowLayer=0,
            kCGWindowOwnerPID=10,
            kCGWindowBounds=dict(X=1, Y=2, Width=3, Height=4),
        )
    ]
    api.kCGWindowImageBoundsIgnoreFraming = 1
    api.kCGWindowImageNominalResolution = 2
    api.CGWindowListCreateImage.return_value = None
    with pytest.raises(ValueError, match="capture failed"):
        mac.capture(10, "editor")
    api.CGWindowListCreateImage.return_value = "image"
    bitmap = api.NSBitmapImageRep.alloc.return_value.initWithCGImage_.return_value
    bitmap.representationUsingType_properties_.return_value = b"png"
    assert mac.capture(10, "editor") == b"png"
