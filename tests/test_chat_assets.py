"""Edge cases of the chat page's shared browser scripts, driven through the real UI."""

import re
from uuid import uuid4

import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]

STAGE_FILE = """([name, type, bytes, padding]) => {
    const parts = [Uint8Array.from(bytes)];
    if (padding) parts.push(new Uint8Array(padding));
    const transfer = new DataTransfer();
    transfer.items.add(new File(parts, name, {type}));
    const input = document.querySelector("#attach");
    input.files = transfer.files;
    input.dispatchEvent(new Event("change"));
}"""


def stage_file(page: Page, name: str, mime: str, data: bytes, padding: int = 0):
    page.evaluate(STAGE_FILE, [name, mime, list(data), padding])


def open_session(page: Page, tmp_path, monkeypatch, *events):
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    run = str(uuid4())
    for kind, data in events:
        session.add(run, kind, data)
    page.evaluate("(id) => localStorage.session = id", session.id)
    page.reload()
    return session


def test_phone_recovers_reading_position_and_draft(chat_page, tmp_path, monkeypatch):
    page = chat_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.add_init_script(
        """document.addEventListener("DOMContentLoaded", () => {
          document.documentElement.dataset.alertInstall = "fixture";
        })"""
    )
    open_session(page, tmp_path, monkeypatch, ("assistant", "Paragraph.\n\n" * 80))
    transcript = page.locator("#chat article")
    page.wait_for_function("document.querySelector('#chat article').scrollTop > 400")
    draft = page.locator("#chat textarea")
    draft.fill("Unsent draft")
    transcript.evaluate("a => a.scrollTop = 210")
    page.wait_for_function("localStorage.phoneReadingPosition?.endsWith(':210')")
    page.reload()
    expect(draft).to_have_value("Unsent draft")
    page.wait_for_function("document.querySelector('#chat article').scrollTop === 210")
    transcript.evaluate("a => a.scrollTop = a.scrollHeight")
    page.wait_for_function("!localStorage.phoneReadingPosition")
    page.reload()
    page.wait_for_function("document.querySelector('#chat article').scrollTop > 400")


COMMONS_CLIP = "https://commons.wikimedia.org/wiki/File:Bird_call.ogg#file"
MP3_CLIP = "https://cdn.freesound.org/previews/41/41528_108319-lq.mp3"


def sample_recording(seconds: float = 4):
    import io
    import wave

    with io.BytesIO() as data:
        with wave.open(data, "wb") as recording:
            recording.setparams((1, 2, 8000, 0, "NONE", ""))
            recording.writeframes(b"\0\0" * int(seconds * 8000))
        return data.getvalue()


def test_recordings_play_on_request_and_share_read_aloud_controls(chat_page, tmp_path, monkeypatch):
    page = chat_page
    page.set_viewport_size({"width": 390, "height": 750})
    direct = "https://upload.wikimedia.org/wikipedia/commons/transcoded/b/bc/Bird_call.ogg/Bird_call.ogg.mp3"
    headers = {"Access-Control-Allow-Origin": "*"}
    seen = []

    def stream(route):
        request = route.request
        assert not {"referer", "cookie", "authorization"}.intersection(request.all_headers())
        seen.append(request.url)
        if "/w/api.php" in request.url:
            assert "titles=File%3ABird_call.ogg" in request.url
            info = {"derivatives": [{"type": "audio/mpeg", "src": direct}]}
            route.fulfill(headers=headers, json={"query": {"pages": [{"videoinfo": [info]}]}})
        else:
            assert request.url in (direct, MP3_CLIP)
            route.fulfill(headers=headers, content_type="audio/wav", body=sample_recording())

    page.context.add_cookies([{"name": "omit", "value": "1", "url": MP3_CLIP}])
    page.route(re.compile(r"^https://"), stream)
    open_session(
        page,
        tmp_path,
        monkeypatch,
        ("user", f"[Original]({MP3_CLIP})"),
        (
            "assistant",
            f"🐓 [听一段真实的公鸡打鸣录音（维基共享资源）]({COMMONS_CLIP})。\n\n"
            f"- [Piglet]({MP3_CLIP}?utm_source=example) · [Credit](https://example.org/sounds)",
        ),
    )
    group = page.locator(".audio-clip")
    expect(group).to_have_count(2)
    expect(group.first.locator("button span")).to_have_text(
        "🐓 听一段真实的公鸡打鸣录音（维基共享资源）。"
    )
    expect(page.get_by_role("link", name="Credit")).to_be_visible()
    expect(group.first.get_by_role("link")).to_have_attribute("href", COMMONS_CLIP)
    first, second = group.locator("button").all()
    expect(first).to_have_accessible_name(re.compile("Play recording.*公鸡"))
    assert seen == []
    first.press("Enter")
    expect(first).to_have_attribute("data-state", "pause")
    assert seen[-1] == direct
    first.click()
    expect(first).to_have_attribute("data-state", "resume")
    first.click()
    expect(first).to_have_attribute("data-state", "pause")
    second.click()
    expect(first).to_have_attribute("data-state", "play")
    expect(second).to_have_attribute("data-state", "pause")
    expect(group.last.get_by_role("status")).to_have_text("0:04")
    assert seen[-1] == MP3_CLIP and len(seen) == 3
    assert page.locator("article").evaluate("a=>a.scrollWidth<=a.clientWidth")
    page.route("**/speech", lambda route: route.abort())
    with page.expect_request("**/speech") as speech:
        page.get_by_role("button", name="Read aloud", exact=True).click()
    expect(second).to_have_attribute("data-state", "play")
    text = speech.value.post_data_json["text"]
    assert "Piglet" in text and "公鸡" in text and "0:04" not in text


def test_recording_rejects_unsafe_sources_and_recovers_after_failure(
    chat_page, tmp_path, monkeypatch
):
    page = chat_page
    open_session(
        page,
        tmp_path,
        monkeypatch,
        (
            "assistant",
            f"[Broken]({COMMONS_CLIP})\n\n"
            f"Listen here\n{PHOTO_BASE}clip.wav\n\n"
            f"[HTTP]({MP3_CLIP.replace('https:', 'http:')})\n\n"
            f"[Impostor]({MP3_CLIP.replace('.org/', '.org.example.org/')})\n\n"
            f"[Userinfo]({MP3_CLIP.replace('https://', 'https://user@')})\n\n"
            f"[Other](https://example.org/sample.wav)\n\n"
            f"`[Code]({MP3_CLIP})`",
        ),
    )
    players = page.locator(".audio-clip")
    expect(players).to_have_count(2)
    for label in ["HTTP", "Impostor", "Userinfo", "Other"]:
        expect(page.get_by_role("link", name=label, exact=True)).to_be_visible()
    headers = {"Access-Control-Allow-Origin": "*"}

    def reject(route):
        assert route.request.url.startswith("https://commons.wikimedia.org/w/api.php?")
        info = {"url": "https://example.org/sample.wav"}
        route.fulfill(headers=headers, json={"query": {"pages": [{"videoinfo": [info]}]}})

    page.route(re.compile(r"^https://"), reject)
    players.first.get_by_role("button").click()
    expect(players.first.get_by_role("status")).to_have_text("Audio playback failed")
    expect(players.first.get_by_role("link")).to_have_attribute("href", COMMONS_CLIP)
    pending = []
    page.route(PHOTO_BASE + "**", lambda route: pending.append(route))
    play = players.last.get_by_role("button")
    with page.expect_request(PHOTO_BASE + "**"):
        play.click()
    expect(play).to_have_attribute("data-state", "cancel")
    play.click()
    expect(play).to_have_attribute("data-state", "play")
    pending[0].abort()
    page.route(
        PHOTO_BASE + "**",
        lambda route: route.fulfill(headers=headers, content_type="audio/wav", body=b"invalid"),
    )
    play.click()
    expect(players.last.get_by_role("status")).to_have_text("Audio playback failed")
    page.route(
        PHOTO_BASE + "**",
        lambda route: route.fulfill(
            headers=headers, content_type="audio/wav", body=sample_recording(0.8)
        ),
    )
    play.click()
    expect(play).to_have_attribute("data-state", "pause")
    expect(play).to_have_attribute("data-state", "play")
    expect(players.last.get_by_role("status")).to_be_empty()


PHOTO_BASE = "https://upload.wikimedia.org/wikipedia/commons/6/68/"


