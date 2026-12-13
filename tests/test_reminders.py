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
def test_task_pages_detect_changes_and_keep_full_titles(monkeypatch, tmp_path):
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
def test_tasks_review(chat_page, launch_link):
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

    page.route("**/tasks", handle)
    page.locator("#chat textarea").fill("draft")
    page.locator("#openTasks").click()
    expect(page.locator("#chat")).to_be_hidden()
    expect(page.locator("main#tasks")).to_be_visible()
    page.locator("#taskTitle").fill('Buy "apples", pears')
    page.locator("#taskTitle").press("Enter")
    expect(page.locator("#taskTitle")).to_be_focused()
    page.locator("#taskGroups input").press("Space")
    expect(page.locator("#taskGroups summary")).to_be_focused()
    page.locator("#taskGroups summary").click()
    page.locator("#taskGroups input").press("Space")
    expect(page.locator("#taskGroups input")).to_be_focused()
    expect(page.locator("#taskStatus")).to_contain_text("0 of 1")
    page.locator("#taskManage summary").click()
    with page.expect_download() as download:
        page.locator("#exportTasks").click()
    assert '"Buy ""apples"", pears"' in download.value.path().read_text()
    page.locator("#showTasks").click()
    expect(page.locator("#taskStatus")).to_contain_text("0 of 1")
    page.locator("#taskManage summary").click()
    page.route("**/tasks", lambda route: route.fulfill(json={"lists": []}), times=1)
    page.locator("#setupTasks").click()
    expect(page.locator("#taskStatus")).to_contain_text("Create a list")
    page.locator("#setupTasks").click()
    expect(page.locator("#taskAdd")).to_be_visible()
    page.locator("#taskTitle").fill("Private draft")
    page.locator("#taskList").select_option("one")
    page.locator("#connectTasks").click()
    expect(page.locator("#taskTitle")).to_have_value("")
    expect(page.locator("#taskStatus")).to_contain_text("0 of 1")
    items.extend(
        [
            {"title": "Late", "due": "2027-01-01", "content": "Long preview " * 70},
            {"title": "Now", "due": "2027-01-02"},
            {"title": "Later", "due": "2027-01-03"},
            {"title": "<img>"},
            {"title": "Finished", "done": True},
        ]
    )
    page.locator("#openTasks").click()
    expect(page.locator("#taskGroups h3")).to_have_text(["Inbox", "Overdue", "Today", "Upcoming"])
    expect(page.locator("#taskGroups img")).to_have_count(0)
    preview = page.locator(".task-body > span")
    assert preview.evaluate(
        "e => Math.abs(e.clientHeight - 3 * parseFloat(getComputedStyle(e).lineHeight)) < 1"
        " && e.scrollHeight > e.clientHeight"
    )
    items[1]["title"] = "Updated"
    page.keyboard.press("Meta+r")
    expect(page.locator("#taskGroups")).to_contain_text("Updated")
    page.locator("#taskGroups summary").click()
    expect(page.get_by_text("Finished", exact=True)).to_be_visible()
    page.locator("#taskManage summary").click()
    page.locator("#disconnectTasks").click()
    expect(page.locator("#defaultTasks")).to_be_visible()
    page.locator("#defaultTasks").click()
    expect(page.locator("#taskGroups")).to_contain_text("Updated")
    page.route("**/tasks", lambda route: route.fulfill(status=409, json={"connected": True}))
    page.keyboard.press("Control+r")
    expect(page.locator("#taskStatus")).to_contain_text("Automation")
    expect(page.locator("#disconnectTasks")).to_be_visible()
    expect(page.locator("#defaultTasks")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#chat textarea")).to_have_value("draft")


@pytest.mark.unit
def test_task_routines_and_session_links(tmp_path, monkeypatch):
    from datetime import date

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(reminders, "selected", lambda: "work")
    folder = tmp_path / "sessions" / "chat"
    folder.mkdir(parents=True)
    item = {"id": "one", "done": False}

    def request(op, **data):
        if op == "list":
            return {"items": [item.copy()]}
        if op == "inspect":
            return item.copy()
        item.update(data)
        return {"created": "one"}

    monkeypatch.setattr(reminders, "_request", request)
    args = {
        "op": "create",
        "title": "Plan",
        "content": "Bring lunch",
        "tags": ["garden", "garden"],
        "subtasks": [{"title": "Pack", "done": True}],
        "repeat": "tuesday",
        "due": "2099-02-01",
        "time": "00:00",
    }
    reminders.execute("work", args, session="chat")
    item["time"] = ""
    row = reminders.sidebar("read")["items"][0]
    assert row["time"] == "00:00" and row["tags"] == ["garden"]
    assert row["session"] == "chat" and row["content"] == "Bring lunch"
    assert date.fromisoformat(row["due"]).weekday() == 1
    reminders.execute("work", {"op": "edit", "id": "one", "repeat": "daily"})
    assert item["due"] == row["due"] and item["time"] == "00:00"
    reminders.execute("work", {"op": "edit", "id": "one", "repeat": "tuesday"})
    assert "session" not in reminders.execute("work", {"op": "list"}, lambda: None)["items"][0]
    original_save = reminders._save

    def interrupt(path, store):
        if "pending" not in store["work"]["one"]:
            raise OSError("save interrupted")
        original_save(path, store)

    with monkeypatch.context() as patch:
        patch.setattr(reminders, "_save", interrupt)
        with pytest.raises(OSError):
            reminders.sidebar("complete", "work", item_id="one", fields={"expected": row["due"]})
    with pytest.raises(ValueError, match="Clear an existing date"):
        reminders.execute("work", {"op": "edit", "id": "one", "due": ""})
    next_row = reminders.sidebar("read")["items"][0]
    assert (date.fromisoformat(next_row["due"]) - date.fromisoformat(row["due"])).days == 7
    assert next_row["subtasks"] == [{"title": "Pack", "done": False}]
    with pytest.raises(ValueError, match="Refresh"):
        reminders.sidebar("complete", "work", item_id="one", fields={"expected": row["due"]})
    item["done"] = True
    with pytest.raises(ValueError, match="Refresh"):
        reminders.sidebar("complete", "work", item_id="one")
    (folder / "deleted").touch()
    assert "session" not in reminders.sidebar("read")["items"][0]
    reminders.sidebar("edit", "work", item_id="one", fields={"repeat": "", "tags": []})
    assert not reminders.sidebar("read")["items"][0]["tags"]
    reminders.execute("work", {"op": "delete", "id": "one"})
    assert json.loads((tmp_path / "task-details.json").read_text())["work"] == {}
    saturday = date(2027, 1, 2)
    assert reminders.occurrence("weekdays", saturday) == "2027-01-04"
    assert reminders.occurrence("weekends", saturday) == "2027-01-02"
    assert reminders.occurrence("daily", saturday) == "2027-01-02"
    for bad in (
        {"tags": [""]},
        {"subtasks": [1]},
        {"repeat": 1},
        {"repeat": "bad"},
        {"time": "25:01"},
        {"time": "morning"},
        {"content": 3},
        {"due": "9999-12-31", "repeat": "monday"},
    ):
        with pytest.raises(ValueError):
            reminders.execute("work", {**args, **bad})
    with pytest.raises(ValueError):
        reminders.execute("work", {"op": "schedule", "id": "one"})


@pytest.mark.e2e
@pytest.mark.browser
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_task_editor_and_links(chat_page, launch_link):
    page = chat_page
    page.locator("#chat textarea").fill("hello")
    page.locator("#chat textarea").press("Enter")
    page.wait_for_function("localStorage.session")
    session = page.evaluate("localStorage.session")
    items = [
        {"id": str(n), "title": f"Linked {n}", "session": session, "done": n == 2} for n in range(3)
    ]

    def handle(route):
        request = route.request.post_data_json
        if request["action"] == "create":
            items.append({"id": "manual", "title": request["title"], **request["fields"]})
        if request["action"] == "edit":
            assert set(request["fields"]) == {"subtasks"}
            items[-1].update(request["fields"])
        route.fulfill(
            json={"list_id": "work", "items": items, "today": "2027-01-02", "name": "Work"}
        )

    page.route("**/tasks", handle)
    page.locator("#openTasks").click()
    page.locator("#taskDetails").click()
    page.locator("#taskName").fill("Plan")
    page.route("**/tasks", lambda route: route.fulfill(status=409, json={}), times=1)
    page.locator("#taskFields .primary").click()
    expect(page.locator("#taskError")).to_contain_text("Could not save")
    expect(page.locator("#taskName")).to_have_value("Plan")
    page.locator("#taskCancel").click()
    page.locator("#taskDetails").click()
    page.locator("#taskName").fill("Plan")
    page.locator("#taskContent").fill("Preview text")
    expect(page.locator("#taskOwner")).to_have_value("me")
    page.locator("#taskOwner").select_option("reflexio")
    page.locator("#taskStart").fill("2099-01-01T09:15")
    page.locator("#taskPriority").select_option("1")
    page.locator("#taskFlag").check()
    page.locator("#taskTags").fill("home, #garden")
    page.locator("#taskTime").fill("09:00")
    page.locator("#taskFields .primary").click()
    expect(page.locator("#taskError")).to_contain_text("Choose a date")
    page.locator("#taskDue").fill("2027-01-05")
    page.locator("#taskRepeat").select_option("tuesday")
    page.locator("#addStep").click()
    page.locator("#taskSteps input").last.fill("Pack")
    page.locator("#taskFields .primary").click()
    row = page.locator(".task-body").filter(has_text="Preview text")
    menu = page.locator("#taskOptions")
    more = page.get_by_role("button", name="More options for Plan")
    more.click()
    expect(menu).to_contain_text("#garden")
    expect(menu).to_contain_text("High")
    expect(row).to_contain_text("Reflexio")
    expect(menu).to_contain_text("Every Tuesday")
    menu.get_by_text("Task details").click()
    page.keyboard.press("Meta+r")
    expect(page.locator("#taskContent")).to_have_value("Preview text")
    page.locator("#taskDue").fill("")
    page.locator("#taskFields .primary").click()
    expect(page.locator("#taskError")).to_contain_text("Apple Reminders")
    page.locator("#taskDue").fill("2027-01-05")
    page.locator("#taskSteps input").first.check()
    page.locator("#taskFields .primary").click()
    more.click()
    expect(menu).to_contain_text("1/1")
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(row).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#sessionTasks")).to_contain_text("(2)")
    page.locator("#sessionTasks").click()
    expect(page.locator("#taskLinks button")).to_have_count(2)
    page.locator("#taskLinks button").last.click()
    expect(page.locator("#taskName")).to_have_value("Linked 1")
    page.locator("#taskCancel").click()
    page.get_by_role("button", name="More options for Linked 0").click()
    menu.get_by_text("Open chat").click()
    expect(page.locator("#chat")).to_be_visible()


@pytest.mark.unit
def test_task_list_reassembles_native_pages(monkeypatch):
    def native(check, **data):
        if "offset" not in data:
            return {"items": [{"id": "first"}], "more": True}
        assert data["offset"] == 1 and data["previous"] == "first"
        return {"items": [{"id": "second"}], "more": False}

    monkeypatch.setattr(reminders, "_native", native)
    assert reminders._request(op="list") == {"items": [{"id": "first"}, {"id": "second"}]}


@pytest.mark.unit
def test_delegated_occurrences(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(reminders, "selected", lambda: "list")
    row = {"id": "one", "done": False, "content": "", "title": "Calculate", "due": "2028-01-05"}

    def native(op, **args):
        if op == "create":
            return {"created": "one"}
        if op == "inspect":
            return row.copy()
        if op == "list":
            return {"items": [row.copy()]}
        if op == "complete":
            row["done"] = True
        if op == "schedule":
            row["due"] = args["due"]
        return {}

    monkeypatch.setattr(reminders, "_request", native)

    def state():
        return reminders.execute("list", {"op": "list"})["items"][0].get("state")

    def edit(**fields):
        reminders.execute("list", {"op": "edit", "id": "one", **fields})

    def finish(identity, item):
        assert state() == "Running"
        with pytest.raises(ValueError):
            edit(title="Change")
        return True

    reminders.work_once(finish)
    reminders.execute(
        "list", {"op": "create", "title": "Calculate", "priority": 1, "flagged": True}
    )
    for invalid in (
        {"owner": "everyone"},
        {"start": "wrong"},
        {"start": "2028-01-01T00:00Z"},
        {"priority": True},
        {"flagged": "yes"},
        {"start": "2032-01-01T12:00"},
    ):
        with pytest.raises(ValueError):
            edit(**invalid)
    edit(owner="reflexio", start="2099-01-01T09:00")
    reminders.work_once(finish)
    assert state() == "Queued"
    edit(owner="me")
    reminders.work_once(finish)
    assert not state()
    edit(owner="reflexio", start="")
    row["content"] = "External edit"
    reminders.work_once(finish)
    assert state() == "Blocked"
    edit(start="2020-01-01T10:00")
    assert state() == "Blocked"
    edit(retry_run="")
    with pytest.raises(reminders.StaleTask):
        edit(retry_run="")
    reminders.work_once(lambda *_: False)
    assert state() == "Blocked"
    blocked_run = reminders.sidebar("read")["items"][0]["run"]
    edit(retry_run=blocked_run)
    with monkeypatch.context() as patch:

        def unavailable(**kwargs):
            raise ValueError("Temporary failure")

        patch.setattr(reminders, "_request", unavailable)
        reminders.work_once(finish)
    assert state() == "Queued"
    reminders.work_once(finish)
    assert state() == "Completed" and row["done"]
    row["done"] = False
    edit(owner="reflexio", repeat="daily", start="2020-01-01T08:00")
    reminders.work_once(finish)
    assert state() == "Queued" and not row["done"]
    reminders.execute("list", {"op": "create", "title": "Calculate", "owner": "reflexio"})
    edit(title="Updated")
    reminders.sidebar("reveal", "list", item_id="one")


@pytest.mark.unit
def test_task_outcome_requires_success(monkeypatch, tmp_path):
    from uuid import uuid4

    from reflexio_agent.interfaces import web

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    for answer, status, expected in [
        ("Blocked", "complete", False),
        ("Result\nTASK_COMPLETED", "failed", False),
        ("Result\nTASK_COMPLETED", "complete", True),
    ]:

        def send(session, text, secret, answer=answer, status=status):
            session.add("test", "assistant", answer)
            session.add("test", "finished", status)

        monkeypatch.setattr(web, "send", send)
        assert web.perform_task(str(uuid4()), {"title": "Test"}, "") == expected
