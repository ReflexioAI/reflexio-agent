from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from playwright.sync_api import expect

from reflexio_agent.configuration.permissions import PERSONAL, PermissionRules
from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import Environment
from reflexio_agent.tools import personal


@pytest.fixture
def mac(monkeypatch, tmp_path):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    for key in PERSONAL:
        PermissionRules(tmp_path).set("personal", key, "ask")
    monkeypatch.setattr(personal, "sys", SimpleNamespace(platform="darwin"))
    run = Mock()
    monkeypatch.setattr(personal, "command", run)
    return run


@pytest.mark.unit
def test_iphone_nearby_city_never_exposes_host_sources_or_delegates(tmp_path, mac):
    city = Mock(return_value="Las Cruces, NM, USA")
    caps = Capabilities(phone_time="2026-12-24T11:00", phone_city=city)
    assert "Never assume a saved home" in build_system_prompt([], caps)
    assert "request the nearby city" in build_system_prompt([], caps)
    assert "request the nearby city" not in build_system_prompt([], caps.delegated())
    event = Mock(return_value={"id": "call"})
    env = Environment(
        Mock(path=tmp_path),
        event,
        Mock(config={"otlp_endpoint": ""}),
        Mock(),
        Mock(),
        workspace=tmp_path,
        capabilities=caps,
    )
    action = {"tool": "personal", "args": {"op": "read", "source": "location"}}
    for args in (
        {"op": "read", "source": "region"},
        {"op": "update", "source": "location"},
        {**action["args"], "text": "extra"},
    ):
        assert "error" in env.execute({**action, "args": args})["result"]
    city.assert_not_called()
    mac.assert_not_called()
    assert env.execute(action)["result"] == {"nearby_city": city.return_value}
    assert "Las Cruces" not in str(event.call_args_list)
    env.capabilities = caps.delegated()
    assert "error" in env.execute(action)["result"]
    city.assert_called_once()


@pytest.mark.unit
def test_region_only_after_approval_in_local_turn(mac, tmp_path):
    browser = Mock()
    event = Mock(return_value={"id": "call"})
    env = Environment(
        Mock(path=tmp_path),
        event,
        Mock(config={"otlp_endpoint": ""}),
        browser,
        Mock(),
        workspace=tmp_path,
        capabilities=Capabilities(personal_access=True),
    )
    mac.return_value = {"returncode": 0, "output": '{"locale":"example"}'}
    action = {"tool": "personal", "args": {"op": "read", "source": "region"}}
    browser.prompt.side_effect = ValueError("declined")
    assert env.execute(action)["result"] == {"error": "declined"}
    mac.assert_not_called()
    browser.prompt.side_effect = None
    assert env.execute(action)["result"] == {"locale": "example"}
    assert "example" not in str(event.call_args_list)
    mac.return_value = {"returncode": 1}
    assert "Could not read" in env.execute(action)["result"]["error"]
    env.capabilities = env.capabilities.delegated()
    assert "error" in env.execute(action)["result"]
    assert mac.call_count == 2


@pytest.mark.unit
def test_personal_shortcut(mac):
    approve = Mock()
    change = "Correct December total to €42."

    def run(argv, **kwargs):
        approve.assert_called_once_with(
            "personal", {"name": "Reflexio Update Finance", "text": change}, None
        )
        assert argv[:3] == ["/usr/bin/shortcuts", "run", "Reflexio Update Finance"]
        path = Path(argv[argv.index("-i") + 1])
        assert path.read_text() == change and change not in str(argv)
        Path(argv[argv.index("-o") + 1]).write_text("Saved")
        return {"returncode": 0}

    mac.side_effect = run
    args = dict(op="update", source="finance", text=change)
    assert personal.execute(args, approve, Mock()) == {"shortcut_output": "Saved"}
    assert not Path(mac.call_args.args[0][-1]).exists()
    mac.side_effect = None
    mac.return_value = {"returncode": 0}
    assert "without confirming" in personal.execute(args, approve, Mock())["status"]
    args = dict(op="read", source="health")
    with pytest.raises(ValueError, match="text summary"):
        personal.execute(args, approve, Mock())
    assert "-i" not in mac.call_args.args[0]
    mac.return_value = {"returncode": 1, "output": "private"}
    with pytest.raises(ValueError, match="Could not confirm") as error:
        personal.execute(args, approve, Mock())
    assert "private" not in str(error.value)

    def large(argv, **kwargs):
        Path(argv[argv.index("-o") + 1]).write_bytes(b"x" * 8193)
        return {"returncode": 0}

    mac.side_effect = large
    with pytest.raises(ValueError, match="8 KiB"):
        personal.execute(args, approve, Mock())


