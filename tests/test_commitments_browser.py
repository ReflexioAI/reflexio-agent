import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]

SETUP = """
from reflexio_agent.tools import assistance, calendar_api, gmail
from datetime import datetime
now = datetime(2031, 1, 14, 10, 35)
address = "announcements@example.org"
def source(*args):
    if args == ("auth", "list"):
        return dict(accounts=[dict(email=address, services=["gmail","calendar"])])
    if args[1] == "calendar":
        return dict(events=[dict(id="office",summary="Appointment 3344",
          start=dict(dateTime=now.replace(hour=13).astimezone().isoformat()),
          end=dict(dateTime=now.replace(hour=14).astimezone().isoformat()))])
    item = {"id":"deadbeef","from":address,"subject":"3344 room changed to 710"}
    if "search" in args:
        return dict(messages=[dict(item,labels=["INBOX"])])
    assert args[3]=="get"
    return dict(message=dict(id=item["id"], labelIds=["INBOX"],
        internalDate=str(int(now.timestamp()*1000)),
        payload=dict(headers=[dict(name=k,value=v) for k,v in item.items()])))
gmail._run = calendar_api.gog = source
handle=assistance.handle
assistance.handle=lambda *a,**kw: handle(*a,clock=lambda:now,**kw)
"""


@pytest.mark.parametrize("width", [375, 1280])
def test_review_commitment(shared_chat_browser, start_web, web_setup, width):
    with (
        start_web(web_setup + SETUP, demo=False) as link,
        shared_chat_browser.new_context(
            user_agent="Reflexio Desktop Electron/45", viewport={"width": width, "height": 760}
        ) as context,
    ):
        page = context.new_page()
        page.set_default_timeout(6500)
        page.goto(link)
        page.locator("#chat textarea").fill("/noti")
        page.get_by_role("option", name="/notifications").click()
        page.locator("#chatAssistance").click()
        panel = page.locator("#assistance")
        follow = panel.locator("[name=follow]")
        panel.locator("[name=account]").check()
        expect(follow).to_be_hidden()
        panel.locator("[name=google]").check()
        follow.check()
        panel.locator("[name=reference]").fill("3344")
        panel.locator("[name=sender]").fill("announcements@example.org")
        assert panel.evaluate("n=>n.scrollWidth<=n.clientWidth")
        panel.get_by_text("Allow and preview", exact=True).click()
        expect(panel).to_contain_text("Room 710")
        panel.get_by_text("Event updates · 3344", exact=True).click()
        expect(panel).to_contain_text("Until 2031-01-14 14:35")
        expect(panel).not_to_contain_text("undefined")
        panel.get_by_text("Enable assistance", exact=True).click()
        panel.get_by_text("Check now", exact=True).click()
        expect(panel).to_contain_text("Room 710")
        assert panel.evaluate("n=>n.scrollWidth<=n.clientWidth")
        panel.get_by_text("Edit", exact=True).click()
        expect(follow).to_be_checked()
        follow.uncheck()
        expect(panel.locator("[name=reference]")).to_be_disabled()
        panel.get_by_text("Stop", exact=True).click()
        expect(panel.locator("[name=account]")).not_to_be_checked()
        expect(follow).to_be_hidden()


@pytest.mark.parametrize("width", [375, 1280])
def test_offer_commitment(shared_chat_browser, start_web, web_setup, width):
    setup = SETUP.replace(
        'return dict(messages=[dict(item,labels=["INBOX"])])',
        """return dict(messages=[dict(item,labels=["INBOX"]),
            dict(item, id="abcd1234", subject="3344 booking confirmed",labels=["INBOX"])])""",
    )
    with (
        start_web(web_setup + setup, demo=False) as link,
        shared_chat_browser.new_context(
            user_agent="Reflexio Desktop Electron/45", viewport={"width": width, "height": 760}
        ) as context,
    ):
        page = context.new_page()
        page.set_default_timeout(6500)
        page.goto(link)
        page.locator("#chat textarea").fill("/noti")
        page.get_by_role("option", name="/notifications").click()
        page.locator("#chatAssistance").click()
        panel = page.locator("#assistance")
        panel.locator("[name=account]").check()
        panel.locator("[name=google]").check()
        panel.get_by_text("Allow and preview", exact=True).click()
        offer = panel.get_by_role("button", name="Follow updates")
        expect(offer).to_be_visible()
        expect(panel).not_to_contain_text("Room 710")
        assert panel.evaluate("n=>n.scrollWidth<=n.clientWidth")
        panel.get_by_text("Enable assistance", exact=True).click()
        offer.click()
        expect(panel).to_contain_text("Room 710")
        expect(offer).to_have_count(0)
        panel.get_by_text("Event updates · 3344", exact=True).click()
        panel.get_by_role("button", name="Stop following").click()
        expect(offer).to_be_visible()
        expect(panel).not_to_contain_text("Room 710")
        expect(panel.get_by_text("Check now", exact=True)).to_be_visible()
        assert panel.evaluate("n=>n.scrollWidth<=n.clientWidth")
        panel.get_by_text("Stop", exact=True).click()
        expect(panel.locator("[name=google]")).not_to_be_checked()


@pytest.mark.parametrize("width", [390, 1280])
def test_source_status_and_recovery(shared_chat_browser, start_web, web_setup, tmp_path, width):
    setup = (
        SETUP
        + """
from pathlib import Path
from reflexio_agent.configuration import home
import subprocess
def sometimes_offline(*args):
    if args[0].startswith("--account") and (home() / "offline").exists():
        raise subprocess.CalledProcessError(1, "gog", stderr="invalid_grant private@example.org")
    return source(*args)
calendar_api.gog = sometimes_offline
def mail(*args):
    if args[0].startswith("--account") and (home() / "offline").exists():
        raise gmail.GmailReadError("Sign in to Google again on the host.")
    return source(*args)
gmail._run = mail
"""
    )
    with (
        start_web(web_setup + setup, demo=False) as link,
        shared_chat_browser.new_context(viewport={"width": width, "height": 760}) as context,
    ):
        page = context.new_page()
        page.goto(link)
        page.locator("#chat textarea").fill("/noti")
        page.get_by_role("option", name="/notifications").click()
        page.locator("#chatAssistance").click()
        panel = page.locator("#assistance")
        for name in ("account", "google"):
            panel.locator(f"[name={name}]").check()
        panel.get_by_text("Allow and preview", exact=True).click()
        panel.get_by_text("Enable assistance", exact=True).click()
        expect(panel.get_by_text("Sources · 3/3 checked")).to_be_visible()
        (tmp_path / "offline").touch()
        panel.get_by_text("Check now", exact=True).click()
        expect(panel.locator("[data-mode]")).to_have_text("Partial")
        expect(
            panel.get_by_text(
                "Gmail, Google Calendar unavailable. Sign in to Google again on the host."
            )
        ).to_have_count(1)
        expect(panel).not_to_contain_text("private@example.org")
        panel.get_by_text("Sources · 1/3 checked").click()
        expect(panel.get_by_text("Gmail · Unavailable · Last success", exact=False)).to_be_visible()
        assert panel.evaluate("n=>n.scrollWidth<=n.clientWidth")
        (tmp_path / "offline").unlink()
        panel.get_by_text("Check now", exact=True).click()
        expect(panel.get_by_text("Sources · 3/3 checked")).to_be_visible()
        expect(panel.locator("[data-mode]")).to_have_text("Enabled")
