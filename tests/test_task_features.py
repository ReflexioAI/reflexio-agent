import base64
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import day_plan, task_assist, task_progress, tasks, vault
from reflexio_agent.tools.task_calendar import events


@pytest.fixture(autouse=True)
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))


def add(title, **kw):
    return tasks.sidebar("create", title, fields=kw)["created"]


def item(uid):
    return next(t for t in tasks.sidebar("read")["items"] if t["id"] == uid)


def change(uid, action="edit", **kw):
    t = item(uid)
    return tasks.sidebar(
        action, item_id=uid, fields={"run": t.get("run"), "revision": t["revision"], **kw}
    )


@pytest.mark.unit
def test_task_run_decisions(tmp_path):
    uid = add("Work", owner="reflexio", review=True)

    def run(message):
        return tasks.work_once(lambda _, t: task_progress.outcome(message, True, t))

    response = run("What color?\nTASK_INPUT")
    assert response and response[2] == "Needs input"
    t = item(uid)
    for action in ("accept", "approve", "respond"):
        with pytest.raises(ValueError):
            change(uid, action)
    with pytest.raises(ValueError):
        change(uid, "respond", run="x", answer="yes")
    change(uid, "respond", answer="blue")
    assert item(uid)["reply"] == "blue" and t["revision"] != item(uid)["revision"]
    response = run("Print blue?\nTASK_APPROVAL")
    assert response and response[2] == "Needs approval"
    with pytest.raises(ValueError):
        change(uid, "approve", revision=t["revision"])
    change(uid, "approve")
    assert "specific" in item(uid)["reply"]
    run("blue\nTASK_COMPLETED")
    assert not item(uid)["done"]
    change(uid, "accept")
    assert item(uid)["done"] and item(uid)["report"] == "blue"
    assert (
        not (task_progress.PRIVATE & tasks.sidebar("read", paired=False)["items"][0].keys())
        == set()
    )
    tasks.sharing(True)
    assert not (task_progress.PRIVATE & tasks.sidebar("read", paired=True)["items"][0].keys())
    with pytest.raises(tasks.SharingDenied):
        tasks.sidebar("approve", item_id=uid, paired=True)
    assert "blue" not in (tmp_path / "tasks" / (uid + ".ics")).read_text()
    change(uid, "reopen")
    run("Verify?\nTASK_APPROVAL")
    change(uid, title="New instructions")
    assert item(uid)["state"] == "Blocked"
    with pytest.raises(ValueError):
        change(uid, "approve")
    change(uid, "respond", answer="Try again")

    def pause(run_id, t):
        change(uid, "pause_run")
        return False

    tasks.work_once(pause)
    assert item(uid)["state"] == "Paused"
    with pytest.raises(ValueError):
        change(uid, "pause_run")
    change(uid, "respond", answer="Continue")
    run("No evidence")
    assert item(uid)["state"] == "Blocked"


@pytest.mark.unit
def test_monitor_trigger_and_goal():
    today = date.today()
    root = add(
        "Study", target=100, unit="pages", context="Books", review_on=str(today), review_days=7
    )
    uid = add("Check", after=root, parent=root, owner="reflexio", condition="True", interval=15)
    assert not tasks.work_once(lambda *_: pytest.fail("Waiting"))
    for key in ("parent", "after"):
        with pytest.raises(ValueError):
            change(root, **{key: uid})
    change(root, progress=10, actual=30)
    change(root, "reviewed", answer="Easy")
    assert item(root)["review_on"] == str(today + timedelta(days=7))
    change(root, "complete")
    tasks.work_once(lambda _, t: task_progress.outcome("No\nTASK_WAIT", True, t))
    assert item(uid)["state"] == "Monitoring"
    assert not tasks.work_once(lambda *_: pytest.fail("Too soon"))
    change(uid, start="", paused=True)
    assert not tasks.work_once(lambda *_: pytest.fail("Paused"))
    change(uid, paused=False)
    response = tasks.work_once(lambda _, t: task_progress.outcome("Yes\nTASK_MATCH", True, t))
    assert response and response[2] == "Completed"
    assert item(uid)["done"]
    assert [e["event"] for e in item(uid)["history"]] == ["Monitoring", "Result", "Completed"]
    assert task_progress.outcome("Yes\nTASK_COMPLETED", True, item(uid))[0] == "Blocked"
    assert task_progress.outcome("Bad\nTASK_ERROR", True, {})[0] == "Blocked"
    for fields in (
        dict(progress=-1),
        dict(actual=0),
        dict(unit=False),
        dict(interval=4),
        dict(paused=1),
        dict(condition="x", owner="reflexio", interval=30, repeat="daily"),
    ):
        with pytest.raises(ValueError):
            add("Invalid", **fields)
    with pytest.raises(ValueError):
        change(root, "reviewed")
    with pytest.raises(ValueError):
        change(root, "skip")
    with pytest.raises(ValueError):
        tasks.sidebar("approve")
    daily = add("Read", repeat="daily", due=str(today - timedelta(days=3)), weekly=5)
    change(daily, "skip")
    assert [e["event"] for e in item(daily)["history"]] == ["Skipped", "Missed", "Missed"]


def model(**result):
    return SimpleNamespace(ask=lambda messages, purpose: result)


