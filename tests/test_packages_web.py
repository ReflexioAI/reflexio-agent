"""Use actual package files and user paths through the web shell."""

import json
import runpy
from pathlib import Path

import pytest
from playwright.sync_api import expect

from reflexio_agent.components.packages import fingerprint

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


def test_package_lifecycle(chat_page):
    page = chat_page
    message = page.get_by_role("textbox", name="Message", exact=True)
    dialog = page.locator("#packages")

    def show():
        message.fill("/packages")
        message.press("Enter")
        expect(dialog).to_be_visible()

    def approve():
        page.locator('dialog[aria-label="Confirm action"] [value=accept]').click()

    def post(path, data):
        return page.evaluate("([path,args])=>post(path,args)", [path, data])

    show()
    row = dialog.locator("section").filter(has_text="Tasks board")
    expect(dialog).to_contain_text("No packages yet")
    module = Path(__file__).parents[1] / "examples/capabilities/build.py"
    feed = dict(releases=list(runpy.run_path(str(module))["examples"]()), revoked=[])
    catalog = dict(
        name="gallery.json", mimeType="application/json", buffer=json.dumps(feed).encode()
    )
    for digest in ("0" * 64, fingerprint(feed)):
        dialog.get_by_label("Catalog file").set_input_files(catalog)
        pin = dialog.get_by_label("Trusted catalog digest")
        pin.fill(digest)
        dialog.get_by_role("button", name="Import", exact=True).click()
        if digest != fingerprint(feed):
            expect(dialog).to_contain_text("Verify the catalog")
            dialog.get_by_text("Back").click()
            expect(dialog).to_contain_text("No packages yet")
    expect(row).to_be_visible()
    search = dialog.locator('input[type="search"]')
    search.fill("absent")
    expect(dialog).to_contain_text("No matching packages")
    search.fill("tasks")
    row.get_by_text("Install").click()
    page.keyboard.press("Escape")
    row.get_by_text("Install").click()
    approve()
    row.get_by_text("Disable").click()
    approve()
    row.get_by_text("Enable").click()
    approve()
    page.set_viewport_size(dict(width=375, height=800))
    page.evaluate('document.documentElement.dataset.theme="dark"')
    expect(row.get_by_text("Open", exact=True)).to_be_visible()
    assert dialog.evaluate("d=>d.scrollWidth<=d.clientWidth+1")
    post("/tasks", dict(action="create", title="Read letter"))
    row.get_by_text("Open", exact=True).click()
    board = page.frame_locator("#savedPage iframe")
    expect(board.locator("html")).to_have_css("color-scheme", "dark")
    board.get_by_text("Show tasks").click()
    approve()
    board.get_by_text("Read letter").click()
    approve()
    expect(board.get_by_text("Completed")).to_be_visible()
    assert post("/tasks", dict(action="read"))["items"][0]["done"]
    page.keyboard.press("Escape")
    show()
    row.get_by_text("Manage").click()
    row.get_by_text("Remove").click()
    approve()
    expect(row.get_by_text("Install")).to_be_visible()
    page.keyboard.press("Escape")
    assert post("/tasks", dict(action="read"))["items"][0]["done"]
    scope = post("/vault", dict(action="create"))["scope"]
    post(
        "/notes",
        dict(op="create", scope=scope, path="Example.md", content="# Example\n\nHello world"),
    )
    show()
    notes = dialog.locator("section").filter(has_text="Notes board")
    notes.get_by_text("Install").click()
    approve()
    notes.get_by_text("Open", exact=True).click()
    board.get_by_text("Show notes").click()
    approve()
    board.get_by_text("Example").click()
    approve()
    expect(page.get_by_text("Hello world", exact=True).first).to_be_visible()


def test_disabled_rollback_shows_target(chat_page):
    page = chat_page
    base = dict(
        format=1,
        name="library",
        author="Owner",
        revision=1,
        purpose="Original page.",
        parts=dict(page="original"),
    )
    upgrade = {
        **base,
        "purpose": "New version.",
        "revision": 2,
        "parent": fingerprint(base),
        "parts": {"page": "second"},
    }
    feed = dict(releases=[upgrade], revoked=[])

    def post(data):
        return page.evaluate("data=>post('/packages',data)", data)

    initial = dict(releases=[base], revoked=[])
    post(dict(action="catalog", catalog=initial, digest=fingerprint(initial)))

    def install_base():
        return post(dict(action="install", name="library", digest=fingerprint(base)))["installed"][
            0
        ]

    first = install_base()
    post(
        dict(
            action="disable",
            name="library",
            digest=fingerprint(base),
            generation=first["generation"],
        )
    )
    post(dict(action="catalog", catalog=feed, digest=fingerprint(feed)))
    message = page.get_by_role("textbox", name="Message", exact=True)
    message.fill("/packages library")
    message.press("Enter")
    dialog = page.locator("#packages")
    confirmation = page.locator('dialog[aria-label="Confirm action"]')
    dialog.get_by_text("Update", exact=True).click()
    expect(confirmation).to_contain_text(fingerprint(upgrade))
    confirmation.locator("[value=accept]").click()
    dialog.get_by_text("Rollback").click()
    expect(confirmation).to_contain_text("2 → 1")
    expect(confirmation).to_contain_text("Original page.")
    expect(confirmation).to_contain_text(fingerprint(base))
    confirmation.locator("[value=accept]").click()
    expect(dialog.get_by_text("Update", exact=True)).to_be_visible()
    expect(dialog.get_by_text("Enable", exact=True)).to_be_visible()
    assert post(dict(action="list"))["installed"][0]["digest"] == fingerprint(base)

    # Another host window removes the installation while the update is being reviewed.
    dialog.get_by_text("Update", exact=True).click()
    expect(confirmation).to_be_visible()

    def remove_base():
        current = post(dict(action="list"))["installed"][0]
        post(
            dict(
                action="remove",
                name="library",
                digest=fingerprint(base),
                generation=current["generation"],
            )
        )

    remove_base()
    post(dict(action="catalog", catalog=initial, digest=fingerprint(initial)))
    installed = install_base()
    post(dict(action="catalog", catalog=feed, digest=fingerprint(feed)))
    confirmation.locator("[value=accept]").click()
    expect(dialog).to_contain_text("installation changed")
    assert post(dict(action="list"))["installed"] == [installed]
    remove_base()
    post(dict(action="install", name="library", digest=fingerprint(upgrade)))
    blocked = dict(releases=[], revoked=[fingerprint(upgrade)])
    post(dict(action="catalog", catalog=blocked, digest=fingerprint(blocked)))
    dialog.get_by_text("Back", exact=True).click()
    expect(dialog.get_by_text("Revoked", exact=True)).to_be_visible()
    expect(dialog.get_by_text("Enable", exact=True)).to_have_count(0)
    expect(dialog.get_by_text("Manage", exact=True)).to_be_visible()
