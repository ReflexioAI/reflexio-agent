import base64
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import gmail

ADDRESS = "me@example.org"
THREAD = "abc123456789"
DRAFT = {"to": "pat@example.org", "subject": "Re: Next steps", "body": "Thanks, Pat!"}


@pytest.mark.unit
def test_gmail_read_and_propose(monkeypatch):
    calls, approvals, sources = [], [], {}

    def run(argv, **kwargs):
        calls.append(argv)
        assert kwargs["timeout"] and "--no-input" in argv
        return SimpleNamespace(stdout=json.dumps(answers.pop(0)))

    monkeypatch.setattr(gmail.subprocess, "run", run)

    def call(op, **args):
        answers.insert(0, {"accounts": [{"email": ADDRESS, "services": ["gmail"]}]})
        return gmail.execute(
            {"op": op, **args}, lambda *p: approvals.append(p), lambda: None, sources
        )

    answers: list[dict] = [
        {"messages": [{"threadId": THREAD, "id": "1", "body": "a" * 2000}, {"labels": ["DRAFT"]}]}
    ]
    result = call("search", query="from:pat")
    assert approvals[0][0] == "personal" and "from:pat" in approvals[0][1]["name"]
    assert result["matches"][0]["truncated"] and len(result["matches"][0]["body"]) == 1800
    assert calls[-1][-2:] == ["--", "from:pat"]

    def part(kind, text):
        return {
            "mimeType": kind,
            "body": {"data": base64.urlsafe_b64encode(text.encode()).decode()},
        }

    html = part("text/html", "<p>Hello</p>")
    msg = {
        "id": "2",
        "internalDate": "1000",
        "payload": {
            "headers": [{"name": "Subject", "value": "Next steps"}],
            "parts": [html, part("text/plain", "Hi")],
        },
    }
    answers.append({"thread": {"messages": [msg]}})
    assert call("read", thread=THREAD)["messages"][0]["body"] == "Hi"
    assert gmail._text(html) == "Hello"
    assert gmail._text({"mimeType": "text/plain", "body": {"data": "SGk"}}) == "Hi"
    assert not gmail._text({**html, "filename": "attachment"})
    assert not gmail._text({})
    assert call("draft", thread=THREAD, **DRAFT)["reply"] == "2"
    assert len(approvals) == 2
    assert "thread" not in call("draft", **DRAFT)
    answers.append({"thread": {"messages": []}})
    for args in [
        dict(op="read", thread=THREAD),
        dict(op="search", query=1),
        dict(op="read", thread="bad"),
        dict(op="search", query=""),
        dict(op="draft", thread="missing"),
        dict(op="send"),
    ]:
        with pytest.raises(ValueError):
            call(**args)
    answers[:] = [{"accounts": []}]
    with pytest.raises(ValueError, match="Connect"):
        gmail.account()
    monkeypatch.setattr(gmail.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(OSError()))
    with pytest.raises(ValueError, match="connection"):
        gmail.account()


def proposal(session):
    draft = {
        "type": "gmail.draft",
        "session": session.id,
        "sender": ADDRESS,
        "thread": THREAD,
        "reply": "aabbccdd",
        "original": "Next steps",
        **DRAFT,
    }
    return session.add("test", "tool_result", {"tool": "gmail", "result": draft})["id"]