@pytest.mark.integration
def test_task_sources_and_private_decisions(monkeypatch):
    text = "Buy oats"
    session = Session(str(uuid4()))
    session.add("r", "user", text)
    session.set_title("Groceries")
    session.add("r", "assistant", "Sure")
    session.add("r", "finished", "complete")
    task_assist.review_chat(session, lambda check: pytest.fail("Opt in first"))
    assert task_assist.automatic(True)
    task_assist.review_chat(session, lambda check: model(tasks=[dict(title=text)]))
    assert task_assist.inbox()["items"][0]["session"] == session.id
    assert not task_assist.automatic(False)
    assert text in task_assist.sources({"scan": "chats"})[0][1]
    assert tasks.execute(dict(op="suggest", title=text), lambda: None, session.id)["suggested"]
    entry = task_assist.inbox()["items"][0]
    assert task_assist.inbox("dismiss", identity=entry["id"])["items"] == []
    assert not task_assist.propose({"text": "  Buy   OATS "}, None)["items"]
    assert not task_assist.propose({"scan": "notes"}, None)["items"]
    root = vault.configure("create")
    assert root is not None
    vault.execute(root, dict(path="Reading.md", op="create", content="Read a book"))
    rows = task_assist.propose(
        {"scan": "notes"},
        model(tasks=[dict(title="Read", owner="reflexio", reason="A book"), dict(title="Read")]),
    )["items"]
    task_assist.advise(
        dict(title="Read", include_note=True, include_memory=True, note="Reading.md"),
        model(steps=[], minutes=5, description="Read pages", next="Open", plan="Read"),
    )
    assert len(rows) == 1 and rows[0]["note"] == "Reading.md"
    add("Taken")
    with pytest.raises(ValueError):
        task_assist.inbox("accept", identity=rows[0]["id"], changes={"title": "taken"})
    task_assist.inbox(
        "accept", identity=rows[0]["id"], changes=dict(owner="reflexio", title="Read tonight")
    )
    t = next(t for t in tasks.sidebar("read")["items"] if t["title"] == "Read tonight")
    assert t.get("owner", "me") == "me" and t["note"] == "Reading.md"
    monkeypatch.setattr(task_assist, "extract_text", lambda *_: "Take a break")
    data = dict(suffix=".pdf", file="YQ==", session=session.id, note="Reading.md")
    first = task_assist.propose(data, None)["items"][0]
    task_assist.inbox("accept", identity=first["id"])
    image = Path("src/reflexio_agent/interfaces/assets/app-icon.png").read_bytes()
    data = dict(file=base64.b64encode(image).decode(), suffix=".png")
    assert task_assist.propose(data, model(tasks=[dict(title="Calendar")]))["items"]
    assert (
        len(tasks.parse_task("two", model(tasks=[dict(title="A"), dict(title="B")]))["items"]) == 3
    )
    assert (
        task_assist.advise(
            {}, model(steps=["Next"], minutes=10, next="go", description="", plan="")
        )["minutes"]
        == 10
    )
    with pytest.raises(ValueError):
        task_assist.advise({}, None)


@pytest.mark.unit
def test_day_planning(monkeypatch):
    class Morning(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 2, 7)

    monkeypatch.setattr(day_plan, "datetime", Morning)
    goal = add("Goal", due="2026-01-02", time="10:30", planned="2026-01-02T09:00")
    change(goal, minutes=60, actual=30)
    add("Practice", minutes=60)
    add("Later", after=goal)
    add("Vacation", until="2026-02-01")
    data = {"from": "09:00", "to": "11:00", "busy": "09:10-09:45", "default": 10}
    plan = day_plan.plan(tasks.sidebar("read")["items"], data, model(order=[0, 1], reason="test"))
    assert plan["capacity"] == 85 and len(plan["rows"]) == 2
    assert [r["planned"] for r in plan["rows"]] == ["2026-01-02T09:45", ""]
    assert item(goal)["planned"] == "2026-01-02T09:00"
    for bad in (dict(busy="12:00-10:00"), dict(calendar="bad"), dict(default=0)):
        with pytest.raises(ValueError):
            day_plan.plan([item(add("Extra"))], data | bad)


@pytest.mark.unit
def test_calendar_events():
    def calendar(props):
        blocks = events(
            "BEGIN:VCALENDAR\nBEGIN:VEVENT\n" + props + "\nEND:VEVENT\nEND:VCALENDAR",
            date(2026, 1, 2),
            1,
        )
        return [(block["start"], block["end"]) for block in blocks]

    event = "DTSTART:20260102T110000\nDTEND:20260102T120000"
    assert calendar(event) == [(660, 720)]
    assert calendar("DTSTART:20260102T110000\nDURATION:PT45M") == [(660, 705)]
    assert calendar("DTSTART:20260101T233000\nDURATION:PT1H") == [(0, 30)]
    assert calendar("DTSTART;VALUE=DATE:20260102") == [(0, 1440)]
    assert calendar("DTSTART:20260102T110000") == []
    assert calendar(event + "\nSTATUS:CANCELLED") == []
    assert calendar("DTSTART;VALUE=DATE:20260102\nDTEND;VALUE=DATE:20260103") == [(0, 1440)]
    assert calendar(event + "\nRRULE:FREQ=DAILY") == [(660, 720)]
    with pytest.raises(ValueError):
        calendar(event + "\nRRULE:FREQ=MINUTELY")


def panel(page):
    def button(label, scope="#taskPanel"):
        return page.locator(scope).get_by_role("button", name=label, exact=True)

    def menu(title, action="Task activity"):
        row = page.locator("#taskGroups li").filter(has=page.locator("strong", has_text=title))
        row.hover()
        row.locator(".task-more").click()
        button(action, "#taskOptions").click()

    def field(label):
        return page.locator("#taskPanel").get_by_label(label, exact=True)

    return button, menu, field


@pytest.mark.e2e
@pytest.mark.browser
def test_suggested_tasks(chat_page):
    page = chat_page
    button, menu, field = panel(page)
    q = page.locator
    root = vault.configure("create")
    assert root is not None
    vault.execute(root, dict(op="create", path="Garden.md", content="Plant herbs"))
    q("#openTasks").click()
    q("#taskSuggested").click()
    q("#taskCapture").click()
    field("Text or corrections").fill("Buy milk\nRead books")
    field("Text or corrections").evaluate("""input=>{
      const dt = new DataTransfer();
      dt.items.add(new File([new Uint8Array(1000001)],"large.png"));
      input.dispatchEvent(new ClipboardEvent("paste",{clipboardData:dt}));
    }""")
    button("Find tasks").click()
    expect(q("#taskPanelError")).to_contain_text("1 MB")
    q("#taskPanelBody").evaluate("""el=>{
      const dt=new DataTransfer();
      dt.items.add(new File(["Buy hats"],"list.txt"));
      for(const type of ["dragover","drop"])
        el.dispatchEvent(new DragEvent(type,{dataTransfer:dt}));
    }""")
    button("Find tasks").click()
    expect(q("#taskGroups .task-section")).to_have_count(3)
    q("#taskViews [data-view=all]").click()
    q("#taskLayouts [data-layout=details]").click()
    q("#taskSidebar .task-suggestions button").first.click()
    expect(q("#taskGroups .task-section")).to_have_count(3)
    q("#taskViews [data-view=all]").click()
    q("#taskLayouts [data-layout=list]").click()
    q("#taskSuggested").click()
    button("Dismiss", "#taskGroups").first.click()
    expect(q("#taskGroups .task-section")).to_have_count(2)
    button("Edit", "#taskGroups").first.click()
    field("Title").fill("Read a book")
    field("Tags").fill("fun")
    button("Accept").click()
    expect(q("#taskGroups .task-section")).to_have_count(1)
    button("Accept", "#taskGroups").click()
    expect(q("#taskGroups")).to_have_text("No suggestions")
    q("#taskCapture").click()
    button("Scan notes").click()
    button("Open note", "#taskGroups").click()
    q("#noteMore").click()
    q("#noteTasks").click()
    expect(field("Text or corrections")).to_have_value("Plant herbs")
    button("Find tasks").click()
    button("Accept", "#taskGroups").click()
    expect(q("#taskGroups")).to_have_text("No suggestions")
    q("[data-view=all]").click()
    menu("Plant herbs")
    button("Open note").click()
    q("#noteMore").click()
    expect(q("#noteTasks")).to_be_visible()


