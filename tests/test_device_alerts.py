import json
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from reflexio_agent.context import Catalog
from reflexio_agent.context.prompt import build_system_prompt
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.core.engine import Environment, invoke
from reflexio_agent.core.sessions import Session
from reflexio_agent.interfaces.devices import DevicePresence
from reflexio_agent.tools import device_alerts as alerts
from reflexio_agent.tools import notifications

WHEN = "2032-01-01T08:00"
MAC = "Mac America/Los_Angeles " + "a" * 64
PHONE = "iPhone Asia/Tokyo " + "b" * 64


@pytest.fixture(autouse=True)
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))


def parse(*args):
    endpoint = alerts.Endpoint.parse(*args)
    assert endpoint
    return endpoint


def sync(device, action="sync", row=None, shared=True, **extra):
    fields = {k: row[k] for k in ("revision", "id")} if row else {}
    return device.sync(dict(action=action, **fields, **extra), shared)["alerts"]


def run(device, op="alarm", shared=True, review=lambda target: None, **kwargs):
    session = kwargs.pop("session", "chat")
    args = dict(op=op, **kwargs)
    if op in ("alarm", "schedule", "reminder"):
        args = {"message": "Wake", "at": WHEN, **args}
    return device.run(session, shared, args, review, device.check)["alerts"]


@pytest.mark.unit
def test_origin_and_wall_clock():
    mac = parse(MAC)
    phone = parse(PHONE)
    assert alerts.Endpoint.parse("") is None
    for bad in ["bad", MAC[:-1], MAC.replace("America/Los_Angeles", "No/Where")]:
        with pytest.raises(ValueError):
            parse(bad)
    sync(mac)
    sync(phone)
    (one,) = run(mac)
    (two,) = run(phone)
    assert one["time"] - two["time"] == 17 * 3600
    assert one["target"] == mac.key and two["target"] == phone.key
    assert run(mac) == [one]
    assert run(phone, target="desktop,phone") == [one, two]
    assert run(phone, "list") == [one, two]
    assert run(phone, "list", False) == []
    assert sync(phone, shared=False) == []
    assert "a" * 64 not in str(sync(mac))
    cap = Capabilities(endpoint=phone, workspace_interfaces=True)
    prompt = build_system_prompt([], cap)
    assert phone.label in prompt and mac.label in prompt and "Asia/Tokyo" in prompt
    assert not cap.delegated().endpoint
    with pytest.raises(ValueError):
        run(mac, target="phone", shared=False)
    (private,) = run(phone, shared=False)
    assert private not in sync(mac)
    assert sync(phone, shared=False)[0]["id"] == private["id"]
    third = parse(PHONE[:-1] + "c")
    sync(third)
    with pytest.raises(ValueError):
        run(mac, target="iPhone")
    assert run(mac, target=phone.label) == [two]
    with pytest.raises(ValueError):
        sync(third, "begin", two)
    for kwargs in (
        {"message": ""},
        {"target": 1},
        {"repeat": "hourly"},
        {"at": None},
        {"at": "2001-01-01T08:00"},
        {"at": "2032-03-14T02:30"},
        {"at": "2032-11-07T01:30"},
    ):
        with pytest.raises(ValueError):
            run(mac, "alarm", True, lambda _: None, **kwargs)
    assert mac.routes({"op": "schedule"}, True, "chat")
    assert not mac.routes({"op": "schedule", "repeat": "weekly"}, True, "chat")
    assert mac.routes({"op": "list"}, False, "chat")
    with notifications.store() as state:
        state["jobs"].append(dict(id="job", session="chat"))
    assert not mac.routes({"op": "cancel", "id": "job"}, True, "chat")
    assert mac.routes({"op": "cancel", "id": one["id"]}, True, "chat")