@pytest.mark.unit
def test_personal_allowlist(mac):
    approve = Mock()
    for args in [
        dict(op="read", source="other"),
        dict(op="read", source="health", text="edit"),
        dict(op="update", source="health", text=" "),
        dict(op="update", source="location", text="x"),
    ]:
        with pytest.raises(ValueError):
            personal.execute(args, approve, Mock())
    approve.assert_not_called()
    mac.assert_not_called()


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_personal_approval(chat_page):
    page = chat_page
    page.get_by_role("button", name="Open settings").click()
    page.get_by_role("button", name="Personal data").click()
    page.locator("#options-health summary").click()
    update = page.locator("#update-health")
    expect(update).to_be_enabled()
    expect(update).to_have_value("ask")
    update.select_option("block")
    expect(page.locator("#personalStatus")).to_have_text("Permission saved.")
    expect(page.locator("#read-health")).to_have_value("ask")
    expect(update).to_have_value("block")
    page.locator("#source-health").select_option("files")
    expect(update).to_have_value("block")
    page.locator("#source-health").select_option("shortcuts")
    expect(page.locator("#source-health")).to_have_value("shortcuts")
    update.select_option("ask")
    expect(update).to_have_value("ask")
    page.get_by_role("button", name="Back to chat").click()
    message = page.get_by_role("textbox", name="Message")
    message.fill("personal synthetic update")
    message.press("Enter")
    expect(page.get_by_text("synthetic update", exact=True)).to_be_visible()
    expect(page.get_by_text("Run “Reflexio Update Health”", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="Always allow this app")).to_have_count(0)
    page.get_by_role("button", name="Decline").click()
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text(
        "Personal data request declined."
    )


@pytest.mark.unit
def test_revoke_during_approval(mac, tmp_path):
    rules = PermissionRules(tmp_path)
    caps = Capabilities(personal_access=True)
    assert "read:health" in build_system_prompt([], caps)
    assert "read:health" not in build_system_prompt([], caps.delegated())
    with pytest.raises(ValueError):
        rules.set("personal", "read:health", "allow")

    def revoke(*_):
        rules.set("personal", "read:health", "block")

    with pytest.raises(ValueError, match="turned off"):
        personal.execute(dict(op="read", source="health"), revoke, Mock())
    assert "read:health" not in build_system_prompt([], caps)
    approve = Mock()
    with pytest.raises(ValueError, match="Access is off"):
        personal.execute(dict(op="read", source="health"), approve, Mock())
    approve.assert_not_called()
    mac.assert_not_called()


@pytest.mark.unit
def test_linux_permissions(mac, tmp_path, monkeypatch):
    personal.sys.platform = "linux"
    rules = PermissionRules(tmp_path)
    rules.set("personal", "read:region", "allow")
    monkeypatch.setattr(personal.locale, "getlocale", lambda: ("en_GB", "utf8"))
    approve = Mock()
    assert personal.execute(dict(op="read", source="region"), approve, Mock())["currency"] == "GBP"
    approve.assert_not_called()
    monkeypatch.setattr(personal.locale, "getlocale", lambda: ("xx_XX", "utf8"))
    assert "currency" not in personal.region(Mock())

    def locate(_, target, pump):
        target["nearby_city"] = "Phoenix, AZ, USA"

    assert personal.execute(dict(op="read", source="location"), locate, Mock()) == {
        "nearby_city": "Phoenix, AZ, USA"
    }
    assert personal.providers("other", False, {}) == []
    with pytest.raises(ValueError):
        personal.execute(dict(op="send", source="region"), approve, Mock())
    assert "Host regional preferences" in personal.instructions()
    assert "files" in personal.instructions()
    mac.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("source", "name", "text"),
    [
        (
            "calendar",
            "one.ics",
            "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:123\nSUMMARY:First\nDTSTART:20261010T110000Z\nEND:VEVENT\nEND:VCALENDAR",
        ),
        (
            "tasks",
            "one.ics",
            "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VTODO\nUID:123\nSUMMARY:First\nEND:VTODO\nEND:VCALENDAR",
        ),
        ("contacts", "one.vcf", "BEGIN:VCARD\nVERSION:3.0\nUID:123\nFN:First\nEND:VCARD"),
        ("health", "one.md", "First summary"),
        ("finance", "one.md", "First budget"),
    ],
)
def test_personal_files(mac, tmp_path, source, name, text):
    personal.sys.platform = "linux"
    approval = Mock()

    def run(op, **args):
        return personal.execute(dict(op=op, source=source, **args), approval, Mock())

    assert not run("read")["ids"]
    result = run("create", id=name, text=text)
    assert run("read")["ids"] == [name]
    assert run("read", id=name)["content"] == text
    assert approval.call_count == 4
    rev = result["revision"]
    if source == "contacts":
        with pytest.raises(ValueError, match="UID"):
            run("update", id=name, revision=rev, text=text.replace("123", "other"))
        PermissionRules(tmp_path).set("personal", "read:contacts", "allow")
        approval.reset_mock()
        run("read", id=name)
        approval.assert_not_called()
    changed = run("update", id=name, revision=rev, text=text.replace("First", "Next"))
    assert (tmp_path / "personal" / changed["previous_version"]).read_text() == text
    with pytest.raises(ValueError, match="changed"):
        run("delete", id=name, revision=rev)
    run("delete", id=name, revision=changed["revision"])
    assert not run("read")["ids"]


