import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from playwright.sync_api import expect, sync_playwright
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from reflexio_agent.interfaces import connection, desktop, terminal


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
    assert [call.args[1] for call in send.call_args_list] == [
        "/library",
        "Read notes\nnotes.txt\nprivate draft",
        "unchanged",
        "~10 minutes remain",
    ]


@pytest.mark.integration
def test_terminal_text_drop_with_escaped_spaces(tmp_path):
    path = tmp_path / "my notes.md"
    path.write_text("Draft")
    assert terminal.dropped_path(path.as_uri() + " is a URI") is None
    assert terminal.dropped_path(str(path).replace(" ", "\\ ")) == path
    assert terminal.read_attachment(path) == ("\nmy notes.md\nDraft", None)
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
              document.querySelector("textarea").dispatchEvent(new DragEvent("drop", {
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
            page.get_by_role("button", name="Agent details").click()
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