@pytest.mark.integration
def test_chat_handoff_uses_each_turns_origin():
    session = Session(str(uuid4()))

    def turn(device, op, final=True):
        decisions = iter(
            [
                {
                    "tool": "notify",
                    "final": final,
                    "args": {"op": op, "message": "Private", "at": WHEN},
                },
                {"reply": "Additional answer"},
            ]
        )
        env = Environment(
            session,
            lambda kind, data: session.add(device.kind, kind, data),
            SimpleNamespace(
                check=lambda: None,
                config={"otlp_endpoint": ""},
                ask=lambda messages, purpose: next(decisions),
                image=None,
                left=3,
            ),
            SimpleNamespace(origins=set()),
            Catalog({}, {}),
            capabilities=Capabilities(endpoint=device, workspace_interfaces=True),
        )
        answer = invoke(env, "Set an alert", "")
        if final:
            assert answer == f"Review and confirm the {op} on your {device.kind}."
        else:
            assert answer == "Additional answer"
        (row,) = [r for r in sync(device) if r["target"] == device.key]
        assert row["target"] == device.key and row["kind"] == op
        assert session.events()[-1]["data"]["result"]["alerts"] == [{"id": row["id"]}]
        return row

    phone, mac = parse(PHONE), parse(MAC)
    first = turn(phone, "alarm")
    second = turn(mac, "reminder")
    assert second["time"] - first["time"] == 17 * 3600
    assert [row["id"] for row in sync(phone)] == [first["id"], second["id"]]
    assert turn(mac, "reminder", final=False)["id"] == second["id"]
    with notifications.store() as state:
        assert not state["jobs"]


@pytest.mark.unit
def test_receipts_and_revisions():
    mac = parse(MAC)
    phone = parse(PHONE)
    sync(phone)
    (first,) = run(mac, target="phone")
    with pytest.raises(ValueError):
        sync(mac, "begin", first)
    sync(phone, "begin", first)
    for op in ("edit", "begin", "decline"):
        with pytest.raises(ValueError):
            sync(phone, op, first)
    with pytest.raises(ValueError):
        run(mac, "edit", id=first["id"])
    sync(phone, "release", first)
    (edited,) = run(mac, "edit", id=first["id"], message="Later")
    with pytest.raises(ValueError):
        sync(phone, "begin", first)
    sync(phone, "begin", edited)
    (saved,) = sync(phone, "confirm", edited)
    assert saved["status"] == "Scheduled"
    assert sync(phone, "confirm", edited) == [saved]
    with pytest.raises(ValueError):
        sync(mac, "edit", saved, target=mac.key)
    (later,) = sync(mac, "edit", saved, at="2032-02-01T21:43")
    assert later["confirmed"]["at"] == WHEN
    (declined,) = sync(phone, "decline", later)
    assert declined["status"] == "Scheduled" and declined["at"] == WHEN
    (cancel,) = run(mac, "cancel", id=saved["id"])
    assert cancel["status"] == "Cancellation pending"
    sync(phone, "begin", cancel)
    (closed,) = sync(phone, "confirm", cancel)
    assert closed["status"] == "Cancelled"
    assert sync(phone, "confirm", cancel) == [closed]
    with pytest.raises(ValueError):
        sync(phone, "edit", cancel)
    with pytest.raises(ValueError):
        run(mac, "edit", id=closed["id"])
    (pending,) = run(mac)
    assert sync(mac, "cancel", pending)[-1]["status"] == "Cancelled"
    (last,) = run(mac, "schedule")
    with notifications.store() as state:
        state["prefs"]["enabled"] = False
    with pytest.raises(ValueError, match="off"):
        sync(mac, "begin", last)
    assert sync(mac, "decline", last)[-1]["status"] == "Declined"


@pytest.mark.unit
def test_approval_revocation_and_changed_targets():
    registry = DevicePresence()
    bearer, key = registry.owner_session()
    code = registry.grants["https", key][0]
    endpoint = parse(PHONE, registry.access_check("https", key, bearer))
    attention = alerts.Attention()
    attention.observe(endpoint, False, True)
    assert attention.current() == endpoint.key

    def revoke(resolved):
        assert resolved[0]["target"] == endpoint.key
        registry.approve(code, False)
        registry.approve(code, True)

    with pytest.raises(ValueError, match="access changed"):
        run(endpoint, review=revoke)
    assert attention.current() is None
    mac = parse(MAC)
    phone = parse(PHONE)
    assert sync(phone) == []

    def travel(_):
        sync(parse(PHONE.replace("Asia/Tokyo", "UTC")))

    with pytest.raises(ValueError, match="Device changed"):
        run(mac, target="phone", review=travel)
    (row,) = run(mac)
    with pytest.raises(ValueError, match="Alert changed"):
        run(mac, "cancel", id=row["id"], review=lambda _: sync(mac, "edit", row, message="Other"))
    attention.observe(phone, False, True)
    attention.observe(mac, True, True, age=20000)
    assert attention.current() == phone.key
    attention.observe(mac, True, True)
    assert not attention.current()
    attention.observe(phone, False, True)
    attention.observe(phone, False, False)
    assert not attention.current()