@pytest.mark.e2e
@pytest.mark.browser
def test_collaboration_page(chat_page):
    page = chat_page
    button, menu, field = panel(page)
    q = page.locator
    today = str(date.today())
    goal = add(
        "Goal",
        target=10,
        progress=1,
        unit="m",
        review_on=today,
        context="garden",
        subtasks=[{"title": "Measure"}],
    )
    daily = add("Read", repeat="daily", due=today, weekly=2, minutes=15, parent=goal)
    agent = add("Draft", review=True, owner="reflexio")

    def work(state):
        tasks.work_once(lambda *_: (state, "Report"))
        q("#openTasks").click()
        expect(q("#taskGroups")).to_contain_text(state)
        menu("Draft")

    work("Needs input")
    field("Response or new instructions").fill("Go")
    button("Respond").click()
    expect(q("#taskGroups")).to_contain_text("Queued")
    work("Needs approval")
    button("Approve this step").click()
    expect(q("#taskGroups")).to_contain_text("Queued")
    work("Ready for review")
    button("Accept result").click()
    expect(q("#taskGroups")).not_to_contain_text("Draft")
    assert item(agent)["done"]
    menu("Read")
    button("Skip once").click()
    expect(q("#taskPanel")).not_to_be_visible()
    assert item(daily)["due"] > today
    menu("Read")
    button("Pause").click()
    expect(q("#taskGroups")).to_contain_text("Paused")
    button("Resume", "#taskGroups").click()
    button("Resume").click()
    expect(q("#taskGroups")).not_to_contain_text("Paused")
    menu("Goal")
    field("Review notes").fill("OK")
    button("Mark reviewed").click()
    expect(q("#taskPanel")).not_to_be_visible()
    menu("Goal")
    button("Measure").click()
    button("Add task").click()
    expect(q("#taskGroups strong").filter(has_text="Measure")).to_be_visible()
    menu("Measure")
    button("Delegate to Reflexio").click()
    field("Monitor until").fill("Done")
    button("Delegate to Reflexio").click()
    expect(q("#taskGroups")).to_contain_text("60 min")
    menu("Goal")
    button("Open task").click()
    q("#taskChips button").first.click()
    q("#taskPlanning summary").click()
    q("[name=minutes]").fill("17")
    q("#taskFields .primary").click()
    expect(q("#taskGroups")).to_contain_text("17 min")

    edits = []

    def assist(route):
        action = route.request.post_data_json["action"]
        if action == "book":
            edits.append(route.request.post_data_json["fields"]["slots"])
            if len(edits) == 1:
                return route.fulfill(status=503, json={})
        if action == "advise":
            return route.fulfill(
                json=dict(plan="Plan", next="Next", steps=["Verify"], description="new", minutes=22)
            )
        route.continue_()

    page.route("**/tasks", assist)
    for label in ["Use description", "Use estimate", "Add selected steps"]:
        menu("Goal", "Ask Reflexio")
        button("Suggest next steps").click()
        button(label).click()
        expect(q("#taskPanel")).not_to_be_visible()
    assert item(goal)["subtasks"][-1]["title"] == "Verify"
    q("[data-view=today]").click()
    q("#planDay").click()
    field("Plan seven days").check()
    button("Preview plan").click()
    button("Apply plan").click()
    expect(q("#taskPanelError")).to_contain_text("Could not finish")
    assert not item(goal).get("planned")
    button("Apply plan").click()
    expect(q("#undoPlan")).to_be_visible()
    assert edits[0] == edits[1] and item(goal)["planned"]
    q("#undoPlan").click()
    button("Undo plan").click()
    expect(q("#undoPlan")).to_be_hidden()
    assert not item(goal)["planned"]


@pytest.mark.browser
@pytest.mark.e2e
def test_capture_selection_and_monitor_controls(chat_page):
    page = chat_page
    q = page.locator
    button, menu, field = panel(page)
    q("#chat textarea").fill("Read the manual")
    page.get_by_role("button", name="Send", exact=True).click()
    reply = page.get_by_text("Offline demo: Read the manual", exact=True)
    expect(reply).to_be_visible()
    reply.select_text()
    q("#captureSelection").click()
    expect(field("Text or corrections")).to_have_value("Offline demo: Read the manual")
    field("Text or corrections").fill("Read")
    button("Find tasks").click()
    expect(q("#taskGroups")).to_contain_text("Read")
    q("#taskCapture").click()
    field("Suggest tasks after each new chat turn").check()
    expect(q("#taskPanelBody")).not_to_have_attribute("inert", "")
    assert task_assist.automatic()
    button("Scan chats").click()
    expect(q("#taskGroups .task-section").first).to_be_visible()
    q("#taskCapture").click()
    field("Image or document").set_input_files(
        dict(
            name="shot.png",
            mimeType="image/png",
            buffer=Path("src/reflexio_agent/interfaces/assets/app-icon.png").read_bytes(),
        )
    )
    field("Text or corrections").fill("Check screenshot")
    button("Find tasks").click()
    expect(q("#taskGroups")).to_contain_text("Check screenshot")
    uid = add("Monitor", owner="reflexio", condition="Check clock", interval=30)
    tasks.work_once(lambda *_: ("Monitoring", "No change"))
    q("[data-view=all]").click()
    expect(q("#taskGroups")).to_contain_text("Monitoring", timeout=12000)
    menu("Monitor")
    button("Pause").click()
    expect(q("#taskGroups")).to_contain_text("Paused")
    assert item(uid)["paused"]
    menu("Monitor")
    button("Resume").click()
    expect(q("#taskGroups")).to_contain_text("Monitoring")
    menu("Monitor", "Ask Reflexio")
    button("Suggest next steps").click()
    expect(q("#taskPanelError")).to_contain_text("Could not finish")
    q("#taskPanelClose").click()
    menu("Monitor")
    change(uid, paused=True)
    button("Pause").click()
    expect(q("#taskPanelError")).to_contain_text("This task changed")