def photo_response(route):
    from base64 import b64decode

    assert not {"referer", "cookie", "authorization"}.intersection(route.request.all_headers())
    route.fulfill(
        content_type="image/png",
        headers={"Access-Control-Allow-Origin": "*"},
        body=b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lfsAAAAASUVORK5CYII="
        ),
    )


@pytest.mark.parametrize(
    ("link", "wiki_title"),
    [
        (
            "直接看图：\nhttps://commons.wikimedia.org/wiki/Category:Cuculus_canorus",
            "Category:Cuculus_canorus",
        ),
        (
            "🐦 [杜鹃](https://commons.wikimedia.org/wiki/Category:Cuculus_canorus)。",
            "Category:Cuculus_canorus",
        ),
        (
            "[杜鹃](https://commons.wikimedia.org/wiki/File:Cuckoo.jpg?tracking=remove#file)",
            "File:Cuckoo.jpg",
        ),
        (
            "![杜鹃](https://commons.wikimedia.org/wiki/Category:Cuculus_canorus)",
            "Category:Cuculus_canorus",
        ),
    ],
)
def test_standalone_commons_media_uses_the_representative_image(
    chat_page, tmp_path, monkeypatch, link, wiki_title
):
    from urllib.parse import parse_qs, urlsplit

    page = chat_page
    page.set_viewport_size({"width": 390, "height": 750})
    requests = []

    def serve(route):
        request = route.request
        requests.append(request.url)
        assert not {"referer", "cookie", "authorization"}.intersection(request.all_headers())
        if request.url.startswith("https://commons.wikimedia.org/w/api.php?"):
            args = parse_qs(urlsplit(request.url).query)
            assert args["titles"] == [wiki_title]
            assert args["prop"] == ["pageimages"]
            assert "tracking" not in args
            result = {
                "pageimage": "Cuckoo.jpg",
                "thumbnail": {"source": PHOTO_BASE + "Cuckoo.jpg?utm_source=strip"},
            }
            route.fulfill(
                headers={"Access-Control-Allow-Origin": "*"}, json={"query": {"pages": [result]}}
            )
        else:
            assert request.url == PHOTO_BASE + "Cuckoo.jpg"
            photo_response(route)

    page.route(re.compile("^https://"), serve)
    open_session(
        page,
        tmp_path,
        monkeypatch,
        ("user", "布谷鸟长什么样？"),
        ("assistant", "大杜鹃\n\n" + link),
    )
    grid = page.locator(".photo-grid")
    expect(grid.locator("img")).to_be_visible()
    expect(grid.get_by_role("link")).to_have_attribute(
        "href",
        link.split("](")[1].split(")")[0] if "](" in link else link.splitlines()[-1],
    )
    grid.get_by_role("button").click()
    viewer = page.get_by_role("dialog", name="Image gallery")
    expect(viewer.get_by_role("link")).to_have_attribute(
        "href", "https://commons.wikimedia.org/wiki/File:Cuckoo.jpg"
    )
    expect(viewer.get_by_role("img")).to_be_visible()
    page.keyboard.press("Escape")
    assert len(requests) == 2


@pytest.mark.parametrize(
    ("thumbnail", "preview"),
    [
        (
            "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ae/Logo.svg/960px-Logo.svg.png",
            True,
        ),
        ("https://upload.wikimedia.org/wikipedia/commons/a/ae/Logo.svg", False),
        (
            "https://thumb.wikimedia.org.example.org/wikipedia/commons/thumb/a/ae/Logo.svg/960px-Logo.svg.png",
            False,
        ),
    ],
)
def test_commons_vector_logo_uses_only_a_raster_thumbnail(
    chat_page, tmp_path, monkeypatch, thumbnail, preview
):
    from urllib.parse import parse_qs, urlsplit

    page = chat_page
    page.set_viewport_size({"width": 390, "height": 844})
    file = "Xiaomi_logo_(2021-).svg"
    source = "https://commons.wikimedia.org/wiki/File:" + file
    requests = []

    def serve(route):
        url = route.request.url
        requests.append(url)
        if url.startswith("https://commons.wikimedia.org/w/api.php?"):
            assert parse_qs(urlsplit(url).query)["titles"] == ["File:" + file]
            data = {"pageimage": file, "thumbnail": {"source": thumbnail + "?utm_source=strip"}}
            route.fulfill(
                headers={"Access-Control-Allow-Origin": "*"}, json={"query": {"pages": [data]}}
            )
        else:
            assert preview and url == thumbnail
            photo_response(route)

    page.route(re.compile("^https://"), serve)
    open_session(
        page,
        tmp_path,
        monkeypatch,
        ("user", "小米的标志长什么样？"),
        ("assistant", f"橙色圆角方块。\n\n[小米标志]({source})"),
    )
    grid = page.locator(".photo-grid")
    expect(grid.get_by_role("link")).to_have_attribute("href", source)
    if preview:
        expect(grid.locator("img")).to_have_css("object-fit", "contain")
        grid.get_by_role("button").click()
        viewer = page.get_by_role("dialog", name="Image gallery")
        expect(viewer.get_by_role("img")).to_be_visible()
        expect(viewer.get_by_role("link")).to_have_attribute("href", source)
    else:
        expect(grid.locator("button, img")).to_have_count(0)
    assert len(requests) == (2 if preview else 1)


def test_commons_citations_stay_in_context_and_missing_or_unsafe_previews_fall_back(
    chat_page, tmp_path, monkeypatch
):
    page = chat_page
    base = "https://commons.wikimedia.org/wiki/Category:"
    requests = []

    def serve(route):
        url = route.request.url
        requests.append(url)
        assert url.startswith("https://commons.wikimedia.org/w/api.php?")
        result = (
            {}
            if "Missing" in url
            else {"pageimage": "a.jpg", "thumbnail": {"source": "https://example.org/tracker.jpg"}}
        )
        route.fulfill(
            headers={"Access-Control-Allow-Origin": "*"}, json={"query": {"pages": [result]}}
        )

    page.route(re.compile("^https://"), serve)
    open_session(
        page,
        tmp_path,
        monkeypatch,
        (
            "assistant",
            f"From [Commons]({base}Citation).\n\n[More]({base}Other) details.\n\n"
            f"[Missing]({base}Missing)\n\n[Unsafe]({base}Unsafe)\n\n"
            f"`[Code]({base}Code)`\n\n[Combined]({base}A%7CB)\n\n"
            "[Article](https://journals.plos.org/plosbiology/article?id=10.1371/journal.pbio.0030386#s5)",
        ),
    )
    expect(page.locator(".photo-grid a")).to_have_count(3)
    expect(page.locator("article .audio-clip, article img")).to_have_count(0)
    expect(page.get_by_text("From Commons.")).to_be_visible()
    expect(page.get_by_text("More details.")).to_be_visible()
    expect(page.get_by_role("link", name="Article")).to_be_visible()
    assert len(requests) == 2


def test_gallery_preserves_playback_and_overflow_collection_links(chat_page, tmp_path, monkeypatch):
    page = chat_page
    page.set_viewport_size({"width": 320, "height": 750})
    page.route(PHOTO_BASE + "**", photo_response)
    page.route(
        MP3_CLIP,
        lambda route: route.fulfill(
            headers={"Access-Control-Allow-Origin": "*"},
            content_type="audio/wav",
            body=sample_recording(),
        ),
    )
    category = "https://commons.wikimedia.org/wiki/Category:Cuculus_canorus"
    body = (
        f"![Cuckoo]({PHOTO_BASE}0.jpg) · [Bird call]({MP3_CLIP})\n\n"
        + "".join(f"![View {i}]({PHOTO_BASE}{i}.jpg)\n\n" for i in range(1, 4))
        + f"[Collection]({category})"
    )
    open_session(page, tmp_path, monkeypatch, ("assistant", body))
    grid = page.locator(".photo-grid")
    expect(grid.locator("img")).to_have_count(4)
    expect(grid.get_by_role("link", name="Collection")).to_have_attribute("href", category)
    expect(grid.locator("figcaption")).to_have_text("Bird call")
    assert grid.evaluate("g => g.querySelector('figure').clientWidth === g.clientWidth")
    play = grid.locator(".audio-clip button")
    play.click()
    expect(play).to_have_attribute("data-state", "pause")


