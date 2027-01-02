import multiprocessing
import os
import sys
from contextlib import contextmanager, nullcontext, redirect_stdout
from io import StringIO
from pathlib import Path
from time import time

import pytest
from playwright.sync_api import expect, sync_playwright


@pytest.fixture(autouse=True)
def isolated_provider_environment(monkeypatch):
    for key in ("PROVIDER", "BASE_URL", "MODEL", "CALLS", "OTLP_ENDPOINT"):
        monkeypatch.delenv(f"REFLEXIO_{key}", raising=False)
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")


@pytest.fixture
def web_setup():
    # UI and API tests need a predictable app list. Real discovery inspects the
    # developer's running apps and a cold AppKit import can outlast an HTTP request.
    return """
from reflexio_agent.interfaces import web
from reflexio_agent.configuration.permissions import app_path
web.installed_apps = lambda: {name: app_path(name) for name in web.SUPPORTED_APPS}
"""


def run_web_server(environment, setup, demo, ready):
    os.environ.clear()
    os.environ.update(environment)
    from reflexio_agent.interfaces import web

    exec(setup, {})
    # The printed invitation contains a single-use code. on_ready receives the
    # private service URL, which must never substitute for the public invitation.
    with redirect_stdout(StringIO()) as output:
        web.serve(
            0,
            demo,
            "",
            on_ready=lambda _: ready.send(output.getvalue().splitlines()[0].split()[-1]),
        )


@pytest.fixture(scope="session")
def web_processes():
    # A clean fork server imports the app once, outside pytest and Playwright.
    # Each test still gets a separate interpreter state, home and HTTP listener.
    if sys.platform == "linux":
        context = multiprocessing.get_context("forkserver")
        modules = ["pytest", "playwright.sync_api", "reflexio_agent.interfaces.web"]
        # Dictation imports NumPy. Keep the fork server single-threaded.
        if os.environ.get("OPENBLAS_NUM_THREADS") == "1":
            modules.append("reflexio_agent.interfaces.dictation")
        context.set_forkserver_preload(modules)
        return context
    return multiprocessing.get_context("spawn")


@pytest.fixture
def start_web(web_processes, tmp_path):
    @contextmanager
    def start(setup, demo=True):
        environment = {**os.environ, "REFLEXIO_HOME": str(tmp_path)}
        reader, writer = web_processes.Pipe(duplex=False)
        with reader, writer:
            server = web_processes.Process(
                target=run_web_server, args=(environment, setup, demo, writer)
            )
            server.start()
            writer.close()
            try:
                assert reader.poll(30), "Timed out starting test web server"
                yield reader.recv()
            finally:
                server.terminate()
                server.join(10)
                if server.is_alive():
                    server.kill()
                    server.join()
                server.close()

    return start


