import re

import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]

# Three 16x24 WebP images encoded by libwebp (lossless, lossy, and alpha).
WEBP_SAMPLES = {
    "lossless": "UklGRhwAAABXRUJQVlA4TA8AAAAvD8AFAAcQ/Y/+ByKi/wEA",
    "lossy": (
        "UklGRkgAAABXRUJQVlA4IDwAAAAwAwCdASoQABgAPm0skUWkIqGYBABABsSgC7LoB+AACEUAAP7w"
        "m0P/kFywuuRr/8gP+QH/ID/+PgIkAAA="
    ),
    "alpha": (
        "UklGRmwAAABXRUJQVlA4WAoAAAAQAAAADwAAFwAAQUxQSAoAAAABB1DuiAhERP8DVlA4IDwAAAAw"
        "AwCdASoQABgAPm0skUWkIqGYBABABsSgC1FoB+AACEUAAP7vvVf/KVeCxu5n/9lY+lY+lY/hVkugAAA="
    ),
}


def test_resize_preserves_jpeg_and_webp_dimensions(chat_page: Page):
    page = chat_page
    preview = page.locator("#attachmentPreview")
    for kind, sample in {"jpeg": None, **WEBP_SAMPLES}.items():
        page.evaluate(
            """async ([kind, sample]) => {
              let blob;
              if (sample) {
                blob = new Blob([Uint8Array.from(atob(sample), c => c.charCodeAt(0))],
                                {type: "image/webp"});
              } else {
                const canvas = document.createElement("canvas");
                canvas.width = 16;
                canvas.height = 24;
                blob = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg"));
              }
              // Padding puts a valid, tiny image over the threshold for client-side resizing.
              const file = new File([blob, new Uint8Array(1000000)], kind, {type: blob.type});
              const transfer = new DataTransfer();
              transfer.items.add(file);
              const input = document.querySelector("#attach");
              input.files = transfer.files;
              input.dispatchEvent(new Event("change"));
            }""",
            [kind, sample],
        )
        expect(page.locator("#attachmentStatus")).to_have_text(kind)
        assert preview.evaluate("""async img => {
            await img.decode();
            const output = await (await fetch(img.src)).blob();
            return [img.naturalWidth, img.naturalHeight, output.type, output.size <= 1000000];
        }""") == [16, 24, "image/webp", True]


def test_drop_feedback_and_image_input_bounds(chat_page: Page):
    page = chat_page
    textarea = page.get_by_role("textbox", name="Message")
    chat = page.locator("#chat")
    status = page.locator("#attachmentStatus")
    textarea.evaluate("""field => {
        const transfer = new DataTransfer();
        transfer.items.add(new File(["Hello"], "one.txt"));
        transfer.items.add(new File(["World"], "two.txt"));
        window.dragFiles = transfer;
        field.dispatchEvent(new DragEvent("dragover", {bubbles:true, dataTransfer:transfer}));
    }""")
    expect(chat).to_have_class("file-drag")
    textarea.evaluate(
        """field => field.dispatchEvent(new DragEvent("dragleave", {bubbles:true}))"""
    )
    expect(chat).not_to_have_class("file-drag")
    textarea.evaluate("""field => field.dispatchEvent(new DragEvent("drop", {
        bubbles: true, dataTransfer: window.dragFiles
    }))""")
    expect(status).to_have_text("Attach one file at a time.")
    page.locator("#attach").evaluate("""input => {
        const transfer = new DataTransfer();
        transfer.items.add(new File([new Uint8Array(20000001)], "large.jpg", {type:"image/jpeg"}));
        input.files = transfer.files;
        input.dispatchEvent(new Event("change"));
    }""")
    expect(status).to_have_text("Choose an image up to 20 MB.")


def test_replacing_an_image_during_preparation_keeps_the_new_attachment(chat_page: Page):
    page = chat_page
    page.evaluate("""async () => {
        const canvas = document.createElement("canvas");
        const png = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
        const slow = new File([png, new Uint8Array(1000000)], "slow.png", {type:"image/png"});
        const closeBitmap = ImageBitmap.prototype.close;
        ImageBitmap.prototype.close = function () {
          closeBitmap.call(this);
          window.resizeFinished = true;
        };
        const gate = new Promise(resolve => { window.finishRead = resolve; });
        slow.arrayBuffer = async () => {
          window.readStarted = true;
          await gate;
          return Blob.prototype.arrayBuffer.call(slow);
        };
        const transfer = new DataTransfer();
        transfer.items.add(slow);
        document.querySelector("#chat textarea").dispatchEvent(new DragEvent("drop", {
          bubbles: true, dataTransfer: transfer
        }));
    }""")
    page.wait_for_function("window.readStarted")
    page.locator("#attach").set_input_files(
        {"name": "replacement.txt", "mimeType": "text/plain", "buffer": b"new attachment"}
    )
    page.evaluate("window.finishRead()")
    page.wait_for_function("window.resizeFinished")
    expect(page.locator("#attachmentStatus")).to_have_text("replacement.txt")
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Use")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Your message")).to_have_text(
        re.compile(
            r"Use\s+\[Attached file ([0-9a-f]{16}): replacement\.txt\]\s+new attachment\s+"
            r"\[End of attached file \1\]"
        )
    )
    expect(page.locator("article img")).to_have_count(0)