def test_photo_gallery_reopens_a_saved_reply_and_preserves_sources(
    chat_page, tmp_path, monkeypatch
):
    page = chat_page
    page.set_viewport_size({"width": 390, "height": 750})
    page.context.add_cookies([{"name": "test", "value": "omit", "url": PHOTO_BASE}])
    page.route(PHOTO_BASE + "**", photo_response)
    open_session(
        page,
        tmp_path,
        monkeypatch,
        ("user", "请把照片放在聊天中"),
        (
            "assistant",
            f"纳瓦霍丘罗绵羊\n\n![实拍照一]({PHOTO_BASE}Sheep_%28123%29.jpg)\n\n"
            f"[![实拍照二]({PHOTO_BASE}two.png)](https://example.org/credit)\n\n"
            "[照片来源](https://example.org/sources)",
        ),
    )
    grid = page.locator(".photo-grid")
    expect(grid.locator("img")).to_have_count(2)
    left, right = [image.bounding_box() for image in grid.locator("img").all()]
    assert left["y"] == right["y"] and left["width"] == right["width"]
    assert left["x"] < right["x"] and right["x"] + right["width"] < 390
    expect(page.get_by_role("link", name="照片来源")).to_be_visible()
    grid.get_by_role("button", name="实拍照一").click()
    dialog = page.get_by_role("dialog", name="Image gallery")
    expect(dialog.get_by_alt_text("实拍照一")).to_be_visible()
    page.keyboard.press("ArrowRight")
    expect(dialog.locator("small")).to_have_text("2 / 2")
    expect(dialog.get_by_role("link")).to_have_attribute("href", "https://example.org/credit")
    page.keyboard.press("ArrowLeft")
    expect(dialog.locator("small")).to_have_text("1 / 2")
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(grid.get_by_role("button", name="实拍照一")).to_be_focused()


def test_captioned_photos_keep_credits_and_fallbacks(chat_page, tmp_path, monkeypatch):
    page = chat_page
    page.set_viewport_size({"width": 320, "height": 720})
    requests = []

    def serve(route):
        requests.append(route.request.url)
        if route.request.url.endswith("1.jpg"):
            route.abort()
        else:
            photo_response(route)

    page.route(re.compile("^https://"), serve)
    credit = "[来源](https://example.org/credit)"
    body = (
        f"![Ram]({PHOTO_BASE}0.jpg) **四角羊** · {credit}\n\n"
        f"![Ewe]({PHOTO_BASE}1.jpg) {credit}\n\n"
        f"- ![Sheep 2]({PHOTO_BASE}2.jpg) in profile · {credit}\n\n"
        f"- **![Sheep 3]({PHOTO_BASE}3.jpg)** — **Side view** (2026)\n\n"
        f"- **![Sheep 4]({PHOTO_BASE}4.jpg)** *View 4*"
    )
    open_session(page, tmp_path, monkeypatch, ("assistant", body))
    grid = page.locator(".photo-grid")
    expect(grid.locator("img")).to_have_count(3)
    expect(grid.locator("figure").first.locator("strong")).to_have_text("四角羊")
    expect(grid.locator("figcaption").nth(2)).to_have_text("Sheep 2 in profile · 来源")
    expect(grid.locator("figcaption").nth(3)).to_have_text("— Side view (2026)")
    expect(grid.get_by_role("link", name="来源")).to_have_count(3)
    expect(grid.get_by_role("link", name="Ewe")).to_have_attribute("href", PHOTO_BASE + "1.jpg")
    expect(grid.get_by_text("View 4")).to_be_visible()
    assert sorted(requests) == [PHOTO_BASE + f"{i}.jpg" for i in range(4)]
    first = grid.get_by_role("button", name="Ram")
    first.press("Enter")
    expect(page.locator("#imageViewer .photo-navigation span")).to_contain_text("四角羊")
    page.keyboard.press("Escape")
    expect(first).to_be_focused()
    page.route("**/speech", lambda route: route.abort())
    with page.expect_request("**/speech") as speech:
        page.get_by_role("button", name="Read aloud", exact=True).click()
    spoken = speech.value.post_data_json["text"]
    assert spoken.count("四角羊") == spoken.count("View 4") == 1


def test_photos_in_a_comparison_sentence_stay_links(chat_page, tmp_path, monkeypatch):
    open_session(
        chat_page,
        tmp_path,
        monkeypatch,
        (
            "assistant",
            f"![A]({PHOTO_BASE}a.jpg) saves $60 over ![B]({PHOTO_BASE}b.jpg) each year.\n\n"
            f"![Plan A]({PHOTO_BASE}a.jpg) saves **$60** over Plan B each year.\n\n"
            f"![Plan B]({PHOTO_BASE}b.jpg) **costs** $60 more.\n\n"
            f"- ![计划甲]({PHOTO_BASE}a.jpg)每年节省60美元。",
        ),
    )
    reply = chat_page.locator("article .markdown")
    expect(reply.locator("p, li")).to_have_text(
        [
            "A saves $60 over B each year.",
            "Plan A saves $60 over Plan B each year.",
            "Plan B costs $60 more.",
            "计划甲每年节省60美元。",
        ]
    )
    expect(reply.get_by_role("link")).to_have_count(5)


def test_wide_comparison_pans_locally_and_reads_cells(chat_page, tmp_path, monkeypatch):
    page = chat_page
    page.set_viewport_size({"width": 320, "height": 700})
    open_session(
        page,
        tmp_path,
        monkeypatch,
        (
            "assistant",
            "**B is cheapest at $336.**\n\n"
            "| Membership | Enrollment | Monthly | Transport | Equipment | Annual total |\n"
            "|---|---|---|---|---|---|\n| Standard | $60 | $25 | $0 | $0 | $360 |\n"
            "| B | $0 | $28 | $0 | $0 | $336 |\n"
            + "| Other | $50 | $40 | $0 | $0 | $530 |\n" * 20
            + "\nIncludes signup fees.",
        ),
    )
    result = page.get_by_text("B is cheapest at $336.", exact=True)
    expect(result).to_be_in_viewport()
    frame = page.get_by_role("table").locator("..")
    assert frame.evaluate("el => { el.scrollLeft = 500; return el.scrollLeft > 0 }")
    label = page.get_by_role("cell", name="Standard")
    expect(label).to_be_in_viewport()
    assert label.evaluate("el => el.offsetHeight < 3 * parseFloat(getComputedStyle(el).lineHeight)")
    expect(page.get_by_role("cell", name="$360")).to_be_in_viewport()
    expect(result).to_be_in_viewport()
    page.keyboard.press("Control+f")
    find = page.get_by_role("searchbox", name="Find in this chat")
    find.fill("$60")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("1 of 1")
    assert page.evaluate("""() => {
      const [match] = CSS.highlights.get('chat-current-match');
      const label = document.querySelector("td").getBoundingClientRect();
      return match.getBoundingClientRect().left >= label.right - 1;
    }""")
    find.press("Escape")
    page.locator("#jumpToLatest").click()
    expect(page.get_by_text("Includes signup fees.", exact=True)).to_be_in_viewport()
    page.route("**/speech", lambda route: route.abort())
    with page.expect_request("**/speech") as speech:
        page.get_by_role("button", name="Read aloud", exact=True).click()
    assert "Standard, $60, $25, $0, $0, $360" in speech.value.post_data_json["text"]


def test_rich_table_preserves_row_labels_and_spoken_lines(chat_page, tmp_path, monkeypatch):
    page = chat_page
    page.set_viewport_size({"width": 320, "height": 700})
    open_session(
        page,
        tmp_path,
        monkeypatch,
        (
            "assistant",
            "```rich-html\n<table><tr><th>Membership</th><th>Commitment</th>"
            "<th>Renewal options</th></tr><tr><td>Professional</td>"
            "<td><p>12</p><p>24 months</p></td><td>MonthlySubscription</td></tr></table>\n```",
        ),
    )
    frame = page.get_by_role("table").locator("..")
    assert frame.evaluate("el => { el.scrollLeft = 500; return el.scrollLeft > 0 }")
    expect(page.get_by_role("cell", name="Professional")).to_be_in_viewport(ratio=0.98)
    page.route("**/speech", lambda route: route.abort())
    with page.expect_request("**/speech") as speech:
        page.get_by_role("button", name="Read aloud", exact=True).click()
    assert "12 24 months" in " ".join(speech.value.post_data_json["text"].split())