@pytest.fixture
def launch_link(tmp_path, request, web_setup, start_web):
    # Model the public-release desktop invitation with a week-old installation.
    marker = tmp_path / "first-desktop-launch"
    marker.touch()
    installed_at = time() - 8 * 24 * 60 * 60
    os.utime(marker, (installed_at, installed_at))
    setup = ""
    if getattr(request, "param", None) == "alerts":
        setup = """
import json
from reflexio_agent.models import Requests
def alert(self, messages, purpose, **kw):
    if purpose == "host_review":
        request = json.loads(messages[-1]["content"])["request"]
        return {"decision": "allow" if request.startswith("Set ") else "ask"}
    if purpose != "chat":
        return {"changes": []}
    return {"tool":"notify", "final":True, "args":{"op":"reminder",
            "message":"Pack bags", "after_seconds":120}}
Requests.ask = alert
"""
    if getattr(request, "param", None) == "delegation":
        setup = """
from time import sleep
from reflexio_agent.models import Requests
from reflexio_agent.configuration import home
def wait_for(stage):
    for _ in range(1000):
        if (home() / stage).exists():
            return
        sleep(.02)
    raise RuntimeError("Test timed out")
def scripted(self, messages, purpose, **kw):
    if purpose == "host_review":
        return {"decision": "allow"}
    if purpose != "chat":
        return {"changes": []}
    if "Tool observation:" in str(messages[-1]):
        return {"reply": "Plan complete"}
    if "Pack my bags" in str(messages[-1]):
        return {"reply": "Ready to go"}
    if "Check dates" in str(messages[-1]):
        wait_for("finish")
        return {"reply": "Dates checked"}
    wait_for("delegate")
    return {"tool": "delegate", "args": {"tasks": [
        {"id": "dates", "task": "Check dates", "instructions": "Review the schedule."}
    ]}}
Requests.ask = scripted
"""
    if getattr(request, "param", None) == "review":
        setup = """
from reflexio_agent.models import Requests
def scripted(self, messages, purpose, **kw):
    if purpose != "chat":
        return {"changes": []}
    if "Tool observation:" in str(messages[-1]):
        return {"reply": "Finished test."}
    return {"tool": "tasks", "args": {"op": "create", "title": "Water the plants"}}
Requests.ask = scripted
"""
    if getattr(request, "param", None) == "browser":
        setup = """
def scripted_turn(session, text, *args, capabilities, **kwargs):
    browser_prompt = capabilities.browser_prompt
    session.add("fixture", "started", {})
    session.add("fixture", "user", text)
    browser_prompt("allow", "https://store.example", lambda: None, None)
    browser_prompt("handoff", "https://store.example", lambda: None, lambda: None)
    session.add("fixture", "assistant", "Back in control")
    session.add("fixture", "finished", "complete")
web.send = scripted_turn
"""
    elif getattr(request, "param", None) == "permissions":
        setup = """
web.operating_system = lambda: "macOS"
from reflexio_agent.tools import paired_chrome as pc
class TaskTab:
    def document(self, op, **args):
        if op == "open":
            self.url = args["target"]
        return {"url": self.url, "document": "fixture", "tree": "Test page"}
pc.open_bridge = lambda *args, **kwargs: TaskTab()
pc.credential = lambda *args: "test-token"
def scripted_turn(session, text, *args, capabilities, **kwargs):
    browser_prompt, paired_chrome = capabilities.browser_prompt, capabilities.paired_chrome
    action, target = text.split(" ", 1)
    try:
        if action == "gmail":
            from reflexio_agent.tools import gmail
            gmail.account = lambda: "research.and.development.team.with.a.long.address@example.org"
            gmail._run = lambda *_: {"messages": []}
            gmail.execute(
                {"op": "search", "query": target},
                lambda action, site, pump: browser_prompt(action, site, lambda: None, pump),
                lambda: None, {},
            )
        elif action == "chrome":
            paired_chrome.enabled.touch()
            paired_chrome.act(
                session.id, {"op": "open", "url": target},
                prompt=lambda action, site, pump, **context: browser_prompt(
                    action, site, lambda: None, pump, **context
                ),
            )
        else:
            if action == "computer":
                target = {"app":"TextEdit","operation":"set_value","can_preview":True,
                          "value":target,"control":{"Value":"Draft"}}
            if action == "review" and target == "selection":
                target = {"tool":"computer", "arguments":{"op":"insert_text","value":"New"},
                          "target":{"app":"Notes","window":"Draft","role":"AXTextField",
                                    "label":"Title","control":"AXTextField Title Old title",
                                    "selection":[0,3],"new_value":"New title","ambiguous":True}}
            elif action == "review":
                target = {"tool":"computer",
                          "arguments":{"op":"press","element":3,"snapshot":"test-token-123"},
                          "target":{"app":"Calendar","window":"Preferences","role":"AXButton",
                                    "label":"Always Allow","control":"AXButton Always Allow",
                                    "context":["Allow meeting notifications?"]}}
            if action == "personal":
                target = ({"name": "browser"} if target == "location" else
                          {"name": "Reflexio Update Health", "text": target})
            browser_prompt(action, target, lambda: None, None)
            if action == "app" and target == "Safari":
                browser_prompt("computer", {"operation":"windows","app":"Safari"},lambda:None,None)
                browser_prompt("app", "Notes",lambda:None,None)
            if action == "computer" and target.get("preview"):
                import base64
                image = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC"
                                         "AAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
                import os, time
                from pathlib import Path
                resume = Path(os.environ["REFLEXIO_HOME"]) / "next-approval"
                capabilities.show_frame("TextEdit","set_value",image)
                for _ in range(400):
                    if resume.exists():
                        break
                    time.sleep(0.05)
                browser_prompt("personal", {"name":"browser"}, lambda: None, None)
    except ValueError as exc:
        session.add("fixture", "assistant", str(exc))
    else:
        session.add("fixture", "assistant", "Approved " + str(target))
web.send = scripted_turn
"""
    elif getattr(request, "param", None) in ("linux", "windows"):
        setup = f'web.operating_system = lambda: "{request.param.capitalize()}"'
    elif getattr(request, "param", None) == "computer_privacy":
        setup = """
web.operating_system = lambda: "macOS"
web.mac_privacy.responsible_app = lambda: "Terminal"
import os
from pathlib import Path
permission = Path(os.environ["REFLEXIO_HOME"]) / "granted"
web.mac_privacy.mac_control.access = lambda: {
    "accessibility": permission.exists(), "capture": permission.with_name("screen").exists()
}
opened = []
def open_pane(kind):
    if kind in opened:
        raise OSError()
    opened.append(kind)
web.mac_privacy.open_settings = open_pane
def scripted_turn(session, text, *args, capabilities, **kwargs):
    session.add("fixture", "started", {})
    session.add("fixture", "user", text)
    try:
        capabilities.browser_prompt("computer", {"operation": "screenshot", "app": "TextEdit",
                                    "permission": text}, lambda: None, None)
    except ValueError as exc:
        result = str(exc)
    else:
        result = "Opened " + ",".join(opened)
    session.add("fixture", "assistant", result)
    session.add("fixture", "finished", "complete")
web.send = scripted_turn
"""
    elif getattr(request, "param", None) == "privacy":
        setup = """
from reflexio_agent.configuration import home
from reflexio_agent.interfaces import desktop_wait
from reflexio_agent.models import Requests
import time
answer = Requests.ask
def wait_for_reply(self, *args, **kwargs):
    for _ in range(200):
        if not (home() / "hold-voice-reply").exists():
            break
        time.sleep(.05)
    return answer(self, *args, **kwargs)
Requests.ask = wait_for_reply
# The voice browser fixture supplies this handle in its /window-share response.
# Expired and unrecognized handles must still go through normal validation.
from types import SimpleNamespace
take_focus = web.live_window.Windows.take_focus
def voice_focus(self, key, session):
    if key == "opaque":
        return SimpleNamespace(app="Example-Pad", pid=10, window="editor", document=b"draft")
    return take_focus(self, key, session)
web.live_window.Windows.take_focus = voice_focus
desktop_wait.desktop_state = web.desktop_state = lambda: (
    "locked" if (home() / "test-lock").exists() else "unlocked"
)
web.operating_system = lambda: "macOS"
from reflexio_agent.interfaces import mac_privacy
state = {"app": "Wave", "accessibility": "denied", "capture": "granted",
         "automation": "not-determined", "files": "denied",
         "local_network": "unknown"}
mac_privacy.status = lambda reminders=True: dict(state)
mac_privacy.computer_status = lambda: {k: state[k] for k in ("app", "capture", "accessibility")}
def privacy_request(kind, reminders=True):
    if kind == "automation":
        state["automation"] = "granted"
    return False
def privacy_settings(kind):
    if kind == "local_network":
        raise OSError("open failed")
mac_privacy.request = privacy_request
mac_privacy.open_settings = privacy_settings
"""
    first_run = getattr(request, "param", None) == "first_run"
    if first_run:
        setup = """
from reflexio_agent.configuration import setup
from reflexio_agent.models import Requests
keys = {}
def credential(action, account, value=""):
    if action == "set":
        keys[account] = value
    return keys.get(account, "")
setup.credential = credential
setup.host_reading = lambda refresh: ({}, {})
grant = '{"sub":"fixture","client_id":"test"}'
setup.chatgpt.login = lambda account: credential("set", account, grant)
setup.chatgpt.grant = lambda expected=None, account=None: (("fixture","test"), "fixture")
def scripted(self, messages, purpose, **kw):
    return {"reply": "First reply"} if purpose == "chat" else {"changes": []}
Requests.ask = scripted
"""
    if getattr(request, "param", None) == "assistance":
        first_run = True
        setup = """
from reflexio_agent.tools import gmail, calendar_accounts, calendar_api
def run(*args, **kwargs):
    if args == ("auth", "list"):
        return dict(accounts=[dict(email="owner@example.org", services=["gmail"]),
             dict(email="a-very-long-personal-calendar-address@example.org",services=["calendar"]),
             dict(email="other@example.org",services=["calendar"])])
    assert args[-1].endswith('subject:"policy"')
    return dict(messages=[dict(id="1", subject="Insurance policy", **{"from":"me"})])
gmail._run = run
calendar_api.local_accounts = lambda **kw: ["other@example.org"]
calendar_api.gog = lambda *args: dict(events=[])
calendar_accounts.accounts = lambda: dict(test=dict(provider="google", error=True,
    primary="linked", label="linked", mode="busy", calendars={"secret":dict(selected=True)}))
"""
    if getattr(request, "param", None) == "launcher":
        # Native lookups and launches only use synthetic results on CI.
        first_run = True
        setup += """
web.operating_system = lambda: "macOS"
from pathlib import Path
from reflexio_agent.configuration import home
from reflexio_agent.context import embeddings
from reflexio_agent.interfaces import launcher
(home()/"config.yaml").write_text("launcher_semantic: true\\n")
web.installed_apps = lambda: {
    name: Path("/Applications" if name == "Numbers" else "/Synthetic")/(name+".app")
    for name in ("Notes","Calculator","Calendar","Passwords","System Settings","Numbers","Music")
}
launcher.bundle_id = lambda path: "com.apple." + path.stem
launcher.app_icon = lambda path: ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC"
    "AAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=") if path.stem!="Music" else ""
def perform(self, action, target, check):
    assert check()
    if target == "expired": raise ValueError("Expired")
    if action == "app" and self.permissions.read()["apps"].get(target) == "block":
        raise ValueError("Blocked")
    (home()/"opened").write_text(action+" "+target)
    return {"ok":True}
launcher.Launcher.perform = perform
launcher.Launcher.search = lambda self,query,contents: [
    dict(title="Report.txt", path="/Downloads/Report.txt",
         token="expired" if query=="gone" else "result")
] if query in {"Report","inside","gone"} else []
embeddings.launcher_matches = lambda config,q,titles: [titles.index("Travel")] if q=="旅行" else []
"""
    if getattr(request, "param", None) in {"permissions", "computer_privacy"}:
        # These scripted approval dialogs simulate an available Mac, even
        # when the test host is locked. No real desktop actions run here.
        setup += """
from reflexio_agent.interfaces import desktop_wait
desktop_wait.desktop_locked = lambda: False
"""
    with start_web(
        web_setup + "web.STAR_INVITATION_ENABLED = True\n" + setup, not first_run
    ) as link:
        yield link