@pytest.mark.unit
def test_confirmed_delivery_is_once_per_draft(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    args = dict(DRAFT, sender=ADDRESS, event=proposal(session))
    calls = []

    def run(*argv, body):
        calls.append((argv, body))
        return {"messageId": "1", "threadId": THREAD} if len(calls) == 1 else {}

    monkeypatch.setattr(gmail, "_run", run)
    for change in (
        {"to": "bad\nCc:other@example.org"},
        {"sender": "other"},
        {"event": "unknown"},
        {"subject": "Title\nBcc: b@example.org"},
        {"body": None},
    ):
        with pytest.raises(ValueError):
            gmail.send(session, args | change)
    assert gmail.send(session, args | {"body": "Edited"})["status"] == "sent"
    assert calls[0][1] == "Edited" and "--reply-to-message-id=aabbccdd" in calls[0][0]
    with pytest.raises(ValueError, match="Already"):
        gmail.send(session, args)
    args.update(event=proposal(session), subject="Changed")
    assert gmail.send(session, args)["status"] == "unknown"
    assert not any(a.startswith("--reply") for a in calls[-1][0])
    with pytest.raises(ValueError, match="Already"):
        gmail.send(session, args)
    assert len(calls) == 2


@pytest.mark.browser
@pytest.mark.e2e
def test_email_card(chat_page, tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    session = Session(str(uuid4()))
    session.add("test", "started", {})
    session.add("test", "user", "Follow up")
    event = proposal(session)
    session.add("test", "assistant", "Review the draft.")
    session.add("test", "finished", "complete")
    page.evaluate("id => localStorage.session=id", session.id)
    page.reload()
    card = page.locator(".email-card")
    expect(card).to_be_visible()
    expect(card.locator("a")).to_have_attribute(
        "href", f"https://mail.google.com/mail/?authuser=me%40example.org#all/{THREAD}"
    )
    button = card.get_by_label("Send email")
    card.get_by_label("Recipient", exact=True).fill("invalid")
    expect(button).to_be_disabled()
    card.get_by_label("Restore original draft").click()
    body = card.locator("textarea")
    body.fill("Edited <b>plain</b>")
    page.reload()
    expect(body).to_have_value("Edited <b>plain</b>")
    composer = page.locator("#chat form textarea")
    composer.fill("Make it shorter")
    with page.expect_request("**/send") as follow_up:
        composer.press("Enter")
    assert follow_up.value.post_data_json["text"] == "Make it shorter"
    expect(page.locator("#stop")).to_be_hidden()
    expect(body).to_have_value("Edited <b>plain</b>")
    page.evaluate("navigator.clipboard.writeText = async t => {window.emailCopy=t;}")
    card.get_by_label("Copy email").click()
    assert page.evaluate("window.emailCopy") == "Edited <b>plain</b>"
    button.click()
    page.locator("dialog[open] [value=cancel]").click()
    requests = []

    def capture(route):
        requests.append(route.request.post_data_json)
        if len(requests) == 1:
            route.fulfill(status=400, json={"error": "Review again"})
        else:
            route.fulfill(json={"status": "sent", "thread": THREAD})

    page.route("**/gmail-send", capture)
    for _ in range(2):
        button.click()
        page.locator("dialog[open] [value=accept]").click()
    expect(card.get_by_role("status")).to_have_text("Sent")
    expect(button).to_be_hidden()
    assert requests[-1] == dict(
        DRAFT, body="Edited <b>plain</b>", event=event, id=session.id, sender=ADDRESS
    )


@pytest.mark.unit
def test_gmail_tool_requires_permission_and_omits_reads_from_journal(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from reflexio_agent.core.capabilities import Capabilities
    from reflexio_agent.core.engine import Environment

    browser = Mock()
    event = Mock(return_value={"id": "call"})
    env = Environment(
        Mock(path=tmp_path, id="session"),
        event,
        Mock(config={"otlp_endpoint": ""}),
        browser,
        Mock(),
        workspace=tmp_path,
        capabilities=Capabilities(personal_access=True),
    )
    monkeypatch.setattr(gmail, "account", lambda: ADDRESS)
    search = Mock(
        return_value={"messages": [{"body": "Private snippet", "id": "123", "threadId": THREAD}]}
    )
    monkeypatch.setattr(gmail, "_run", search)
    action = {"tool": "gmail", "args": {"op": "search", "query": "from:pat"}}
    browser.prompt.side_effect = ValueError("declined")
    assert env.execute(action)["result"] == {"error": "declined"}
    search.assert_not_called()
    browser.prompt.side_effect = None
    assert "Private snippet" in str(env.execute(action))
    assert "Private snippet" not in str(event.call_args_list)
    env.execute({"tool": "gmail", "args": dict(DRAFT, op="draft", thread=THREAD)})
    assert event.call_args.args[1]["result"]["session"] == "session"
    env.capabilities = env.capabilities.delegated()
    assert "error" in env.execute(action)["result"]
    assert search.call_count == 1


@pytest.mark.unit
def test_follow_up_uses_last_proposal_and_actual_delivery(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    event = proposal(session)
    session.add("test", "tool_result", {"tool": "gmail", "result": {"status": "completed"}})
    reply = session.add("test", "assistant", "Please review.")
    sources = {}
    assert gmail.recent_context(session.events(), [], sources) == ""
    context = gmail.recent_context(session.events(), [reply], sources)
    assert "unsent" in context and DRAFT["body"] in context
    assert sources[THREAD]["reply"] == "aabbccdd"
    session.add("test", "email_delivery", dict(DRAFT, event=event, status="pending"))
    session.add(
        "test", "email_delivery", dict(DRAFT, event=event, status="sent", body="Final edit")
    )
    sources.clear()
    context = gmail.recent_context(session.events(), [reply], sources)
    assert not sources and '"status": "sent"' in context and "Final edit" in context
    assert DRAFT["body"] not in context