@pytest.mark.unit
def test_bad_records(mac, tmp_path):
    from reflexio_agent.tools import personal_files as files

    personal.sys.platform = "linux"
    for op, args in [
        ("read", {"offset": -1}),
        ("read", {"id": "../test.md"}),
        ("read", {"id": "sub/test.md"}),
        ("create", {"id": "test.md", "text": ""}),
        ("update", {"id": "test.md", "text": "test"}),
    ]:
        with pytest.raises(ValueError):
            personal.execute(dict(op=op, source="health", **args), Mock(), Mock())
    for source, text in [
        ("contacts", "invalid"),
        ("contacts", "BEGIN:VCARD\nFN:\nEND:VCARD"),
        ("contacts", "BEGIN:VCARD\nFN:Name\nUID:\nEND:VCARD"),
        (
            "calendar",
            "BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:1\nEND:VEVENT\nBEGIN:VTODO\nUID:2\nEND:VTODO\nEND:VCALENDAR",
        ),
    ]:
        with pytest.raises(ValueError):
            files.identity(source, text)
    folder = tmp_path / "personal" / "health"
    folder.mkdir(parents=True)
    (folder / "big.md").write_text("a" * 8193)
    with pytest.raises(ValueError, match="8 KiB"):
        personal.execute(dict(op="read", source="health", id="big.md"), Mock(), Mock())
    (folder / "linked.md").symlink_to(folder / "big.md")
    with pytest.raises(OSError):
        personal.execute(dict(op="read", source="health", id="linked.md"), Mock(), Mock())


@pytest.mark.unit
def test_connectors(mac, monkeypatch, tmp_path):
    import json
    from contextlib import asynccontextmanager, nullcontext

    from reflexio_agent.tools import personal_connectors as connectors

    path = tmp_path / "personal-integrations.json"
    path.write_text("{")
    assert connectors.configured() == {}
    rules = PermissionRules(tmp_path)
    rules.personal_source("finance", "integration")
    rules.set("personal", "read:finance", "ask")
    args = dict(op="read", source="finance")

    def set_url(url):
        path.write_text(json.dumps({"read:finance": {"url": url}}))

    for url in ["http://example.org", "https://example.org/?key=test"]:
        set_url(url)
        with pytest.raises(ValueError, match="URL"):
            personal.execute(args, Mock(), Mock())
    set_url("https://example.org")
    with pytest.raises(ValueError, match="changed"):
        personal.execute(args, lambda *_: set_url("https://another.example.org"), Mock())
    response = Mock()
    monkeypatch.setattr(connectors.httpx, "stream", lambda *a, **kw: nullcontext(response))
    response.iter_bytes.return_value = [b"OK"]
    assert personal.execute(args, Mock(), Mock()) == {"output": "OK"}
    response.iter_bytes.return_value = [b"a" * 8193]
    with pytest.raises(ValueError, match="8 KiB"):
        connectors.execute("http://localhost", None, "example")

    @asynccontextmanager
    async def transport(*args, **kwargs):
        yield (None, None, None)

    class Session:
        error = False

        async def initialize(self):
            pass

        async def call_tool(self, tool, inputs):
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text="ok")], isError=self.error
            )

    sdk = SimpleNamespace(
        streamable_http_client=transport, ClientSession=lambda *_: nullcontext(Session())
    )
    monkeypatch.setattr(connectors, "import_module", lambda _: sdk)
    assert connectors.execute("example", "get", None) == {"output": "ok"}
    Session.error = True
    with pytest.raises(ValueError, match="Integration failed"):
        connectors.execute("example", "get", None)
    monkeypatch.setattr(connectors, "import_module", Mock(side_effect=ImportError()))
    with pytest.raises(ValueError, match="integrations extra"):
        connectors.execute("example", "get", None)


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_browser_location(chat_page):
    page = chat_page
    page.context.set_geolocation({"latitude": 33.4484, "longitude": -112.074})
    page.context.grant_permissions(["geolocation"])
    field = page.get_by_role("textbox", name="Message")
    field.fill("personal location")
    field.press("Enter")
    with page.expect_request("**/browser-decision") as submit:
        page.get_by_role("button", name="Allow once").click()
    assert submit.value.post_data_json["city"] == "Phoenix, AZ, USA"
    assert "position" not in submit.value.post_data_json
    reply = page.get_by_label("Assistant reply").last
    expect(reply).to_contain_text("Phoenix, AZ, USA")
    expect(reply).not_to_contain_text("latitude")