def test_photo_grid_limits_visible_tiles_and_swipes_through_all(chat_page, tmp_path, monkeypatch):
    page = chat_page
    requests = []

    def respond(route):
        requests.append(route.request.url)
        photo_response(route)

    page.route("https://images.pexels.com/**", respond)
    page.route("https://images.unsplash.com/**", respond)
    page.route(PHOTO_BASE + "**", respond)
    page.set_viewport_size({"width": 390, "height": 650})
    body = "\n".join(f"- ![Sheep {i}]({PHOTO_BASE}{i}.webp)" for i in range(4))
    body += "\n- ![More](https://images.unsplash.com/photo-123-abc?tracking=omit)"
    body += "\n\nAnother place\n\n![Solo](https://images.pexels.com/photos/42/pexels-photo-42.jpeg)"
    open_session(page, tmp_path, monkeypatch, ("assistant", body))
    grids = page.locator(".photo-grid")
    expect(grids).to_have_count(2)
    expect(grids.first.locator("img")).to_have_count(4)
    expect(grids.first).to_be_in_viewport(ratio=0.99)
    assert not any("unsplash" in url for url in requests)
    grids.first.locator("button[data-more='+1']").click()
    viewer = page.locator("#imageViewer")
    viewer.evaluate("""el => {
        for (const [type, x] of [["touchstart", 240], ["touchend", 32]]) {
          const touch = new Touch({identifier: 1, target: el, clientX: x, clientY: 300});
          el.dispatchEvent(new TouchEvent(type, {touches: [touch], changedTouches: [touch]}));
        }
    }""")
    expect(viewer.get_by_alt_text("More")).to_be_visible()
    assert "https://images.unsplash.com/photo-123-abc?w=1200&fm=jpg" in requests
    viewer.get_by_role("button", name="Next image").click()
    expect(viewer.get_by_alt_text("Sheep 0")).to_be_visible()
    viewer.get_by_role("button", name="Close image viewer").click()
    grids.last.locator("img").click()
    expect(viewer.get_by_alt_text("Solo")).to_be_visible()
    expect(viewer.locator(".photo-navigation button").first).to_be_hidden()
    viewer.click(position={"x": 10, "y": 12})


def test_photo_only_reply_reads_all_descriptions_before_download(chat_page, tmp_path, monkeypatch):
    page = chat_page
    pending = []
    page.route(PHOTO_BASE + "**", lambda route: pending.append(route))
    labels = ["Black ram", "White ewe", "Two lambs", "A herd", "Four horns"]
    body = "\n\n".join(
        f"![{label}]({PHOTO_BASE}{i}.jpg?utm_source=commons.wikimedia.org)"
        for i, label in enumerate(labels)
    )
    open_session(page, tmp_path, monkeypatch, ("assistant", body))
    expect(page.locator(".photo-grid button")).to_have_count(4)
    expect(page.locator(".photo-grid img")).to_have_count(0)
    page.route("**/speech", lambda route: route.abort())
    with page.expect_request("**/speech") as speech:
        page.get_by_role("button", name="Read aloud", exact=True).click()
    assert speech.value.post_data_json["text"].split() == " ".join(labels).split()
    for route in pending:
        assert "?" not in route.request.url
        route.abort()


def test_photo_preview_keeps_untrusted_and_failed_images_as_links(chat_page, tmp_path, monkeypatch):
    page = chat_page
    requests = []

    def serve(route):
        url = route.request.url
        requests.append(url)
        headers = {"Access-Control-Allow-Origin": "*"}
        if url.endswith("redirect.jpg"):
            headers["Location"] = "https://example.org/redirected"
            route.fulfill(status=302, headers=headers)
        elif url.endswith("broken.png"):
            route.fulfill(content_type="image/png", body=b"not a PNG", headers=headers)
        else:
            route.fulfill(content_type="text/html", body="Login", headers=headers)

    page.route(re.compile("^https://"), serve)
    reply = (
        f"![First]({PHOTO_BASE}redirect.jpg)  \n![Second]({PHOTO_BASE}broken.png)\n\n"
        f"![Third]({PHOTO_BASE}login.png)\n\n"
        "![Third party](https://example.org/tracker.png)\n\n"
        "![Private](https://127.0.0.1/private.jpg)\n\n"
        "![Lookalike](https://upload.wikimedia.org.example.org/wikipedia/commons/6/68/other.jpg)\n\n"
        f"Keep ![<img src=x>]({PHOTO_BASE}inline.png) in prose.\n\n"
        f"`![example]({PHOTO_BASE}code.png)`\n\n"
        f"[Normal]({PHOTO_BASE}plain.png)"
    )
    open_session(page, tmp_path, monkeypatch, ("assistant", reply))
    expect(page.locator(".photo-grid a")).to_have_count(3)
    expect(page.locator("article img")).to_have_count(0)
    expect(page.get_by_role("link", name="<img src=x>")).to_be_visible()
    expect(page.get_by_role("link", name="Third party")).to_be_visible()
    assert sorted(requests) == [PHOTO_BASE + f for f in ["broken.png", "login.png", "redirect.jpg"]]


def riff_webp(chunk: bytes, body: bytes) -> bytes:
    return b"RIFF" + bytes(4) + b"WEBP" + chunk + body


def test_unreadable_large_images_explain_the_supported_formats(chat_page: Page):
    page = chat_page
    status = page.locator("#attachmentStatus")
    unsupported = "Choose a PNG, JPEG or WebP image."
    # Each file claims an image type but its header carries no usable dimensions.
    for name, data in [
        ("bad-lossless.webp", riff_webp(b"VP8L", bytes(4) + b"\x00" + bytes(16))),
        ("unknown-chunk.webp", riff_webp(b"ALPH", bytes(24))),
        ("scan-first.jpg", b"\xff\xd8\xff\xda" + bytes(16)),
        ("short-segment.jpg", b"\xff\xd8\xff\xe0\x00\x01" + bytes(16)),
        ("overlong-segment.jpg", b"\xff\xd8\xff\xe0\xff\xf0" + bytes(16)),
    ]:
        stage_file(page, name, "image/jpeg", data, padding=1_000_000)
        expect(status).to_have_text(unsupported)
    png = b"\x89PNG\r\n\x1a\n" + bytes(4) + b"IHDR"
    for width, height in [(0, 10), (8000, 8000)]:
        size = width.to_bytes(4, "big") + height.to_bytes(4, "big")
        stage_file(page, "huge.png", "image/png", png + size + bytes(8), padding=1_000_000)
        expect(status).to_have_text("Choose an image up to 32 megapixels.")


def test_image_that_cannot_be_reencoded_reports_a_retryable_error(chat_page: Page):
    page = chat_page
    page.evaluate("""async () => {
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 4;
        const png = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
        // Model a browser that cannot encode WebP output for the resized image.
        HTMLCanvasElement.prototype.toBlob = function (callback) { callback(null); };
        const transfer = new DataTransfer();
        const photo = new File([png, new Uint8Array(1000000)], "photo.png", {type: "image/png"});
        transfer.items.add(photo);
        const input = document.querySelector("#attach");
        input.files = transfer.files;
        input.dispatchEvent(new Event("change"));
    }""")
    expect(page.locator("#attachmentStatus")).to_have_text(
        "Could not prepare this image. Try another file."
    )


def test_only_the_latest_of_several_queued_large_images_is_attached(chat_page: Page):
    page = chat_page
    page.evaluate("""async () => {
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 4;
        const png = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
        const gate = new Promise(resolve => { window.releaseFirst = resolve; });
        const input = document.querySelector("#attach");
        for (const name of ["first.png", "second.png", "third.png"]) {
          const file = new File([png, new Uint8Array(1000000)], name, {type: "image/png"});
          if (name === "first.png") {
            file.arrayBuffer = async () => {
              await gate;
              return Blob.prototype.arrayBuffer.call(file);
            };
          }
          const transfer = new DataTransfer();
          transfer.items.add(file);
          input.files = transfer.files;
          input.dispatchEvent(new Event("change"));
        }
        window.releaseFirst();
    }""")
    status = page.locator("#attachmentStatus")
    expect(status).to_have_text("third.png")
    expect(page.locator("#attachmentPreview")).to_be_visible()