@pytest.mark.integration
def test_chat_continues_work_with_files():
    from reflexio_agent.configuration import home
    from reflexio_agent.configuration.storage import internal
    from reflexio_agent.core.capabilities import Capabilities
    from reflexio_agent.core.engine import Environment

    uid = add("Edit a file", owner="reflexio", review=True)
    env = Environment(
        Session(str(uuid4())),
        None,
        SimpleNamespace(check=lambda: None),
        None,
        None,
        capabilities=Capabilities(task_access=True),
    )

    def decide(action, **args):
        row = env.dispatch("tasks", {"op": "list"}, "")["items"][0]
        return env.dispatch(
            "tasks",
            {"id": uid, "run": row["run"], "revision": row["revision"], "op": action, **args},
            "",
        )

    def work(sid, t):
        folder = internal(home(), "workspaces") / sid
        folder.mkdir(parents=True, exist_ok=True)
        draft = folder / "draft.txt"
        if not t.get("reply"):
            draft.write_text("First")
            return "Needs input", "What should I append?"
        assert draft.read_text() == "First"
        if t["reply"] == "Second":
            return "Needs approval", "Append Second?"
        draft.write_text("First Second")
        return "Ready for review", "Check draft.txt"

    tasks.work_once(work)
    initial = item(uid)
    with pytest.raises(ValueError):
        decide("respond", run="wrong", answer="Second")
    with pytest.raises(tasks.SharingDenied):
        tasks.execute(dict(op="approve", id=uid, revision=initial["revision"]), paired=True)
    decide("respond", answer="Second")
    tasks.work_once(work)
    assert item(uid)["state"] == "Needs approval"
    with pytest.raises(tasks.StaleTask):
        decide("approve", revision=initial["revision"])
    decide("approve")
    tasks.work_once(work)
    assert item(uid)["run"] == initial["run"]
    decide("accept")
    assert item(uid)["done"]
    assert (
        internal(home(), "workspaces") / initial["run"] / "draft.txt"
    ).read_text() == "First Second"


def test_chat_reviews_drafts_without_tasks_page():
    from reflexio_agent.core.capabilities import Capabilities
    from reflexio_agent.core.engine import Environment
    from reflexio_agent.interfaces import pages

    pages.change("remove", "tasks")
    session = Session(str(uuid4()))
    env = Environment(
        session,
        None,
        SimpleNamespace(check=lambda: None),
        None,
        None,
        capabilities=Capabilities(task_access=True),
    )

    def chat(op, **fields):
        return env.dispatch("tasks", {"op": op, **fields}, "")

    for title in ("Mail card", "Water plants"):
        chat("suggest", title=title, reason="From chat")
    first, second = chat("suggestions")["items"]
    assert "session" not in first
    chat("accept_suggestion", id=first["id"], owner="reflexio", title="Send card")
    chat("dismiss", id=second["id"])
    assert not chat("suggestions")["items"]
    assert "rows" in chat("plan", **{"from": "08:00", "to": "17:00"})
    with pytest.raises(tasks.StaleTask):
        tasks.sidebar("accept_suggestion", item_id=first["id"])
    with pytest.raises(tasks.SharingDenied):
        tasks.execute({"op": "suggestions"}, paired=True)
    pages.change("restore", "tasks")
    (item,) = tasks.sidebar("read")["items"]
    assert item["title"] == "Send card" and item.get("owner", "me") == "me"
    assert item["session"] == session.id


@pytest.mark.e2e
@pytest.mark.browser
def test_configured_capture_and_access(chat_page):
    p = chat_page
    q = p.locator
    drafts = task_assist.propose({"text": "Buy hats\nBuy oats"}, None)
    q("#openTasks").click()

    def parse(route):
        if route.request.post_data_json["action"] == "parse":
            return route.fulfill(json=drafts)
        route.continue_()

    p.route("**/tasks", parse)
    q("#taskAdd").click()
    q("#taskName").fill("Buy hats and oats")
    q("#taskSubmit").click()
    expect(q("#taskGroups .task-section")).to_have_count(2)
    q("[data-view=all]").click()
    q("#taskAdd").click()
    q("#taskName").fill("Keep as one")
    q("#chooseContent").click()
    q("#taskPlanning summary").click()
    q("[name=minutes]").fill("35")
    q("#taskDue").fill("2030-02-01")
    q("#taskSubmit").click()
    expect(q("#taskError")).to_contain_text("Review and save manually")
    p.evaluate("workspace=false; taskView.access()")
    expect(q("#taskPlanning")).to_be_hidden()
    p.evaluate("workspace=true; taskView.access()")
    expect(q("[name=minutes]")).to_have_value("35")
    q("#taskSubmit").click()
    expect(q("#taskGroups")).to_contain_text("35 min")
    assert tasks.sidebar("read")["items"][0]["due"] == "2030-02-01"


def test_recurring_prerequisite():
    routine = add("Routine", repeat="daily", due=str(date.today()))
    job = add("After routine", owner="reflexio", after=routine)
    change(routine, "skip")
    assert item(job)["after"] == routine
    change(routine, "complete")
    assert not item(job).get("after")
    tasks.work_once(lambda *_: ("Completed", "Verified"))
    assert item(job)["done"]


def test_retry_edited_acceptance(monkeypatch):
    draft = task_assist.propose({"text": "Send letter"}, None)["items"][0]
    original = tasks._save

    def save(path, state):
        if path.name == "task-suggestions.json":
            raise OSError("disk full")
        original(path, state)

    monkeypatch.setattr(tasks, "_save", save)
    with pytest.raises(OSError):
        task_assist.inbox("accept", identity=draft["id"], changes={"title": "Send mail"})
    monkeypatch.setattr(tasks, "_save", original)
    assert not task_assist.inbox("accept", identity=draft["id"])["items"]
    assert [t["title"] for t in tasks.sidebar("read")["items"]] == ["Send mail"]


def test_capture_preserves_input_and_configured_single_task(monkeypatch):
    import json

    session = Session(str(uuid4()))
    session.add("r", "user", "Buy oats")
    session.add("r", "assistant", "x" * 10000)
    session.add("r", "finished", "complete")
    task_assist.automatic(True)

    def ask(messages, purpose):
        content = json.loads(messages[-1]["content"][1]["text"])[0]
        assert content.startswith("Buy oats\n") and len(content) == 8000
        return {"tasks": []}

    task_assist.review_chat(session, lambda check: SimpleNamespace(ask=ask))
    monkeypatch.setattr(
        task_assist, "sidebar_sessions", lambda _: [{"id": session.id, "title": "Shopping"}]
    )

    def missing(self):
        raise FileNotFoundError

    monkeypatch.setattr(Session, "events", missing)
    assert not task_assist.sources({"scan": "chats"})
    with pytest.raises(ValueError):
        tasks.parse_task("Buy oats", model(tasks=[{"title": "Oats"}]), single=True)
    assert not task_assist.inbox()["items"]


