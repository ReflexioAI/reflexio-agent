from datetime import date

import pytest
from playwright.sync_api import expect

from reflexio_agent.tools import reminders, tasks


@pytest.mark.unit
def test_optional_automation(monkeypatch):
    for code in (0, 1):
        monkeypatch.setattr(
            reminders, "command", lambda *args, code=code, **kwargs: {"returncode": code}
        )
        if code:
            with pytest.raises(ValueError):
                reminders.authorize()
        else:
            reminders.authorize()


@pytest.mark.unit
def test_task_files(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = tmp_path / "tasks"
    assert tasks.sidebar("folder") == {"folder": str(folder)}
    assert tasks.sidebar("read")["items"] == []
    uid = tasks.sidebar("create", "First", fields={"flagged": True, "priority": 1})["created"]
    file = (folder / (uid + ".ics")).rename(folder / "external.ics")
    assert "BEGIN:VTODO" in file.read_text()
    assert tasks.sidebar("download", item_id=uid)["text"].encode() == file.read_bytes()
    with pytest.raises(ValueError):
        tasks.sidebar("download", item_id="unknown")
    before = tasks.sidebar("read")["items"][0]
    with pytest.raises(tasks.StaleTask):
        tasks.execute({"op": "delete", "id": uid}, lambda: None)
    assert before["priority"] == 1 and before["flagged"]
    file.write_text(file.read_text().replace("SUMMARY:First", "SUMMARY:Edited\nX-TEST:custom"))
    with pytest.raises(tasks.StaleTask):
        tasks.sidebar("complete", item_id=uid, fields={"revision": before["revision"]})
    tasks.execute({"op": "rename", "id": uid, "title": "New"})
    tasks.execute({"op": "schedule", "id": uid, "due": "2027-03-02"})
    assert "DUE;VALUE=DATE:20270302" in file.read_text()
    tasks.sidebar("edit", item_id=uid, fields={"due": ""})
    assert "DUE" not in file.read_text()
    tasks.sidebar("complete", item_id=uid)
    assert "STATUS:COMPLETED" in file.read_text()
    tasks.sidebar("reopen", item_id=uid)
    assert "X-TEST:custom" in file.read_text()
    assert "COMPLETED" not in file.read_text()
    (folder / "bad.ics").write_text("bad")
    (folder / "skip.txt").touch()
    (folder / "copy.ics").write_bytes(file.read_bytes())
    (folder / "link.ics").symlink_to(file)
    result = tasks.sidebar("read")
    assert result["skipped"] == 4 and not result["items"]
    (folder / "copy.ics").unlink()
    tasks.execute({"op": "delete", "id": uid})
    assert not file.exists()
    with pytest.raises(ValueError):
        tasks.sidebar("connect")


@pytest.mark.unit
def test_task_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    for i in range(4):
        tasks.execute({"op": "create", "title": str(i), "content": "a" * 6000})
    first = tasks.execute({"op": "list"}, lambda: None)
    more = {"op": "list", "cursor": first["next_cursor"]}
    assert tasks.execute(more, lambda: None)["items"]
    tasks.sidebar("create", "new")
    with pytest.raises(ValueError, match="changed"):
        tasks.execute(more, lambda: None)


@pytest.mark.e2e
@pytest.mark.browser
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_tasks_review(chat_page, launch_link):
    page = chat_page
    items = []

    def handle(route):
        payload = route.request.post_data_json
        action = payload["action"]
        if action == "parse":
            return route.fulfill(json={"title": payload["title"]})
        if action == "folder":
            return route.fulfill(json={"folder": "/test"})
        if action == "create":
            items.append({"id": "new", "title": payload["title"]})
        if action in ("complete", "reopen"):
            assert payload["item_id"] == "new"
            items[0]["done"] = action == "complete"
        route.fulfill(json={"items": items, "today": "2027-01-02"})

    page.route("**/tasks", handle)
    page.locator("#chat textarea").fill("draft")
    page.locator("#openTasks").click()
    expect(page.locator("#chat")).to_be_hidden()
    expect(page.locator("main#tasks")).to_be_visible()
    add = page.get_by_role("button", name="Add a task")
    add.click()
    expect(page.locator("#taskName")).to_be_focused()
    page.locator("#taskName").fill("Cancel me")
    page.keyboard.press("Escape")
    expect(add).to_be_focused()
    add.click()
    expect(page.locator("#taskName")).to_have_value("")
    page.locator("#taskName").fill("Buy pears")
    page.locator("#taskName").press("Enter")
    expect(add).to_be_focused()
    page.locator("#taskGroups input").press("Space")
    expect(page.locator("#taskFilter")).to_be_focused()
    expect(page.locator("#taskGroups input")).to_have_count(0)
    page.locator("#taskFilter").click()
    page.get_by_role("switch", name="Completed tasks").check()
    page.locator("#taskGroups input").press("Space")
    expect(page.locator("#taskGroups input")).to_be_focused()
    expect(page.locator("#taskStatus")).to_be_empty()
    expect(page.locator("#tasks #taskFolder")).to_have_count(0)
    page.get_by_role("button", name="Open settings").click()
    page.locator("#tasksNav").click()
    expect(page.locator("#taskFolder")).to_have_text("/test")
    page.get_by_role("button", name="Back to Tasks").click()
    page.locator("#openTasks").click()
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
    page.locator("[data-view=upcoming]").click()
    expect(page.locator(".task-body strong")).to_have_text(["Later"])
    page.locator("[data-view=today]").click()
    expect(page.locator(".task-body strong")).to_have_text(["Late", "Now"])
    page.locator("[data-view=all]").click()
    page.locator("#taskSearch").click()
    expect(page.locator("[data-scope=tasks]")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    expect(page.locator("#taskGroups img")).to_have_count(0)
    expect(page.locator("time.overdue > svg")).to_have_count(1)
    preview = page.locator(".task-body > span")
    for width, lines in [(390, 3), (1280, 1)]:
        page.set_viewport_size({"width": width, "height": 800})
        assert preview.evaluate(
            "(e,n) => Math.abs(e.clientHeight - n * parseFloat(getComputedStyle(e).lineHeight)) < 1"
            " && e.scrollHeight > e.clientHeight",
            lines,
        )
    items[1]["title"] = "Updated"
    page.keyboard.press("Meta+r")
    expect(page.locator("#taskGroups")).to_contain_text("Updated")

    expect(page.locator("#taskGroups").get_by_text("Finished", exact=True)).to_be_visible()
    page.route("**/tasks", lambda route: route.fulfill(status=409, json={}))
    page.keyboard.press("Control+r")
    expect(page.locator("#taskStatus")).to_contain_text("Could not load")
    page.keyboard.press("Escape")
    expect(page.locator("#chat textarea")).to_have_value("draft")


@pytest.mark.unit
def test_task_routines_and_session_links(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    folder = tmp_path / "sessions" / "chat"
    folder.mkdir(parents=True)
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
    uid = tasks.execute(args, session="chat")["created"]
    row = tasks.sidebar("read")["items"][0]
    assert row["time"] == "00:00" and row["tags"] == ["garden"] and row["session"] == "chat"
    assert date.fromisoformat(row["due"]).weekday() == 1
    assert "session" not in tasks.execute({"op": "list"}, lambda: None)["items"][0]
    tasks.sidebar("complete", item_id=uid, fields={"expected": row["due"]})
    (folder / "deleted").touch()
    next_row = tasks.sidebar("read")["items"][0]
    assert "session" not in next_row
    assert (date.fromisoformat(next_row["due"]) - date.fromisoformat(row["due"])).days == 7
    assert not next_row["subtasks"][0]["done"]
    with pytest.raises(tasks.StaleTask):
        tasks.sidebar("complete", item_id=uid, fields={"expected": row["due"]})
    tasks.sidebar("edit", item_id=uid, fields={"repeat": "", "tags": []})
    assert not tasks.sidebar("read")["items"][0]["tags"]
    saturday = date(2027, 1, 2)
    assert tasks.occurrence("weekdays", saturday) == "2027-01-04"
    assert tasks.occurrence("weekends", saturday) == "2027-01-02"
    assert tasks.occurrence("daily", saturday) == "2027-01-02"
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
            tasks.execute({**args, **bad})
    with pytest.raises(ValueError):
        tasks.execute({"op": "schedule", "id": "one"})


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
        if request["action"] == "parse":
            return route.fulfill(json={"title": request["title"], "priority": 9})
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
    page.locator("#taskAdd").click()
    page.locator("#taskName").fill("Plan")
    page.route("**/tasks", lambda route: route.fulfill(status=409, json={}), times=1)
    page.locator("#taskSubmit").click()
    expect(page.locator("#taskError")).to_contain_text("Could not parse")
    expect(page.locator("#taskName")).to_have_value("Plan")
    page.locator("#taskCancel").click()
    page.locator("#taskAdd").click()
    page.locator("#taskName").fill("Plan")
    page.locator("#chooseContent").click()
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
    page.locator("#tasksTitle").hover()
    expect(more).to_have_css("opacity", "0")
    row.hover()
    expect(more).to_have_css("opacity", "1")
    more.click()
    expect(menu.locator("button")).to_have_text(
        ["Copy", "Archive", "Complete", "Open task", "Ask Reflexio", "Task activity", "Delete"]
    )
    expect(menu.locator("button > svg[aria-hidden=true]")).to_have_count(7)
    expect(menu.locator("[data-action=delete]:last-child")).to_be_visible()
    expect(menu).to_contain_text("#garden")
    expect(menu).to_contain_text("High")
    expect(row).to_contain_text("Reflexio")
    expect(menu).to_contain_text("Every Tuesday")
    expect(row.locator("time > svg:first-child")).to_have_attribute("aria-hidden", "true")
    expect(row.locator("time > svg:last-child")).to_have_attribute("aria-label", "Every Tuesday")
    expect(row.locator("time")).to_have_attribute("datetime", "2027-01-05T09:00")
    expect(row.locator("strong")).to_have_css(
        "font-size", page.locator("#openTasks").evaluate("e => getComputedStyle(e).fontSize")
    )
    assert row.evaluate(
        """e => parseFloat(getComputedStyle(e.querySelector("span")).fontSize)
            < parseFloat(getComputedStyle(e.querySelector("strong")).fontSize)"""
    )
    menu.get_by_text("Open task").click()
    page.keyboard.press("Meta+r")
    expect(page.locator("#taskContent")).to_have_value("Preview text")
    page.locator("#taskChips button").first.click()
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
def test_delegated_occurrences(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    tasks.work_once(lambda *_: False)
    uid = tasks.sidebar("create", "Calculate")["created"]
    file = tmp_path / "tasks" / (uid + ".ics")

    def state():
        return tasks.execute({"op": "list"})["items"][0].get("state")

    def edit(**fields):
        tasks.execute({"op": "edit", "id": uid, **fields})

    def finish(identity, item):
        assert state() == "Running"
        with pytest.raises(ValueError):
            edit(title="Change")
        return True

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
    tasks.work_once(finish)
    assert state() == "Queued"
    edit(owner="me")
    tasks.work_once(finish)
    assert not state()
    edit(owner="reflexio", start="")
    file.write_text(file.read_text().replace("Calculate", "External edit"))
    tasks.work_once(finish)
    assert state() == "Blocked"
    edit(start="2020-01-01T10:00")
    assert state() == "Blocked"
    edit(retry_run="")
    with pytest.raises(tasks.StaleTask):
        edit(retry_run="")
    tasks.work_once(lambda *_: False)
    assert state() == "Blocked"
    blocked_run = tasks.sidebar("read")["items"][0]["run"]
    edit(retry_run=blocked_run)
    tasks.work_once(finish)
    assert state() == "Completed" and "STATUS:COMPLETED" in file.read_text()
    tasks.sidebar("reopen", item_id=uid)
    edit(title="Updated", repeat="daily", start="2020-01-01T08:00")
    tasks.work_once(finish)
    assert state() == "Queued" and "STATUS:NEEDS-ACTION" in file.read_text()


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
        activity = []

        def send(session, text, secret, capabilities, answer=answer, status=status):
            assert not capabilities.task_access and not capabilities.file_access
            capabilities.turn_activity("working")
            session.add("test", "assistant", answer)
            session.add("test", "finished", status)

        monkeypatch.setattr(web, "send", send)
        result = web.perform_task(
            str(uuid4()), {"title": "Test"}, "", turn_activity=activity.append
        )
        assert activity == ["working"]
        assert result[0] == ("Completed" if expected else "Blocked")


@pytest.mark.integration
def test_chat_dispatch_and_external_changes(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4

    from reflexio_agent.core.capabilities import Capabilities
    from reflexio_agent.core.engine import Environment
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    caps = Capabilities(task_access=True)
    assert not caps.delegated().task_access
    env = Environment(
        session, None, SimpleNamespace(check=lambda: None), None, None, capabilities=caps
    )
    created = env.dispatch("tasks", {"op": "create", "title": "Draft", "owner": "reflexio"}, "")
    uid = created["created"]
    item = env.dispatch("tasks", {"op": "list"}, "")["items"][0]
    assert item["id"] == uid and "session" not in item
    assert tasks.sidebar("read")["items"][0]["session"] == session.id
    env.dispatch(
        "tasks", {"op": "edit", "id": uid, "revision": item["revision"], "title": "Draft note"}, ""
    )

    def change_during_run(run, current):
        path = tmp_path / "tasks" / (uid + ".ics")
        path.write_text(path.read_text().replace("Draft note", "Edited in another app"))
        return True

    tasks.work_once(change_during_run)
    item = tasks.sidebar("read")["items"][0]
    assert item["state"] == "Blocked" and not item["done"]
    assert item["title"] == "Edited in another app"


@pytest.mark.unit
def test_task_capture(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    class Model:
        def ask(self, messages, purpose):
            assert purpose == "task_parse"
            assert messages[-1]["content"] == "Meet at the park every weekday"
            return {
                "title": "Meet",
                "location": "Park",
                "repeat": "weekdays",
                "owner": "reflexio",
                "archived": True,
            }

    fields = tasks.parse_task("Meet at the park every weekday", Model())
    assert fields == {"title": "Meet", "location": "Park", "repeat": "weekdays"}
    uid = tasks.sidebar("create", fields.pop("title"), fields=fields)["created"]
    assert tasks.sidebar("read")["items"][0]["location"] == "Park"
    tasks.sidebar("edit", item_id=uid, fields={"archived": True, "owner": "reflexio"})
    tasks.work_once(lambda *_: pytest.fail("Archived task ran"))
    assert tasks.sidebar("read")["items"][0]["archived"]
    tasks.sidebar("delete", item_id=uid)
    assert not tasks.sidebar("read")["items"]


@pytest.mark.e2e
@pytest.mark.browser
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_task_dictation_and_archive(chat_page, launch_link):
    page = chat_page
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Read a book"}))
    page.locator("#chat textarea").fill("keep")
    page.locator("#openTasks").click()
    page.locator("#taskAdd").click()
    page.locator("#taskMic").click()
    expect(page.locator("#taskError")).to_contain_text("Recording")
    page.wait_for_timeout(500)
    page.locator("#taskMic").click()
    expect(page.locator("#taskName")).to_have_value("Read a book")
    expect(page.locator("#chat textarea")).to_have_value("keep")
    page.locator("#taskSubmit").click()
    page.locator(".task-more").click()
    menu = page.locator("#taskOptions")
    menu.get_by_text("Archive", exact=True).click()
    expect(page.locator(".task-more")).to_have_count(0)
    page.locator("#taskFilter").click()
    page.locator("[data-filter=Status]").click()
    page.locator("#taskChoices").get_by_text("Archived", exact=True).click()
    page.locator(".task-more").click()
    menu.get_by_text("Unarchive").click()
    expect(page.locator(".task-more")).to_have_count(0)
    page.locator("#taskFilter").click()
    page.locator("#taskReset").click()
    page.locator("#taskSearch").click()
    page.locator("#searchQuery").fill("book")
    page.locator("#searchResults [role=option]").first.click()
    expect(page.locator("#taskName")).to_have_value("Read a book")


@pytest.mark.e2e
@pytest.mark.browser
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_task_views_and_inline_edit(chat_page, launch_link):
    page = chat_page
    items = [
        {"id": "1", "title": "Zebra", "tags": ["Zoo"], "due": "2027-01-03", "priority": 1},
        {"id": "2", "title": "Bear", "tags": ["Zoo"], "due": "2027-01-08", "priority": 5},
        {"id": "3", "title": "Ant", "due": "2027-01-09"},
        {"id": "4", "title": "Dog"},
    ]

    def handle(route):
        data = route.request.post_data_json
        if data["action"] == "edit":
            assert data["item_id"] == "1"
            items[0].update(title=data["title"], **data["fields"])
        route.fulfill(json={"items": items, "today": "2027-01-02"})

    page.route("**/tasks", handle)
    page.locator("#openTasks").click()
    titles = page.locator(".task-body strong")

    def choose(category, value):
        page.locator("#taskFilter").click()
        page.locator(f'[data-filter="{category}"]').click()
        page.locator("#taskChoices").get_by_text(value, exact=True).click()

    page.locator("#taskFilter").click()
    page.locator("[data-filter=Date]").hover()
    expect(page.locator("#taskChoices")).to_be_visible()
    expect(page.locator("#taskFilters > button > svg:first-child")).to_have_count(9)
    page.locator("#taskChoices").get_by_text("This week").click()
    expect(titles).to_have_text(["Zebra"])
    choose("Date", "No date")
    expect(titles).to_have_text(["Dog"])
    choose("Date", "Next 7 days")
    expect(titles).to_have_text(["Zebra", "Bear"])
    choose("Tags", "#Zoo")
    choose("Sort by", "Name")
    expect(titles).to_have_text(["Bear", "Zebra"])
    choose("Group by", "Priority")
    expect(page.locator("#taskGroups > h3")).to_have_text(["High", "Medium"])
    choose("Priority", "High")
    expect(titles).to_have_text(["Zebra"])
    titles.click()
    expect(page.locator("#taskGroups li #taskEditor[open]")).to_be_visible()
    expect(page.locator("#taskEditor:modal")).to_have_count(0)
    expect(page.locator("#taskName")).to_have_css("outline-style", "none")
    icons = page.locator("#taskFields .settings-actions svg")
    expect(icons).to_have_count(2)
    for icon in icons.all():
        expect(icon).to_have_css("width", "20px")
        expect(icon).to_have_css("height", "20px")
    page.locator("#taskName").fill("Discard")
    page.keyboard.press("Escape")
    expect(titles).to_have_text(["Zebra"])
    titles.click()
    page.locator("#taskName").fill("Zebras")
    page.locator("#taskContent").fill("Check tickets")
    page.locator("#taskFields .primary").click()
    expect(titles).to_have_text(["Zebras"])
    expect(page.locator(".task-body > span")).to_have_text("Check tickets")


@pytest.mark.unit
def test_paired_task_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    with pytest.raises(tasks.SharingDenied):
        tasks.sidebar("read", paired=True)
    assert tasks.sharing(True)
    for fields in ({"owner": "reflexio"}, {"start": ""}, {"retry_run": "old"}, {"archived": True}):
        with pytest.raises(tasks.SharingDenied):
            tasks.sidebar("create", "Test", fields=fields, paired=True)
    uid = tasks.execute({"op": "create", "title": "Assigned", "owner": "reflexio"}, session="chat")[
        "created"
    ]
    item = tasks.sidebar("read", paired=True)["items"][0]
    assert "session" not in item and "run" not in item
    for action in ("complete", "reopen", "edit"):
        with pytest.raises(tasks.StaleTask):
            tasks.sidebar(action, "Change", uid, {"revision": item["revision"]}, paired=True)
    assert not tasks.sharing(False)
    with pytest.raises(tasks.SharingDenied):
        tasks.sidebar("create", "Disabled", paired=True)


@pytest.mark.browser
@pytest.mark.e2e
def test_task_view_keyboard_filters_and_stale_edits(chat_page):
    page = chat_page
    items = [
        {"id": "1", "title": "Today", "due": "2027-01-31", "priority": 5, "tags": ["Plan"]},
        {"id": "2", "title": "Later", "due": "2027-02-02", "priority": 1, "owner": "reflexio"},
        {"id": "3", "title": "Unscheduled", "created": "2027-01-30"},
    ]

    def handle(route):
        action = route.request.post_data_json["action"]
        if action == "read":
            return route.fulfill(json={"items": items, "today": "2027-01-31"})
        if action == "parse":
            return route.fulfill(json={"title": "Draft"})
        route.fulfill(status=409, json={"stale": True})

    page.route("**/tasks", handle)
    page.locator("#openTasks").click()
    titles = page.locator(".task-body strong")
    expect(titles).to_have_count(3)
    menu = page.locator("#taskFilter")

    def choose(category, value):
        menu.click()
        option = page.locator(f'[data-filter="{category}"]')
        option.press("ArrowRight")
        page.locator("#taskChoices").get_by_text(value, exact=True).click()

    menu.click()
    page.locator("[data-filter=Date]").press("ArrowRight")
    page.keyboard.press("ArrowLeft")
    expect(page.locator("[data-filter=Date]")).to_be_focused()
    page.keyboard.press("Escape")
    for period in ("Today", "This month"):
        choose("Date", period)
        expect(titles).to_have_text(["Today"])
    choose("Date", "Next 30 days")
    expect(titles).to_have_count(2)
    choose("Date", "All")
    choose("Sort by", "Due date")
    expect(titles).to_have_text(["Today", "Later", "Unscheduled"])
    choose("Sort by", "Priority")
    expect(titles).to_have_text(["Later", "Today", "Unscheduled"])
    choose("Sort by", "Owner")
    expect(titles.last).to_have_text("Later")
    for key in ("Date", "Date added", "Status", "Owner", "Tags"):
        choose("Group by", key)
        expect(page.locator("#taskGroups > h3").first).to_be_visible()
    menu.click()
    page.locator("#taskReset").click()
    box = page.locator("#taskGroups input").first
    # A stale completion reverts the checkbox, sometimes before the click returns.
    box.click()
    expect(page.locator("#taskStatus")).to_contain_text("This task changed")
    expect(box).not_to_be_checked()
    titles.first.click()
    page.locator("#taskName").fill("Unsaved")
    page.locator("#taskFields .primary").click()
    expect(page.locator("#taskError")).to_contain_text("This task changed")
    expect(page.locator("#taskName")).to_have_value("Unsaved")


@pytest.mark.browser
@pytest.mark.e2e
def test_running_and_archived_task_actions(chat_page):
    page = chat_page
    page.evaluate("""() => {
        document.documentElement.setAttribute("data-phone-alerts", "");
        navigator.clipboard.writeText = async () => { throw Error("Permission denied"); };
    }""")
    items = [
        {"id": "1", "title": "Run report", "state": "Running", "due": "2028-06-12"},
        {"id": "2", "title": "Past report", "archived": True},
    ]
    page.route(
        "**/tasks", lambda route: route.fulfill(json={"items": items, "today": "2028-06-11"})
    )
    page.locator("#openTasks").click()
    expect(page.locator(".task-body")).to_be_disabled()
    expect(page.locator("#taskGroups input")).to_be_disabled()
    page.locator(".task-more").click()
    menu = page.locator("#taskOptions")
    expect(menu.get_by_text("Delete", exact=True)).to_have_count(0)
    alert = menu.locator("[data-phone-alert]").evaluate("b => JSON.parse(b.dataset.phoneAlert)")
    assert alert == {"kind": "reminder", "title": "Run report", "at": "2028-06-12T08:00"}
    menu.get_by_text("Copy", exact=True).click()
    expect(page.locator(".message-popup")).to_contain_text("Select the text to copy it.")
    expect(page.locator(".message-popup")).to_contain_text("Run report")
    page.keyboard.press("Escape")
    page.locator("#taskSearch").click()
    page.locator("#searchQuery").fill("Past report")
    page.locator("#searchResults [role=option]").first.click()
    expect(page.locator("#taskName")).to_have_value("Past report")
