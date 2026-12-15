import sys
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent import cli
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import pages
from reflexio_agent.tools import tasks


@pytest.mark.integration
def test_installation(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    def command(*args):
        monkeypatch.setattr(sys, "argv", ["reflexio-agent", "interface", *args])
        cli.agent_main()
        return capsys.readouterr().out

    assert "dashboard" in command("list")
    root = pages.directory()
    source = root / "dashboard/view.js"
    source.write_text("tampered")
    template = b"<!-- view scripts -->"
    assert b"mountDashboard" not in pages.render(template)
    pages.initialize()
    assert b"mountDashboard" in pages.render(template)
    for name in pages.BUILTINS:
        assert name not in command("remove", name)
        assert not (root / name).exists()
    assert "none" in command("list")
    tasks.execute({"op": "create", "title": "Survives removal"})
    before = {f: f.read_bytes() for f in tmp_path.rglob("*.ics")}
    assert before
    for name in pages.BUILTINS:
        assert name in command("restore", name)
    assert all(f.read_bytes() == data for f, data in before.items())
    path = tmp_path / "file.html"
    path.write_text("hello")
    assert "work" in command("save", "work", str(path))
    assert pages.custom("work") == "hello"
    for args in [
        ("remove",),
        ("save", "work", str(path)),
        ("remove", "../work"),
        ("save", "tasks", str(path)),
        ("restore", "work"),
    ]:
        with pytest.raises(SystemExit):
            command(*args)
    assert "work" not in command("remove", "work")
    (root / "work.html").symlink_to(path)
    with pytest.raises(ValueError):
        pages.custom("work")
    pages.change("remove", "dashboard")
    (root / "dashboard").symlink_to(tmp_path)
    for action in ("remove", "restore"):
        with pytest.raises(ValueError):
            pages.change(action, "dashboard")
    root.rename(tmp_path / "other")
    root.symlink_to(tmp_path / "other")
    pages.initialize()
    assert not pages.names()
    assert pages.render(template) == b""


@pytest.mark.browser
@pytest.mark.e2e
def test_optional_pages(chat_page, tmp_path, monkeypatch):
    page = chat_page
    errors = []
    page.on("pageerror", lambda e: errors.append(e.message))
    draft = page.locator("#chat textarea")

    def apply(command):
        draft.fill("/interface " + command)
        draft.press("Enter")
        with page.expect_navigation():
            page.get_by_role("button", name="Apply", exact=True).click()
        expect(draft).to_be_visible()

    for name in pages.BUILTINS:
        apply("remove " + name)
        assert not (tmp_path / "interfaces" / name).exists()
    expect(page.locator("#openTasks,#openNotes,#sidebarSettings,#sidebarDashboard")).to_have_count(
        0
    )
    assert page.evaluate("async () => (await api('/dashboard?kind=overview')).status") == 404
    draft.fill("/model")
    draft.press("Enter")
    expect(page.locator("#modelPicker")).to_be_visible()
    page.locator("#cancelModel").click()
    draft.fill("Hello")
    draft.press("Enter")
    expect(page.locator("article")).to_contain_text("Offline demo: Hello")
    apply("theme dark")
    assert (tmp_path / ".internal/state/appearance").read_text() == "dark"
    apply("quiet 20:00-07:00")
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(page.evaluate("localStorage.session"))
    session.add(
        str(uuid4()),
        "assistant",
        "```html\n<!DOCTYPE html><html><body><p>Static</p>"
        "<script>document.body.remove()</script></body></html>\n```\n\n/interface save my-page",
    )
    session.add(
        str(uuid4()),
        "assistant",
        "```html\n<!DOCTYPE html><html><body>Later</body></html>\n```"
        "\n\n```text\n/interface remove settings\n```",
    )
    page.reload()
    proposal = page.get_by_role("button", name="save my-page")
    expect(proposal).to_be_visible()
    expect(page.get_by_role("button", name="remove settings")).to_have_count(0)
    proposal.click()
    page.keyboard.press("Escape")
    assert not (tmp_path / "interfaces/my-page.html").exists()
    proposal.click()
    with page.expect_navigation():
        page.get_by_role("button", name="Apply", exact=True).click()
    page.get_by_role("button", name="my-page", exact=True).click()
    expect(page.frame_locator("#savedPage iframe").locator("p")).to_have_text("Static")
    page.keyboard.press("Escape")
    apply("remove my-page")
    for name in pages.BUILTINS:
        apply("restore " + name)
    expect(page.locator("#sidebarSettings")).to_be_visible()
    expect(page.locator("article")).to_contain_text("Offline demo: Hello")

    # Recording starts after confirmation while the response is still in flight.
    def start_recording(route):
        response = route.fetch()
        page.locator("#voiceBar").evaluate("bar => bar.hidden = false")
        route.fulfill(response=response)

    page.route("**/appearance", start_recording, times=1)
    draft.fill("/interface theme light")
    draft.press("Enter")
    page.get_by_role("button", name="Apply", exact=True).click()
    expect(page.locator(".message-popup")).to_contain_text("Change saved")
    expect(page.locator("#voiceBar")).to_be_visible()
    assert not errors


@pytest.mark.integration
def test_separate_release_media(tmp_path, monkeypatch):
    import json
    import shutil

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    lean = tmp_path / "lean"
    lean.mkdir()
    (lean / "release.json").write_text(
        json.dumps({name: pages._index(name) for name in pages.BUILTINS})
    )
    media = tmp_path / "media"
    shutil.copytree(pages.SOURCE / "tasks", media / "tasks")
    monkeypatch.setattr(pages, "SOURCE", lean)
    pages._index.cache_clear()
    try:
        pages.initialize()
        assert not pages.names()
        with pytest.raises(ValueError):
            pages.change("restore", "tasks")
        monkeypatch.setenv("REFLEXIO_VIEW_SOURCE", str(media))
        assert pages.change("restore", "tasks") == ["tasks"]
        (media / "tasks/view.js").write_text("edited")
        with pytest.raises(ValueError):
            pages.change("restore", "tasks")
        assert pages.names() == ["tasks"]
        assert not pages.change("remove", "tasks")
        assert not (pages.directory() / "tasks").exists()
        with pytest.raises(ValueError):
            pages.change("remove", "unknown")
        for damaged in ([], {}, {"tasks": ["invalid"]}, {"tasks": {"../file": None}}):
            (lean / "release.json").write_text(json.dumps(damaged))
            pages._index.cache_clear()
            with pytest.raises(ValueError):
                pages.change("restore", "tasks")
            assert pages.render(b"<!-- view scripts -->") == b""
    finally:
        pages._index.cache_clear()


@pytest.mark.browser
@pytest.mark.e2e
def test_agent_task_links_after_page_restored(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    pages.change("remove", "tasks")
    page = chat_page
    session = Session(str(uuid4()))
    run = str(uuid4())
    session.add(run, "user", "Schedule a review")
    result = tasks.execute({"op": "create", "title": "Review"}, session=session.id)
    session.add(run, "tool_result", {"tool": "tasks", "result": result})
    session.add(run, "assistant", "Created Review")
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    expect(page.locator("article")).to_contain_text("Created Review")
    expect(page.locator("#sessionTasks")).to_have_count(0)
    pages.change("restore", "tasks")
    page.reload()
    expect(page.locator("#sessionTasks")).to_contain_text("(1)")
    page.locator("#sessionTasks").click()
    page.locator("#taskLinks button").click()
    expect(page.locator("#taskName")).to_have_value("Review")
    page.route("**/tasks", lambda route: route.fulfill(status=503, json={}))
    with page.expect_response("**/tasks"):
        page.reload()
    expect(page.locator("#sessionTasks")).to_be_hidden()


@pytest.mark.integration
def test_damaged_page_does_not_block_recovery(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    broken = pages.directory() / "dashboard/view.js"
    broken.mkdir(parents=True)
    personal = broken / "keep.txt"
    personal.write_text("mine")
    monkeypatch.setattr(sys, "argv", ["reflexio-agent", "interface", "list"])
    cli.agent_main()
    assert "Installed pages: tasks, notes, settings" in capsys.readouterr().out
    scripts = pages.render(b"<!-- view scripts -->")
    assert b"mountDashboard" not in scripts
    assert b"mountSettings" in scripts and b"mountTasks" in scripts
    pages.change("remove", "dashboard")
    assert personal.read_text() == "mine"
    broken.rename(tmp_path / "recovered")
    assert "dashboard" in pages.change("restore", "dashboard")