def test_profile_load_failure_can_be_retried_from_settings(chat_page: Page):
    page = chat_page
    page.route("**/profile", lambda route: route.fulfill(status=503), times=1)
    page.get_by_role("button", name="Account menu").click()
    page.locator("#editProfile").click()
    expect(page.locator("#profileStatus")).to_have_text(
        "Could not load profile. Reopen it to retry."
    )
    expect(page.get_by_label("Name", exact=True)).to_be_disabled()
    page.locator("#connectionNav").click()
    page.locator("#profileNav").click()
    expect(page.get_by_label("Name", exact=True)).to_be_enabled()
    expect(page.locator("#profileStatus")).to_be_empty()


def test_avatar_upload_crops_to_square_and_remove_restores_initials(chat_page: Page):
    import base64

    page = chat_page
    page.get_by_role("button", name="Account menu").click()
    page.locator("#editProfile").click()
    page.get_by_label("Name", exact=True).fill("Ada Lovelace")
    avatar = page.locator(".avatar-editor .avatar")
    expect(page.get_by_text("Upload photo", exact=True)).to_have_count(0)
    page.keyboard.press("Shift+Tab")
    expect(page.get_by_label("Upload photo")).to_be_focused()
    expect(page.locator(".avatar-editor .upload")).to_have_css("outline-style", "solid")
    with page.expect_file_chooser() as picker:
        avatar.click()
    picker.value.set_files(
        {
            "name": "portrait.webp",
            "mimeType": "image/webp",
            "buffer": base64.b64decode(WEBP_SAMPLES["alpha"]),
        }
    )
    assert avatar.locator("img").evaluate("""async img => {
        await img.decode();
        return [img.naturalWidth, img.naturalHeight, img.src.startsWith('data:image/png;')];
    }""") == [160, 160, True]
    page.get_by_role("button", name="Save profile").click()
    expect(page.locator("#profileStatus")).to_have_text("Profile saved.")
    page.get_by_role("button", name="Remove", exact=True).click()
    expect(avatar).to_have_text("AL")
    expect(page.locator("#removeAvatar")).to_be_hidden()
    page.get_by_role("button", name="Save profile").click()
    expect(page.locator("#profileStatus")).to_have_text("Profile saved.")
    expect(page.locator(".sidebar-account .avatar")).to_have_text("AL")


