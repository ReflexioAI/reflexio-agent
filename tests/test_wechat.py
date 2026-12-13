import plistlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexio_agent.configuration import permissions
from reflexio_agent.tools import desktop_apps, mac_control, wechat
from reflexio_agent.tools.computer import Computer

pytestmark = pytest.mark.unit


@pytest.fixture
def chat(monkeypatch):
    attrs = {
        "window": {"Title": "WeChat", "Children": ["name", "list", "chats", "window"]},
        "name": {"Identifier": "current_chat_name_label", "Value": "Alex"},
        "list": {"Identifier": "chat_message_list", "Children": ["date", "message", "blank"]},
        "chats": {"Identifier": "session_list", "Children": ["row"]},
        "row": {"Identifier": "session_item_Alex"},
        "date": {"Title": "Friday 17:42", "Identifier": ""},
        "message": {"Title": "I am heading home", "Identifier": "chat_bubble_item_view"},
        "blank": {"Title": ""},
    }
    mac = Mock()
    mac.get.side_effect = lambda item, key: attrs[item].get(key)
    mac.actions.return_value = []
    mac.visible.return_value = True
    mac.running.return_value = {"WeChat 2": 42}
    mac.windows.return_value = ["window"]
    monkeypatch.setattr(mac_control, "access", lambda: {"accessibility": True})
    monkeypatch.setattr(mac_control, "Mac", lambda: mac)
    monkeypatch.setattr(wechat, "time", SimpleNamespace(sleep=lambda _: None))
    computer = Computer()
    approve = Mock()
    (window,) = computer.execute(dict(op="windows", app="WeChat 2"), approve, Mock())["windows"]

    def read(query="Alex", **kwargs):
        return computer.execute(
            dict(op="inspect", app="WeChat 2", window=window, query=query, **kwargs),
            approve,
            Mock(),
        )

    return attrs, mac, read, approve


def test_exact_chat_and_dates(chat):
    attrs, mac, read, approve = chat
    assert read()["visible_rows"][1]["text"] == "I am heading home"
    assert approve.call_args.args[1]["operation"] == "conversation"
    attrs["message"]["Identifier"] = ""
    assert read(dates_only=True)["visible_rows"] == [{"index": 0, "text": "Friday 17:42"}]
    with pytest.raises(ValueError, match="exact"):
        read("")
    with pytest.raises(ValueError, match="older"):
        read(page="click")
    with pytest.raises(ValueError, match="unique"):
        read("Al")
    mac.act.assert_not_called()
    attrs["name"]["Value"] = "Elsewhere"
    with pytest.raises(ValueError, match="changed"):
        read(page="older")

    def select(*args):
        attrs["name"]["Value"] = "Alex"

    mac.act.side_effect = select
    assert read()["chat"] == "Alex"
    mac.act.assert_called_once_with("row", "press", None)


def test_history_paging(chat):
    attrs, mac, read, approve = chat
    offsets = {"list": 0, "date": 10, "message": 50, "blank": 80}
    mac.frame.side_effect = lambda key: SimpleNamespace(origin=SimpleNamespace(y=offsets[key]))
    with pytest.raises(ValueError, match="No visible change"):
        read(page="older")

    attrs["offscreen"] = {"Title": "hidden"}
    attrs["message"]["Title"] = "x" * 20001
    attrs["list"]["Children"].insert(0, "offscreen")
    hidden = {"offscreen"}
    mac.visible.side_effect = lambda parent, item: item not in hidden

    def scroll(pid, item, page, check):
        hidden.clear()
        offsets.update(date=60, offscreen=5)
        check()
        attrs["date"]["Title"] = "Monday 18:42"

    mac.scroll_list.side_effect = scroll
    assert read(page="older", dates_only=True)["visible_rows"][0]["text"] == "Monday 18:42"
    assert approve.call_args.args[1]["operation"] == "older"

    def switch(*args):
        attrs["name"]["Value"] = "Different"

    mac.scroll_list.side_effect = switch
    with pytest.raises(ValueError, match="changed"):
        read(page="newer")