@pytest.mark.unit
def test_tab_fallback_retarget_and_expiration(monkeypatch):
    tab = parse("Browser UTC " + "d" * 64)
    phone = parse(PHONE)
    sync(phone)
    with pytest.raises(ValueError, match="browser"):
        run(tab)
    (row,) = run(tab, "reminder")
    assert tab.label not in phone.context(True)
    (updated,) = sync(tab, "edit", row, target=phone.key)
    assert updated["target"] == phone.key
    assert updated["time"] == alerts.instant(WHEN, phone.zone)
    with pytest.raises(ValueError):
        run(tab, "edit", id=row["id"], target="phone")
    sync(phone, "begin", updated)
    sync(phone, "confirm", updated)
    assert sync(phone, "removed", updated)[0]["status"] == "Cancelled"
    (other,) = run(phone)
    (later,) = run(phone, message="another")
    sync(phone, "begin", later)
    sync(phone, "confirm", later)
    monkeypatch.setattr(alerts.time, "time", lambda: other["time"] + 1)
    assert [r["status"] for r in sync(phone)] == ["Request expired", "Scheduled time passed"]
    with pytest.raises(ValueError, match="expired"):
        sync(phone, "begin", other)
    monkeypatch.setattr(alerts.time, "time", lambda: other["time"] + 86401)
    assert not sync(phone)


@pytest.mark.integration
def test_attention_is_separate_from_scheduled_work():
    with notifications.store() as state:
        state["prefs"]["quiet"] = False
        for kind in ("finished", "watch", "reminder"):
            notifications.record(
                state, kind, "private", datetime.now(), interrupt=kind == "reminder"
            )

    def poll(audience):
        return [
            r["kind"]
            for r in notifications.handle({"action": "poll"}, False, audience=audience)["alerts"]
        ]

    assert poll("active") == ["finished"]
    assert poll("active") == []
    assert poll("host") == ["digest"]
    assert poll("all") == []


@pytest.mark.e2e
@pytest.mark.browser
def test_browser_alert_card(chat_page):
    page = chat_page
    page.set_viewport_size({"width": 375, "height": 760})
    expect(page.locator("#sidebar")).to_be_hidden()
    page.locator("#agentHost").click()
    page.locator("#showDeviceAlerts").click()
    dialog = page.locator("#deviceAlerts")
    expect(dialog).to_contain_text("No device alerts")
    dialog.get_by_text("Done").click()
    page.locator("#back").click()
    tab = parse(page.evaluate("deviceAlerts.header()"))
    (row,) = run(tab, "reminder")
    session = Session(str(uuid4()))
    session.add(
        str(uuid4()),
        "tool_result",
        dict(tool="notify", result=dict(type="device.alert", alerts=[row])),
    )
    page.evaluate("(id) => localStorage.session=id", session.id)
    page.reload()
    card = page.locator("[data-alert-id]")
    expect(card).to_contain_text("Keep this tab open")
    card.get_by_text("Manage").click()
    dialog.get_by_text("Edit", exact=True).click()
    dialog.get_by_label("Label").fill("")
    dialog.get_by_text("Request change").click()
    expect(dialog).to_contain_text("Choose a label")
    dialog.get_by_label("Label").fill("Follow up")
    dialog.get_by_text("Request change").click()
    expect(dialog).to_contain_text("Follow up")
    assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
    dialog.get_by_text("Set reminder").click()
    expect(dialog).to_contain_text("Scheduled")
    dialog.get_by_text("Request cancellation").click()
    expect(dialog).to_contain_text("Cancellation pending")
    dialog.get_by_text("Confirm cancellation").click()
    page.get_by_role("button", name="Cancel reminder").click()
    expect(dialog).to_contain_text("Cancelled")
    dialog.get_by_text("Done").click()
    expect(card).to_contain_text("Cancelled")


