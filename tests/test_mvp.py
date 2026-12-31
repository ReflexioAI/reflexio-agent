from uuid import uuid4

import pytest

from reflexio_agent.components import apply, digest, propose, target, undo
from reflexio_agent.core.engine import run
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools.shell import shell


@pytest.mark.integration
def test_cross_client_and_partial_write(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    s = Session(str(uuid4()))
    run(s, "hello", demo=True)
    with s.log.open("ab") as f:
        f.write(b'{"schema"')
    other = Session(s.id)
    run(other, "again", demo=True)
    events = s.events()
    assert [e["data"] for e in events if e["kind"] == "assistant"] == [
        "Offline demo: hello",
        "Offline demo: again",
    ]
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))


@pytest.mark.integration
def test_candidate_conflict_and_undo(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    first = propose("memory", "format", "Use CSV.", ["event"])
    apply(first)
    next_id = propose("memory", "format", "Use TSV.", ["correction"])
    path = target("memory", "format")
    path.write_text("Use JSON.")
    with pytest.raises(ValueError):
        apply(next_id)
    path.write_text("Use CSV.")
    apply(next_id)
    undo(next_id)
    assert path.read_text() == "Use CSV."


@pytest.mark.integration
@pytest.mark.docker
def test_real_docker_workspace(tmp_path):
    path = tmp_path / "workspace"
    result = shell(path, "echo 'print(6 * 7)' > answer.py && python answer.py")
    assert result["returncode"] == 0, result
    assert result["output"].strip() == "42"
    assert shell(path, "cat answer.py")["returncode"] == 0
    assert not (path / "events.jsonl").exists()


@pytest.mark.integration
@pytest.mark.evaluation
@pytest.mark.parametrize("previous_title_failure", [None, "legacy", "recent"])
def test_model_tool_and_extraction(tmp_path, monkeypatch, previous_title_failure):
    import httpx

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    calls = []

    import json as codec
    from contextlib import contextmanager

    @contextmanager
    def stream(method, url, headers, timeout, json):
        calls.append(json)
        s_events = s.events()
        current_run = s_events[-1]["run"]
        assert sum(e["kind"] == "request" and e["run"] == current_run for e in s_events) == len(
            calls
        )
        if len(calls) == 1:
            answer = {
                "tool": "propose",
                "args": {"kind": "tools", "name": "hello", "body": "echo hello"},
            }
        elif len(calls) == 2:
            assert codec.loads(json["messages"][-1]["content"])["tool"] == "propose"
            answer = {"decision": "allow"}
        elif len(calls) == 3:
            answer = {"reply": "Draft ready.", "title": "Ignored premium title"}
        elif len(calls) == 5:
            assert url == "https://api.openai.com/v1/responses"
            assert json["model"] == "gpt-6-luna"
            assert json["reasoning"] == {"effort": "low"}
            assert json["max_output_tokens"] == 256
            turns = codec.loads(json["input"][0]["content"])
            assert [turn["text"] for turn in turns] == (
                [
                    "Set up a CSV workflow.",
                    "I hit a blocker.",
                    "Remember I use CSV.",
                    "Draft ready.",
                ]
                if previous_title_failure
                else ["Remember I use CSV.", "Draft ready."]
            )
            events = [
                {
                    "type": "response.output_text.delta",
                    "delta": '```json\n{"title":"CSV workflow setup"}\n```',
                },
                {"type": "response.completed", "response": {}},
            ]
            yield httpx.Response(
                200,
                request=httpx.Request("POST", url),
                text="".join("data: " + codec.dumps(event) + "\n\n" for event in events),
            )
            return
        else:
            answer = {
                "changes": [
                    {
                        "kind": "memory",
                        "name": "format",
                        "body": "Use CSV.",
                        "sources": [
                            next(
                                e["id"]
                                for e in s_events
                                if e["kind"] == "user" and e["run"] == current_run
                            )
                        ],
                    }
                ]
            }
        yield httpx.Response(
            200,
            request=httpx.Request("POST", url),
            text="data: "
            + codec.dumps(
                {"choices": [{"delta": {"content": codec.dumps(answer)}, "finish_reason": "stop"}]}
            )
            + "\n\ndata: [DONE]\n",
        )

    monkeypatch.setattr(httpx, "stream", stream)
    s = Session(str(uuid4()))
    if previous_title_failure:
        previous = str(uuid4())
        s.add(previous, "user", "Set up a CSV workflow.")
        s.add(previous, "assistant", "I hit a blocker.")
        s.add(previous, "request", {"purpose": "title", "remaining": 0})
        failure = (
            {
                "reason": "ReadTimeout",
                "route": digest(codec.dumps(["openai", "https://api.openai.com/v1", None])),
            }
            if previous_title_failure == "recent"
            else "InvalidProviderReply"
        )
        s.add(previous, "title_error", failure)
        s.add(previous, "finished", "complete")
    monkeypatch.setenv("REFLEXIO_MODEL", "gpt-5")
    run(s, "Remember I use CSV.", secret="fixture")
    if previous_title_failure == "recent":
        assert not (s.path / "title.txt").exists()
        assert len(calls) == 4
    else:
        assert (s.path / "title.txt").read_text() == "CSV workflow setup"
        assert len(calls) == 5
    assert calls[2]["model"] == "gpt-5"
    assert len(list((tmp_path / ".internal/learning" / "candidates").iterdir())) == 1
    assert (tmp_path / "memory" / "format.md").read_text() == "Use CSV."
    assert "fixture" not in s.log.read_text()


@pytest.mark.integration
@pytest.mark.parametrize("title", ["CSV workflow setup", " "])
def test_title_has_budget_after_tool_calls_in_graphical_chat(tmp_path, monkeypatch, title):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from json import dumps

    import httpx

    from reflexio_agent.configuration import settings

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    config = settings({"calls": 2})

    @contextmanager
    def stream(method, url, headers, timeout, json):
        request = [e["data"] for e in session.events() if e["kind"] == "request"][-1]
        if request["purpose"] == "title":
            events = [
                {"type": "response.output_text.delta", "delta": dumps({"title": title})},
                {"type": "response.completed", "response": {}},
            ]
        else:
            if request["remaining"] == 1:
                action = {
                    "tool": "propose",
                    "args": {"kind": "tools", "name": "hello", "body": "echo hello"},
                }
            else:
                assert "last model request" in json["messages"][-1]["content"]
                action = {"reply": "Draft ready."}
            events = [{"choices": [{"delta": {"content": dumps(action)}}]}]
        yield httpx.Response(
            200,
            request=httpx.Request(method, url),
            text="".join("data: " + dumps(event) + "\n\n" for event in events),
        )

    monkeypatch.setattr(httpx, "stream", stream)
    with ThreadPoolExecutor() as title_worker:
        run(
            session,
            "Help me set up a CSV workflow.",
            secret="test-key",
            config=config,
            title_worker=title_worker,
        )

    events = session.events()
    assert [e["data"] for e in events if e["kind"] == "request"] == [
        {"purpose": "chat", "remaining": 1},
        {"purpose": "chat", "remaining": 0},
        {"purpose": "title", "remaining": 0},
    ]
    finished = next(e for e in events if e["kind"] == "finished")
    title_request = next(
        e for e in events if e["kind"] == "request" and e["data"]["purpose"] == "title"
    )
    assert finished["data"] == "complete" and finished["seq"] < title_request["seq"]
    title_path = session.path / "title.txt"
    if title.strip():
        assert title_path.read_text() == title
    else:
        assert not title_path.exists()
        assert any(e["kind"] == "title_error" for e in session.events())
        with ThreadPoolExecutor() as title_worker:
            run(
                session,
                "Please continue.",
                secret="test-key",
                config=config,
                title_worker=title_worker,
            )
        purposes = [e["data"]["purpose"] for e in session.events() if e["kind"] == "request"]
        assert purposes.count("title") == 1
        assert session.events()[-1]["data"] == "complete"


@pytest.mark.integration
def test_pending_title_allows_followup_and_keeps_manual_rename(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from reflexio_agent.configuration import settings
    from reflexio_agent.core.sessions import change_session
    from reflexio_agent.models import Requests

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    config = settings({"calls": 2})
    naming, learning, release = Event(), Event(), Event()

    def ask(self, messages, purpose, **kwargs):
        self.left -= 1
        return {"reply": "Ready."}

    def title(self, conversation):
        naming.set()
        assert release.wait(5)
        return "Generated conversation title"

    def extract(*args, **kwargs):
        assert naming.wait(5)
        learning.set()
        return []

    monkeypatch.setattr(Requests, "ask", ask)
    monkeypatch.setattr(Requests, "conversation_title", title)
    monkeypatch.setattr("reflexio_agent.core.engine.extract", extract)
    with (
        ThreadPoolExecutor(max_workers=1) as title_worker,
        ThreadPoolExecutor(max_workers=1) as learning_worker,
    ):
        try:
            run(
                session,
                "Prepare the workshop.",
                secret="test-key",
                config=config,
                title_worker=title_worker,
                learning_worker=learning_worker,
            )
            assert naming.wait(5)
            assert learning.wait(5)
            run(
                session,
                "Include bike tire repairs.",
                secret="test-key",
                config=config,
                title_worker=title_worker,
                learning_worker=learning_worker,
            )
            change_session(session.id, "rename", "My workshop plan")
        finally:
            release.set()

    assert [e["data"] for e in session.events() if e["kind"] == "finished"] == [
        "complete",
        "complete",
    ]
    assert (session.path / "title.txt").read_text() == "My workshop plan"


@pytest.mark.browser
@pytest.mark.e2e
def test_browser_form_and_graphical_chat(tmp_path, monkeypatch, web_setup):
    import os
    import subprocess
    import sys
    from uuid import UUID

    from reflexio_agent.tools.browser import Browser

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    with subprocess.Popen(
        [sys.executable, "-c", web_setup + "web.serve(0, True, '')"],
        stdout=subprocess.PIPE,
        text=True,
        env=os.environ.copy(),
    ) as proc:
        try:
            assert proc.stdout
            url = proc.stdout.readline().strip().split()[-1]
            from urllib.error import HTTPError
            from urllib.request import urlopen

            base = url.split("/#")[0]
            with pytest.raises(HTTPError) as denied:
                urlopen(base + "/sessions")
            assert denied.value.code == 403
            browser = Browser([base])
            try:
                text, png = browser.act({"op": "open", "url": url})
                assert browser.page
                browser.page.locator("#recents small").wait_for(state="attached")
                assert browser.page.locator("#recents small").is_visible()
                assert browser.page.locator("#viewRecents").is_hidden()
                assert "Message" in text and png.startswith(b"\x89PNG")
                browser.act(
                    {"op": "fill", "selector": "#chat textarea", "value": "Hello from the browser"}
                )
                browser.act({"op": "scroll", "pixels": 300})
                browser.act({"op": "click", "selector": "#chat button[type=submit]"})
                assert browser.page
                browser.page.get_by_text(
                    "Offline demo: Hello from the browser", exact=True
                ).wait_for()
                page = browser.page
                menu = page.get_by_role("button", name="Account menu")
                menu.click()

                def theme(value):
                    return page.get_by_role("button", name=value.capitalize(), exact=True)

                def background():
                    return page.evaluate("getComputedStyle(document.body).backgroundColor")

                assert theme("system").get_attribute("aria-pressed") == "true"
                page.emulate_media(color_scheme="light")
                light = background()
                page.emulate_media(color_scheme="dark")
                dark = background()
                assert light != dark
                theme("light").click()
                page.wait_for_selector('html[data-theme="light"]')
                assert background() == light
                page.reload()
                menu.click()
                assert (
                    theme("light").get_attribute("aria-pressed") == "true" and background() == light
                )
                theme("dark").click()
                page.wait_for_selector('html[data-theme="dark"]')
                page.emulate_media(color_scheme="light")
                assert background() == dark
                theme("system").click()
                page.wait_for_selector('html[data-theme="system"]')
                assert background() == light
                page.keyboard.press("Escape")
                assert page.get_by_role("button", name="Start recording").is_visible()
                model = page.locator("#pickModel")
                effort = page.locator("#pickEffort")
                page.locator("#sidebarDevices").click()
                control = page.locator("#devicesPage #chatModel")
                assert "GPT-4o mini" in control.inner_text()
                control.click()
                target = page.locator("#modelTarget")
                target.wait_for()
                assert target.inner_text() == page.locator("#chatTitle").text_content()
                model.click()
                page.get_by_role("button", name="GPT-5 mini", exact=True).click()
                assert page.locator("#levelName").inner_text() == "Medium"
                effort.click()
                assert page.get_by_role("button", name="Medium", pressed=True).is_visible()
                page.get_by_role("button", name="High", exact=True).click()
                page.locator("#saveModel").click()
                page.locator("#devicesPage #undoModel").wait_for()
                page.locator("#back").click()
                with page.expect_request(lambda request: request.url.endswith("/send")) as sending:
                    page.get_by_label("Message", exact=True).fill("Use the selected model")
                    page.get_by_role("button", name="Send", exact=True).click()
                body = sending.value.post_data_json
                assert isinstance(body, dict)
                selected = body["selection"]
                assert selected["model"] == "gpt-5-mini" and selected["effort"] == "high"
                page.get_by_text("Offline demo: Use the selected model", exact=True).wait_for()
                page.locator("#sidebarDevices").click()
                control.click()
                model.click()
                page.get_by_role("button", name="GPT-4o mini", exact=True).click()
                assert effort.is_hidden()
                page.keyboard.press("Escape")
                page.locator("#back").click()
                title = "Hello from the browser"
                page.locator("#recents").get_by_role("button", name=title, exact=True).hover()
                page.get_by_role("button", name=f"Pin {title}", exact=True).click()
                pinned = page.locator(
                    "#recents .session-row:has([aria-pressed=true]) .session-link"
                )
                pinned.wait_for()
                assert pinned.inner_text() == title
                page.reload()
                pinned.click()
                assert pinned.get_attribute("aria-current") == "true"
                page.get_by_role("button", name=f"Unpin {title}", exact=True).click()
                pinned.wait_for(state="detached")
                assert (
                    page.locator("#recents")
                    .get_by_role("button", name=title, exact=True)
                    .is_visible()
                )
                page.get_by_role("button", name="Search", exact=True).click()
                dialog = page.get_by_role("dialog", name="Search")
                query = dialog.get_by_role("combobox", name="Search")
                query.fill("no matching words here")
                dialog.get_by_text("No results").wait_for()
                query.fill("offline demo")
                dialog.get_by_role("option", name="Hello from the browser", exact=False).click()
                assert dialog.is_hidden()
                identity = browser.page.evaluate("localStorage.session")
                assert UUID(identity)
                events = Session(identity).events()
                assert {e["run"] for e in events if e["kind"] == "started"} == {
                    e["run"] for e in events if e["kind"] == "finished" and e["data"] == "complete"
                }
                import httpx
                from filelock import FileLock

                with FileLock(str(Session(identity).path / "run.lock")):
                    blocked = httpx.post(
                        base + "/send",
                        json={"id": identity, "text": "keep this draft"},
                        headers={
                            "Origin": base,
                            "Authorization": "Bearer " + page.evaluate("sessionStorage.access"),
                        },
                    )
                assert blocked.status_code == 409

                message = page.get_by_role("textbox", name="Message")
                message.fill("Previous draft")
                new_chat = page.get_by_role("button", name="New chat", exact=True)
                new_chat.click()
                new_chat.click()
                assert message.input_value() == "" and message.evaluate(
                    "e => e === document.activeElement"
                )
                assert page.locator("article").inner_text() == ""
                assert len(list((tmp_path / "sessions").iterdir())) == 1
                message.fill("A fresh conversation")
                message.press("Enter")
                page.get_by_text("Offline demo: A fresh conversation", exact=True).wait_for()
                page.locator("#recents").get_by_role(
                    "button", name="A fresh conversation", exact=True
                ).wait_for()
                assert page.evaluate("localStorage.session") != identity
                # Browser.close stops the driver directly. Let coverage capture the final document.
                page.close()
            finally:
                browser.close()
        finally:
            proc.terminate()


@pytest.mark.integration
@pytest.mark.evaluation
def test_nested_agent_cannot_exceed_parent_budget(tmp_path, monkeypatch):
    from reflexio_agent.models import Requests

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_CALLS", "3")
    apply(propose("subagents", "helper", "Summarize the task.", []))
    original = Requests.ask

    def scripted(self, messages, purpose):
        original(self, messages, purpose)
        if purpose == "host_review":
            return {"decision": "allow"}
        if self.left == 2:
            return {"tool": "delegate", "args": {"name": "helper", "task": "Write a summary"}}
        return {"reply": "Child finished"}

    monkeypatch.setattr(Requests, "ask", scripted)
    session = Session(str(uuid4()))
    run(session, "Delegate", demo=True)
    events = session.events()
    assert [e["data"]["purpose"] for e in events if e["kind"] == "request"] == [
        "chat",
        "host_review",
        "chat",
    ]
    assert events[-1]["data"] == "complete"
    assert "reserve the parent" in next(
        e["data"]["result"]["error"] for e in events if e["kind"] == "tool_result"
    )


@pytest.mark.integration
def test_otlp_export_omits_chat_content(tmp_path, monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from queue import Queue
    from threading import Thread

    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    received = Queue()

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            received.put(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("OTEL_BSP_SCHEDULE_DELAY", "100")
    with HTTPServer(("127.0.0.1", 0), Receiver) as receiver:
        monkeypatch.setenv(
            "REFLEXIO_OTLP_ENDPOINT", f"http://127.0.0.1:{receiver.server_port}/v1/traces"
        )
        thread = Thread(target=receiver.serve_forever, daemon=True)
        thread.start()
        try:
            session = Session(str(uuid4()))
            run(session, "private fixture content", demo=True)
            packet = received.get(timeout=10)
            assert b"private fixture content" not in packet
            request = ExportTraceServiceRequest.FromString(packet)
            trace = next(
                s
                for resource in request.resource_spans
                for scope in resource.scope_spans
                for s in scope.spans
                if s.name == "agent.run"
            )
            assert trace.trace_id.hex() == next(
                e["data"] for e in session.events() if e["kind"] == "trace"
            )
        finally:
            receiver.shutdown()
            thread.join()


@pytest.mark.unit
def test_session_key_rejects_changed_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXIO_BASE_URL", "https://other.invalid")
    with pytest.raises(ValueError, match="Provider changed"):
        run(Session(str(uuid4())), "hello", secret=("https://original.invalid", "fixture"))


@pytest.mark.integration
@pytest.mark.docker
def test_workspace_limit_and_teardown(tmp_path, monkeypatch):
    import subprocess

    from reflexio_agent.tools import shell as sandbox

    path = tmp_path / "workspace"
    assert shell(path, "df -T /work | tail -1 | awk '{print $2}'")["output"].strip() == "tmpfs"
    original = sandbox.command
    names = []

    def interrupt(args, **kwargs):
        if "bash" in args:
            names.append(args[2])
            raise TimeoutError
        return original(args, **kwargs)

    monkeypatch.setattr(sandbox, "command", interrupt)
    with pytest.raises(TimeoutError):
        shell(path, "sleep 60")
    assert subprocess.run(["docker", "inspect", names[0]], capture_output=True).returncode == 1


@pytest.mark.integration
def test_redirect_stops_before_unlisted_destination():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from playwright.sync_api import Error

    from reflexio_agent.tools.browser import Browser

    visits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/large":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                try:
                    self.wfile.write(b"a" * (5 << 20))
                except OSError:
                    pass
                return
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{server.server_port}/elsewhere")
            else:
                visits.append(self.path)
                self.send_response(200)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        browser = Browser([base])
        try:
            with pytest.raises(Error):
                browser.act({"op": "open", "url": base + "/start"})
            assert not visits
            with pytest.raises(Error):
                browser.act({"op": "open", "url": base + "/large"})
        finally:
            browser.close()
            server.shutdown()
            thread.join()


@pytest.mark.integration
@pytest.mark.docker
def test_preserves_workspace_on_export_error_and_untouched_inodes(tmp_path):
    path = tmp_path / "workspace"
    path.mkdir()
    keep = path / "keep"
    keep.write_text("original")
    with keep.open("a") as writer:
        assert shell(path, "touch new")["returncode"] == 0
        writer.write(" and later")
    assert keep.read_text() == "original and later"
    with pytest.raises(ValueError, match="Cannot save workspace"):
        shell(path, "mkdir secret && mv keep secret/ && chmod 000 secret")
    assert keep.read_text() == "original and later"


@pytest.mark.integration
def test_browser_fetch_wall_clock_deadline():
    import asyncio
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from reflexio_agent.tools.browser import fetch_resource

    class Slow(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            try:
                for _ in range(60):
                    self.wfile.write(b"x")
                    time.sleep(0.05)
            except OSError:
                pass

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Slow) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/"
            with pytest.raises(TimeoutError):
                asyncio.run(fetch_resource("GET", url, {}, None, timeout=0.3))
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.integration
def test_sidebar_history_and_pin_order(tmp_path, monkeypatch):
    import os

    from reflexio_agent.core.sessions import pin_session, sidebar_sessions

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    first, second = Session(str(uuid4())), Session(str(uuid4()))
    first.add("a", "user", "Plan\nthe release")
    second.add("b", "user", "Review settings")
    # Make the initial order explicit even on filesystems with coarse mtimes.
    os.utime(first.log, (100, 100))
    os.utime(second.log, (200, 200))
    pin_session(first.id, True)
    assert sidebar_sessions() == [
        {"id": second.id, "title": "Review settings", "pinned": False},
        {"id": first.id, "title": "Plan the release", "pinned": True},
    ]
    # Search can ask for the opening message of titled chats, to tell similar titles apart.
    (second.path / "title.txt").write_text("Settings review", encoding="utf-8")
    assert sidebar_sessions(include_preview=True)[0]["preview"] == "Review settings"
    assert "preview" not in sidebar_sessions(include_preview=True)[1]
    assert "preview" not in sidebar_sessions("review", include_preview=True)[0]
    # A failed first run is not the preview; the user's opening message is.
    third = Session(str(uuid4()))
    third.add("c", "finished", "Provider is not configured")
    third.add("c", "user", "Draft the weekly plan")
    (third.path / "title.txt").write_text("Weekly plan", encoding="utf-8")
    os.utime(third.log, (50, 50))
    rows = {row["id"]: row for row in sidebar_sessions(include_preview=True)}
    assert rows[third.id]["preview"] == "Draft the weekly plan"
    assert sidebar_sessions()[-1] == {"id": third.id, "title": "Weekly plan", "pinned": False}
    first.add("a", "assistant", "Ready")
    assert sidebar_sessions("READY") == [
        {"id": first.id, "title": "Plan the release", "pinned": True, "snippet": "Ready"}
    ]
    # Every word must match, in any order and across the title and messages.
    assert [row["id"] for row in sidebar_sessions("release ready")] == [first.id]
    assert sidebar_sessions("release missing") == []
    long = "word " * 30 + "needle " + "tail " * 60
    second.add("b", "assistant", long)
    snippet = sidebar_sessions("NEEDLE")[0]["snippet"]
    assert snippet.startswith("…") and snippet.endswith("…") and "needle" in snippet
    assert len(snippet) <= 182
    # Case folding can lengthen text, so the snippet must still contain the match.
    second.add("b", "assistant", "ß" * 100 + " marker " + "tail " * 60)
    assert "marker" in sidebar_sessions("marker")[0]["snippet"]
    pin_session(first.id, False)
    rows = {row["id"]: row for row in sidebar_sessions()}
    assert rows[first.id]["pinned"] is False


@pytest.mark.integration
@pytest.mark.parametrize(
    ("lead", "spoken", "expected"),
    [
        (" Orange, marked fixture. ", False, "Orange, marked [redacted]."),
        ("Orange", True, None),
        ("x" * 241, False, None),
        ({"reply": "malformed"}, False, None),
    ],
)
def test_tool_lead_uses_only_the_visible_draft(tmp_path, monkeypatch, lead, spoken, expected):
    from reflexio_agent.configuration import settings
    from reflexio_agent.core.capabilities import Capabilities
    from reflexio_agent.models import Requests

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    seen = []

    def search(*args):
        seen.append(session.draft())
        return "White letters"

    def ask(self, messages, purpose):
        assert purpose == "chat"
        self.left -= 1
        if self.left:
            return {"tool": "search", "args": {"query": "logo"}, "lead": lead}
        seen.append(session.draft())
        return {"reply": "Orange with white letters."}

    monkeypatch.setattr("reflexio_agent.core.engine.search_catalog", search)
    monkeypatch.setattr(Requests, "ask", ask)
    (session.path / "title.txt").write_text("Logo")
    run(
        session,
        "Describe it and check the lettering.",
        secret="fixture",
        capabilities=Capabilities(html_preview=True, spoken_reply=spoken),
        config=settings({"calls": 2}),
    )
    assert seen == [expected, expected]
    assert session.draft() is None
    assert "marked" not in session.log.read_text()
    assert [e["data"] for e in session.events() if e["kind"] == "assistant"] == [
        "Orange with white letters."
    ]