def test_clock_moves_during_planning(monkeypatch):
    times = iter([datetime(2026, 1, 1, 8, 59, 50), datetime(2026, 1, 1, 9, 0, 10)])

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return next(times)

    monkeypatch.setattr(day_plan, "datetime", Clock)
    uid = add("Call", minutes=1)
    plan = day_plan.plan(
        [item(uid)],
        {"from": "09:00", "to": "10:00", "busy": "09:02-09:03:30"},
        model(order=[0], reason=""),
    )
    assert plan["capacity"] == 57
    assert plan["rows"][0]["planned"] == "2026-01-01T09:01"


@pytest.mark.integration
def test_pause_before_engine_start(monkeypatch):
    from reflexio_agent.core import engine
    from reflexio_agent.interfaces import web

    uid = add("Delay startup", owner="reflexio")

    def unexpected(*args, **kwargs):
        pytest.fail("Paused worker reached the provider")

    monkeypatch.setattr(engine, "Requests", unexpected)

    def start(sid, task):
        change(uid, "pause_run")
        result = web.perform_task(sid, task, "test")
        assert "Run cancelled" in Session(sid).events()[-1]["data"]
        return result

    tasks.work_once(start)
    paused = item(uid)
    assert paused["state"] == "Paused"
    change(uid, "respond", answer="Resume")

    def resume(sid, task):
        assert sid == paused["run"] and not tasks.TaskSession(sid).cancelled("fresh")
        return "Completed", "Done"

    tasks.work_once(resume)
    assert item(uid)["done"]


@pytest.mark.integration
def test_board_stages(tmp_path):
    uid = add("Write")
    before = item(uid)
    change(uid, in_progress=True)
    assert item(uid)["in_progress"]
    assert "STATUS:IN-PROCESS" in (tmp_path / "tasks" / f"{uid}.ics").read_text()
    with pytest.raises(tasks.StaleTask):
        tasks.sidebar(
            "edit", item_id=uid, fields=dict(revision=before["revision"], in_progress=False)
        )
    with pytest.raises(ValueError, match="stage"):
        change(uid, in_progress=1)
    change(uid, "complete")
    assert item(uid)["done"] and not item(uid)["in_progress"]
    with pytest.raises(tasks.StaleTask):
        change(uid, in_progress=True)
    change(uid, "reopen")
    assert not item(uid)["in_progress"]
    routine = add("Read", due=date.today().isoformat(), repeat="daily")
    change(routine, in_progress=True)
    change(routine, "complete")
    assert not item(routine)["in_progress"] and not item(routine)["done"]


@pytest.mark.browser
@pytest.mark.e2e
def test_task_layouts(chat_page):
    today = date.today()
    other = today + timedelta(days=1 if today.day < 27 else -1)
    uid = add("Check budget", due=today.isoformat(), time="11:30", priority=1)
    add("Read notes")
    q = chat_page.locator
    q("#openTasks").click()
    expect(q("#taskLayouts [data-layout=list]")).to_have_attribute("aria-pressed", "true")
    q("button[data-layout=calendar]").press("Enter")
    expect(q(".task-agenda")).to_be_visible()
    q('.task-day [aria-current="date"]').press("ArrowRight")
    expect(q('.task-day [aria-pressed="true"]')).to_be_focused()
    q(".calendar-tools .next").click()
    q(".calendar-tools .previous").click()
    q(".go-today").click()
    q(".calendar-tools").get_by_text("Week", exact=True).click()
    expect(q(".task-day")).to_have_count(7)
    q(".calendar-tools .previous").click()
    q(".go-today").click()
    q(".calendar-tools").get_by_text("Month", exact=True).click()
    q("#taskUndated").click()
    expect(q(".task-body")).to_contain_text("Read notes")
    cell = q(f'[data-day="{other}"]')
    cell.locator("button").click()
    q("#addOnDay").click()
    expect(q("#taskDue")).to_have_value(other.isoformat())
    q("#taskClose").click()
    q(".calendar-task").drag_to(cell)
    expect(cell.locator(".calendar-task")).to_have_text("11:30 Check budget")
    assert item(uid)["due"] == other.isoformat() and item(uid)["time"] == "11:30"
    q(".calendar-task").click()
    q("#taskName").fill("Review budget")
    q("#taskFields .primary").click()
    expect(q(".calendar-task")).to_contain_text("Review budget")
    q("button[data-layout=board]").click()
    progress = q('[data-lane="In progress"]')
    card = q(".task-lane li").filter(has_text="Review budget")
    card.drag_to(progress)
    expect(progress).to_contain_text("Review budget")
    card.hover()
    card.locator(".task-more").click()
    q("#taskOptions").get_by_text("Move to To do").click()
    expect(progress).not_to_contain_text("Review budget")
    card.drag_to(q('[data-lane="Completed"]'))
    expect(card).to_have_count(0)
    q(".task-lane").get_by_text("Show completed").click()
    expect(card.locator("input")).to_be_checked()
    card.drag_to(q('[data-lane="To do"]'))
    expect(card.locator("input")).not_to_be_checked()
    q("#taskFilter").click()
    q('[data-filter="Group by"]').click()
    q("#taskChoices").get_by_text("Priority", exact=True).click()
    expect(q("[data-lane=High]")).to_contain_text("Review budget")
    q("#taskSuggested").click()
    expect(q("#taskLayouts")).to_be_hidden()
    q("#taskViews [data-view=all]").click()
    chat_page.reload()
    q("#openTasks").click()
    expect(progress).to_be_visible()
    chat_page.set_viewport_size({"width": 390, "height": 844})
    for layout in ["board", "calendar", "list"]:
        q(f"button[data-layout={layout}]").click()
        assert q("#tasks").evaluate("e=>e.scrollWidth<=e.clientWidth")