@contextmanager
def launch_chat_browser():
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            args=[
                "--use-fake-device-for-media-stream",
                "--use-fake-ui-for-media-stream",
            ]
        )
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture(scope="module")
def shared_chat_browser(request):
    # Playwright keeps an asyncio loop running. Mixed modules may call asyncio.run
    # between browser tests and need the driver to stop after each test.
    if (
        request.node.get_closest_marker("browser") is None
        and request.config.option.markexpr != "browser"
    ):
        yield None
    else:
        with launch_chat_browser() as browser:
            yield browser


@pytest.fixture
def chat_page(launch_link, shared_chat_browser):
    # Keep cookies, permissions and storage isolated even when reusing Chromium.
    manager = nullcontext(shared_chat_browser) if shared_chat_browser else launch_chat_browser()
    with (
        manager as browser,
        browser.new_context(user_agent="Reflexio Desktop Electron/45") as context,
    ):
        page = context.new_page()
        page.goto(launch_link)
        expect(page.get_by_role("textbox", name="Message")).to_be_visible()
        yield page


@pytest.fixture
def iphone_layout():
    """Inject the app's actual layout and stub only its native message handler."""
    source = (Path(__file__).parents[1] / "ios/Reflexio/Connection.swift").read_text()
    layout = source.split('static let phoneLayout = """', 1)[1].split('"""', 1)[0]
    layout = layout.replace(r"\(phoneStyles)", Path("ios/Reflexio/Phone.css").read_text()).replace(
        r"\(buildDescription)", "0.1.37"
    )
    return (
        """document.addEventListener("DOMContentLoaded", () => {
          window.webkit = {messageHandlers: {phoneActions: {postMessage() {}}}};
        """
        + layout
        + "});"
    )


