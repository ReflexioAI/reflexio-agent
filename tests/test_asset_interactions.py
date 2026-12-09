from playwright.sync_api import Page, expect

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
        document.querySelector("textarea").dispatchEvent(new DragEvent("drop", {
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
        "Use replacement.txt new attachment"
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