@pytest.mark.unit
def test_fresh_legacy_and_explicit_personal_preferences(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    rules = PermissionRules(tmp_path)
    data = personal.settings(True)
    assert data["rules"]["read:location"] == "auto"
    assert data["sources"]["location"]["provider"] == "browser"
    for source in ("contacts", "calendar", "tasks"):
        assert data["sources"][source]["provider"] == "files"
        assert data["rules"][f"read:{source}"] == "auto"
    selected = {**rules.read(), "sources": {"location": "shortcuts"}}
    assert personal.settings(True, selected)["rules"]["read:location"] == "ask"
    assert data["rules"]["read:health"] == data["rules"]["update:contacts"] == "ask"
    assert not personal.enabled()
    assert not rules.path.exists()
    rules.set("personal", "read:contacts", "block")
    assert PermissionRules(tmp_path).read()["personal"]["read:contacts"] == "block"
    assert "read:contacts" not in personal.enabled(discover=True)
    assert personal.settings(True)["rules"]["read:region"] == "auto"
    for key in ("read:finance", "update:contacts"):
        with pytest.raises(ValueError):
            rules.set("personal", key, "auto")
    # Old versions dropped the key on Off. Preserve that denial and explicit grants.
    rules.path.write_text('{"personal":{"read:region":"allow","read:location":"ask"}}')
    state = personal.settings(True)
    assert state["sources"]["location"]["provider"] == "shortcuts"
    assert state["rules"]["read:region"] == "allow"
    assert state["rules"]["read:contacts"] == "block"
    assert state["rules"]["read:location"] == "ask"


@pytest.mark.unit
def test_remembered_read_rechecks_recipient_source_policy_and_revocation(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    key = "read:contacts"
    args = dict(op="read", source="contacts")
    rules = PermissionRules(tmp_path)

    def accept(action, site, pump):
        assert action == "personal" and site["rememberRead"] == "contacts"
        site["remembered"] = True

    approve = Mock(side_effect=accept)

    def read(recipient="a", **kwargs):
        return personal.execute(args, approve, Mock(), recipient=recipient, **kwargs)

    assert read()["ids"] == []
    assert read()["ids"] == []
    assert approve.call_count == 1
    assert not personal.enabled()
    assert personal.settings(False)["remembered"] == [key]
    approve.side_effect = ValueError("declined")
    with pytest.raises(ValueError, match="declined"):
        read("b")
    with pytest.raises(ValueError, match="declined"):
        read(review=lambda *a, **k: True)
    assert not read()["ids"]
    rules.personal_source("contacts", "files")
    assert not personal.settings(False)["remembered"]
    with pytest.raises(ValueError, match="off"):
        read()
    rules.personal_source("contacts", "integration")
    with pytest.raises(ValueError):
        rules.set("personal", key, "auto")
    rules.personal_source("contacts", "files")
    rules.set("personal", key, "auto")

    def revoke(*_):
        rules.set("personal", key, "block")
        rules.set("personal", key, "auto")

    approve.side_effect = revoke
    with pytest.raises(ValueError, match="changed"):
        read()
    approve.side_effect = accept
    monkeypatch.setattr(personal.personal_files, "execute", revoke)
    with pytest.raises(ValueError, match="changed"):
        read()
    assert not rules.read()["personal_grants"]


@pytest.mark.unit
def test_personal_review_knows_the_resolved_source():
    from reflexio_agent.core.permission_judge import Judge

    gate = Judge("read", "Look up a contact", Mock())

    def check(provider, op="read"):
        return gate.guard(
            "personal",
            dict(op=op, source="contacts"),
            Mock(secret=""),
            None,
            target={"provider": provider},
            confirmed_by_source=True,
        )

    for provider in ("files", "browser", "system", "iPhone"):
        assert not check(provider)
    for provider in ("integration", "shortcuts"):
        with pytest.raises(ValueError, match="Read-only"):
            check(provider)
    with pytest.raises(ValueError, match="Read-only"):
        check("files", "delete")
    gate.mode = "ask"
    assert check("files")
    gate.mode = "automatic"
    gate.decide = Mock(return_value="block")
    with pytest.raises(ValueError, match="blocked"):
        check("files")