def test_unnamed_pasted_files_use_generic_labels_and_text_paste_is_ignored(chat_page: Page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    status = page.locator("#attachmentStatus")
    page.evaluate("""() => {
        window.paste = (clipboardData) => {
          const event = new Event("paste", {bubbles: true, cancelable: true});
          if (clipboardData) Object.defineProperty(event, "clipboardData", {value: clipboardData});
          document.querySelector("#chat textarea").dispatchEvent(event);
        };
        window.pasteFile = (bytes, type) => window.paste({
          files: [new File([Uint8Array.from(bytes)], "", {type})], items: [],
        });
    }""")
    # Plain text and paste events without clipboard data leave the composer alone.
    page.evaluate("window.paste(null)")
    page.evaluate("window.paste({files: [], items: [{kind: 'string'}]})")
    expect(page.locator("#attachment")).to_be_hidden()
    page.evaluate("window.pasteFile([104, 105], 'text/plain')")
    expect(status).to_have_text("Attached file")
    expect(page.locator("#attachmentInfo")).to_have_text("Text file · 2 B")
    page.evaluate("""async () => {
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 4;
        const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
        window.pasteFile(new Uint8Array(await blob.arrayBuffer()), "image/png");
    }""")
    expect(status).to_have_text("Pasted image")
    # Sending an image without text asks the agent to review it.
    draft.press("Enter")
    turn = page.get_by_role("region", name="Your message")
    expect(turn).to_contain_text("Review the attached image.")
    expect(turn.get_by_role("img", name="Attached image")).to_be_visible()


def test_drag_feedback_ignores_text_and_drops_outside_the_chat(chat_page: Page):
    page = chat_page
    chat = page.locator("#chat")
    drag = """([name, kind, target, related]) => {
        const transfer = new DataTransfer();
        if (kind === "file") transfer.items.add(new File(["Hello"], "hello.txt"));
        else transfer.setData("text/plain", "Hello");
        const options = {bubbles: true, dataTransfer: transfer};
        if (related) options.relatedTarget = document.querySelector(related);
        document.querySelector(target).dispatchEvent(new DragEvent(name, options));
    }"""

    def dispatch(name, kind, target, related=None):
        page.evaluate(drag, [name, kind, target, related])

    dispatch("dragover", "text", "#chat textarea")
    expect(chat).not_to_have_class("file-drag")
    dispatch("dragover", "file", "#chat textarea")
    expect(chat).to_have_class("file-drag")
    # Moving between elements inside the chat keeps the drop highlight.
    dispatch("dragleave", "file", "#chat textarea", "#chat form")
    expect(chat).to_have_class("file-drag")
    dispatch("dragover", "file", "#sidebar")
    expect(chat).not_to_have_class("file-drag")
    dispatch("drop", "text", "#chat textarea")
    dispatch("drop", "file", "#sidebar")
    expect(page.locator("#attachment")).to_be_hidden()


def test_sending_while_an_invalid_image_is_prepared_reports_the_failure(chat_page: Page):
    page = chat_page
    page.evaluate("""() => {
        const gate = new Promise(resolve => { window.releaseImage = resolve; });
        const file = new File([new Uint8Array(1000001)], "broken.png", {type: "image/png"});
        file.arrayBuffer = async () => { await gate; return new ArrayBuffer(1000001); };
        const transfer = new DataTransfer();
        transfer.items.add(file);
        const input = document.querySelector("#attach");
        input.files = transfer.files;
        input.dispatchEvent(new Event("change"));
    }""")
    expect(page.locator("#attachmentStatus")).to_have_text("Preparing image…")
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Describe it")
    draft.press("Enter")
    page.evaluate("window.releaseImage()")
    dialog = page.get_by_role("dialog", name="Message")
    expect(dialog).to_contain_text("Choose a PNG, JPEG or WebP image.")
    dialog.get_by_role("button", name="Close").click()
    expect(draft).to_have_value("Describe it")


def test_text_attachment_with_null_bytes_is_rejected(chat_page: Page):
    page = chat_page
    stage_file(page, "binary.log", "text/plain", b"abc\x00def")
    page.get_by_role("textbox", name="Message").fill("Read")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.get_by_role("dialog", name="Message")).to_contain_text("Choose a UTF-8 text file.")


def test_forecast_falls_back_to_plain_text_without_the_card_layout(
    chat_page: Page, tmp_path, monkeypatch
):
    from reflexio_agent.interfaces.weather import daily_card

    daily = {
        "time": ["2026-12-09", "2026-12-10"],
        "weather_code": [0, 61],
        "temperature_2m_min": [5, 7],
        "temperature_2m_max": [12, 14],
        "precipitation_probability_max": [10, None],
    }
    event = {"tool": "forecast", "result": daily_card(daily, "Lisbon", "°C", 2)}
    chat_page.route("**/assets/weather/adaptivecards.min.js", lambda route: route.abort())
    open_session(chat_page, tmp_path, monkeypatch, ("tool_result", event))
    card = chat_page.get_by_label("Weather forecast")
    expect(card).to_contain_text("Lisbon")
    expect(card).to_contain_text("5 / 12°C · 10%")
    expect(card).to_contain_text("7 / 14°C · —")
    expect(card).to_contain_text("Open-Meteo")
    expect(card.locator(".forecast-card")).to_have_count(0)


def test_search_palette_shows_how_long_ago_each_chat_was_active(chat_page: Page):
    page = chat_page
    now = page.evaluate("Date.now()")
    ages = {"Just now": 10_000, "Minutes": 5 * 60_000, "Hours": 3 * 3_600_000}
    ages["Days"] = 3 * 86_400_000
    chats = [
        {"id": f"chat-{i}", "title": title, "pinned": False, "updated_ms": now - age}
        for i, (title, age) in enumerate(ages.items())
    ]
    page.route("**/search?*", lambda route: route.fulfill(json=chats))
    page.get_by_role("button", name="Search", exact=True).click()
    rows = page.get_by_role("dialog", name="Search").locator(".palette-row .palette-age")
    expect(rows).to_have_text(["<1m", "5m", "3h", "3d"])
    expect(rows.nth(2)).to_have_attribute("title", "Last active 3h ago")


def test_copy_reply_without_async_clipboard_uses_the_selection_fallback(
    chat_page: Page, tmp_path, monkeypatch
):
    page = chat_page
    page.add_init_script("""
        Object.defineProperty(navigator, "clipboard", {value: undefined});
        document.addEventListener("copy", event => { window.copied = event.target.value; });
    """)
    open_session(page, tmp_path, monkeypatch, ("user", "Share it"), ("assistant", "Copy **this**"))
    row = page.get_by_role("group", name="Reply actions")
    copy = row.get_by_role("button", name="Copy reply")
    copy.click()
    expect(row.get_by_text("Copied", exact=True)).to_be_visible()
    assert page.evaluate("window.copied") == "Copy **this**"
    expect(copy).to_be_focused()
    page.evaluate("document.execCommand = () => false")
    copy.click()
    expect(row.get_by_text("Copy failed", exact=True)).to_be_visible()


def test_neural_read_aloud_groups_sentences_into_passages(chat_page: Page, tmp_path, monkeypatch):
    page = chat_page
    sentence = "This sentence keeps going" + " and going" * 16 + "."
    reply = "First part. " + " ".join([sentence] * 3)
    open_session(page, tmp_path, monkeypatch, ("user", "Read"), ("assistant", reply))
    page.evaluate("""() => {
        window.Audio = class {
          constructor() { window.clip = this; }
          async play() {} pause() {} load() {} removeAttribute() {}
        };
    }""")
    passages = []

    def speak(route):
        passages.append(route.request.post_data_json["text"])
        route.fulfill(content_type="audio/wav", body=b"clip")

    page.route("**/speech", speak)
    page.get_by_role("button", name="Read aloud", exact=True).click()
    page.wait_for_function("window.clip.src?.startsWith('blob:')")
    page.evaluate("window.clip.onended()")
    page.wait_for_function("() => window.clip.onended && window.clip.src")
    expect(page.get_by_role("button", name="Pause reading")).to_be_visible()
    page.evaluate("window.clip.onended()")
    expect(page.get_by_role("button", name="Read aloud", exact=True)).to_be_visible()
    assert len(passages) == 2
    assert passages[0].startswith("First part. This sentence")
    assert passages[1] == sentence
    assert all(len(text) <= 500 for text in passages)
    assert " ".join(passages).split() == reply.split()
    assert page.evaluate("""() => createVoiceService().passages(
        "# Title " + "**New** `file` for [Qwen](https://example.org), open this file now.", 26)
    """) == ["Title New file for Qwen,", "open this file now."]
    assert page.evaluate("""() => createVoiceService().passages(
        "你好世界🍎你好世界", 5)
    """) == ["你好世界", "🍎你好世", "界"]