@pytest.mark.e2e
@pytest.mark.browser
def test_phone_and_desktop_confirmations(chat_page):
    page = chat_page
    page.add_init_script("""
      document.addEventListener("DOMContentLoaded", () => {
        if (sessionStorage.isPhone) {
          document.documentElement.dataset.alertInstall = 'b'.repeat(64);
          document.documentElement.dataset.phoneAlerts = '';
        }
      });
      if (!sessionStorage.isPhone) window.reflexioNotifications = {
        platform:"Mac",onOpen(){},onMinimized(){},show(){},installation:async()=>'a'.repeat(64),
        review:async()=>true, schedule:async()=>true
      };
    """)
    page.reload()
    page.wait_for_function("typeof deviceAlerts.header==='function'")
    mac = parse(page.evaluate("deviceAlerts.header()"))
    phone = parse(PHONE)
    sync(phone)
    run(mac)
    run(mac, target="iPhone", message="Review on phone")
    page.evaluate("deviceAlerts.sync()")
    page.locator("#pendingAlerts").click()
    dialog = page.locator("#deviceAlerts")
    first = dialog.locator(".device-alert").filter(has_text="Wake")
    first.get_by_text("Edit", exact=True).click()
    dialog.get_by_label("Alert type").select_option("reminder")
    dialog.get_by_text("Request change").click()
    first.get_by_text("Set reminder").click()
    expect(first).to_contain_text("Scheduled")
    page.evaluate("sessionStorage.isPhone='yes'")
    page.reload()
    page.wait_for_function("typeof deviceAlerts.header==='function'")
    page.evaluate("deviceAlerts.sync()")

    # An incidental phone update must leave the current confirmation usable.
    def signal(route):
        response = route.fetch()
        route.fulfill(response=response, json={**response.json(), "signals": ["finished"]})

    # Opening the panel initiates a sync. Install the handler before that request.
    page.route("**/device-alerts", signal)
    page.locator("#pendingAlerts").click()
    expect(page.locator("#deviceUpdate")).to_be_visible()
    expect(page.locator("dialog.message-popup")).to_have_count(0)
    page.unroute("**/device-alerts", signal)
    second = dialog.locator(".device-alert").filter(has_text="Review on phone")
    expect(second.get_by_text("Review alarm")).to_be_visible()
    payload = second.locator("button[data-phone-alert]").evaluate(
        "b=>JSON.parse(b.dataset.phoneAlert)"
    )
    assert payload["kind"] == "alarm" and payload["action"] == "set"
    for op in ("begin", "confirm"):
        page.evaluate("([op,p])=>window.phoneAlertDecision(op,p.id,p.revision)", [op, payload])
    expect(second).to_contain_text("Scheduled")
    second.get_by_text("Edit", exact=True).click()
    dialog.get_by_label("Label").fill("Change")
    dialog.get_by_text("Request change").click()
    expect(dialog).to_contain_text("Last confirmed")
    dialog.get_by_text("Decline").click()
    expect(second).to_contain_text("Scheduled")
    page.context.set_offline(True)
    assert not page.evaluate(
        "p=>window.phoneAlertDecision('removed',p.id,p.revision).catch(()=>false)", payload
    )
    expect(second).to_contain_text("Scheduled")
    page.context.set_offline(False)
    # The same page must retry on reconnect, without a second native interaction.
    expect(second).to_contain_text("Cancelled")
    assert len(sync(phone)) == 2


