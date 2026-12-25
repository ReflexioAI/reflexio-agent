import sys
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent import cli
from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.core.capabilities import Capabilities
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
    expect(page.locator("#taskLinks")).to_be_hidden()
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


@pytest.mark.unit
def test_presentation_guidance_follows_the_active_client():
    desktop = build_system_prompt(set(), Capabilities(html_preview=True, local_results=True))
    phone = Capabilities(html_preview=True, phone_time="2026-12-24T12:30")
    mobile = build_system_prompt(set(), phone)
    references = {}
    compact = build_system_prompt(set(), phone, references=references)
    for prompt in (desktop, mobile, compact):
        assert "Lead with the answer" in prompt
        assert ("narrow screen" in prompt) == (prompt != desktop)
        assert ('"delivery":"user"' in prompt) == (prompt == desktop)
    assert "numbers already in chat" in desktop and "local-only delivery" in desktop
    assert "compact rows" in mobile and "compact rows" in references["interface"]
    for guidance in (desktop, mobile, references["interface"]):
        assert "reuse relevant verified direct links" in guidance
        assert "exclude repeats" in guidance
    assert "compact rows" not in build_system_prompt(set(), Capabilities())
    assert "natural speech" not in desktop
    assert "natural speech" in build_system_prompt(set(), Capabilities(spoken_reply=True))


@pytest.mark.unit
def test_preview_instructions_follow_access():
    def prompt(**options):
        return build_system_prompt(set(), Capabilities(html_preview=True, **options))

    guest = prompt()
    assert "speech <" in guest
    assert "speech <" not in prompt(spoken_reply=True)
    assert "speech <" not in build_system_prompt(set(), Capabilities())
    assert "reflexio.remember" in guest
    assert "runs automatically inline" in guest
    assert "reflexio.invoke" not in guest and "/interface open" not in guest
    paired = prompt(workspace_interfaces=True)
    assert "/interface open" in paired and "tool.request" in paired
    assert "choose Keep" not in paired and "tasks.list" not in paired
    notes = prompt(workspace_interfaces=True, vault_access=True)
    assert "notes.list" in notes and "files.list" not in notes
    host = prompt(
        workspace_interfaces=True,
        interface_commands=True,
        task_access=True,
        vault_access=True,
        file_access=True,
    )
    assert all(s in host for s in ("choose Keep", "tasks.list", "notes.list", "files.list"))