def test_system_read_aloud_chooses_the_best_local_voice_and_ignores_stale_utterances(
    chat_page: Page, tmp_path, monkeypatch
):
    page = chat_page
    page.add_init_script("""localStorage.speechEngine = "system";
    window.spoken = [];
    Object.defineProperty(window, "speechSynthesis", {value: {
        getVoices() {
          const locale = navigator.language, base = locale.split("-")[0];
          const voices = {
            foreign: {name: "Premium Foreign", lang: "fr-FR", localService: true},
            remote: {name: "Natural Remote", lang: locale, localService: false},
            regional: {name: "Enhanced Regional", lang: base, localService: true},
            exact: {name: "Enhanced Exact", lang: locale, localService: true},
            premium: {name: "Premium Regional", lang: base + "_XX", localService: true},
          };
          return (window.voiceNames || Object.keys(voices)).map(name => voices[name]);
        },
        speak(u) { window.spoken.push(u); }, pause() {}, resume() {}, cancel() {}
    }});
    Object.defineProperty(window, "SpeechSynthesisUtterance", {value: class {
        constructor(text) { this.text = text; }
    }});""")
    open_session(
        page,
        tmp_path,
        monkeypatch,
        ("user", "Read"),
        ("assistant", "First reply"),
        ("assistant", "Second reply"),
    )
    replies = page.get_by_role("group", name="Reply actions")
    first = replies.first.get_by_role("button", name="Read aloud", exact=True)
    second = replies.last.get_by_role("button", name="Read aloud", exact=True)
    voice = "window.spoken.at(-1).voice?.name"
    page.evaluate("window.voiceNames = ['foreign', 'remote', 'regional', 'exact']")
    first.click()
    assert page.evaluate(voice) == "Enhanced Exact"
    page.evaluate("window.voiceNames = undefined")
    second.click()
    assert page.evaluate(voice) == "Premium Regional"
    # The cancelled first utterance may still report its end or an error.
    page.evaluate("window.spoken[0].onend(); window.spoken[0].onerror()")
    expect(replies.last.get_by_role("button", name="Pause reading")).to_be_visible()
    expect(replies.first.get_by_text("Read aloud unavailable")).to_have_count(0)
    page.evaluate("window.spoken[1].onend()")
    page.evaluate("window.voiceNames = ['foreign', 'remote']")
    first.click()
    assert page.evaluate(voice) is None
    # Escape hides a reply action's tooltip without leaving the button.
    copy = replies.first.get_by_role("button", name="Copy reply")
    copy.focus()
    tip = copy.locator(".reply-tip")
    expect(tip).to_be_visible()
    copy.press("Shift")
    expect(tip).to_be_visible()
    copy.press("Escape")
    expect(tip).to_be_hidden()
    expect(copy).to_be_focused()


def test_neural_read_aloud_handles_early_resume_switches_and_playback_errors(
    chat_page: Page, tmp_path, monkeypatch
):
    page = chat_page
    # Browsers without Intl.Segmenter read the reply in length-limited chunks.
    page.add_init_script("delete Intl.Segmenter")
    open_session(
        page,
        tmp_path,
        monkeypatch,
        ("user", "Read"),
        ("assistant", "First reply"),
        ("assistant", "Second reply"),
    )
    page.evaluate("""() => {
        window.Audio = class {
          constructor() { window.clip = this; this.plays = 0; }
          async play() { this.plays++; } pause() {} load() {} removeAttribute() {}
        };
    }""")
    pending = []
    page.route("**/speech", lambda route: pending.append(route))
    replies = page.get_by_role("group", name="Reply actions")
    first = replies.first
    first.get_by_role("button", name="Read aloud", exact=True).click()
    expect(first.get_by_text("Preparing local voice…")).to_be_visible()
    first.get_by_role("button", name="Pause reading").click()
    # Resuming before the clip arrives simply lets it play when ready.
    first.get_by_role("button", name="Resume reading").click()
    assert pending[0].request.post_data_json["text"] == "First reply"
    pending[0].fulfill(content_type="audio/wav", body=b"clip")
    page.wait_for_function("window.clip.plays === 1")
    page.evaluate("window.clip.onerror(new Event('error'))")
    expect(first.get_by_text("Audio playback failed")).to_be_visible()
    expect(first.get_by_role("button", name="Read aloud", exact=True)).to_be_visible()

    # Switching replies abandons the clip that was still being prepared.
    first.get_by_role("button", name="Read aloud", exact=True).click()
    page.wait_for_function("document.querySelector('[data-state=pause]')")
    replies.last.get_by_role("button", name="Read aloud", exact=True).click()
    expect(replies.last.get_by_text("Preparing local voice…")).to_be_visible()
    assert len(pending) == 3
    pending[2].fulfill(content_type="audio/wav", body=b"clip")
    page.wait_for_function("window.clip.plays === 1")
    expect(replies.last.get_by_role("button", name="Pause reading")).to_be_visible()
    expect(first.get_by_role("button", name="Read aloud", exact=True)).to_be_visible()
    expect(first.get_by_text("Audio playback failed")).to_have_count(0)


def forecast_event(days, location="Reykjavik", unit="°C"):
    result = {
        "type": "weather.forecast.v1",
        "location": location,
        "source": "https://api.open-meteo.com/v1/forecast",
        "source_name": "Open-Meteo",
        "unit": unit,
        "days": days,
    }
    return {"tool": "forecast", "result": result}


def test_forecast_cards_handle_flat_temperatures_and_unknown_icons(
    chat_page: Page, tmp_path, monkeypatch
):
    flat = {"date": "2026-12-09", "condition": "Calm", "icon": "aurora", "low": 2, "high": 2}
    rainy = {"date": "2026-12-10", "condition": "Rain", "icon": "rain", "low": 1, "high": 4}
    open_session(
        chat_page,
        tmp_path,
        monkeypatch,
        ("tool_result", forecast_event([{**flat, "precipitation": 0}])),
        ("tool_result", forecast_event([{**rainy, "precipitation": 80}], "Oslo")),
    )
    cards = chat_page.get_by_label("Weather forecast")
    expect(cards).to_have_count(2)
    first, second = cards.first, cards.last
    expect(first).to_contain_text("1-day weather forecast")
    track = first.locator(".forecast-track span")
    assert track.evaluate("bar => [bar.style.left, bar.style.right]") == ["50%", "50%"]
    assert first.locator(".forecast-hero img").get_attribute("src") == (
        "/assets/weather/not-available.svg"
    )
    expect(second).to_contain_text("Oslo")
    expect(second.locator(".forecast-rain")).to_have_text("80%")

    expect(cards.locator(".forecast-widget")).to_have_count(0)
    data = forecast_event([{**rainy, "precipitation": 80}], "Oslo")["result"]
    snapshot = chat_page.evaluate(
        """async data => {
        document.documentElement.dataset.snapshotWidget = "true";
        const panel = await renderForecast(data);
        return panel.querySelector(".forecast-widget").dataset.widgetSnapshot;
    }""",
        data,
    )
    assert "Oslo" in snapshot and "Rain" in snapshot and "80%" in snapshot


def test_draft_grows_with_its_text_where_field_sizing_is_unsupported(chat_page: Page):
    page = chat_page
    page.add_init_script("""(() => {
        const supports = CSS.supports.bind(CSS);
        CSS.supports = (...args) => args[0] === "field-sizing" ? false : supports(...args);
    })()""")
    page.reload()
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("one")
    single = draft.evaluate("field => field.offsetHeight")
    draft.fill("one\ntwo\nthree\nfour")
    page.wait_for_function(
        "single => document.querySelector('#chat textarea').offsetHeight > single",
        arg=single,
    )
    # Leaving the chat hides the draft; returning keeps the text and its height.
    page.get_by_role("button", name="Open settings").click()
    page.get_by_role("button", name="Back to chat").click()
    expect(draft).to_have_value("one\ntwo\nthree\nfour")
    draft.fill("")
    page.wait_for_function("document.querySelector('#chat textarea').style.height === 'auto'")
    page.locator("#chat .compose-actions").dispatch_event("click")
    expect(draft).to_be_focused()