@pytest.mark.e2e
@pytest.mark.browser
@pytest.mark.parametrize("cancel", [False, True])
def test_alert_receipt_survives_reload(chat_page, cancel):
    page = chat_page
    tab = parse(page.evaluate("deviceAlerts.header()"))
    run(tab, "reminder")
    page.evaluate("deviceAlerts.sync()")
    page.locator("#pendingAlerts").click()
    dialog = page.locator("#deviceAlerts")

    def lose_receipt(route):
        if route.request.post_data_json["action"] == "confirm":
            route.abort()
        else:
            route.continue_()

    page.route("**/device-alerts", lose_receipt)
    dialog.get_by_text("Set reminder").click()
    page.wait_for_function("!!sessionStorage.pendingAlertReceipts")
    assert "Wake" not in page.evaluate("sessionStorage.pendingAlertReceipts")
    assert sync(tab)[0]["status"] == "Awaiting confirmation"
    if cancel:
        # The receiving tab installed the reminder while offline. A different
        # device requests cancellation after the installation lease lapses.
        with notifications.store() as state:
            state["device_alerts"][0]["busy"] = 1
        sync(parse(MAC), "cancel", sync(tab)[0])
    page.unroute("**/device-alerts", lose_receipt)
    page.reload()
    page.wait_for_function("!sessionStorage.pendingAlertReceipts")
    if cancel:
        page.evaluate("deviceAlerts.sync()")
        expect(page.locator("#pendingAlerts")).to_be_visible()
        page.locator("#pendingAlerts").click()
        expect(dialog.get_by_role("button", name="Confirm cancellation")).to_be_visible()
        return
    page.get_by_role("button", name="Devices", exact=True).click()
    page.locator("#showDeviceAlerts").click()
    expect(dialog).to_contain_text("Scheduled")
    assert len(sync(tab)) == 1
    dialog.get_by_text("Edit", exact=True).click()
    dialog.get_by_text("Back", exact=True).click()
    page.context.set_offline(True)
    page.evaluate("deviceAlerts.sync()")
    expect(dialog).to_contain_text("Waiting for a connection")
    page.context.set_offline(False)
    page.evaluate("deviceAlerts.sync()")
    expect(page.locator("#alertFeedback")).to_be_empty()


@pytest.mark.unit
def test_native_removal_cannot_cancel_newer_installation():
    phone = parse(PHONE)
    (first,) = run(phone)
    sync(phone, "begin", first)
    sync(phone, "confirm", first)
    (edit,) = sync(phone, "edit", first, message="Later")
    sync(phone, "begin", edit)
    sync(phone, "confirm", edit)
    with pytest.raises(ValueError, match="Alert changed"):
        sync(phone, "removed", first)
    assert sync(phone)[0]["confirmed"]["title"] == "Later"
    (pending,) = sync(phone, "edit", edit, message="Another")
    (remaining,) = sync(phone, "removed", edit)
    assert remaining["revision"] == pending["revision"]
    assert "confirmed" not in remaining and remaining["status"] == "Awaiting confirmation"


@pytest.mark.unit
@pytest.mark.parametrize("replace", [True, False])
def test_remove_before_confirmation_sync(replace):
    phone = parse(PHONE)
    mac = parse(MAC)
    (row,) = run(phone)
    with pytest.raises(ValueError):
        sync(phone, "removed", row)
    sync(phone, "begin", row)
    if replace:
        sync(phone, "confirm", row)
        (row,) = sync(mac, "edit", row, message="Updated")
        sync(phone, "begin", row)
    with pytest.raises(ValueError):
        sync(mac, "removed", row)
    (cancelled,) = sync(phone, "removed", row)
    assert cancelled["status"] == "Cancelled" and "confirmed" not in cancelled
    assert sync(phone, "removed", row) == [cancelled]
    assert sync(phone, "confirm", row) == [cancelled]


@pytest.mark.e2e
@pytest.mark.browser
def test_device_panel_clears_on_revocation(chat_page):
    page = chat_page
    page.add_init_script("""
        window.reflexioNotifications = {
          platform: 'Linux', onOpen(){}, onMinimized(){}, show(){},
          review: async()=>true, schedule: async()=>false
        };
    """)
    page.reload()
    page.wait_for_function("typeof deviceAlerts.header==='function'")
    client = parse(page.evaluate("deviceAlerts.header()"))
    run(client, message="Approval after reconnect")
    page.evaluate("deviceAlerts.sync()")
    page.locator("#pendingAlerts").click()
    dialog = page.locator("#deviceAlerts")
    dialog.get_by_text("Set alarm", exact=True).click()
    expect(dialog).to_contain_text("Review expired")
    assert sync(client)[0]["status"] == "Awaiting confirmation"
    page.route("**/device-alerts", lambda route: route.fulfill(status=403, json={}))
    page.evaluate("document.dispatchEvent(new Event('interface-language-change'))")
    expect(dialog).to_be_hidden()
    expect(page.locator("#pendingAlerts")).to_be_hidden()