@pytest.mark.browser
@pytest.mark.e2e
def test_failed_save_preserves_task_editor(chat_page):
    uid = add("Original")
    q = chat_page.locator
    q("#openTasks").click()
    q(".task-body").click()
    q("#taskName").fill("Draft")
    change(uid, priority=1)
    q("#taskFields .primary").click()
    expect(q("#taskError")).to_contain_text("changed")
    expect(q("#taskLayouts")).to_have_js_property("inert", True)
    expect(q("#taskName")).to_have_value("Draft")
    q("#taskCancel").click()
    chat_page.evaluate("""() => {
        const save = Storage.prototype.setItem;
        Storage.prototype.setItem = function(key, value) {
            if (key === "taskLayout") throw new DOMException("Full", "QuotaExceededError");
            save.call(this, key, value);
        };
    }""")
    q("button[data-layout=board]").click()
    expect(q('[data-lane="To do"]')).to_contain_text("Original")


@pytest.mark.unit
def test_week_slots_and_conflicts(tmp_path, monkeypatch):
    class Morning(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 4, 8)

    monkeypatch.setattr(day_plan, "datetime", Morning)
    cal = tmp_path / "calendars" / "events.ics"
    cal.parent.mkdir()
    cal.write_text(
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:20270104T090000\nUID:1\n"
        "DURATION:PT30M\nRRULE:FREQ=DAILY\nEND:VEVENT\nBEGIN:VEVENT\nUID:1\n"
        "RECURRENCE-ID:20270105T090000\nSTATUS:CANCELLED\nEND:VEVENT\nEND:VCALENDAR"
    )
    args = dict(days=2, cap=50, buffer=5)
    tasks.planning_hours(args)
    locked = add("Busy", locked=True, planned="2027-01-04T10:00", minutes=20)
    flex = add(
        "Focus",
        due="2027-01-04",
        repeat="daily",
        minimum=20,
        minutes=50,
        preferred="09:30",
        flex_from="09:00",
        flex_to="10:00",
        planned="2027-01-04T10:00",
    )
    other = add("Read", minutes=50)
    preview = tasks.execute(dict(op="agenda", days=2))
    assert set(preview["conflicts"]) == {flex, locked} and len(preview["events"]) == 1
    slots = {r["id"]: r for r in preview["rows"]}
    assert slots[flex]["minutes"] == 25 and slots[flex]["planned"] == "2027-01-04T09:35"
    assert slots[other]["planned"] == "2027-01-05T09:00"
    request = dict(op="book", slots=slots, snapshot=preview["snapshot"], options=args)
    original = cal.read_bytes()
    cal.unlink()
    with pytest.raises(tasks.StaleTask):
        tasks.execute(request)
    cal.write_bytes(original)
    for bad in (
        {},
        {locked: slots[other]},
        {other: dict(slots[other], planned="2027-01-04T09:00")},
    ):
        with pytest.raises(ValueError):
            tasks.execute(request | dict(slots=bad))
    assert not item(other).get("planned")
    batch = tasks.execute(request, check=lambda: None)
    undo = dict(op="undo_plan", **batch)
    assert item(flex)["block"] == 25
    tasks.execute(undo)
    assert item(flex)["planned"].endswith("10:00")
    with pytest.raises(ValueError):
        tasks.execute(undo)
    request["snapshot"] = tasks.execute(dict(op="agenda", days=2))["snapshot"]
    batch = tasks.execute(request)
    change(other, minutes=60)
    with pytest.raises(ValueError):
        tasks.execute(dict(op="undo_plan", **batch))
    assert cal.read_bytes() == original
    with pytest.raises(ValueError):
        change(flex, flex_to="08:30")
    with pytest.raises(ValueError):
        add("No start", locked=True)
    for op in ("book", "clock_in", "agenda", "undo_plan"):
        with pytest.raises(tasks.SharingDenied):
            tasks.sidebar(op, paired=True)


@pytest.mark.unit
def test_personal_timer_and_estimates():
    a = add("Read", tags=["paper"], minutes=30)
    b = add("Write", tags=["paper"])
    change(a, "clock_in")
    for uid in (a, b):
        with pytest.raises(ValueError):
            change(uid, "clock_in")
    change(a, "clock_out")
    assert item(a)["spent"] == 1
    change(a, actual=15)
    assert day_plan.duration(item(a), 10) == 15
    change(a, "complete")
    plan = tasks.execute({"op": "agenda"})
    assert plan["rows"][0]["learned"] and plan["rows"][0]["minutes"] == 15
    change(b, "clock_in")
    change(b, "complete")
    assert not item(b)["timer"]


@pytest.mark.browser
@pytest.mark.e2e
def test_agenda_and_tracked_time(chat_page, tmp_path):
    page = chat_page
    q = page.locator
    button, menu, field = panel(page)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    uid = add("Outline", minutes=25)
    add("Overdue", due="2020-01-01")
    cal = tmp_path / "calendars" / "agenda.ics"
    cal.parent.mkdir()
    cal.write_text(
        f"BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:{date.today():%Y%m%d}T090000\n"
        "SUMMARY:Demo\nDURATION:PT30M\nRRULE:FREQ=DAILY\nEND:VEVENT\nEND:VCALENDAR"
    )

    def advise(route):
        if route.request.post_data_json["action"] == "advise":
            return route.fulfill(json=dict(plan="Schedule", steps=["Share outline"]))
        route.continue_()

    page.route("**/tasks", advise)
    q("#openTasks").click()
    menu("Outline")
    button("Start timer").click()
    expect(q("#taskGroups")).to_contain_text("Minutes spent")
    menu("Outline")
    button("Stop timer").click()
    expect(q("#taskPanel")).to_be_hidden()
    menu("Outline")
    button("Planned time").click()
    field("Planned time").fill(tomorrow + "T09:00")
    button("Save").click()
    expect(q("#taskPanelError")).not_to_be_empty()
    field("Planned time").fill(tomorrow + "T11:00")
    button("Save").click()
    expect(q("#taskPanel")).to_be_hidden()
    assert item(uid)["block"] == 24
    q("[data-view=today]").click()
    expect(q("#taskGroups")).to_contain_text("At risk")
    button("Delegate to Reflexio", "#taskGroups").first.click()
    q("#taskPanelClose").click()
    q(".day-brief button").first.click()
    button("Prepare meeting").click()
    button("Capture tasks").click()
    expect(q("#taskPanel textarea")).to_have_value("Share outline")
    q("#taskPanelClose").click()
    q("[data-view=all]").click()
    q("button[data-layout=calendar]").click()
    button("Day", ".calendar-tools").click()
    q(".calendar-tools .next").click()
    q(".time-grid button").filter(has_text="Demo").click()
    field("Meeting notes").fill("Follow up")
    button("Capture follow-ups").click()
    expect(q("#taskPanel textarea")).to_have_value("Follow up")
    q("#taskPanelClose").click()
    q(".time-grid button").filter(has_text="Outline").drag_to(q(f'[data-slot="{tomorrow}T12:00"]'))
    button("Save").click()
    expect(q("#taskPanel")).to_be_hidden()
    assert item(uid)["planned"] == tomorrow + "T12:00" and not item(uid)["due"]


