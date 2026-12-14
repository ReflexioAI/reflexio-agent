import sys

import pytest
from playwright.sync_api import expect

from reflexio_agent import cli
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
    with pytest.raises(ValueError):
        pages.initialize()


@pytest.mark.browser
@pytest.mark.e2e
def test_optional_pages(chat_page, tmp_path):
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
    expect(page.locator("#openTasks,#sidebarSettings,#sidebarDashboard")).to_have_count(0)
    assert page.evaluate("async () => (await api('/dashboard?kind=overview')).status") == 404
    draft.fill("Hello")
    draft.press("Enter")
    expect(page.locator("article")).to_contain_text("Hello")
    apply("theme dark")
    assert (tmp_path / "appearance").read_text() == "dark"
    apply("quiet 20:00-07:00")
    page.evaluate(
        """() => post('/interfaces',{action:'save',name:'my-page',
        document:'<p>Static</p><script>document.body.remove()</script>'})"""
    )
    page.reload()
    page.get_by_role("button", name="my-page").click()
    expect(page.frame_locator("#savedPage iframe").locator("p")).to_have_text("Static")
    page.keyboard.press("Escape")
    apply("remove my-page")
    for name in pages.BUILTINS:
        apply("restore " + name)
    expect(page.locator("#sidebarSettings")).to_be_visible()
    expect(page.locator("article")).to_contain_text("Hello")
    assert not errors