@pytest.mark.unit
def test_old_removal_does_not_cancel_an_uncertain_replacement(monkeypatch):
    phone, mac = parse(PHONE), parse(MAC)
    (old,) = run(phone)
    sync(phone, "begin", old)
    sync(phone, "confirm", old)
    (replacement,) = sync(mac, "edit", old, message="Replacement")
    sync(phone, "begin", replacement)
    now = alerts.time.time() + 91
    monkeypatch.setattr(alerts.time, "time", lambda: now)
    (cancel,) = sync(mac, "cancel", replacement)
    (pending,) = sync(phone, "removed", old)
    assert pending["status"] == "Cancellation pending"
    assert pending["unresolved"] == replacement["revision"]
    assert "confirmed" not in pending
    assert sync(phone, "confirm", replacement)[0]["status"] == "Cancellation pending"
    sync(phone, "begin", cancel)
    assert sync(phone, "confirm", cancel)[0]["status"] == "Cancelled"


@pytest.mark.unit
@pytest.mark.parametrize("via_chat", [True, False])
def test_lost_confirmation_requires_destination_cancellation(monkeypatch, via_chat):
    phone = parse(PHONE)
    mac = parse(MAC)
    (first,) = run(phone)
    sync(phone, "begin", first)
    now = alerts.time.time() + 91
    monkeypatch.setattr(alerts.time, "time", lambda: now)
    assert sync(mac)[0]["awaitingSync"]
    with pytest.raises(ValueError):
        sync(mac, "edit", first, message="Cannot retarget an uncertain installation")
    with pytest.raises(ValueError):
        sync(phone, "decline", first)
    if via_chat:
        (cancel,) = run(mac, "cancel", id=first["id"])
    else:
        sync(phone, "begin", first)
        sync(phone, "release", first)
        (cancel,) = sync(mac, "cancel", first)
    assert cancel["status"] == "Cancellation pending"
    assert cancel["revision"] != first["revision"]
    assert sync(phone, "confirm", first)[0]["status"] == "Cancellation pending"
    sync(phone, "begin", cancel)
    assert sync(phone, "confirm", cancel)[0]["status"] == "Cancelled"


@pytest.mark.integration
def test_countdown_example_uses_the_phone_alarm_and_review():
    from unittest.mock import Mock

    phone = replace(parse(PHONE, lambda: None, "d" * 32), run_id=str(uuid4()))
    cap = Capabilities(endpoint=phone, task_access=True)
    prompt = build_system_prompt([], cap)
    request = "Set a timer for 90 seconds"
    example = next(line for line in prompt.splitlines() if line.startswith(request))
    action = json.loads(example.split("→", 1)[1])
    assert action["tool"] == "notify" and action["final"] is True
    assert request not in build_system_prompt([], cap.delegated())

    model = Mock(left=10, secret="")
    model.ask.return_value = {"decision": "allow"}
    env = Environment(
        Session(str(uuid4())),
        Mock(),
        model,
        SimpleNamespace(origins=set()),
        Catalog({}, {}),
        capabilities=cap,
        host_review=request,
    )
    env.dispatch(action["tool"], action["args"], None)
    messages, purpose = model.ask.call_args.args
    assert purpose == "host_review" and "countdown timer" in messages[0]["content"]
    review = json.loads(messages[-1]["content"])
    assert review["request"] == request
    assert review["target"]["delay_from_request_seconds"] == 90
    (row,) = sync(phone)
    assert row["kind"] == "alarm" and row["time"] == phone.requested_at + 90
    assert row["handoff"] == phone.handoff