@pytest.mark.unit
def test_reserve_saved_tasks_and_midnight_buffers(monkeypatch):
    class Morning(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 4, 7)

    monkeypatch.setattr(day_plan, "datetime", Morning)
    fixed = add("Booked", planned="2027-01-04T09:00", minutes=60)
    urgent = add("Urgent", due="2027-01-04", minutes=60)
    opts = {"from": "09:00", "to": "10:00"}
    preview = tasks.execute(dict(op="plan", **opts))
    slots = {r["id"]: r for r in preview["rows"] if r["planned"]}
    assert list(slots) == [fixed]
    tasks.execute(dict(op="book", slots=slots, snapshot=preview["snapshot"], options=opts))
    calendar = (
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:20270104T234500\n"
        "DURATION:PT10M\nEND:VEVENT\nEND:VCALENDAR"
    )
    change(urgent, due="2027-01-05", until="2027-01-05", minutes=5)
    req = dict(op="plan", days=2, calendar=calendar, buffer=15) | {"from": "00:00", "to": "01:00"}
    assert tasks.execute(req)["rows"][0]["planned"] == "2027-01-05T00:10"
    times = iter([datetime(2027, 1, 4, 8, 59), datetime(2027, 1, 4, 9, 2)])
    monkeypatch.setattr(Morning, "now", lambda: next(times))
    response = day_plan.plan([item(fixed)], opts, model(order=[0], reason=""))
    assert not response["rows"]


@pytest.mark.unit
def test_calendar_fall_back_and_unsupported_range(monkeypatch):
    import time

    try:
        with monkeypatch.context() as env:
            env.setenv("TZ", "America/New_York")
            time.tzset()
            event = (
                "BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:20261101T055000Z\n"
                "DTEND:20261101T061000Z\nEND:VEVENT\nEND:VCALENDAR"
            )
            block = events(event, date(2026, 11, 1), 1)[0]
            assert block["start"] <= 60 and block["end"] >= 120
            with pytest.raises(ValueError):
                events(
                    event.replace(
                        "DTEND:", "RECURRENCE-ID;RANGE=THISANDFUTURE:20261101T055000Z\nDTEND:"
                    ),
                    date(2026, 11, 1),
                    1,
                )
    finally:
        time.tzset()


@pytest.mark.unit
def test_correct_running_timer_and_external_completion(tmp_path):
    one = add("Read", minutes=20)
    two = add("Write")
    change(one, "clock_in")
    change(one, actual=5)
    assert item(one)["spent"] == 5 and not item(one)["timer"]
    change(one, "clock_in")
    path = tmp_path / "tasks" / (one + ".ics")
    path.write_bytes(path.read_bytes().replace(b"STATUS:NEEDS-ACTION", b"STATUS:COMPLETED"))
    assert item(one)["done"] and not item(one)["timer"] and item(one)["spent"] == 5
    change(two, "clock_in")
    assert item(two)["timer"]
    removed = tmp_path / "tasks" / (two + ".ics")
    raw = removed.read_bytes()
    removed.unlink()
    other = add("Sort")
    change(other, "clock_in")
    removed.write_bytes(raw)
    assert not item(two)["timer"] and item(other)["timer"]


@pytest.mark.unit
def test_task_review_retains_correction_after_long_prompt(monkeypatch):
    session = Session(str(uuid4()))
    task_assist.automatic(True)
    session.add("r", "user", "Plan the orchard meeting on Monday. " + "x" * 9000)
    session.add("r", "direction", "Actually Tuesday.")
    session.add("r", "assistant", "Noted.")
    session.add("r", "finished", "complete")
    rows = []
    monkeypatch.setattr(task_assist, "propose", lambda data, model, **kw: rows.append(data))
    task_assist.review_chat(session, lambda check: None)
    assert rows[0]["text"].startswith("Plan the orchard meeting")
    assert rows[0]["text"].endswith("Actually Tuesday.\nNoted.")
    assert len(rows[0]["text"]) <= 8000


@pytest.mark.browser
@pytest.mark.e2e
def test_workspace_task_details(chat_page):
    page = chat_page
    q = page.locator
    mine = add("Pick dates", content="Choose a weekend", due=date.today().isoformat())
    delegated = add("Compare stays", owner="reflexio", review=True)
    tasks.work_once(lambda _, t: task_progress.outcome("Cypress House\nTASK_COMPLETED", True, t))
    q("#openTasks").click()
    expect(q("#taskLayouts [data-layout=details]")).to_be_visible()
    q("#taskSidebar").get_by_text("Me", exact=True).click()
    expect(q("#taskGroups")).not_to_contain_text("Compare stays")
    q("#taskSidebar").get_by_text("All", exact=True).click()
    q("#taskLayouts [data-layout=details]").press("Enter")
    expect(q("#taskGroups")).to_contain_text("Cypress House")
    review = q("#taskSidebar button").filter(has_text="Compare stays")
    expect(review.locator("[data-state=attention]")).to_be_visible()
    expect(review).to_contain_text("Ready for review")
    q("#taskGroups textarea").fill("Check fees")
    q("#taskSidebar").get_by_text("Pick dates", exact=True).click()
    expect(q("#taskGroups")).to_contain_text("Choose a weekend")
    q("#taskLayouts [data-layout=board]").click()
    q("#taskLayouts [data-layout=details]").click()
    expect(q("#taskGroups")).to_contain_text("Pick dates")
    q("#taskSidebar").get_by_text("Compare stays", exact=True).click()
    expect(q("#taskGroups textarea")).to_have_value("Check fees")
    q("#taskGroups").get_by_text("Accept result", exact=True).click()
    expect(q("#taskGroups")).to_contain_text("Pick dates")
    expect(review).to_have_count(0)
    q("#taskFilter").click()
    page.get_by_role("switch", name="Completed tasks").check()
    expect(review.locator("[data-state=completed]")).to_be_visible()
    q("#taskFilter").click()
    page.get_by_role("switch", name="Completed tasks").uncheck()
    assert item(delegated)["done"]
    page.set_viewport_size({"width": 390, "height": 800})
    q("#taskGroups").get_by_text("Complete", exact=True).click()
    expect(q("#taskGroups")).to_have_text("No tasks")
    assert item(mine)["done"]


