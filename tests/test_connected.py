from __future__ import annotations

import base64
from datetime import date
from threading import Thread
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import expect

from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import Environment
from reflexio_agent.core.sessions import Session
from reflexio_agent.tools import calendar_accounts as ca
from reflexio_agent.tools import calendar_api, connected, gmail, mail_api, tasks
from reflexio_agent.tools import calendar_auth as auth
from reflexio_agent.tools import mail_accounts as ma

ADDRESS = "owner@example.org"
FIELDS = {"to": "client@example.org", "subject": "Review", "body": "Draft text"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(
        calendar_api,
        "gog",
        lambda *args: {
            "accounts": [
                dict(
                    email=ADDRESS,
                    services=["gmail"],
                    valid=True,
                    scopes=[auth.MAIL["google"]["manage"]],
                )
            ]
        },
    )
    e = Environment(
        Mock(path=tmp_path, id="test"),
        Mock(return_value={"id": "call"}),
        Mock(config={"otlp_endpoint": ""}, secret=""),
        Mock(),
        Mock(),
        workspace=tmp_path,
        capabilities=Capabilities(personal_access=True),
    )
    return e


def run(env, op, tool="mail", **args):
    return env.execute(dict(tool=tool, args=dict(op=op, **args)))["result"]


def gog(mode="manage"):
    return ma.handle(dict(action="connect", provider="gog", login=ADDRESS, mode=mode))["accounts"][
        0
    ]["key"]


@pytest.mark.integration
@pytest.mark.parametrize("provider", ["google", "outlook"])
@pytest.mark.parametrize("mode", ["read", "manage"])
def test_oauth_grants(env, monkeypatch, provider, mode):
    values = {}

    def credentials(action, key, value=""):
        assert key.startswith("mail-")
        if action == "set":
            values[key] = value
        if action == "delete":
            del values[key]
        return values.get(key, "")

    monkeypatch.setattr(auth, "credential", credentials)
    for key in ["MICROSOFT_CLIENT_ID", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"]:
        monkeypatch.setenv("REFLEXIO_" + key, "local")
    workers = []

    def browser(url):
        params = parse_qs(urlsplit(url).query)
        assert params["scope"] == [auth.MAIL[provider][mode]]
        assert "calendar" not in params["scope"][0].lower()

        def visit():
            httpx.get(
                params["redirect_uri"][0],
                params=dict(state=params["state"][0], code="ok"),
                trust_env=False,
            )

        worker = Thread(target=visit)
        worker.start()
        workers.append(worker)

    monkeypatch.setattr(auth.webbrowser, "open", browser)
    consent = {
        "scope": auth.MAIL[provider][mode],
        "refresh_token": "refresh",
        "access_token": "access",
    }

    def post(url, **kwargs):
        return httpx.Response(200, json=consent, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)

    def request(method, url, **kw):
        assert kw["headers"]["Authorization"] == "Bearer access"
        assert url == (
            calendar_api.GRAPH.rstrip("/") if provider == "outlook" else mail_api.GMAIL + "profile"
        )
        return httpx.Response(
            200, json=dict(mail=ADDRESS, emailAddress=ADDRESS), request=httpx.Request(method, url)
        )

    monkeypatch.setattr(httpx, "request", request)
    state = ma.handle(dict(action="connect", provider=provider, mode=mode))
    assert "refresh" not in ma.path().read_text()
    assert "refresh" not in str(state)
    account = state["accounts"][0]
    assert ma.client(account).address() == ADDRESS
    assert ma.handle(dict(action="disconnect", key=account["key"]))["accounts"] == []
    assert not values
    if mode == "manage":
        consent["scope"] = auth.MAIL[provider]["read"]
        with pytest.raises(ValueError, match="not granted"):
            ma.handle(dict(action="connect", provider=provider, mode=mode))
    for worker in workers:
        worker.join()


@pytest.mark.unit
def test_mail_boundaries(env, monkeypatch):
    assert gmail.INSTRUCTIONS in connected.instructions()
    assert run(env, "accounts") == {"accounts": []}
    key = gog("read")
    assert "Outlook" in connected.instructions()
    assert run(env, "accounts")["accounts"][0]["mode"] == "read"
    for op, fields in [
        ("create", FIELDS),
        ("compose", FIELDS),
        ("mark", dict(id="uid", read=True)),
        ("search", dict(query="")),
        ("read", dict(id="../")),
        ("send", {}),
    ]:
        assert "error" in run(env, op, account=key, **fields)
    assert not env.browser.prompt.called
    old = key
    key = gog()
    assert key != old
    assert "error" in run(env, "read", account=old, id="x")
    assert "error" in run(env, "mark", account=key, id="x", read=1)
    assert "error" in run(env, "create", account=key, **dict(FIELDS, body="a" * 17000))
    env.judge.mode = "read"
    assert "Read-only" in run(env, "create", account=key, **FIELDS)["error"]
    env.judge.mode = "automatic"
    env.judge.decide = Mock(return_value="allow")
    api = Mock()
    api.search.return_value = {"matches": [{"body": "Private hit"}]}
    api.write.return_value = "id"
    monkeypatch.setattr(ma, "client", lambda a: api)
    assert "Private hit" in str(run(env, "search", account=key, query="x"))
    assert "Private hit" not in str(env.event.call_args_list)
    assert run(env, "create", account=key, **FIELDS)["id"] == "id"
    assert env.browser.prompt.call_count == 1
    assert env.browser.prompt.call_args.args[1]["target"]["account"] == ADDRESS
    api.write.reset_mock()
    env.browser.prompt.side_effect = ValueError("declined")
    assert "declined" in run(env, "create", account=key, **FIELDS)["error"]
    env.browser.prompt.side_effect = lambda *_: ma.handle(dict(action="disconnect", key=key))
    assert "error" in run(env, "create", account=key, **FIELDS)
    api.write.assert_not_called()
    env.capabilities = env.capabilities.delegated()
    assert "error" in run(env, "accounts")
    assert "error" in run(env, "list", "calendar")
    monkeypatch.setattr(calendar_api, "gog", Mock(side_effect=OSError))
    assert ma.local() == {}
    with pytest.raises(ValueError):
        ma.handle({"action": "edit"})
    with pytest.raises(ValueError):
        ma.connect(dict(provider="invalid", mode="read"))
    monkeypatch.setattr(
        calendar_api,
        "gog",
        lambda *args: {"accounts": [dict(email=ADDRESS, services=["gmail"], valid=True)]},
    )
    with pytest.raises(ValueError):
        gog()
    monkeypatch.setattr(
        calendar_api,
        "gog",
        lambda *args: {"accounts": [dict(email=ADDRESS, services=["gmail"], valid=False)]},
    )
    assert ADDRESS in ma.local() and ADDRESS not in ma.local(verify=True)
    with pytest.raises(KeyError):
        gog("read")


@pytest.mark.unit
def test_mail_rechecks_and_stops(env, monkeypatch):
    key = gog()
    api = Mock()
    api.read.side_effect = [({"id": "id"}, "first"), ({"id": "id"}, "later")]
    monkeypatch.setattr(ma, "client", lambda a: api)
    assert "error" in run(env, "trash", account=key, id="id")
    assert not env.uncertain_change
    api.write.assert_not_called()
    api.write.side_effect = TimeoutError
    assert "not confirmed" in run(env, "create", account=key, **FIELDS)["error"]
    assert "error" in run(env, "create", account=key, **FIELDS)
    api.write.assert_called_once()
    api.write.reset_mock()
    env.uncertain_change = False
    api.read.side_effect = OSError("private")
    assert "private" not in run(env, "read", account=key, id="id")["error"]
    api.read.side_effect = None
    api.read.return_value = ({"editable": False}, "rev")
    ref = run(env, "read_draft", id="x", account=key)["reference"]
    assert (
        "in the mail app"
        in run(env, "update", id="x", account=key, reference=ref, **FIELDS)["error"]
    )
    api.read.return_value = ({"editable": True}, "new")
    assert "current draft" in run(env, "delete", id="x", account=key, reference=ref)["error"]

    def cancel(*args):
        env.requests.check.side_effect = InterruptedError

    env.browser.prompt.side_effect = cancel
    with pytest.raises(InterruptedError):
        run(env, "create", account=key, **FIELDS)
    api.write.assert_not_called()


def gmail_item(draft=False) -> dict:
    return dict(
        id="mid",
        internalDate="1000000000000",
        labelIds=["DRAFT"] if draft else ["UNREAD"],
        payload=dict(
            headers=[dict(name="Subject", value="Title")],
            mimeType="text/plain",
            body=dict(data="SGk"),
        ),
    )


@pytest.mark.unit
def test_reconnect_identity_and_credential_cleanup(env, monkeypatch):
    key = gog()
    other = dict(key="another", label="wrong@example.org", mode="read", provider="google")
    monkeypatch.setattr(ma, "connect", lambda args: (other, "synthetic"))
    secret = Mock()
    monkeypatch.setattr(auth, "credential", secret)
    with pytest.raises(ValueError):
        ma.handle(dict(action="connect", key=key))
    ma.handle(dict(action="disconnect", key=key))
    with pytest.raises(ValueError):
        ma.handle(dict(action="connect", key=key))
    secret.assert_not_called()
    ma.handle(dict(action="connect"))
    secret.side_effect = OSError
    result = ma.handle(dict(action="disconnect", key=other["key"]))
    assert result["cleanup_failed"] and not result["accounts"]
    secret.side_effect = None
    monkeypatch.setattr(tasks, "_save", Mock(side_effect=OSError))
    with pytest.raises(OSError):
        ma.handle(dict(action="connect"))
    secret.assert_called_with("delete", "mail-another")


@pytest.mark.unit
def test_outlook_body_formats(monkeypatch):
    client = mail_api.Client("outlook", "synthetic")
    raw = {
        "id": "id",
        "isRead": True,
        "isDraft": True,
        "changeKey": "revision",
        "bodyPreview": "Partial",
    }
    assert mail_api.outlook(raw)["preview"] == "Partial" and "body" not in mail_api.outlook(raw)
    monkeypatch.setattr(client, "api", Mock(return_value=raw))
    for kind in ("1", "2", "3", "4"):
        raw["body"] = dict(contentType="html", content="<p>Intro</p>")
        raw["singleValueExtendedProperties"] = [{"id": "Integer 0x1016", "value": kind}]
        draft, _ = client.read("id", True)
        assert draft["editable"] == (kind == "1")
        assert draft["body"] == "Intro"


@pytest.mark.unit
@pytest.mark.parametrize("provider", ["google", "gog"])
def test_gmail_pages(monkeypatch, provider):
    client = mail_api.Client(provider, "synthetic")

    def list_page(*args, **kw):
        if "--page=second" in args or kw.get("params", {}).get("pageToken") == "second":
            return {"drafts": [dict(id="older", messageId="m", message={"id": "m"})]}
        return {"nextPageToken": "second"}

    monkeypatch.setattr(client, "api", list_page)
    monkeypatch.setattr(client, "cli", list_page)
    page = client.search("", True)
    assert client.search("", True, page["next_page"]) == {
        "matches": [dict(id="older", message_id="m")],
        "next_page": "",
    }


@pytest.mark.integration
@pytest.mark.parametrize("provider", ["gog", "google", "outlook"])
def test_provider_mail_operations(env, monkeypatch, provider, tmp_path):
    ms = provider == "outlook"
    calls = []
    key = gog()

    def cli(*args, body=None):
        calls.append((args, body))
        if "send" in args:
            return dict(threadId="thread")
        if "drafts" in args:
            if "list" in args:
                return {"drafts": [{"id": "draft", "messageId": "gid"}]}
            if "get" in args:
                return {"draft": {"message": gmail_item(True)}}
            return {"draftId": "draft"}
        if "get" in args:
            return dict(message=gmail_item())
        return {"messages": [{"id": "mid", "subject": "One"}]}

    def request(method, url, params, headers, json, **opts):
        assert headers["Authorization"] == "Bearer test"
        assert url.startswith(calendar_api.GRAPH if ms else mail_api.GMAIL)
        path = url.removeprefix(calendar_api.GRAPH if ms else mail_api.GMAIL)
        calls.append((method, path, json))
        if ms:
            item = {
                "id": "mid",
                "isDraft": "draft" in path,
                "isRead": False,
                "@odata.etag": "rev",
                "body": {"content": "Hi", "contentType": "text"},
                "singleValueExtendedProperties": [{"id": "Integer 0x1016", "value": "1"}],
            }
            if method == "GET":
                data = (
                    {"value": [dict(item, id="draft" if "drafts" in path else "mid")]}
                    if params and "$top" in params
                    else item
                )
            elif path == "sendMail":
                assert json["message"]["subject"] == "Review"
                data = None
            elif path == "messages":
                assert json["body"]["content"] == "Draft text"
                data = {"id": "draft"}
            else:
                assert headers["If-Match"] == "rev"
                data = {"id": "moved"}
        elif method == "GET":
            data = {
                "drafts": [{"id": "draft", "message": {"id": "gid"}}],
                "messages": [{"id": "mid"}],
                "message": gmail_item(True),
                **gmail_item(),
            }
        else:
            if path == "messages/send":
                assert b"Subject: Review" in base64.urlsafe_b64decode(json["raw"])
            data = {"threadId": "thread", "id": "draft"}
        return httpx.Response(200, json=data, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", request)
    monkeypatch.setattr(gmail, "_run", cli)
    client = mail_api.Client(provider, "test")
    monkeypatch.setattr(ma, "client", lambda a: client)

    def act(op, **args):
        return run(env, op, account=key, **args)

    assert act("search", query="test")["matches"][0]["id"] == "mid"
    entry = act("drafts")["matches"][0]
    assert entry["id"] == "draft"
    if not ms:
        assert entry["message_id"] == "gid"
    assert act("read", id="mid")["body"] == "Hi"
    assert act("read_draft", id="draft")["body"] == "Hi"
    assert act("create", **FIELDS)["id"] == "draft"
    for op, args in [("update", FIELDS), ("delete", {})]:
        ref = act("read_draft", id="draft")["reference"]
        assert act(op, id="draft", reference=ref, **args)["status"] == "completed"
    for op, args in [
        ("mark", {"read": True}),
        ("mark", {"read": False}),
        ("archive", {}),
        ("trash", {}),
    ]:
        moved = act(op, id="mid", **args)
        assert moved["status"] == "completed"
        if ms and op in ("archive", "trash"):
            assert moved["id"] == "moved"
    if ms:
        assert ("POST", "messages/mid/move", {"destinationId": "deleteditems"}) in calls
        assert "error" in act("delete", id="mid")
    if provider == "google":
        assert ("POST", "messages/mid/modify", {"removeLabelIds": ["INBOX"]}) in calls
    assert env.browser.prompt.call_count == 7
    draft = act("compose", **FIELDS)
    session = Session(str(uuid4()))
    event = session.add(
        "test", "tool_result", dict(tool="mail", result={**draft, "session": session.id})
    )["id"]
    payload = dict(event=event, sender=ADDRESS, **FIELDS)
    assert gmail.send(session, payload)["status"] == ("accepted" if ms else "sent")
    with pytest.raises(ValueError):
        gmail.send(session, payload)
    retry = session.add(
        "test", "tool_result", dict(tool="mail", result={**draft, "session": session.id})
    )["id"]
    payload["event"] = retry
    submit = Mock(side_effect=OSError)
    monkeypatch.setattr(client, "submit", submit)
    assert gmail.send(session, payload) == {"status": "unknown"}
    with pytest.raises(ValueError):
        gmail.send(session, payload)
    pending = session.add(
        "test", "tool_result", dict(tool="mail", result={**draft, "session": session.id})
    )["id"]
    ma.handle(dict(action="disconnect", key=key))
    with pytest.raises(ValueError, match="connected mailbox"):
        gmail.send(session, dict(payload, event=pending))
    submit.assert_called_once()


@pytest.mark.integration
@pytest.mark.parametrize("provider", ["gog", "google", "outlook"])
def test_event_crud(env, monkeypatch, provider):
    ms = provider == "outlook"
    day = date.today().isoformat()
    item = {"title": "Focus", "start": day + "T09:00", "end": day + "T10:00"}
    account = dict(
        key="key",
        mode="manage",
        primary="cal",
        label=ADDRESS,
        provider=provider,
        calendars=dict(
            cal=dict(name="Work", selected=True, writable=True, primary=True),
            hidden=dict(name="Family", selected=False, writable=True, primary=False),
        ),
    )
    db = {}
    writes = []

    def mutate(method, body, version):
        assert version == (db["etag"] if db else None)
        if method == "DELETE":
            db.clear()
        else:
            db.update(body, id="event", etag="v" + str(len(writes)))
        writes.append(method)
        return db

    def api(self, url, method="GET", params=None, body=None, etag=None):
        if method == "GET":
            if url.endswith("/event"):
                return db.copy()
            return {"value" if ms else "items": [db] if db else []}
        if method == "POST":
            assert body is not None
            assert body["sensitivity" if ms else "visibility"] == "private"
        return mutate(method, body, etag)

    def cli(self, op, *args):
        if op == "events":
            return {"events": [db] if db else []}
        if op == "get":
            return {"event": db.copy()}
        if op == "create":
            assert "--visibility=private" in args
        assert "--send-updates=none" in args
        if op == "delete":
            return mutate("DELETE", None, db["etag"])
        fields = dict(v.split("=", 1) for v in args if "=" in v)
        return mutate(
            "POST" if op == "create" else "PATCH",
            dict(
                summary=fields["--summary"],
                start=dict(dateTime=fields["--from"]),
                end=dict(dateTime=fields["--to"]),
            ),
            db.get("etag"),
        )

    monkeypatch.setattr(calendar_api.Client, "call", api)
    monkeypatch.setattr(calendar_api.Client, "cli", cli)
    monkeypatch.setattr(auth, "refresh", lambda a: "t")
    ca.sync(account)
    tasks._save(ca.path(), dict(key=account))

    def events():
        return run(env, "list", "calendar")["calendars"][0]

    assert "error" in run(env, "list", "calendar", days=40)
    assert "unavailable" in run(env, "list", "calendar", start="2000-01-01")["calendars"][0]
    assert len(run(env, "list", "calendar")["calendars"]) == 1
    target = events()["target"]
    assert "error" in run(env, "create", "calendar", target="unknown", **item)

    def act(op, **fields):
        return run(env, op, "calendar", target=target, **fields)

    env.judge.mode = "ask"
    env.browser.prompt.side_effect = ValueError("declined")
    assert "declined" in act("create", **item)["error"]
    assert not writes
    env.browser.prompt.side_effect = None
    assert act("create", **item)["refreshed"]
    assert events()["events"][0]["title"] == "Focus"
    db["showAs"] = "free"
    ca.handle(dict(action="sync", key="key"))
    assert events()["events"][0]["free"]
    assert not ca.availability(date.today(), 1, False)
    ref = events()["events"][0]["reference"]
    assert act("update", reference=ref, **dict(item, title="Edited"))["refreshed"]
    assert "error" in act("delete", reference=ref)
    ref = events()["events"][0]["reference"]
    assert act("delete", reference=ref)["refreshed"]
    assert not events()["events"] and writes == ["POST", "PATCH", "DELETE"]
    assert env.browser.prompt.call_count == 4
    assert env.browser.prompt.call_args.args[1]["target"]["event"]["title"] == "Edited"

    def revoke(*args):
        account["mode"] = "busy"
        tasks._save(ca.path(), dict(key=account))

    env.browser.prompt.side_effect = revoke
    assert "error" in act("create", **item)
    assert "target" not in events()
    assert len(writes) == 3


@pytest.mark.browser
@pytest.mark.integration
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_mail_settings(chat_page):
    page = chat_page
    actions = []

    def respond(route):
        req = route.request.post_data_json
        actions.append(req)
        accounts = []
        if req["action"] == "connect":
            accounts = [dict(key="key", provider=req["provider"], label=ADDRESS, mode=req["mode"])]
        route.fulfill(
            json=dict(accounts=accounts, local={ADDRESS: False}, providers=["outlook", "google"])
        )

    page.route("**/mail-accounts", respond)
    page.on("dialog", lambda d: d.accept())
    q = page.locator
    q("#sidebarSettings").click()
    q("#personalNav").click()
    expect(q("#mailMode")).to_have_value("read")
    q("#mailSource").select_option(label="Gmail · " + ADDRESS)
    expect(q("#mailScope")).to_be_visible()
    expect(q('#mailMode option[value="manage"]')).to_be_disabled()
    q("#mailSource").select_option(label="Outlook")
    q("#mailMode").select_option("manage")
    q("#mailConnect").click()
    expect(q("#mailAccounts")).to_contain_text(ADDRESS)
    q("#mailAccounts summary").click()
    expect(q("#mailAccounts select")).to_have_value("manage")
    expect(q("#mailAccounts").get_by_text("Select at least one calendar.")).to_be_hidden()
    # Changing the add-account selector must not affect an existing native account.
    q("#mailSetup summary").click()
    q("#mailSource").select_option(label="Gmail · " + ADDRESS)
    expect(q('#mailMode option[value="manage"]')).to_be_disabled()
    q("#mailAccounts").get_by_text("Reconnect", exact=True).click()
    expect(q("#mailSource")).to_be_hidden()
    assert actions[-1]["key"] == "key"
    q("#mailAccounts summary").click()
    expect(q('#mailAccounts option[value="manage"]')).to_be_enabled()
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    q("#mailAccounts").get_by_text("Disconnect", exact=True).click()
    expect(q("#mailAccounts summary")).to_have_count(0)
    assert [x["action"] for x in actions] == ["list", "connect", "connect", "disconnect"]


@pytest.mark.integration
@pytest.mark.parametrize("op", ["drafts", "search"])
def test_outlook_continuation_is_bound_to_original_lookup(env, monkeypatch, op):
    client = mail_api.Client("outlook", "synthetic")
    monkeypatch.setattr(ma, "client", lambda account: client)
    key = gog("read")
    path = "mailFolders/drafts/messages" if op == "drafts" else "messages"
    url = calendar_api.GRAPH + path + "?%24skiptoken=a%2Bb"
    calls = []

    def request(method, endpoint, **options):
        calls.append(endpoint)
        page: dict = {"value": []}
        if endpoint == url:
            page["value"].append(dict(id="older", isDraft=op == "drafts", isRead=True))
        else:
            page["@odata.nextLink"] = url
        return httpx.Response(200, json=page, request=httpx.Request(method, endpoint))

    monkeypatch.setattr(httpx, "request", request)
    page = run(env, op, account=key, query="topic")["next_page"]
    assert page and "skiptoken" not in page
    for cursor, query in [(url, "topic"), (page, "changed")]:
        assert "error" in run(env, op, account=key, query=query, page=cursor)
    assert run(env, op, account=key, query="topic", page=page)["matches"][0]["id"] == "older"
    assert calls == [calendar_api.GRAPH + path, url]


@pytest.mark.integration
def test_alias_draft_cannot_be_replaced_under_primary_address(env, monkeypatch):
    client = mail_api.Client("google", "synthetic")
    monkeypatch.setattr(ma, "client", lambda account: client)
    key = gog()
    item = gmail_item(True)
    item["payload"]["headers"].append({"name": "From", "value": "Team <alias@example.org>"})
    api = Mock(return_value={"message": item})
    monkeypatch.setattr(client, "api", api)
    draft = run(env, "read_draft", account=key, id="draft")
    assert not draft["editable"]
    change = run(env, "update", account=key, id="draft", reference=draft["reference"], **FIELDS)
    assert "mail app" in change["error"]
    env.browser.prompt.assert_not_called()
    assert all(call.args == ("drafts/draft",) for call in api.call_args_list)

    result = run(env, "delete", account=key, id="draft", reference=draft["reference"])
    assert result["status"] == "completed"
    env.browser.prompt.assert_called_once()
    api.assert_called_with("drafts/draft", "DELETE")