def test_dictation_recovers_from_cancelled_permission_and_recorder_errors(chat_page: Page):
    page = chat_page
    mic = page.get_by_role("button", name="Start recording")
    status = page.locator("#composerStatus")
    page.evaluate("""() => {
        const request = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
        window.permission = [];
        navigator.mediaDevices.getUserMedia = constraints => new Promise((resolve, reject) => {
          window.permission.push({allow: () => request(constraints).then(stream => {
            window.grantedStream = stream;
            resolve(stream);
          }), deny: reject});
        });
        const Recorder = window.MediaRecorder;
        window.MediaRecorder = class extends Recorder {
          constructor(...args) { super(...args); window.recorder = this; }
        };
    }""")
    # Cancelling while the browser asks for permission releases a late grant.
    mic.click()
    expect(status).to_have_text("Starting microphone…")
    expect(page.locator("#voiceHint")).to_have_text("Starting microphone…")
    expect(page.locator("#voiceHint")).to_be_visible()
    expect(page.get_by_role("button", name="Stop and transcribe")).to_be_disabled()
    page.get_by_role("button", name="Cancel dictation").click()
    page.evaluate("window.permission[0].allow()")
    page.wait_for_function(
        "window.grantedStream?.getTracks().every(track => track.readyState === 'ended')"
    )
    expect(mic).to_be_enabled()
    expect(status).to_be_empty()

    mic.click()
    page.evaluate("window.permission[1].allow()")
    expect(status).to_contain_text("Recording from")
    page.evaluate("window.recorder.dispatchEvent(new Event('error'))")
    expect(status).to_have_text("Microphone recording failed.")
    expect(page.get_by_role("group", name="Voice recording")).to_be_hidden()
    # A late error from a recorder that was already discarded changes nothing.
    page.evaluate("window.recorder.dispatchEvent(new Event('error'))")
    expect(status).to_have_text("Microphone recording failed.")

    mic.click()
    page.evaluate(
        "window.permission[2].deny(new DOMException('Requested device not found', 'NotFoundError'))"
    )
    expect(status).to_have_text("Requested device not found")
    expect(mic).to_be_enabled()


def test_dictation_reports_silence_and_unexplained_transcription_failures(chat_page: Page):
    page = chat_page
    responses = iter([(200, {"text": ""}), (500, {})])

    def transcribe(route):
        # Slow captures may include interim previews before the two final requests.
        if route.request.headers.get("x-reflexio-voice") == "preview":
            return route.fulfill(json={"text": ""})
        code, data = next(responses)
        route.fulfill(status=code, json=data)

    page.route("**/dictation", transcribe)
    # Emit encoded chunks during capture so each stop has decodable audio.
    page.evaluate("""() => {
        const AudioContext = window.AudioContext;
        window.meterAttempts = 0;
        window.AudioContext = class extends AudioContext {
            constructor() {
                if (++window.meterAttempts === 1) throw new Error("Meter unavailable");
                super();
            }
        };
        const start = MediaRecorder.prototype.start;
        MediaRecorder.prototype.start = function () {
          window.gotAudioChunk = false;
          this.addEventListener("dataavailable", event => {
            if (event.data.size) window.gotAudioChunk = true;
          });
          start.call(this, 100);
        };
    }""")
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Keep me")

    def dictate():
        page.locator("#openSearch").click()
        page.locator("#searchQuery").fill("Start recording")
        page.locator("#searchResults").get_by_text("Start recording", exact=True).click()

    finish = page.get_by_role("button", name="Stop and transcribe")
    status = page.locator("#composerStatus")
    for message in ("No speech detected.", "Could not transcribe recording."):
        dictate()
        expect(finish).to_be_enabled()
        if message == "No speech detected.":
            page.wait_for_function("window.meterAttempts === 1")
            expect(page.locator("#voiceHint")).to_have_text("Recording…")
            expect(page.locator("#voiceHint")).to_be_visible()
        page.wait_for_function("window.gotAudioChunk")
        finish.click()
        expect(status).to_have_text(message)
        expect(draft).to_have_value("Keep me")


def test_recording_stops_by_itself_after_two_minutes(chat_page: Page):
    page = chat_page
    page.clock.install()
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "long note"}))
    page.get_by_role("button", name="Start recording").click()
    expect(page.get_by_role("button", name="Stop and transcribe")).to_be_enabled()
    page.clock.run_for("02:01")
    expect(page.get_by_role("textbox", name="Message")).to_have_value("long note")


def test_profile_shows_only_the_latest_load_and_ignores_repeat_opens(chat_page: Page):
    page = chat_page
    held = []

    def hold(route):
        if route.request.method == "GET":
            held.append(route)
        else:
            route.fallback()

    page.route(re.compile(r"/profile(?:\?badge=1)?$"), hold)
    page.reload()
    page.wait_for_function("() => true")
    assert len(held) == 1
    page.get_by_role("button", name="Account menu").click()
    page.locator("#editProfile").click()
    page.locator("#connectionNav").click()
    page.locator("#profileNav").click()
    # Choosing the open profile tab again does not reload it.
    page.locator("#profileNav").click()
    page.wait_for_timeout(200)
    assert len(held) == 3
    name = page.get_by_label("Name", exact=True)
    expect(name).to_be_disabled()
    held[2].fulfill(json={"name": "Latest", "email": "", "about": "", "avatar": ""})
    expect(name).to_have_value("Latest")
    held[0].fulfill(json={"name": "Stale", "email": "", "about": "", "avatar": ""})
    held[1].fulfill(status=503)
    page.wait_for_timeout(200)
    expect(name).to_have_value("Latest")
    expect(page.locator("#profileStatus")).to_be_empty()
    expect(name).to_be_enabled()


def test_profile_tab_does_not_reload_while_a_save_is_pending(chat_page: Page):
    page = chat_page
    saves, loads = [], []

    def track(route):
        (saves if route.request.method == "POST" else loads).append(route)
        if route.request.method == "GET":
            route.fallback()

    page.get_by_role("button", name="Account menu").click()
    page.route("**/profile", track)
    page.locator("#editProfile").click()
    name = page.get_by_label("Name", exact=True)
    expect(name).to_be_enabled()
    # Cancelling the photo picker leaves the profile unchanged.
    page.locator("#avatarFile").dispatch_event("change")
    expect(name).to_be_enabled()
    name.fill("Pending")
    page.get_by_role("button", name="Save profile").click()
    page.wait_for_function("() => true")
    expect(name).to_be_disabled()
    page.locator("#connectionNav").click()
    page.locator("#profileNav").click()
    assert len(saves) == 1 and len(loads) == 1
    saves[0].fallback()
    expect(page.locator("#profileStatus")).to_have_text("Profile saved.")
    expect(name).to_have_value("Pending")
    assert len(loads) == 1


def test_changing_language_before_the_profile_loads_keeps_the_greeting(chat_page: Page):
    page = chat_page
    held = []
    page.route(
        "**/profile?badge=1",
        lambda route: held.append(route) if route.request.method == "GET" else route.fallback(),
    )
    page.reload()
    page.locator("#sidebarSettings").click()
    page.get_by_role("button", name="General", exact=True).click()
    page.get_by_role("combobox", name="Language", exact=True).select_option("es")
    expect(page.locator("html")).to_have_attribute("lang", "es")
    held[0].fulfill(json={"name": "Ada Lovelace", "email": "", "about": "", "avatar": ""})
    expect(page.locator(".sidebar-account .account-name")).to_have_text("Ada Lovelace")
    expect(page.locator("#greeting")).to_contain_text("Ada")