@pytest.mark.browser
@pytest.mark.e2e
def test_details_keeps_selection_visible_during_review(chat_page):
    page = chat_page
    page.set_viewport_size({"width": 1080, "height": 570})
    q = page.locator
    for i in range(14):
        add(f"Personal task {i}")
    add("Review trip", owner="reflexio", review=True)
    tasks.work_once(lambda _, t: task_progress.outcome("Ready\nTASK_COMPLETED", True, t))
    q("#openTasks").click()
    q("#taskLayouts [data-layout=details]").click()
    last = q("#taskSidebar button").last
    last.click()
    expect(q("#taskSidebar [aria-current]")).to_be_in_viewport()
    q("#taskSidebar").get_by_text("Review trip").click()
    expect(q("#taskSidebar [aria-current]")).to_be_in_viewport()
    q("#taskGroups textarea").fill("Please adjust")
    q("#taskGroups summary").first.click()
    q("#taskGroups").get_by_label("New child task").fill("Read terms")
    q("#taskGroups").get_by_text("Add task", exact=True).click()
    expect(q("#taskSidebar")).to_contain_text("Read terms")
    expect(q("#taskGroups textarea")).to_have_value("Please adjust")
    q("#taskGroups summary").first.click()
    q("#taskGroups button").filter(has_text="Read terms").click()
    q("#taskPanelClose").click()
    q("#openTasks").click()
    expect(q("#taskGroups")).to_have_js_property("inert", False)
    expect(q("#taskGroups h2")).to_have_text("Review trip")
    q("#taskGroups").get_by_text("Open task", exact=True).click()
    q("#taskName").fill("Review Carmel trip")
    q("#taskFields .primary").click()
    expect(q("#taskGroups h2")).to_have_text("Review Carmel trip")
    expect(q("#taskGroups textarea")).to_have_value("")
    q("#taskGroups").get_by_text("Restore original draft").click()
    expect(q("#taskGroups textarea")).to_have_value("Please adjust")
    page.route("**/tasks", lambda route: None)
    q("#taskGroups").get_by_text("Respond", exact=True).click()
    expect(q("#taskAdd")).to_be_disabled()


@pytest.mark.browser
@pytest.mark.e2e
def test_details_draft_tracks_field_when_task_requests_input(chat_page):
    q = chat_page.locator
    add("Review trip", owner="reflexio", review=True)
    q("#openTasks").click()
    q("#taskLayouts [data-layout=details]").click()
    q("#taskGroups summary").first.click()
    q("#taskGroups").get_by_label("New child task").fill("Read terms")
    q("#openSessions").click()
    tasks.work_once(lambda _, t: task_progress.outcome("Which hotel?\nTASK_INPUT", True, t))
    q("#openTasks").click()
    expect(q("#taskGroups textarea")).to_have_value("")
    expect(q("#taskGroups").get_by_label("New child task")).to_have_value("Read terms")
    q("#taskGroups textarea").fill("Check the first one")
    q("#taskGroups").get_by_text("Respond", exact=True).click()
    expect(q("#taskGroups")).to_contain_text("Queued")

    def follow_up(run_id, task):
        Session(run_id).write_draft("Checking availability")
        q("#openTasks").click()
        expect(q("#taskGroups")).to_contain_text("Checking availability")
        return task_progress.outcome("Available\nTASK_COMPLETED", True, task)

    tasks.work_once(follow_up)


@pytest.mark.browser
@pytest.mark.e2e
def test_hidden_task_editor_does_not_block_mobile_drawer(chat_page):
    add("Original")
    q = chat_page.locator
    q("#openTasks").click()
    q(".task-body").click()
    q("#taskName").fill("Draft")
    q("#openSessions").click()
    chat_page.set_viewport_size({"width": 390, "height": 844})
    expect(q("#sidebar")).to_be_hidden()
    q("#sidebarToggle").click()
    chat_page.keyboard.press("Escape")
    expect(q("#sidebar")).to_be_hidden()
    q("#sidebarToggle").click()
    q("#openTasks").click()
    expect(q("#taskName")).to_have_value("Draft")


@pytest.mark.integration
@pytest.mark.parametrize("reenable", [True, False])
def test_chat_capture_skips_explicit_drafts_and_rechecks_opt_in(reenable):
    session = Session(str(uuid4()))
    session.add("first", "user", "Suggest a task for buying oats")
    result = tasks.execute({"op": "suggest", "title": "Buy oats"}, session=session.id)
    session.add("first", "tool_result", {"tool": "tasks", "result": result})
    session.add("first", "finished", "complete")
    task_assist.automatic(True)
    task_assist.review_chat(session, lambda check: pytest.fail("Already proposed"))
    assert len(task_assist.inbox()["items"]) == 1
    assert tasks.execute({"op": "list"})["items"] == []

    session.add("second", "user", "I need to check tickets.")
    session.add("second", "finished", "complete")

    def disable(*args):
        task_assist.automatic(False)
        if reenable:
            task_assist.automatic(True)
        return {"tasks": [{"title": "Check tickets"}]}

    with pytest.raises(InterruptedError):
        task_assist.review_chat(session, lambda check: SimpleNamespace(ask=disable))
    assert len(task_assist.inbox()["items"]) == 1
    task_assist.automatic(True)
    task_assist.review_chat(session, lambda check: model(tasks=[dict(title="Check tickets")]))
    assert len(task_assist.inbox()["items"]) == 2


@pytest.mark.integration
def test_chat_capture_revoked_before_dispatch(monkeypatch):
    from reflexio_agent import models

    session = Session(str(uuid4()))
    session.add("r", "user", "I need to check tickets.")
    session.add("r", "finished", "complete")
    task_assist.automatic(True)
    monkeypatch.setattr(models.httpx, "stream", lambda *a, **kw: pytest.fail("Sent after opt-out"))

    def make_model(check):
        return models.Requests(
            dict(
                provider="openai",
                base_url="http://localhost",
                model="test",
                calls=1,
                otlp_endpoint="",
            ),
            lambda *_: task_assist.automatic(False),
            check,
        )

    with pytest.raises(InterruptedError):
        task_assist.review_chat(session, make_model)
    assert task_assist.inbox()["items"] == []


@pytest.mark.integration
def test_failed_opt_in_leaves_automatic_capture_off(monkeypatch):
    import json

    def fail_write(value, stream):
        raise OSError("Disk full")

    monkeypatch.setattr(json, "dump", fail_write)
    with pytest.raises(OSError, match="Disk full"):
        task_assist.automatic(True)
    assert not task_assist.automatic()
