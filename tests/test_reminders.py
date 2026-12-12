import json

import pytest
from playwright.sync_api import expect

from reflexio_agent.tools import reminders


@pytest.mark.unit
def test_list_scope_and_actions(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    calls = []

    def run(argv, **kwargs):
        args = json.loads(argv[-1])
        calls.append(args)
        response = [{"id": "work"}] if args["op"] == "lists" else {"items": []}
        return {"returncode": 0, "output": json.dumps(response)}

    monkeypatch.setattr(reminders, "command", run)
    assert reminders.sidebar("read")["items"] == []
    assert calls == []
    with pytest.raises(ValueError, match="No reminders"):
        reminders.execute(reminders.DEFAULT, {"op": "delete", "id": "missing"})
    assert reminders.sidebar("lists") == {"lists": [{"id": "work"}]}
    with pytest.raises(ValueError):
        reminders.sidebar("connect", "missing")
    assert reminders.sidebar("connect", "work")["items"] == []

    def cancel():
        raise InterruptedError

    with pytest.raises(InterruptedError):
        reminders.execute("work", {"op": "create", "title": "Cancelled"}, cancel)
    assert calls[-1]["op"] == "list"
    assert reminders.execute("work", {"op": "list"}, lambda: None)["next_cursor"] is None
    reminders.execute("work", {"op": "create", "title": " Test ", "list": "other"})
    assert calls[-1] == {"op": "create", "title": "Test", "list": "work"}
    reminders.execute("work", {"op": "schedule", "id": "one", "due": "2027-02-03"})
    assert calls[-1]["due"] == "2027-02-03"
    for args in [{"op": "create"}, {"op": "delete"}, {"op": "lists"}]:
        with pytest.raises(ValueError):
            reminders.execute("work", args)
    with pytest.raises(ValueError):
        reminders.sidebar("bad")
    assert reminders.sidebar("connect", "") == {}
    with pytest.raises(ValueError, match="changed"):
        reminders.execute("work", {"op": "delete", "id": "one"})
    monkeypatch.setattr(reminders, "command", lambda *a, **kw: {"returncode": 1})
    with pytest.raises(ValueError, match="access"):
        reminders.sidebar("lists")


@pytest.mark.unit
def test_todo_pages_detect_changes_and_keep_full_titles(monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    items = [{"title": str(i) * 600, "done": False} for i in range(26)]
    monkeypatch.setattr(reminders, "selected", lambda: "test")
    monkeypatch.setattr(reminders, "_request", lambda **kwargs: {"items": items})
    first = reminders.execute("test", {"op": "list"}, lambda: None)
    assert first["items"][0]["title"] == "0" * 600
    more = {"op": "list", "cursor": first["next_cursor"]}
    assert reminders.execute("test", more, lambda: None)["items"][0] == items[len(first["items"])]
    items[0]["done"] = True
    with pytest.raises(ValueError, match="changed"):
        reminders.execute("test", more, lambda: None)


@pytest.mark.unit
def test_default_list_is_created_once_and_can_be_restored(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    calls = []

    def request(**args):
        calls.append(args)
        if args["op"] == "initialize":
            return "native"
        if args["op"] == "lists":
            return [{"id": "other"}]
        return {"items": []}

    monkeypatch.setattr(reminders, "_request", request)
    source = reminders.selected()

    def check():
        pass

    reminders.execute(source, {"op": "create", "title": "first"}, check)
    assert calls.pop(0) == {"op": "authorize", "check": check}
    reminders.sidebar("create", source, title="second")
    reminders.sidebar("complete", source, item_id="one")
    reminders.sidebar("reopen", source, item_id="one")
    reminders.sidebar("show", source)
    assert [row.get("list") for row in calls] == [None] + ["native"] * 5
    reminders.sidebar("connect", "other")
    with pytest.raises(ValueError, match="changed"):
        reminders.sidebar("create", source, title="stale")
    reminders.sidebar("connect", source)
    assert calls[-1]["list"] == "native"
    monkeypatch.setattr(reminders, "_request", lambda **kwargs: False)
    assert reminders.sidebar("connect", source)["items"] == []
    assert "reminders_default" not in reminders.read_config()


@pytest.mark.unit
def test_cancel_after_list_creation_preserves_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    calls = []

    def request(**args):
        calls.append(args["op"])
        return "native"

    def check():
        if "initialize" in calls:
            raise InterruptedError

    monkeypatch.setattr(reminders, "_request", request)
    with pytest.raises(InterruptedError):
        reminders.execute(reminders.DEFAULT, {"op": "create", "title": "cancelled"}, check)
    assert calls == ["authorize", "initialize"]
    assert reminders.read_config()["reminders_default"] == "native"


@pytest.mark.e2e
@pytest.mark.browser
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_todos_review(chat_page, launch_link):
    page = chat_page
    items = []
    selected = "reflexio"

    def handle(route):
        nonlocal selected
        payload = route.request.post_data_json
        action = payload["action"]
        if action == "lists":
            return route.fulfill(
                json={"lists": [{"name": "Test", "account": "Local", "id": "one"}]}
            )
        if action == "connect":
            selected = payload["list_id"]
        if action == "create":
            items.append({"id": "new", "title": payload["title"]})
        if action in ("complete", "reopen"):
            assert payload["item_id"] == "new"
            items[0]["done"] = action == "complete"
        data = {"list_id": selected, "name": "Test", "items": items, "today": "2027-01-02"}
        route.fulfill(json=data if selected else {})

    page.route("**/todos", handle)
    page.locator("#chat textarea").fill("draft")
    page.locator("#openTodos").click()
    expect(page.locator("#chat")).to_be_hidden()
    expect(page.locator("main#todos")).to_be_visible()
    page.locator("#todoTitle").fill('Buy "apples", pears')
    page.locator("#todoTitle").press("Enter")
    expect(page.locator("#todoTitle")).to_be_focused()
    page.locator("#todoGroups input").press("Space")
    expect(page.locator("#todoGroups summary")).to_be_focused()
    page.locator("#todoGroups summary").click()
    page.locator("#todoGroups input").press("Space")
    expect(page.locator("#todoGroups input")).to_be_focused()
    expect(page.locator("#todoStatus")).to_contain_text("0 of 1")
    page.locator("#todoManage summary").click()
    with page.expect_download() as download:
        page.locator("#exportTodos").click()
    assert '"Buy ""apples"", pears"' in download.value.path().read_text()
    page.locator("#showTodos").click()
    expect(page.locator("#todoStatus")).to_contain_text("0 of 1")
    page.locator("#todoManage summary").click()
    page.route("**/todos", lambda route: route.fulfill(json={"lists": []}), times=1)
    page.locator("#setupTodos").click()
    expect(page.locator("#todoStatus")).to_contain_text("Create a list")
    page.locator("#setupTodos").click()
    expect(page.locator("#todoAdd")).to_be_visible()
    page.locator("#todoTitle").fill("Private draft")
    page.locator("#todoList").select_option("one")
    page.locator("#connectTodos").click()
    expect(page.locator("#todoTitle")).to_have_value("")
    expect(page.locator("#todoStatus")).to_contain_text("0 of 1")
    items.extend(
        [
            {"title": "Late", "due": "2027-01-01"},
            {"title": "Now", "due": "2027-01-02"},
            {"title": "Later", "due": "2027-01-03"},
            {"title": "<img>"},
            {"title": "Finished", "done": True},
        ]
    )
    page.locator("#refreshTodos").click()
    expect(page.locator("#todoGroups h3")).to_have_text(["Overdue", "Today", "Upcoming", "No date"])
    expect(page.locator("#todoGroups img")).to_have_count(0)
    page.locator("#todoGroups summary").click()
    expect(page.get_by_text("Finished", exact=True)).to_be_visible()
    page.locator("#todoManage summary").click()
    page.locator("#disconnectTodos").click()
    expect(page.locator("#defaultTodos")).to_be_visible()
    page.locator("#defaultTodos").click()
    expect(page.locator("#todoGroups")).to_contain_text("Late")
    page.route("**/todos", lambda route: route.fulfill(status=409, json={"connected": True}))
    page.locator("#refreshTodos").click()
    expect(page.locator("#todoStatus")).to_contain_text("Automation")
    expect(page.locator("#disconnectTodos")).to_be_visible()
    expect(page.locator("#defaultTodos")).to_be_visible()
    page.locator("#closeTodos").click()
    expect(page.locator("#chat textarea")).to_have_value("draft")