def test_search_palette_without_matches_ignores_navigation_keys(chat_page: Page):
    page = chat_page
    page.route("**/search?*", lambda route: route.fulfill(json=[]))
    page.get_by_role("button", name="Search", exact=True).click()
    dialog = page.get_by_role("dialog", name="Search")
    query = page.get_by_role("combobox", name="Search")
    query.fill("zzqxj nothing matches")
    expect(dialog.get_by_role("option")).to_have_count(0)
    for key in ("ArrowDown", "Enter", "Control+1"):
        query.press(key)
    expect(dialog).to_be_visible()
    # Opening search again keeps the same dialog and clears the query.
    page.keyboard.press("Control+k")
    expect(query).to_have_value("")
    dialog.locator("#searchTools").click()
    dialog.get_by_role("button", name="Commands", exact=True).click()
    expect(dialog.get_by_role("button", name="Commands", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(query).to_be_focused()
    query.press("Escape")
    expect(dialog).to_be_hidden()


def test_cards_share_the_page_surface_in_both_themes(chat_page: Page):
    page = chat_page
    page.locator("#sidebarSettings").click()
    card = page.locator(".settings-card:visible").first
    expect(card).to_be_visible()
    for theme in ("light", "dark"):
        page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
        canvas = page.locator("body").evaluate("el => getComputedStyle(el).backgroundColor")
        for item in (card, page.locator("#hostApproval"), page.locator("#previewOpen")):
            expect(item).to_have_css("background-color", canvas)
            expect(item).to_have_css("box-shadow", "none")
        menu = page.locator("#taskFilters")
        expect(menu).not_to_have_css("background-color", canvas)
        expect(menu).not_to_have_css("box-shadow", "none")


@pytest.mark.parametrize("newer", [False, True])
def test_stop_during_credential_wait(chat_page: Page, newer):
    page = chat_page
    sid, run = str(uuid4()), str(uuid4())
    page.route(
        "**/send", lambda route: route.fulfill(json=sid, headers={"X-Reflexio-Task-After": "0"})
    )
    rows = [{"kind": "started", "data": {}, "run": run, "id": "start"}]
    requests = []

    def transcript(route):
        headers = (
            {"X-Reflexio-Working": "0"}
            if len(rows) > 1
            else {"X-Reflexio-Working": "1", "X-Reflexio-Waiting": "credentials"}
        )
        route.fulfill(json=rows, headers=headers)

    def stop(route):
        requests.append(route.request.post_data_json)
        route.fulfill(status=503 if len(requests) == 1 else 200, json={})

    page.route("**/" + sid, transcript)
    page.route("**/stop", stop)
    page.evaluate("privateDesktop.presence({desktop: true})")
    draft = page.locator("#chat textarea")
    draft.fill("Check this call")
    stage_file(page, "call.png", "image/png", page.screenshot())
    expect(page.locator("#attachmentPreview")).to_be_visible()
    draft.press("Enter")
    expect(page.locator("#runActivity")).to_contain_text("Waiting for provider access")
    expect(page.locator("#controlRecovery")).to_be_visible()
    button = page.locator("#stop")
    button.click()
    popup = page.locator(".message-popup")
    expect(popup).to_contain_text("Couldn’t confirm Stop")
    popup.get_by_role("button", name="Close").click()
    expect(button).to_be_enabled()
    if newer:
        draft.fill("A different request")
    button.click()
    expect(button).to_be_disabled()
    expect(page.locator("#runActivity")).to_have_text("Stopping…")
    expect(page.locator("#controlRecovery")).to_be_hidden()
    rows.append(
        {"kind": "finished", "data": "InterruptedError: Run cancelled", "run": run, "id": "end"}
    )
    expect(button).to_be_hidden()
    assert requests == [{"id": sid, "run": run}] * 2
    expect(draft).to_have_value("A different request" if newer else "Check this call")
    expect(page.locator("#attachmentPreview")).to_be_visible(visible=not newer)


def test_replacing_gallery_revokes_its_open_viewer(chat_page, tmp_path, monkeypatch):
    from reflexio_agent.configuration.permissions import PermissionRules

    page = chat_page
    site = "https://cdn.shopify.com"
    photos = [f"{site}/s/files/1/123/files/view-{n}.jpg" for n in range(5)]
    rows = [
        {"kind": "image", "url": url, "label": "View", "ref": f"media:{i}"}
        for i, url in enumerate(photos, 1)
    ]
    seen = []

    def photo(route):
        seen.append(route.request.url)
        photo_response(route)

    page.route(site + "/**", photo)
    open_session(
        page,
        tmp_path,
        monkeypatch,
        ("tool_result", {"tool": "browser", "result": {"media": rows}}),
        ("assistant", "\n".join(f"![View {n}]({url})" for n, url in enumerate(photos))),
    )
    grid = page.locator(".photo-grid")
    expect(grid.locator("img")).to_have_count(4)
    grid.locator("button").last.click()
    viewer = page.locator("#imageViewer")
    expect(viewer).to_be_visible()
    page.evaluate("""() => {
        window.advance = document.querySelector('.photo-navigation button:last-of-type').onclick;
    }""")
    expect(viewer.locator("small")).to_have_text("4 / 5")
    assert sorted(seen) == photos[:4]
    PermissionRules(tmp_path).set("sites", site, "block")
    expect(grid).to_have_count(0)
    expect(viewer).to_be_hidden()
    page.evaluate("() => window.advance()")
    expect(viewer).to_be_hidden()
    assert sorted(seen) == photos[:4]


def test_current_reply_reconciles_site_permissions_without_reload(chat_page, tmp_path, monkeypatch):
    from reflexio_agent.configuration.permissions import PermissionRules

    page = chat_page
    site = "https://interactive-examples.mdn.mozilla.net"
    sound = site + "/media/cc0-audio/sample.mp3"
    rows = [{"kind": "audio", "url": sound, "label": "Songbird", "ref": "media:1"}]
    page.route(
        sound,
        lambda route: route.fulfill(
            content_type="audio/wav",
            body=sample_recording(20),
            headers={"Access-Control-Allow-Origin": "*"},
        ),
    )
    open_session(
        page,
        tmp_path,
        monkeypatch,
        ("tool_result", {"tool": "browser", "result": {"media": rows}}),
        ("assistant", f"[Songbird]({sound})"),
    )
    play = page.get_by_role("button", name=re.compile("Play recording.*Songbird"))
    page.evaluate("""() => {
        window.AudioContext = class extends AudioContext {
          constructor() { super(); window.playback = this; }
        };
    }""")
    play.click()
    expect(page.get_by_role("button", name=re.compile("Pause.*Songbird"))).to_be_visible()
    rules = PermissionRules(tmp_path)
    rules.set("sites", site, "block")
    expect(page.get_by_role("link", name="Songbird", exact=True)).to_have_attribute("href", sound)
    expect(page.locator(".audio-clip")).to_have_count(0)
    page.wait_for_function("playback.state === 'closed'", timeout=3000)
    rules.set("sites", site, "default")
    expect(play).to_be_visible()
    assert page.evaluate("playback.state") == "closed"


def test_observed_page_assets_are_scoped_to_the_selected_reply(chat_page, tmp_path, monkeypatch):
    page = chat_page
    page.set_viewport_size({"width": 375, "height": 740})
    picture = "https://cdn.shopify.com/s/files/1/123/files/product.jpg"
    video = "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/sample.mp4"
    sound = "https://journals.plos.org/plosbiology/article/file?type=supplementary&id=10.1371/journal.pbio.0030386.sa001"
    guide = "https://www.example.org/guide.pdf"
    unsupported = PHOTO_BASE + "Footage.ogg"
    private = "https://printer.local/sound.wav"
    items = [
        ("image", picture),
        ("video", video),
        ("audio", sound),
        ("document", guide),
        ("audio", private),
        ("video", unsupported),
    ]
    rows = [
        {"kind": kind, "url": url, "label": "Example asset", "ref": f"media:{n}"}
        for n, (kind, url) in enumerate(items, 1)
    ]
    seen = []

    def public(route):
        seen.append(route.request.url)
        if route.request.url == picture:
            photo_response(route)
        else:
            route.fulfill(
                content_type="text/html",
                body="not a video",
                headers={"Access-Control-Allow-Origin": "*"},
            )

    page.route(re.compile("^https://"), public)
    page.route(
        "**/audio/*/media:3",
        lambda route: route.fulfill(content_type="audio/wav", body=sample_recording()),
    )
    session = open_session(
        page,
        tmp_path,
        monkeypatch,
        ("tool_result", {"tool": "browser", "result": {"media": rows}}),
        (
            "assistant",
            f"![Photo]({picture})\n\n[Video]({video})\n\n"
            f"[Mouse]({sound})\n\n[Manual]({guide})\n\nSee [details]({guide}) here.\n\n"
            f"[Other]({private})\n\n[Footage]({unsupported})",
        ),
    )
    expect(page.locator(".photo-grid img")).to_be_visible()
    for link in [".file-preview:not([data-inline])", ".file-preview[data-inline]"]:
        expect(page.locator(link)).to_have_attribute("data-source", "PDF · www.example.org")
    expect(page.locator(".file-preview[data-inline]")).to_have_text("details")
    expect(page.locator(".file-preview small")).to_have_text("Example asset")
    expect(page.get_by_role("link", name="Footage", exact=True)).to_have_attribute(
        "href", unsupported
    )
    assert seen == [picture]
    player = page.get_by_role("button", name=re.compile("Play recording.*Mouse"))
    player.click()
    expect(page.get_by_role("button", name=re.compile("Pause.*Mouse"))).to_be_visible()
    page.get_by_role("button", name=re.compile("Play video.*Video")).click()
    expect(page.get_by_text("Video playback failed")).to_be_visible()
    expect(player).to_be_visible()
    assert seen == [picture, video]
    assert page.locator("article").evaluate("a=>a.scrollWidth<=a.clientWidth")
    session.add(str(uuid4()), "assistant", f"[Other run]({sound})")
    page.reload()
    expect(page.get_by_role("link", name="Other run")).to_be_visible()
    expect(page.locator(".audio-clip")).to_have_count(2)