def test_clipboard_file_item_can_be_sent_while_resize_is_pending(chat_page: Page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Inspect the clipboard image.")
    draft.evaluate("""async field => {
        const canvas = document.createElement("canvas");
        const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
        const file = new File([blob, new Uint8Array(1000000)], "clipboard.png", {type:"image/png"});
        const gate = new Promise(resolve => { window.completeRead = resolve; });
        file.arrayBuffer = async () => {
          await gate;
          return Blob.prototype.arrayBuffer.call(file);
        };
        // Some clipboards expose images through items only, alongside a plain text entry.
        const paste = new Event("paste", {bubbles: true, cancelable: true});
        Object.defineProperty(paste, "clipboardData", { value: { files: [],
          items: [{kind: "string"}, {kind: "file", getAsFile: () => file}]
        } });
        field.dispatchEvent(paste);
    }""")
    expect(page.locator("#attachmentStatus")).to_have_text("Preparing image…")
    draft.press("Enter")
    page.evaluate("window.completeRead()")
    turn = page.get_by_role("region", name="Your message")
    expect(turn).to_have_text("Inspect the clipboard image.")
    expect(turn.get_by_role("img", name="Attached image")).to_be_visible()


def test_invalid_large_image_can_be_replaced_after_send_failure(chat_page: Page):
    page = chat_page
    page.locator("#attach").evaluate("""input => {
        const transfer = new DataTransfer();
        const file = new File([new Uint8Array(1000001)], "blank.jpg", {type: "image/jpeg"});
        transfer.items.add(file);
        input.files = transfer.files;
        input.dispatchEvent(new Event("change"));
    }""")
    expect(page.locator("#attachmentStatus")).to_have_text("Choose a PNG, JPEG or WebP image.")
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Keep this draft")
    draft.press("Enter")
    dialog = page.get_by_role("dialog", name="Message")
    expect(dialog).to_contain_text("Choose a PNG, JPEG or WebP image.")
    dialog.get_by_role("button", name="Close").click()
    page.get_by_role("button", name="Remove attachment").click()
    expect(draft).to_have_value("Keep this draft")
    expect(page.locator("#attachment")).to_be_hidden()


def test_model_picker_supports_keyboard_navigation_and_load_failures(chat_page: Page):
    page = chat_page
    page.locator("#chat textarea").fill("/model")
    page.locator("#chat textarea").press("Enter")
    page.locator("#pickModel").click()
    options = page.locator("#choiceList button")
    first = options.first
    expect(first).to_be_focused()
    first.press("ArrowUp")
    expect(options.last).to_be_focused()
    options.last.press("ArrowDown")
    expect(first).to_be_focused()
    first.press("ArrowDown")
    expect(options.nth(1)).to_be_focused()
    options.nth(1).press("ArrowUp")
    expect(first).to_be_focused()
    first.press("Escape")
    expect(page.locator("#pickModel")).to_be_focused()
    page.route("**/models", lambda route: route.fulfill(status=503), times=1)
    page.reload()
    expect(page.locator("#modelName")).to_have_text("Model unavailable")
    expect(page.locator("#composerStatus")).to_have_text("Could not load model choices.")
    expect(page.locator("#pickModel")).to_be_disabled()
    page.reload()
    expect(page.locator("#pickModel")).to_be_enabled()


def test_profile_memories_edit_hide_forget_and_undo(chat_page: Page, tmp_path):
    page = chat_page
    page.locator("#sidebarSettings").click()
    page.locator("#profileNav").click()
    page.get_by_role("button", name="Add a memory").click()
    text = page.get_by_role("textbox", name="Memory", exact=True)
    text.fill("I prefer trains.")
    page.get_by_label("Section", exact=True).fill("Travel")
    page.get_by_role("button", name="Remember", exact=True).click()
    fact = page.locator(".profile-copy")
    expect(fact).to_have_text("I prefer trains.")
    (path,) = (tmp_path / "memory").glob("*.md")
    assert path.read_text() == "# Travel\n\nI prefer trains."
    page.locator(".profile-more").click()
    page.get_by_role("button", name="Hide from profile").click()
    page.get_by_text("Other memories", exact=True).click()
    expect(fact).to_have_count(0)
    assert path.exists()
    page.get_by_role("button", name="Show on profile").click()
    fact.click()
    text.fill("Not saved")
    text.press("Escape")
    expect(fact).to_have_text("I prefer trains.")
    fact.click()
    text.fill("Direct trains only")
    path.write_text("# Travel\nI prefer boats.")
    text.press("Control+Enter")
    expect(page.locator("#profileReload")).to_be_visible()
    expect(text).to_have_value("Direct trains only")
    page.locator("#profileReload").click()
    expect(fact).to_have_text("I prefer boats.")
    fact.click()
    text.fill("I prefer <b>ferries</b>.")
    page.locator("#profileEditor .primary").click()
    expect(fact).to_have_text("I prefer <b>ferries</b>.")
    assert not fact.locator("b").count()
    page.locator(".profile-more").click()
    page.locator(".profile-options .danger").click()
    page.locator(".message-popup [value=accept]").click()
    expect(fact).to_have_count(0)
    assert not path.exists()
    page.locator("#profileUndo").click()
    expect(fact).to_have_text("I prefer <b>ferries</b>.")


def test_translated_profile_edits_original(chat_page: Page):
    page = chat_page

    def enable_display(route):
        response = route.fetch()
        route.fulfill(response=response, json={**response.json(), "localTranslation": True})

    page.route("**/profile", enable_display)
    page.route(
        "**/profile?display=zh-Hans",
        lambda route: route.fulfill(json={"Travel": "旅行", "I prefer trains.": "我喜欢火车。"}),
    )
    page.locator("#interfaceLanguage").select_option("zh-Hans", force=True)
    page.locator("#sidebarSettings").click()
    page.locator("#profileNav").click()
    page.locator(".profile-add").click()
    page.locator("#profileEditor textarea").fill("I prefer trains.")
    page.locator("#profileEditor input").fill("Travel")
    page.locator("#profileEditor textarea").press("Control+Enter")
    fact = page.locator(".profile-copy")
    expect(fact).to_have_text("我喜欢火车。")
    expect(page.locator("#profileMemories h2")).to_have_text("旅行")
    fact.click()
    expect(page.locator("#profileEditor textarea")).to_have_value("I prefer trains.")
    expect(page.locator("#profileEditor input")).to_have_value("Travel")
    draft = page.locator("#profileEditor textarea")
    draft.fill("Unsaved")
    page.locator("#interfaceLanguage").select_option("en", force=True)
    expect(page.locator("#profileMemories h2")).to_have_text("Travel")
    expect(draft).to_have_value("Unsaved")
    draft.press("Escape")
    expect(fact).to_have_text("I prefer trains.")
    page.locator("#interfaceLanguage").select_option("zh-Hans", force=True)
    expect(fact).to_have_text("我喜欢火车。")