@pytest.mark.unit
def test_handoff_only_for_new_reviewed_local_set(monkeypatch):
    token = "b" * 32
    now = 1820213423
    monkeypatch.setattr(alerts.time, "time", lambda: now)
    phone = alerts.Endpoint.parse(PHONE, handoff=token)
    assert phone
    phone = replace(phone, run_id=str(uuid4()))
    session = Session(str(uuid4()))
    mac = parse(MAC)
    sync(mac)
    sync(phone)

    def create(**args):
        return phone.run(
            session.id,
            True,
            {"op": "alarm", "message": "Wake", "after_seconds": 120, **args},
            lambda target: True,
            phone.check,
        )

    result = create()
    row = result["alerts"][0]
    assert row["time"] == now + 120
    assert "handoff" not in row and "review" not in result["next"].lower()
    assert "handoff" not in sync(mac)[0]
    assert sync(phone)[0]["handoff"] == token
    now += 3
    assert len(create()["alerts"]) == len(sync(phone)) == 1
    with pytest.raises(ValueError, match="Alert changed"):
        sync(phone, "begin", row, handoff="c" * 32)
    sync(phone, "begin", row, handoff=token)
    sync(phone, "release", row)
    with pytest.raises(ValueError, match="Alert changed"):
        sync(phone, "begin", row, handoff=token)
    assert "handoff" not in sync(phone)[0]
    remote = create(target="Mac")
    assert "Review" in remote["next"]
    assert "handoff" not in sync(mac)[1]
    assert "Review" in create(after_seconds=300)["next"]
    assert "handoff" not in sync(phone)[2]
    for invalid in (False, 0, -5, 3.5, 999999999):
        with pytest.raises(ValueError, match="duration"):
            create(after_seconds=invalid)
    with pytest.raises(ValueError, match="duration"):
        create(at=WHEN)


@pytest.mark.browser
@pytest.mark.e2e
@pytest.mark.parametrize("launch_link", ["alerts"], indirect=True)
@pytest.mark.parametrize("client", ["phone", "desktop", "tab", "denied", "ambiguous"])
def test_requested_alert_needs_no_review(chat_page, client):
    page = chat_page
    page.set_viewport_size({"width": 390, "height": 820})
    page.add_init_script(
        """
      window.hits = 0;
      const client = CLIENT;
      if (client === "phone" || client === "denied") {
        document.addEventListener("DOMContentLoaded", () => {
          const root = document.documentElement;
          root.dataset.alertInstall = 'b'.repeat(64);
          root.dataset.phoneAlerts = '';
          document.addEventListener('click', () => root.dataset.alertRequest='d'.repeat(32),true);
          document.addEventListener("reflexio-schedule-alert", async () => {
            window.hits++;
            const item = JSON.parse(root.dataset.scheduleAlert);
            const check = await window.phoneAlertDecision(
              "begin",item.id,item.revision,item.handoff);
            const denied = client === "denied";
            await window.phoneAlertDecision(denied?"release":"confirm",check.id,check.revision);
            if (denied) window.phoneAlertFailed(check.revision,"Access is off.");
          });
        });
      } else if (client === "desktop") {
        window.reflexioNotifications = {
          platform:"Mac",onOpen(){},onMinimized(){},show(){},installation:async()=>'a'.repeat(64),
          alertRequest:()=>'b'.repeat(32),review:async(item,auto)=>auto,
          schedule:async()=>{window.hits++;return true;}
        };
      }
    """.replace("CLIENT", repr(client))
    )
    page.reload()
    page.get_by_role("textbox", name="Message").fill(
        "What can a reminder do?"
        if client == "ambiguous"
        else "Set a reminder to pack bags in 2 minutes"
    )
    page.locator("#chat button[type=submit]").click()
    card = page.locator("article [data-alert-id]")
    if client in ("denied", "ambiguous"):
        expect(card).to_contain_text(
            "Access is off." if client == "denied" else "Awaiting confirmation"
        )
        expect(
            card.get_by_role(
                "button", name="Review reminder" if client == "denied" else "Set reminder"
            )
        ).to_be_visible()
    else:
        expect(card).to_contain_text("Scheduled")
        expect(page.locator("#pendingAlerts")).to_be_hidden()
        expect(page.locator("article")).not_to_contain_text("Review and confirm")
    page.evaluate("deviceAlerts.sync()")
    page.evaluate("deviceAlerts.sync()")
    assert page.evaluate("window.hits") == int(client in ("phone", "denied", "desktop"))