@pytest.mark.integration
def test_interface_write_failure_keeps_the_original_and_grant(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    pages.change("keep", "original", "first")
    revision = pages.personal("original", host=True)["revision"]
    pages.change("share", "original", revision=revision, shared=True)
    write = pages._write
    for filename, action in (
        ("interface-access.json", "remove"),
        ("interface-access.json", "update"),
        ("original.html", "update"),
    ):

        def fail(path, data, target=filename):
            if path.name == target:
                raise PermissionError
            write(path, data)

        monkeypatch.setattr(pages, "_write", fail)
        with pytest.raises(PermissionError):
            pages.change(action, "original", "second", revision=revision)
        assert pages.personal("original", host=False)["document"] == "first"


@pytest.mark.integration
def test_personal_sharing_tracks_exact_reviewed_source(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    pages.change("save", "legacy", "static")
    legacy = pages.personal("legacy", host=True)
    assert not legacy["interactive"]
    with pytest.raises(ValueError):
        pages.change("share", "legacy", revision=legacy["revision"], shared=True)
    with pytest.raises(ValueError):
        pages.change("keep", "empty", "")
    pages.change("keep", "trip", "estimate")
    first = pages.personal("trip", host=True)["revision"]
    assert pages.personal_names(host=False) == []
    pages.change("share", "trip", revision=first, shared=True)
    assert pages.personal_names(host=False) == ["trip"]
    assert pages.personal("trip", host=False)["document"] == "estimate"
    pages.change("update", "trip", "summary", revision=first)
    with pytest.raises(ValueError):
        pages.personal("trip", host=False)
    for action in ["update", "share", "remove"]:
        with pytest.raises(ValueError, match="changed"):
            pages.change(action, "trip", "late edit", revision=first)
    second = pages.personal("trip", host=True)
    pages.change("share", "trip", revision=second["revision"], shared=True)
    (pages.directory() / "trip.html").write_text("manual edit")
    assert pages.personal_names(host=False) == []
    assert not pages.personal("trip", host=True)["interactive"]
    assert pages.custom("trip") == "manual edit"


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize(
    "width,height,panel", [(390, 850, 720), (1120, 780, 802), (1440, 850, 720)]
)
def test_inline_planner_fits_chat_and_resizes_with_controls(
    chat_page, tmp_path, monkeypatch, width, height, panel
):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    run = str(uuid4())
    session.add(run, "user", "Build an interactive planner with a duration slider.")
    source = """```html
<!doctype html><style>body{margin:0}main{height:720px}</style>
<main><input aria-label="Duration" type="range"><output></output></main>
<script>
const slider = document.querySelector("input"), panel = document.querySelector("main");
slider.oninput = () => {
  document.querySelector("output").textContent = slider.value;
  panel.style.height = slider.value === "100" ? "1250px" : "225px";
};
</script>
```"""
    source = source.replace("720px", f"{panel}px")
    session.write_draft(source)
    page = chat_page
    page.set_viewport_size({"width": width, "height": height})
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    expect(page.locator("article .code-card")).to_contain_text("Loading…")
    expect(page.locator("article iframe,article pre")).to_have_count(0)
    draft = page.locator("#chat textarea")
    draft.fill("Don't lose this")
    session.clear_draft()
    session.add(run, "assistant", source)
    frame = page.locator("article iframe")
    expect(frame).to_be_visible()

    def fits(height):
        page.wait_for_function(
            """height => {
                const f = document.querySelector('article iframe');
                return Math.abs(parseFloat(getComputedStyle(f).height) - height) < 2;
            }""",
            arg=height,
        )
        assert (
            page.frame_locator("article iframe")
            .locator("body")
            .evaluate("() => document.documentElement.scrollHeight <= innerHeight + 1")
        )

    fits(panel)
    expect(page.locator("#jumpToLatest")).to_be_hidden()
    expect(draft).to_be_focused()
    assert frame.evaluate("""f => {
        const r=f.getBoundingClientRect(), a=f.closest('article').getBoundingClientRect();
        return r.top >= a.top && r.bottom <= a.bottom && r.left >= a.left && r.right <= a.right;
    }""")
    planner = page.frame_locator("article iframe")
    slider = planner.get_by_role("slider")
    slider.press("End")
    expect(planner.locator("output")).to_have_text("100")
    fits(1250)
    expect(slider).to_be_in_viewport()
    slider.press("Home")
    fits(225)
    expect(draft).to_have_value("Don't lose this")
    session.add(str(uuid4()), "assistant", "Next reply")
    expect(page.get_by_text("Next reply", exact=True)).to_be_visible()
    expect(planner.locator("output")).to_have_text("0")


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize(
    "layout",
    [
        "position:absolute;height:720px",
        "height:80vh",
        "height:100vh;padding:8px",
        "height:calc(1000px - 100vh)",
    ],
)
def test_inline_layout_settles_above_later_reply(chat_page, tmp_path, monkeypatch, layout):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add(
        str(uuid4()),
        "assistant",
        "```html\n<!doctype html><style>body{margin:0}</style>"
        f'<main style="{layout}"><button>Resize</button></main>'
        """<script>
const panel = document.querySelector("main");
panel.onclick = () => setTimeout(() => {
  panel.style.height = panel.style.height === "950px" ? "260px" : "950px";
}, 0);
</script>
```""",
    )
    session.add(str(uuid4()), "assistant", "Latest answer")
    page = chat_page
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    frame = page.locator('article iframe[style*="height"]')
    expect(frame).to_be_visible()
    heights = frame.evaluate("""async frame => {
        const sizes = new Set();
        for (let i = 0; i < 12; i++) {
            await new Promise(requestAnimationFrame);
            if (i >= 4) sizes.add(parseFloat(frame.style.height));
        }
        return [...sizes];
    }""")
    assert len(heights) == 1
    expect(page.get_by_text("Latest answer", exact=True)).to_be_in_viewport()
    if "absolute" in layout:
        assert abs(heights[0] - 720) <= 1  # Fractional CSS zoom rounds the viewport.
        button = frame.content_frame.get_by_role("button", name="Resize")
        for height in (950, 260):
            button.press("Enter")
            page.wait_for_function(
                """h => Math.abs(parseFloat(document.querySelector("article iframe").style.height)
                     - h) <= 1""",
                arg=height,
            )
    else:
        assert 200 < heights[0] < 1000


@pytest.mark.browser
@pytest.mark.e2e
def test_inline_reply_preserves_reader_position_and_interaction(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add(str(uuid4()), "user", "Instructions\n\n" * 20)
    session.add(
        str(uuid4()),
        "assistant",
        """```html
<!doctype html><main style="height:1450px">
<input type="checkbox" style="width:48px;height:48px"></main>
<script>window.ready=true</script>
```""",
    )
    page = chat_page
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    frame = page.locator("article iframe")
    expect(frame).to_have_css("height", "1466px")
    article = page.locator("article")
    before = article.evaluate("a => a.scrollTop -= 150")
    check = frame.content_frame.get_by_role("checkbox")
    # Click in screen coordinates so the driver doesn't scroll the zoomed frame.
    bounds = frame.bounding_box()
    assert bounds
    page.mouse.click(bounds["x"] + 24, bounds["y"] + 24)
    expect(check).to_be_checked()
    page.evaluate(
        "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )
    assert abs(article.evaluate("a => a.scrollTop") - before) < 2
    page.locator("#sidebarSettings").click()
    page.get_by_role("button", name="General", exact=True).click()
    page.get_by_role("combobox", name="Language", exact=True).select_option("es")
    page.get_by_role("button", name="Configuración · Volver al chat", exact=True).click()
    expect(check).to_be_checked()
    page.locator("#jumpToLatest").click()
    back = page.locator("article [data-code=back]")
    expect(back).to_be_in_viewport()
    page.locator("#chat textarea").fill("Line\n" * 5)
    expect(page.locator("#jumpToLatest")).to_be_hidden()
    expect(back).to_be_in_viewport()
    back.click()
    expect(page.locator("article pre")).to_be_in_viewport()


@pytest.mark.browser
@pytest.mark.e2e
def test_incomplete_html_does_not_run(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    source = "```html\n<!doctype html><script>document.title='Partial'</script>"
    session.add(str(uuid4()), "assistant", source)
    chat_page.evaluate("id => localStorage.session = id", session.id)
    chat_page.reload()
    expect(chat_page.locator("article iframe")).to_have_attribute("sandbox", "")


@pytest.mark.browser
@pytest.mark.e2e
def test_personal_interface(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    errors = []
    page.on("pageerror", lambda error: errors.append(error.message))
    page.set_default_timeout(5000)
    tasks.execute({"op": "create", "title": "Read chapter"})
    session = Session(str(uuid4()))
    source = """<!DOCTYPE html><button id="step">+1</button><output></output>
<button id="read">Refresh</button><button id="finish">Done</button>
<button id="notes">Notes</button><button id="files">Files</button>
<button id="request">Request</button>
<script>
let n = reflexio.state.count || 0, items;
const out = document.querySelector("output");
out.textContent = n;
step.onclick = async () => { await reflexio.remember({count: ++n}); out.textContent = n; };
async function call(op, args) {
 try {
  const data = await reflexio.invoke(op, args);
  if(op === "tasks.list") items=data;
  out.textContent = JSON.stringify(data);
 } catch {out.textContent="Denied"}
}
read.onclick = () => call("tasks.list");
finish.onclick = () => call("tasks.complete",{id:items[0].id});
notes.onclick = () => call("notes.list");
files.onclick = () => call("files.list");
request.onclick = () => call("tool.request",{name:"double",inputs:{n:2}});
</script>"""
    session.add(str(uuid4()), "assistant", f"```html\n{source}\n```")
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    preview = page.frame_locator("article iframe")
    preview.locator("#step").click()
    expect(preview.locator("output")).to_have_text("1")
    # Losing workspace access while a temporary preview is loading data
    # must take effect before the client next refreshes its permissions.
    checks = []

    def verify(route):
        checks.append(route.request.url)
        if len(checks) == 1:
            route.continue_()
        else:
            route.fulfill(status=403)

    page.route("**/personal-pages?check=1", verify)
    preview.locator("#read").click()
    page.locator(".message-popup [value=accept]").click()
    expect(preview.locator("output")).to_have_text("Denied")
    assert len(checks) == 2
    page.unroute("**/personal-pages?check=1", verify)
    page.locator(".keep-interface").click()
    page.locator("#keepInterface input").fill("counter")
    page.locator("#keepInterface [type=submit]").click()
    saved = page.frame_locator("#savedPage iframe")
    expect(saved.locator("output")).to_have_text("1")
    saved.locator("#step").click()
    expect(saved.locator("output")).to_have_text("2")
    # A transient catalog failure must not discard an open interface.
    page.route("**/personal-pages", lambda route: route.fulfill(status=503), times=1)
    page.evaluate("personal.refresh()")
    expect(saved.locator("output")).to_have_text("2")
    # A chat preview behind the modal cannot ask the user for a grant.
    assert preview.locator("body").evaluate("""async () => {
        try { await reflexio.invoke('tasks.list'); return false; } catch { return true; }
    }""")
    expect(page.locator(".message-popup")).to_have_count(0)
    page.reload()
    page.locator("#openSearch").click()
    page.locator("#searchQuery").fill("counter")
    page.locator("#searchResults .palette-row").filter(has_text="counter").first.click()
    result = saved.locator("output")
    expect(result).to_have_text("2")
    # A damaged local preference must not lock the user out of a saved page.
    close = page.locator("#savedPage").get_by_role("button", name="Close", exact=True)
    expect(close).to_have_attribute("title", "Close")
    assert close.evaluate("b => getComputedStyle(b, '::before').content") == '"×"'
    close.click()
    revision = pages.personal("counter", host=True)["revision"]
    page.evaluate("key => localStorage.setItem(key, '{')", f"interface:counter:{revision}")
    page.locator(".personal-link").click()
    expect(result).to_have_text("0")
    saved.locator("#step").click()
    expect(result).to_have_text("1")
    close.click()
    page.locator(".personal-link").click()
    expect(result).to_have_text("1")
    assert (
        saved.locator("body").evaluate("""() => {
        try { return !!parent.document } catch { return false }
    }""")
        is False
    )
    accept = page.locator(".message-popup [value=accept]")
    saved.locator("#read").click()
    page.locator(".message-popup [value=cancel]").click()
    expect(result).to_have_text("Denied")
    saved.locator("#read").click()
    accept.click()
    expect(result).to_contain_text("Read chapter")
    saved.locator("#finish").click()
    expect(page.locator(".message-popup")).to_contain_text("Read chapter")
    accept.click()
    expect(result).to_contain_text("completed")
    assert tasks.sidebar("read")["items"][0]["done"]
    saved.locator("#notes").click()
    accept.click()
    expect(result).to_have_text("[]")
    saved.locator("#files").click()
    accept.click()
    expect(result).to_have_text("Denied")
    saved.locator("#request").click()
    accept.click()
    draft = page.locator("#chat textarea")
    expect(page.locator("#savedPage")).to_have_count(0)
    expect(page.locator("#attachmentStatus")).to_have_text("request.json")
    assert "tool request" in draft.input_value()
    page.locator("#removeAttachment").click()
    draft.fill("/interface open counter")
    draft.press("Enter")
    menu = page.locator("#savedPage summary")
    menu.click()
    page.get_by_text("Share with workspace", exact=True).click()
    accept.click()
    page.locator("#savedPage").get_by_text("Stop sharing", exact=True).click()
    expect(page.get_by_text("Share with workspace", exact=True)).to_be_visible()
    page.get_by_text("Improve", exact=True).click()
    expect(page.locator("#attachmentStatus")).to_have_text("counter.html")
    assert "Improve" in draft.input_value() and source not in draft.input_value()
    page.locator("#removeAttachment").click()
    draft.fill("")
    page.locator(".keep-interface").click()
    expect(page.locator("#keepInterface input")).to_have_value("")
    page.locator("#keepInterface button").first.click()
    run = str(uuid4())
    tag = "0123456789abcdef"
    original = pages.custom("counter")
    session.add(
        run,
        "user",
        f"Add a heading\n\n[Attached file {tag}: counter.html]\n"
        f"{original}\n[End of attached file {tag}]",
    )
    session.add(run, "document_attachment", {"name": "counter.html"})
    session.add(run, "assistant", f"```html\n{source}<h1>Improved</h1>\n```")
    page.reload()
    expect(page.locator("article summary").filter(has_text="counter.html")).to_be_visible()
    page.locator(".keep-interface").last.click()
    expect(page.locator("#keepInterface input")).to_have_value("counter")
    page.locator("#keepInterface [type=submit]").click()
    accept.click()
    expect(saved.locator("h1")).to_have_text("Improved")
    page.locator("#savedPage").get_by_role("button", name="Close", exact=True).click()
    page.locator(".keep-interface").last.click()
    page.locator("#keepInterface [type=submit]").click()
    expect(page.locator("#keepInterface [role=status]")).to_contain_text("changed")
    page.keyboard.press("Escape")
    page.locator(".personal-link").click()
    menu.click()
    page.locator("#savedPage details").get_by_text("Remove", exact=True).click()
    accept.click()
    expect(page.locator(".personal-link")).to_have_count(0)
    assert not (pages.directory() / "counter.html").exists()
    assert tasks.sidebar("read")["items"][0]["done"]
    assert not errors


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("script", ["throw Error('broken')", "Promise.reject(Error('broken'))"])
def test_failed_preview_cannot_be_kept(chat_page, tmp_path, monkeypatch, script):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    page.set_default_timeout(5000)
    session = Session(str(uuid4()))
    session.add(
        str(uuid4()),
        "assistant",
        f"```html\n<!doctype html><script>{script}</script>\n```",
    )
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    page.frame_locator("article iframe").locator("body").wait_for(state="attached")
    page.locator(".keep-interface").click()
    page.locator("#keepInterface input").fill("broken")
    page.locator("#keepInterface [type=submit]").click()
    expect(page.locator("#keepInterface [role=status]")).to_contain_text("script error")
    assert "broken" not in pages.names()


@pytest.mark.browser
@pytest.mark.e2e
def test_legacy_review_and_stale_completion(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    page.set_default_timeout(7000)
    tasks.sidebar("create", "Original", fields={"due": "2027-01-10", "time": "17:00"})
    pages.change(
        "save",
        "planner",
        """<!DOCTYPE html><output>Static</output>
<button id="list">List</button><button id="complete">Complete</button>
<script>
const out = document.querySelector("output");
let target;
out.textContent="Active";
list.onclick=async () => {
  try {
    [target] = await reflexio.invoke("tasks.list");
    out.textContent=target.title;
  } catch { out.textContent="Unavailable" }
};
complete.onclick=async () => {
  try { await reflexio.invoke("tasks.complete",target); out.textContent="Changed" }
  catch { out.textContent="Rejected" }
}
</script>""",
    )
    page.reload()
    page.locator(".personal-link").click()
    panel = page.locator("#savedPage")
    frame = panel.frame_locator("iframe")
    expect(frame.locator("output")).to_have_text("Static")
    panel.locator("summary").click()
    panel.get_by_text("Preview", exact=True).click()
    expect(frame.locator("output")).to_have_text("Active")
    with page.expect_request("**/personal-pages?check=1&name=planner"):
        frame.locator("#list").click()
        page.locator(".message-popup [value=accept]").click()
    expect(frame.locator("output")).to_have_text("Original")
    panel.get_by_text("Keep", exact=True).click()
    page.locator("#keepInterface [type=submit]").click()
    accept = page.locator(".message-popup [value=accept]")
    accept.click()
    expect(frame.locator("output")).to_have_text("Active")
    frame.locator("#list").click()
    accept.click()
    expect(frame.locator("output")).to_have_text("Original")
    frame.locator("#complete").click()
    expect(page.locator(".message-popup")).to_contain_text("2027-01-10 17:00")
    item = tasks.sidebar("read")["items"][0]
    tasks.sidebar("edit", "Revised", item["id"], {"revision": item["revision"]})
    accept.click()
    expect(frame.locator("output")).to_have_text("Rejected")
    assert not tasks.sidebar("read")["items"][0]["done"]
    assert frame.locator("body").evaluate("""async () => {
        try { await reflexio.invoke('host_command'); return false; } catch { return true; }
    }""")

    # An already approved request can still be in flight when a page is removed.
    def remove_before_delivery(route):
        response = route.fetch()
        pages.change("remove", "planner")
        route.fulfill(response=response)

    page.route("**/tasks", remove_before_delivery, times=1)
    frame.locator("#list").click()
    accept.click()
    expect(frame.locator("output")).to_have_text("Unavailable")


@pytest.mark.browser
@pytest.mark.e2e
def test_linked_task_rechecks_count_and_preserves_other_edits(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    q = page.locator
    session = Session(str(uuid4()))
    run = str(uuid4())
    session.add(run, "user", "Book trains")
    first = tasks.execute({"op": "create", "title": "Outbound"}, session=session.id)
    session.add(run, "tool_result", {"tool": "tasks", "result": first})
    session.add(run, "assistant", "Added")
    tasks.execute({"op": "create", "title": "Other"})
    page.evaluate("id => localStorage.session = id", session.id)
    page.reload()
    expect(q("#sessionTasks")).to_contain_text("(1)")
    q("#openTasks").click()
    q(".task-body").filter(has_text="Other").click()
    q("#taskName").fill("Keep this edit")
    q("#openSessions").click()
    q("#sessionTasks").click()
    expect(page.get_by_text("Finish your draft first.", exact=False)).to_be_visible()
    page.keyboard.press("Escape")
    q("#openTasks").click()
    expect(q("#taskName")).to_have_value("Keep this edit")
    q("#taskCancel").click()
    q("#openSessions").click()
    expect(q("#sessionTasks")).to_contain_text("(1)")
    tasks.execute({"op": "create", "title": "Return"}, session=session.id)
    q("#sessionTasks").click()
    expect(q("#taskLinks button")).to_have_count(2)
    page.keyboard.press("Escape")
    expect(q("#sessionTasks")).to_be_focused()
    q("#sessionTasks").click()
    q("#taskLinks button").filter(has_text="Return").click()
    expect(q("#taskName")).to_have_value("Return")


@pytest.mark.unit
def test_reply_formats_and_scheduling_follow_available_context():
    from reflexio_agent.context.compact import Results
    from reflexio_agent.core.capabilities import SPEECH_LINE_LIMIT
    from reflexio_agent.interfaces.rich_reply import render_reply

    caps = Capabilities(html_preview=True, task_access=True)
    pages = Results()
    compact = build_system_prompt(set(), caps, references=pages.items)
    assert "speech <" in compact and f"{SPEECH_LINE_LIMIT} characters" in compact
    assert "speech <" not in pages.items["interface"]
    assert "snapshot" in pages.items["tools"]
    for size in [SPEECH_LINE_LIMIT, SPEECH_LINE_LIMIT + 1]:
        rendered = render_reply("```speech ja-JP\n" + "語" * size + "\n```")
        assert ("spoken-phrase" in rendered) == (size <= SPEECH_LINE_LIMIT)
    full = build_system_prompt(set(), caps)
    assert "Only book a preview after confirmation" in full
    assert "snapshot" in full and "undo_plan" in full
    assert "undo_plan" not in build_system_prompt(set(), Capabilities())


@pytest.mark.unit
@pytest.mark.parametrize("marker", ["```", "~~~"])
def test_speech_delimiter_is_separate_from_playback_text(marker):
    from reflexio_agent.interfaces.rich_reply import render_reply

    opening = marker + "speech fr\n"
    inline = render_reply(opening + "bonjour" + marker)
    assert inline == render_reply(opening + "bonjour\n" + marker)
    assert ">bonjour" + marker + "</span>" in render_reply(
        opening + "bonjour" + marker + "\n" + marker
    )
    assert "spoken-phrase" not in render_reply(opening + marker)