def test_unavailable_or_ambiguous(chat):
    attrs, mac, read, approve = chat
    attrs["message"]["Title"] = "x" * 20001
    with pytest.raises(ValueError, match="large"):
        read()
    attrs["window"]["Children"].remove("list")
    with pytest.raises(ValueError, match="changed"):
        read()
    attrs["list"]["Identifier"] = "current_chat_name_label"
    attrs["window"]["Children"].append("list")
    with pytest.raises(ValueError, match="changed"):
        read()


def test_launch_named_copy(monkeypatch, tmp_path):
    target = tmp_path / "WeChat 2.app"
    (target / "Contents").mkdir(parents=True)
    for module in [permissions, desktop_apps, mac_control]:
        monkeypatch.setattr(module, "app_path", lambda name: tmp_path / (name + ".app"))
    monkeypatch.setattr(desktop_apps, "sys", SimpleNamespace(platform="darwin"))
    command = Mock(return_value={"returncode": 0})
    monkeypatch.setattr(desktop_apps, "command", command)
    metadata = target / "Contents/Info.plist"
    metadata.write_bytes(plistlib.dumps({"CFBundleIdentifier": "other"}))
    with pytest.raises(ValueError, match="installed"):
        desktop_apps.open_app("WeChat 2", Mock(), Mock())
    command.assert_not_called()
    metadata.write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.tencent.xinWeChat"}))
    desktop_apps.open_app("WeChat 2", Mock(), Mock())
    assert command.call_args.args[0][-1] == str(target)


def test_scroll_requires_visible_target(monkeypatch):
    api = Mock()
    monkeypatch.setattr(mac_control, "importlib", SimpleNamespace(import_module=lambda _: api))
    mac = mac_control.Mac()
    api.NSRunningApplication.runningApplicationWithProcessIdentifier_.return_value = None
    with pytest.raises(ValueError):
        mac.bring_forward(42, "window")
    api.NSRunningApplication.runningApplicationWithProcessIdentifier_.return_value = Mock()
    api.AXUIElementPerformAction.return_value = 0
    mac.bring_forward(42, "window")
    api.AXUIElementCopyAttributeValue.return_value = (0, "rect")
    api.AXValueGetValue.return_value = (True, "frame")
    api.CGRectIntersectsRect.return_value = True
    assert mac.visible("viewport", "cell")
    api.AXUIElementCopyActionNames.return_value = (0, [])
    assert mac.actions("row") == []
    mac.get = Mock(return_value=None)
    with pytest.raises(ValueError):
        mac.scroll_list(42, "list", "older", Mock())
    mac.get.side_effect = lambda item, key: {
        "Size": "size",
        "Position": "position",
        "Parent": "list",
    }.get(key)
    api.AXValueGetValue.return_value = (True, SimpleNamespace(x=4, y=6, width=300, height=400))
    api.AXUIElementCopyElementAtPosition.return_value = (0, "row")
    front = api.NSWorkspace.sharedWorkspace.return_value.frontmostApplication.return_value
    front.processIdentifier.return_value = 23
    with pytest.raises(ValueError, match="focus"):
        mac.scroll_list(42, "list", "older", Mock())
    api.CGEventPost.assert_not_called()
    front.processIdentifier.return_value = 42
    mac.scroll_list(42, "list", "newer", Mock())
    api.CGEventPost.assert_called_once()


def test_hidden_chat_and_timestamp_like_text(chat):
    attrs, mac, read, approve = chat
    mac.visible.side_effect = lambda parent, item: item not in {"message", "row"}
    assert "heading" not in str(read())
    attrs["name"]["Value"] = "Someone else"
    with pytest.raises(ValueError, match="unique"):
        read()
    attrs["name"]["Value"] = "Alex"
    attrs["date"]["Title"] = "Meet 17:42"
    assert read(dates_only=True)["visible_rows"] == []
    attrs["date"]["Title"] = "Friday 17:42"
    mac.actions.return_value = ["AXPress"]
    assert read(dates_only=True)["visible_rows"] == []