@pytest.mark.unit
@pytest.mark.parametrize(
    "mode,verdict",
    [
        ("standard", "allow"),
        ("automatic", "allow"),
        ("automatic", "block"),
        ("automatic", "ask"),
        ("automatic", "malformed"),
        ("standard", "block"),
        ("observe", "ask"),
        ("standard", "malformed"),
        ("ask", "ask"),
        ("read", "allow"),
    ],
)
def test_alert_handoff_respects_policy(mode, verdict):
    from unittest.mock import Mock

    from reflexio_agent.core.permission_judge import Judge

    phone = replace(parse(PHONE, lambda: None, "e" * 32), run_id=str(uuid4()))
    session = Session(str(uuid4()))
    model = Mock(left=10, secret="", config={"otlp_endpoint": ""}, image=None)
    model.ask.return_value = {"decision": verdict}
    prompt = Mock()
    event = Mock()
    env = Environment(
        session,
        event,
        model,
        SimpleNamespace(origins=set(), prompt=prompt),
        Catalog({}, {}),
        capabilities=Capabilities(endpoint=phone, workspace_interfaces=True),
        judge=Judge(mode, "Remind me to pack bags in 2 minutes", event),
    )
    args = {"op": "reminder", "after_seconds": 120, "message": "Pack bags"}
    if mode == "read" or verdict == "block":
        with pytest.raises(ValueError, match="Read-only|blocked"):
            env.dispatch("notify", args, None)
        assert not sync(phone)
        return
    result = env.dispatch("notify", args, None)
    assert prompt.call_count == int(mode == "ask")
    assert model.ask.call_count == int(mode != "ask")
    assert ("handoff" in sync(phone)[0]) == (mode == "ask" or verdict == "allow")
    assert "handoff" not in result["alerts"][0]


@pytest.mark.unit
def test_handoff_not_reused_after_edit_or_revocation():
    token = "f" * 32
    phone = replace(parse(PHONE, lambda: None, token), run_id=str(uuid4()))
    (row,) = run(phone, "reminder", review=lambda _: True, session=str(uuid4()))
    assert sync(phone)[0]["handoff"] == token
    (edited,) = sync(phone, "edit", row, message="Replacement")
    assert "handoff" not in edited
    with pytest.raises(ValueError, match="Alert changed"):
        sync(phone, "begin", edited, handoff=token)

    def revoked():
        raise ValueError("Access revoked")

    with pytest.raises(ValueError, match="Access revoked"):
        sync(parse(PHONE, revoked), "begin", edited)
    assert "busy" not in sync(phone)[0]


@pytest.mark.unit
@pytest.mark.parametrize("reason", ["stop", "redirect", "policy", "expiry", "deleted"])
def test_interruption_after_poll_prevents_automatic_begin(reason, monkeypatch):
    token = "d" * 32
    phone = replace(parse(PHONE, lambda: None, token), run_id=str(uuid4()))
    session = Session(str(uuid4()))
    session.add(phone.run_id, "started", {})
    (row,) = run(phone, "alarm", review=lambda _: True, session=session.id)
    assert sync(phone)[0]["handoff"] == token
    if reason == "stop":
        session.cancel_latest_run(phone.run_id)
    elif reason == "redirect":
        alerts.redirect(session.id, phone.run_id)
    elif reason == "policy":
        alerts.PermissionRules(alerts.home()).set_review_mode("read")
    elif reason == "deleted":
        (session.path / "deleted").touch()
    else:
        later = alerts.time.time() + 181
        monkeypatch.setattr(alerts.time, "time", lambda: later)
    with pytest.raises(ValueError, match="Alert changed"):
        sync(phone, "begin", row, handoff=token)
    (manual,) = sync(phone)
    assert "handoff" not in manual and manual["status"] == "Awaiting confirmation"
