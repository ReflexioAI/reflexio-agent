import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


def test_outage_pauses_polling_and_preserves_draft(chat_page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Keep this draft")
    status = page.locator("#connectionStatus")
    page.route("**/sidebar*", lambda route: route.abort())
    page.route("**/models", lambda route: route.fulfill(status=503))
    attempts = []
    page.on("request", lambda req: attempts.append(req.url.split("/")[-1]))
    with page.expect_response("**/models"):
        page.evaluate("refreshSidebar()")
    expect(status).to_be_visible(timeout=4500)
    draft.press("Enter")
    page.locator("#sidebarSettings").click()
    expect(status).to_be_visible()
    page.evaluate("showChat()")
    expect(status).to_be_visible()

    assert "send" not in attempts
    assert all(path == "models" for path in attempts[attempts.index("models") :])
    expect(draft).to_have_value("Keep this draft")
    page.unroute("**/sidebar*")
    page.unroute("**/models")
    status.get_by_role("button").click()
    expect(status).to_be_hidden()
    expect(draft).to_have_value("Keep this draft")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Offline demo")


def test_lost_send_reply_is_never_replayed(chat_page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    calls = []

    def lose_reply(route):
        calls.append(route.fetch().status)
        route.abort()

    page.route("**/send", lose_reply)
    draft.fill("One delivery")
    draft.press("Enter")
    expect(page.locator(".message-popup")).to_contain_text("Delivery uncertain")
    expect(page.locator("#connectionStatus")).to_be_hidden()
    expect(draft).to_have_value("One delivery")
    expect(page.locator("#sidebar")).to_contain_text("One delivery")
    assert calls == [200]


def test_rejection_during_outage_is_definitive(chat_page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    page.route("**/models", lambda route: route.fulfill(status=503))

    def reject(route):
        page.evaluate("connection.lost()")
        route.fulfill(status=400, json={"error": "Message rejected"})

    page.route("**/send", reject)
    draft.fill("Keep this")
    draft.press("Enter")
    expect(page.locator(".message-popup")).to_contain_text("Message rejected")
    expect(draft).to_have_value("Keep this")


def test_recovery_clock_sleeps_and_backs_off(chat_page):
    page = chat_page
    page.route(
        "**/clock-test",
        lambda route: route.fulfill(
            content_type="text/html", body='<script src="/assets/connectivity.js"></script>'
        ),
    )
    page.goto(page.evaluate("location.origin") + "/clock-test")
    assert page.evaluate("""async () => {
        let delay, probes = 0, restored = 0, now = 0;
        Date.now = () => now;
        Math.random = () => .5;
        window.setTimeout = (_, ms) => { delay = ms; return 1; };
        window.clearTimeout = () => { delay = 0; };
        const clock = window.connectionRecovery({
            probe: async () => ++probes === 8,
            changed() {}, restored() { restored++; }
        });
        clock.lost();
        clock.lost();
        const delays = [delay];
        for (let i = 0; i < 7; i++) {
            if (i === 5) now = 300000;
            if (i === 6) now = 1800000;
            await clock.retry();
            delays.push(delay);
        }
        clock.minimize(true);
        await clock.retry();
        delays.push(delay, probes);
        clock.minimize(false);
        clock.wake();
        await Promise.resolve();
        delays.push(probes, restored, clock.offline);
        return delays;
    }""") == [1000, 2000, 4000, 8000, 16000, 30000, 120000, 300000, 0, 7, 8, 1, False]


@pytest.mark.parametrize("text", ["Keep this draft", "/summarize", "/extract", "/tune"])
def test_one_status_while_sending_and_reconnecting(chat_page, text):
    page = chat_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.route("**/models", lambda route: route.fulfill(status=503))
    # Hold the write while a separate read detects an outage.
    page.evaluate("""() => {
        const send = window.fetch;
        window.fetch = (url, options) => url === "/send" ?
            new Promise((resolve, reject) => { window.drop = () => reject(new TypeError()); })
            : send(url, options);
    }""")
    draft = page.locator("#chat textarea")
    draft.fill(text)
    draft.press("Enter")
    page.wait_for_function("!!window.drop")
    progress = page.locator("#runActivity:visible, #commandPending:visible")
    expect(progress).to_have_count(1)
    if text.startswith("/"):
        expect(progress).to_contain_text(text)
    page.evaluate("connection.lost()")
    status = page.locator("#connectionStatus")
    expect(status).to_be_visible()
    expect(progress).to_have_count(0)
    expect(page.locator("article section[data-kind=user]")).to_be_hidden()
    expect(status.get_by_role("button", name="Try again")).to_be_visible()
    page.evaluate("drop()")
    expect(page.locator(".message-popup")).to_contain_text("Delivery uncertain")
    expect(draft).to_have_value(text)
