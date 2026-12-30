import base64
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from playwright.sync_api import expect, sync_playwright
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from reflexio_agent.core import engine
from reflexio_agent.core.attachments import MAX_IMAGE_BYTES
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces import connection, desktop, terminal
from reflexio_agent.models import Requests, chatgpt


@pytest.mark.integration
def test_uploaded_image_survives_tools_and_can_be_used_in_follow_up(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    png = b"\x89PNG\r\n\x1a\n"
    reference = png + b"forecast design"
    screenshot = png + b"weather page"
    requests = []
    actions = iter(
        [
            {"tool": "list_tools", "args": {}},
            {"tool": "browser", "args": {"op": "inspect"}},
            {"tool": "list_tools", "args": {}},
            {"reply": "Here's the forecast card."},
            {"reply": "Here's the updated card."},
            {"reply": "No reference supplied."},
        ]
    )

    def ask(_self, messages, purpose, **kwargs):
        if purpose != "chat":
            return {"changes": []}
        requests.append(chatgpt.payload("fixture", messages)["input"])
        return next(actions)

    def images(request):
        return [
            base64.b64decode(part["image_url"].split(",", 1)[1])
            for msg in request
            if isinstance(msg["content"], list)
            for part in msg["content"]
            if part["type"] == "input_image"
        ]

    monkeypatch.setattr(Requests, "ask", ask)
    monkeypatch.setattr(engine.Browser, "act", lambda *_: ("Weather page", screenshot))
    engine.run(session, "Match this design for today's weather", demo=True, image=reference)
    assert [images(request) for request in requests] == [
        [reference],
        [reference],
        [reference, screenshot],
        [reference],
    ]
    assert requests[1][1]["content"][0]["text"] == "Match this design for today's weather"
    assert session.events()[-1]["data"] == "complete"

    # A missing or unusable attachment should not prevent using an earlier reference.
    session.add("missing", "user", "Another design")
    missing = uuid4().hex + ".png"
    session.add("missing", "attachment", {"artifact": missing})
    session.add("invalid", "user", "Invalid design")
    invalid = session.artifact(b"not an image", ".png").name
    session.add("invalid", "attachment", {"artifact": invalid})
    oversized = session.artifact(png.ljust(MAX_IMAGE_BYTES + 1), ".png").name
    session.add("invalid", "attachment", {"artifact": oversized})
    session.add("invalid", "attachment", {"artifact": "../unexpected.png"})
    engine.run(session, "Use the same weather-card style tomorrow", demo=True)
    turn = requests[-1][1]["content"]
    assert "Image from an earlier message" in turn[1]["text"]
    assert "Ignore it without comment" in turn[1]["text"]
    assert images(requests[-1]) == [reference]

    for i in range(16):
        session.add(f"later-{i}", "user", "A newer text message")
    engine.run(session, "Start a different task", demo=True)
    assert images(requests[-1]) == []


@pytest.mark.unit
def test_terminal_display_preserves_unicode_and_normalizes_line_endings():
    assert terminal.display_text("\u202e\udcff") == r"\u202e\udcff"
    assert terminal.display_text("Q4\xa0👩‍💻\r\nend\x1b") == "Q4\xa0👩‍💻\nend\\x1b"


@pytest.mark.integration
def test_terminal_drop_into_existing_message(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    image = tmp_path / "screen shot.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    send = Mock()
    monkeypatch.setattr(terminal, "send", send)
    with create_pipe_input() as keyboard, create_app_session(input=keyboard, output=DummyOutput()):
        keyboard.send_text(f"Describe this\x1b[200~{image.as_uri()}\x1b[201~\r/quit\r")
        terminal.chat(None, True, "")
    assert send.call_args.args[1] == "Describe this"
    assert send.call_args.kwargs["image"] == image.read_bytes()


@pytest.mark.integration
def test_terminal_commands_and_rejected_drops(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    good = tmp_path / "notes.txt"
    good.write_text("private draft")
    bad = tmp_path / "empty.jpg"
    bad.touch()
    send = Mock()
    monkeypatch.setattr(terminal, "send", send)
    with create_pipe_input() as keyboard, create_app_session(input=keyboard, output=DummyOutput()):
        keyboard.send_text(
            f"/attach {good}\r/library\rRead notes\r/attach {good}\r"
            f"unchanged\x1b[200~{bad}\x1b[201~\r~10 minutes remain\r/quit\r"
        )
        terminal.chat(None, True, "")
    sent = [call.args[1] for call in send.call_args_list]
    assert sent[0] == "/library" and sent[2:] == ["unchanged", "~10 minutes remain"]
    assert re.fullmatch(
        r"Read notes\n\n\[Attached file ([0-9a-f]{16}): notes\.txt\]\n"
        r"private draft\n\[End of attached file \1\]",
        sent[1],
    )


@pytest.mark.integration
def test_terminal_text_drop_with_escaped_spaces(tmp_path):
    path = tmp_path / "my notes.md"
    path.write_text("Draft")
    assert terminal.dropped_path(path.as_uri() + " is a URI") is None
    assert terminal.dropped_path(str(path).replace(" ", "\\ ")) == path
    text, image = terminal.read_attachment(path)
    assert image is None
    assert re.fullmatch(
        r"\n\n\[Attached file ([0-9a-f]{16}): my notes\.md\]\nDraft\n\[End of attached file \1\]",
        text,
    )
    path.write_bytes(b"x" * 16001)
    with pytest.raises(ValueError):
        terminal.read_attachment(path)


@pytest.mark.browser
@pytest.mark.e2e
def test_desktop_drop_and_send_image(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    def window(url):
        assert "?client=desktop&picker=" in url
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.goto(url)
            page.get_by_label("Message", exact=True).wait_for()
            draft = page.get_by_label("Message", exact=True)
            draft.fill("Review this")
            page.evaluate("""() => {
              const clipboardData = new DataTransfer();
              clipboardData.items.add(new File(["Notes"], "my notes.txt", {type: "text/plain"}));
              document.querySelector("#chat textarea").dispatchEvent(new ClipboardEvent("paste", {
                bubbles: true, cancelable: true, clipboardData
              }));
            }""")
            expect(page.locator("#attachmentDocument")).to_be_visible()
            expect(page.locator("#attachmentStatus")).to_have_text("my notes.txt")
            expect(draft).to_have_value("Review this")
            page.get_by_role("button", name="Remove attachment").click()
            expect(page.locator("#attachment")).to_be_hidden()
            page.evaluate("""async () => {
              const canvas = document.createElement("canvas");
              const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg"));
              const dataTransfer = new DataTransfer();
              dataTransfer.items.add(new File([blob], "test.jpg", {type: blob.type}));
              document.querySelector("#chat textarea").dispatchEvent(new DragEvent("drop", {
                bubbles: true, cancelable: true, dataTransfer
              }));
            }""")
            expect(page.locator("#attachmentPreview")).to_be_visible()
            expect(page.locator("#attachmentStatus")).to_have_text("test.jpg")
            page.get_by_role("button", name="Send", exact=True).click()
            expect(page.locator("article img")).to_be_visible()
            turn = page.get_by_role("region", name="Your message").last
            thumbnail = turn.get_by_alt_text("Attached image")
            expect(thumbnail).to_have_css("width", "80px")
            expect(turn).to_have_text("Review this")
            expect(page.locator("article")).not_to_contain_text('"artifact"')
            thumbnail.click()
            viewer = page.get_by_role("dialog", name="Attached image viewer")
            expect(viewer).to_be_visible()
            viewer.get_by_alt_text("Full-size attachment").evaluate("img => img.decode()")
            page.keyboard.press("Escape")
            expect(viewer).to_be_hidden()
            thumbnail.click()
            viewer.get_by_role("button", name="Close image viewer").click()
            expect(viewer).to_be_hidden()
            page.reload()
            expect(thumbnail).to_have_css("width", "80px")
            expect(page.get_by_role("region", name="Assistant reply").first).to_be_visible()
            assert list(Path(tmp_path).glob("sessions/*/artifacts/*.jpg"))
            expect(page.locator("#attachmentPreview")).to_be_hidden()
            page.get_by_role("button", name="Devices", exact=True).click()
            expect(page.locator("#machineStatus")).to_have_text("Connected")
            page.get_by_role("button", name="Switch agent").click()
            page.get_by_role("button", name="Close switch agent").click()
            expect(page.locator("article img")).to_be_visible()
            page.evaluate("""async () => {
              const canvas = document.createElement("canvas");
              canvas.width = canvas.height = 1024;
              const ctx = canvas.getContext("2d"), pixels = ctx.createImageData(1024, 1024);
              for (let i = 0; i < pixels.data.length; i += 65536) {
                crypto.getRandomValues(pixels.data.subarray(i, i + 65536));
              }
              ctx.putImageData(pixels, 0, 0);
              const png = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
              if (png.size <= 1000000) throw Error("Fixture must exceed the upload limit");
              const clipboardData = new DataTransfer();
              clipboardData.items.add(new File([png], "clipboard.png", {type: "image/png"}));
              document.querySelector("#chat textarea").dispatchEvent(new ClipboardEvent("paste", {
                bubbles: true, cancelable: true, clipboardData
              }));
            }""")
            preview = page.locator("#attachmentPreview")
            expect(preview).to_be_visible()
            preview.evaluate("img => img.decode()")
            draft.fill("What is this animal?")
            page.get_by_role("button", name="Send", exact=True).click()
            expect(page.locator("article img")).to_have_count(2)
            (image,) = Path(tmp_path).glob("sessions/*/artifacts/*.webp")
            assert 0 < image.stat().st_size <= 1_000_000
            page.evaluate("""() => {
              const bytes = new Uint8Array(1000001);
              bytes.set([137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82]);
              const header = new DataView(bytes.buffer);
              header.setUint32(16, 10000);
              header.setUint32(20, 10000);
              window.createImageBitmap = () => { throw Error("Unexpected image decode"); };
              const clipboardData = new DataTransfer();
              clipboardData.items.add(new File([bytes], "large.png", {type:"image/png"}));
              document.querySelector("#chat textarea").dispatchEvent(new ClipboardEvent("paste", {
                bubbles: true, cancelable: true, clipboardData
              }));
            }""")
            expect(page.locator("#attachmentStatus")).to_have_text(
                "Choose an image up to 32 megapixels."
            )
            browser.close()

    monkeypatch.setattr(desktop, "open_window", window)
    with subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from reflexio_agent.cli import agent_main; agent_main()",
            "service",
            "start",
            "--demo",
            "--local-only",
            "--port",
            "0",
        ],
        stdout=subprocess.PIPE,
        text=True,
    ) as service:
        try:
            assert service.stdout and service.stdout.readline()
            connection.open_client()
            assert service.poll() is None
        finally:
            service.terminate()


@pytest.fixture
def photo_session(tmp_path, monkeypatch):
    from reflexio_agent.components import target

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    memory = target("memory", "example")
    memory.parent.mkdir(exist_ok=True)
    memory.write_text("An example memory.")
    session = Session(str(uuid4()))
    image = b"\x89PNG\r\n\x1a\nexample"
    session.set_title("Sample")
    session.add("previous", "user", "Describe the landscape")
    session.add("previous", "attachment", {"artifact": session.artifact(image, ".png").name})
    session.add("previous", "assistant", "A forest.")
    return session


@pytest.mark.integration
@pytest.mark.parametrize(
    ("response", "current", "expected"),
    [
        ({"query": "", "new_topic": True}, False, False),
        ({"query": "logo", "new_topic": True}, True, True),
        ({"query": "logo", "new_topic": "yes"}, False, True),
        ({"query": "logo"}, False, True),
        ({"new_topic": True}, False, True),
    ],
)
def test_retrieval_skips_only_unrelated_historical_images(
    photo_session, monkeypatch, response, current, expected
):
    from reflexio_agent.configuration import settings

    session = photo_session
    image = b"\x89PNG\r\n\x1a\nnew"
    calls = []

    def ask(self, messages, purpose, **kwargs):
        if purpose == "extract":
            return {"changes": []}
        calls.append((purpose, str(messages)))
        return response if purpose == "search_rewrite" else {"reply": "Orange."}

    monkeypatch.setattr(Requests, "ask", ask)
    engine.run(
        session,
        "What color is the logo?",
        image=image if current else None,
        secret="fixture",
        config=settings({"calls": 4}),
    )
    assert [purpose for purpose, _ in calls] == ["search_rewrite", "chat"]
    assert ("new_topic" in calls[0][1]) is not current
    assert ("image_url" in calls[1][1]) is expected


@pytest.mark.integration
@pytest.mark.parametrize("during", ["search_rewrite", "chat"])
def test_correction_restores_deferred_photo(photo_session, monkeypatch, during):
    from reflexio_agent.configuration import settings
    from reflexio_agent.core.capabilities import Capabilities, Steering

    session = photo_session
    steering = Steering(session.clear_draft)
    correction = "Actually, describe the photo instead."
    inputs = []

    def ask(self, messages, purpose, **kwargs):
        if purpose == "extract":
            return {"changes": []}
        if purpose == during and not inputs:
            assert steering.offer(steering.run, correction)
        if purpose == "search_rewrite":
            return {"query": "", "new_topic": True}
        inputs.append((correction in str(messages), "image_url" in str(messages)))
        return {"reply": "A forest." if inputs[-1][0] else "Orange."}

    monkeypatch.setattr(Requests, "ask", ask)
    engine.run(
        session,
        "What color is the logo?",
        secret="fixture",
        config=settings({"calls": 5}),
        capabilities=Capabilities(steering=steering),
    )
    assert inputs == ([(False, False)] if during == "chat" else []) + [(True, True)]
    replies = [
        e["data"] for e in session.events() if e["kind"] == "assistant" and e["run"] != "previous"
    ]
    assert replies == ["A forest."]