@pytest.fixture(params=["mobile-web", "iphone"])
def touch_page(launch_link, shared_chat_browser, request, iphone_layout):
    manager = nullcontext(shared_chat_browser) if shared_chat_browser else launch_chat_browser()
    with (
        manager as browser,
        browser.new_context(
            viewport={"width": 390, "height": 844},
            is_mobile=True,
            has_touch=True,
            reduced_motion="reduce",
        ) as context,
    ):
        page = context.new_page()
        if request.param == "iphone":
            page.add_init_script(iphone_layout)
        page.goto(launch_link)
        expect(page.get_by_role("textbox", name="Message")).to_be_visible()
        yield page


@pytest.fixture
def sample_report():
    """A two-page PDF with an extractable text layer."""
    from io import BytesIO

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    report = PdfWriter()
    for text in (b"Workshop report", b"Bike repairs increased by 20 percent."):
        page = report.add_blank_page(width=200, height=200)
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject(
                    {
                        NameObject("/F1"): DictionaryObject(
                            {
                                NameObject("/Type"): NameObject("/Font"),
                                NameObject("/Subtype"): NameObject("/Type1"),
                                NameObject("/BaseFont"): NameObject("/Helvetica"),
                            }
                        )
                    }
                )
            }
        )
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 20 100 Td (" + text + b") Tj ET")
        page[NameObject("/Contents")] = stream
    output = BytesIO()
    report.write(output)
    return output.getvalue()
