import re

import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


@pytest.mark.parametrize("leave_chat", [False, True])
def test_generated_title_refreshes_chat_and_sidebar(chat_page, tmp_path, monkeypatch, leave_chat):
    from reflexio_agent.core.sessions import Session, write_title

    page = chat_page
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    message = page.get_by_role("textbox", name="Message")
    message.fill("Help me set up a CSV workflow")
    message.press("Enter")
    expect(page.locator(".session-link")).to_have_text("Help me set up a CSV workflow")
    expect(page.locator("section[data-kind=assistant]")).to_contain_text("Offline demo")

    session = Session(page.evaluate("localStorage.session"))
    if leave_chat:
        page.locator("#newChat").click()
        expect(page.locator("#chatTitle")).to_be_empty()
        page.locator(".session-link").focus()
    else:
        session.add("follow-up", "started", {})
    write_title(session.path, "CSV workflow setup")

    expect(page.locator(".session-link")).to_have_text("CSV workflow setup")
    if leave_chat:
        expect(page.locator(".session-link")).to_be_focused()
        page.locator(".session-link").click()
    expect(page.locator("#chatTitle")).to_have_text("CSV workflow setup")


@pytest.mark.parametrize("launch_link", ["permissions"], indirect=True)
def test_settings_manage_saved_app_and_chrome_permissions(chat_page: Page):
    page = chat_page

    def ask(text):
        message = page.get_by_role("textbox", name="Message")
        message.fill(text)
        message.press("Enter")

    page.get_by_role("button", name="Open settings").click()
    page.get_by_role("button", name="Computer Use").click()
    search = page.get_by_role("searchbox", name="Search apps")
    expect(page.locator("#appPermissions .app-rule:visible")).to_have_count(0)
    search.fill("calc")
    calculator = page.get_by_role("radiogroup", name="Calculator permission")
    calculator.get_by_role("radio", name="Allow").check()
    expect(page.locator("#appPermissionsStatus")).to_have_text("Permission saved.")
    page.get_by_role("button", name="Back to chat").click()
    ask("app Calculator")
    replies = page.get_by_label("Assistant reply").filter(has_text="Approved Calculator")
    expect(replies).to_have_count(1)
    ask("app Calculator")
    expect(replies).to_have_count(2)
    ask("chrome https://example.com")
    page.get_by_role("button", name="Always allow this site").click()
    expect(page.get_by_text("Approved https://example.com", exact=True)).to_be_visible()

    page.get_by_role("button", name="Open settings").click()
    page.get_by_role("button", name="Computer Use").click()
    expect(page.get_by_text("App control", exact=True)).to_be_visible()
    app = page.get_by_role("radiogroup", name="Calculator permission", exact=True)
    expect(app.get_by_role("radio", name="Allow")).to_be_checked()
    expect(page.get_by_text("Opens without asking")).to_be_visible()
    reset = page.get_by_role("button", name="Reset app rules")
    expect(reset).to_be_visible()
    reset.click()
    expect(page.locator("#appPermissionsStatus")).to_have_text("Access reset.")
    expect(app.get_by_role("radio", name="Ask")).to_be_checked()
    expect(reset).to_be_hidden()
    page.route(
        "**/access-rules",
        lambda route: route.fulfill(status=503, json={"error": "Host unavailable."}),
        times=1,
    )
    app.get_by_role("radio", name="Block").click()
    expect(page.locator("#appPermissionsStatus")).to_have_text("Host unavailable.")
    expect(app.get_by_role("radio", name="Ask")).to_be_checked()
    expect(page.get_by_text("Never opens")).to_have_count(0)
    app.get_by_role("radio", name="Block").check()
    expect(app.get_by_role("radio", name="Block")).to_be_checked()
    expect(app.get_by_role("radio", name="Block")).to_be_focused()
    expect(page.get_by_text("Never opens")).to_be_visible()

    # Resets save one app at a time: when one fails, the list shows what the host kept.
    search.fill("cal")
    calendar = page.get_by_role("radiogroup", name="Calendar permission", exact=True)
    calendar.get_by_role("radio", name="Allow").check()
    expect(calendar.get_by_role("radio", name="Allow")).to_be_checked()

    def fail_calendar_reset(route):
        if route.request.post_data_json.get("target") == "Calendar":
            route.fulfill(status=503, json={"error": "Host unavailable."})
        else:
            route.continue_()

    page.route("**/access-rules", fail_calendar_reset)
    reset.click()
    expect(page.locator("#appPermissionsStatus")).to_have_text(
        "Could not reset access for Calendar. Host unavailable."
    )
    expect(app.get_by_role("radio", name="Ask")).to_be_checked()
    expect(calendar.get_by_role("radio", name="Allow")).to_be_checked()
    expect(reset).to_be_visible()
    page.unroute("**/access-rules", fail_calendar_reset)
    app.get_by_role("radio", name="Block").check()
    expect(app.get_by_role("radio", name="Block")).to_be_checked()
    calendar.get_by_role("radio", name="Ask").check()
    expect(calendar.get_by_role("radio", name="Ask")).to_be_checked()
    page.get_by_role("button", name="Browser", exact=True).click()
    site = page.get_by_role("combobox", name="https://example.com permission")
    expect(site).to_have_value("allow")
    expect(page.locator("#siteDecision")).to_be_hidden()
    expect(page.locator("#addSiteRule button")).to_be_hidden()
    page.locator("#siteOrigin").fill("https://example.com")
    for width in (390, 1280):
        page.set_viewport_size({"width": width, "height": 800})
        assert page.locator("#sitePermissionsCard select").evaluate_all("""controls => {
          const styles = controls.map(control => {
            const box = control.getBoundingClientRect();
            const style = getComputedStyle(control);
            return [box.left, box.width, box.height, style.font, style.borderRadius,
              style.padding, style.border];
          });
          const unique = new Set(styles.map(row => JSON.stringify(row)));
          return styles.length === 3 && unique.size === 1 &&
            controls.every(control => getComputedStyle(control).fontWeight === "400");
        }""")
    site.select_option("default")
    expect(site).to_have_count(0)
    page.get_by_label("Website", exact=True).fill("https://example.com")
    permission = page.get_by_label("Permission", exact=True)
    permission.select_option("block")
    page.get_by_role("button", name="Add rule").click()
    expect(site).to_have_value("block")
    expect(page.locator("#siteDecision")).to_be_hidden()
    default = page.get_by_role("combobox", name="Default browsing policy")
    expect(default).to_have_value("ask")
    default.select_option("allow")
    expect(default).to_have_value("allow")
    page.get_by_label("Website", exact=True).fill("https://ask.example")
    expect(permission).to_have_value("ask")
    page.get_by_role("button", name="Add rule").click()
    expect(page.get_by_role("combobox", name="https://ask.example permission")).to_have_value("ask")
    page.get_by_role("button", name="Back to chat").click()
    ask("app Calculator")
    expect(page.get_by_text("Calculator is blocked in Computer Use settings.")).to_be_visible()
    ask("chrome https://example.com")
    replies = page.get_by_role("region", name="Assistant reply")
    expect(
        replies.get_by_text("Chrome website blocked in Settings: https://example.com")
    ).to_be_visible()
    ask("chrome https://unlisted.example")
    expect(page.get_by_text("Approved https://unlisted.example", exact=True)).to_be_visible()
    ask("chrome https://ask.example")
    conversation = page.get_by_role("button", name="Allow for this conversation")
    conversation.click()
    approved = page.get_by_label("Assistant reply").filter(has_text="Approved https://ask.example")
    expect(approved).to_have_count(1)
    ask("chrome https://ask.example")
    expect(approved).to_have_count(2)
    page.get_by_role("button", name="New chat", exact=True).click()
    ask("chrome https://ask.example")
    expect(conversation).to_be_visible()
    page.get_by_role("button", name="Open settings").click()
    page.get_by_role("button", name="Browser", exact=True).click()
    blocked_site = page.get_by_role("combobox", name="https://ask.example permission")
    blocked_site.select_option("block")
    expect(blocked_site).to_have_value("block")
    page.get_by_role("button", name="Back to chat").click()
    expect(
        replies.get_by_text("Chrome website blocked in Settings: https://ask.example")
    ).to_be_visible()
    expect(conversation).to_have_count(0)


def test_devices_navigation_preserves_chat_and_resolves_skills(chat_page: Page):
    page = chat_page
    page.route(
        "**/skills",
        lambda route: route.fulfill(
            json=[
                {"name": "devices", "description": "Inventory"},
                {"name": "setup", "description": "Configure my toolkit"},
                {"name": "dev", "description": "Development"},
            ]
        ),
    )
    draft = page.locator("#chat textarea")
    draft.fill("Keep this")
    expect(page.locator("#agentHost")).to_be_hidden()
    page.locator("#sidebarToggle").click()
    expect(page.locator("#agentHost")).to_be_visible()
    page.locator("#agentHost").click()
    expect(page.locator("#devicesPage #machineStatus")).to_have_text("Connected")
    page.get_by_role("button", name="Account menu").click()
    expect(page.locator("#accountMenu #chatModel")).to_have_count(0)
    expect(page.locator("#devicesPage #chatModel")).to_be_visible()
    page.keyboard.press("Escape")
    page.locator("#back").click()
    expect(page.locator("#agentHost")).to_be_focused()
    page.keyboard.press("Control+k")
    query = page.locator("#searchQuery")
    query.fill("agent details")
    result = page.get_by_role("option")
    expect(result).to_have_count(1)
    expect(result).to_contain_text("Devices")
    result.click()
    expect(page.locator("#devicesPage")).to_be_visible()
    page.locator("#back").click()
    expect(draft).to_have_value("Keep this")
    page.keyboard.press("Control+k")
    query.fill("open settings")
    query.press("Enter")
    expect(page.locator("#devicesPage")).to_be_visible()
    page.locator("#back").click()
    draft.fill("/")
    menu = page.get_by_role("listbox", name="Chat commands")
    expect(menu.get_by_role("option", name="/skill:devices", exact=True)).to_be_visible()
    expect(menu.get_by_role("option", name="/skill:setup", exact=True)).to_be_visible()
    menu.get_by_role("option", name="/devices", exact=True).click()
    expect(page.locator("#devicesPage")).to_be_visible()
    page.locator("#back").click()
    expect(draft).to_have_value("")
    page.keyboard.press("Control+k")
    query.fill("/dev")
    expect(page.locator("#searchResults [aria-selected=true]")).to_have_attribute(
        "data-id", "command:/dev"
    )
    query.press("Enter")
    expect(draft).to_have_value("/dev ")
    draft.fill("/de")
    draft.press("v")
    expect(menu.get_by_role("option", selected=True)).to_have_text("/dev")
    with page.expect_request("**/send") as request:
        draft.press("Enter")
    message = request.value.post_data_json
    assert isinstance(message, dict) and message["text"] == "/dev"
    expect(page.locator("#devicesPage")).to_be_hidden()


def test_exact_skill_before_discovery_finishes(chat_page: Page):
    pending = []
    chat_page.route("**/skills", lambda route: pending.append(route))
    draft = chat_page.locator("#chat textarea")
    with chat_page.expect_request("**/skills"):
        draft.fill("/s")
    draft.press("ArrowDown")
    draft.press("Enter")
    pending.pop().fulfill(json=[{"name": "s", "description": "Short skill"}])
    expect(draft).to_have_value("/summarize")
    with chat_page.expect_request("**/skills"):
        draft.fill("/dev")
    draft.press("Enter")
    expect(chat_page.locator("#devicesPage")).to_be_hidden()
    with chat_page.expect_request("**/send") as request:
        pending.pop().fulfill(json=[{"name": "dev", "description": "Development"}])
    message = request.value.post_data_json
    assert isinstance(message, dict) and message["text"] == "/dev"


def test_search_waits_for_exact_skill_ahead_of_chat(chat_page: Page):
    pending = []
    chat_page.route("**/skills", lambda route: pending.append(route))
    chat_page.route(
        "**/search?*",
        lambda route: route.fulfill(json=[{"id": "other", "title": "/dev notes"}]),
    )
    with chat_page.expect_request("**/skills"):
        chat_page.locator("#openSearch").click()
    query = chat_page.locator("#searchQuery")
    query.fill("/dev")
    results = chat_page.get_by_role("listbox", name="Search results")
    expect(results.get_by_role("option", selected=True)).to_contain_text("/dev notes")
    query.press("Enter")
    pending.pop().fulfill(json=[{"name": "dev", "description": "Development"}])
    expect(chat_page.locator("#chat textarea")).to_have_value("/dev ")


def test_unavailable_skills_preserve_prefix_until_explicit_choice(chat_page: Page):
    chat_page.route("**/skills", lambda route: route.abort())
    chat_page.locator("#openSearch").click()
    query = chat_page.locator("#searchQuery")
    query.fill("/dev")
    query.press("Enter")
    expect(chat_page.locator("#searchStatus")).to_contain_text("Could not load skills")
    expect(query).to_have_value("/dev")
    chat_page.route("**/skills", lambda route: route.fulfill(json=[]), times=1)
    query.press("Enter")
    expect(chat_page.locator("#devicesPage")).to_be_visible()
    chat_page.locator("#back").click()
    draft = chat_page.locator("#chat textarea")
    draft.fill("/dev")
    draft.press("Enter")
    expect(chat_page.locator("#commandDescription")).to_contain_text("Could not load skills")
    expect(draft).to_have_value("/dev")
    chat_page.route("**/skills", lambda route: route.fulfill(json=[]), times=1)
    draft.press("Enter")
    expect(chat_page.locator("#devicesPage")).to_be_visible()


def test_browser_agent_details_and_switch(chat_page: Page):
    page = chat_page
    page.route("**/host", lambda route: route.fulfill(json={"name": "Office Mac"}))
    details = page.get_by_role("button", name="Devices", exact=True)
    details.click()
    expect(page.locator("#machineName")).to_have_text("Office Mac")
    expect(page.locator("#machineStatus")).to_have_text("Connected")
    page.locator("#back").click()
    expect(page.locator("#hostDetails")).to_be_hidden()
    details.click()
    page.get_by_role("button", name="Switch agent").click()
    dialog = page.get_by_role("dialog", name="Switch agent")
    dialog.get_by_label("Agent URL").fill("http://127.0.0.1:8765/#abcd2345")
    page.route("http://127.0.0.1:8765/", lambda route: route.fulfill(body="Next agent"))
    dialog.get_by_role("button", name="Open agent").click()
    expect(page).to_have_url("http://127.0.0.1:8765/#abcd2345")


def capture_audio_chunks(page: Page):
    # Ask Chromium to emit chunks during capture. This lets the test stop as soon as
    # the real encoder has produced audio, independent of CI scheduling.
    page.evaluate("""() => {
        const start = MediaRecorder.prototype.start;
        MediaRecorder.prototype.start = function() {
            window.gotAudioChunk = false;
            this.addEventListener("dataavailable", event => {
                if (event.data.size) window.gotAudioChunk = true;
            });
            start.call(this, 100);
        };
    }""")


def test_dictation_transcribes_fake_microphone_and_preserves_draft_on_failure(chat_page: Page):
    page = chat_page
    capture_audio_chunks(page)
    responses = iter(
        [(200, {"text": "a recorded phrase"}), (503, {"error": "Speech model offline."})]
    )
    pcm_lengths = []

    def transcribe(route):
        assert route.request.headers["content-type"] == "application/octet-stream"
        # Slow runs can emit interim audio before Stop. Only final requests consume the two replies.
        if route.request.headers.get("x-reflexio-voice") == "preview":
            route.fulfill(json={"text": "interim words"})
            return
        pcm_lengths.append(len(route.request.post_data_buffer))
        status, data = next(responses)
        route.fulfill(status=status, json=data)

    page.route("**/dictation", transcribe)
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Before recording")

    def dictate():
        page.locator("#openSearch").click()
        page.locator("#searchQuery").fill("Start recording")
        page.locator("#searchResults").get_by_text("Start recording", exact=True).click()

    finish = page.get_by_role("button", name="Stop and transcribe")
    for success in (True, False):
        dictate()
        expect(finish).to_be_enabled()
        expect(page.locator("#composerStatus")).to_contain_text("Recording from")
        page.wait_for_function("() => window.gotAudioChunk")
        finish.click()
        expect(page.get_by_role("group", name="Voice recording")).to_be_hidden()
        if not success:
            expect(page.locator("#composerStatus")).to_have_text("Speech model offline.")
        expect(draft).to_have_value("Before recording a recorded phrase")
        expect(draft).to_be_focused()
    assert len(pcm_lengths) == 2 and all(n > 0 and n % 2 == 0 for n in pcm_lengths)
    dictate()
    expect(finish).to_be_enabled()
    page.locator("#sidebarToggle").click()
    page.locator("#agentHost").click()
    expect(page.locator("#captureNotice")).to_be_visible()
    expect(page.locator("#devicesPage")).to_be_hidden()
    expect(finish).to_be_enabled()
    page.locator("#sidebarToggle").click()
    page.get_by_role("button", name="Cancel dictation").click()
    expect(page.locator("#dictate")).to_be_enabled()
    expect(draft).to_have_value("Before recording a recorded phrase")
    assert len(pcm_lengths) == 2

    dictate()
    expect(finish).to_be_enabled()
    page.get_by_role("button", name="Open dashboard").click()
    page.get_by_role("button", name="Back to chat").click()
    expect(page.locator("#dictate")).to_be_enabled()
    expect(draft).to_have_value("Before recording a recorded phrase")
    assert len(pcm_lengths) == 2


def test_dictation_waits_for_a_waking_microphone_while_already_recording(chat_page: Page):
    page = chat_page
    # A waking microphone sends exact silence before real input; this one wakes on wakeMic().
    page.evaluate("""() => {
        navigator.mediaDevices.getUserMedia = async () => {
            const context = new AudioContext({sinkId: {type: "none"}});
            const tone = context.createOscillator(), gain = context.createGain();
            gain.gain.value = 0;
            window.wakeMic = () => {
                window.wokeAfter = performance.now() - window.recordingSince;
                gain.gain.value = 1;
            };
            const output = context.createMediaStreamDestination();
            tone.connect(gain).connect(output);
            tone.start();
            return output.stream;
        };
        const start = MediaRecorder.prototype.start;
        MediaRecorder.prototype.start = function(...args) {
            window.recorder = this;
            window.recordingSince = performance.now();
            new MutationObserver((_, observer) => {
                const form = document.getElementById("dictate").closest("form");
                if (!form.hasAttribute("data-listening")) return;
                window.listeningAfter = performance.now() - window.recordingSince;
                observer.disconnect();
            }).observe(document.body, {subtree: true, attributes: true});
            return start.apply(this, args);
        };
    }""")
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Hello"}))
    page.get_by_role("button", name="Start recording").click()
    finish = page.get_by_role("button", name="Stop and transcribe")
    page.wait_for_function("window.recorder?.state === 'recording'")
    # Capture is running, but the controls still say the microphone is starting.
    expect(page.locator("#voiceHint")).to_have_text("Starting microphone…")
    expect(finish).to_be_disabled()
    page.evaluate("window.wakeMic()")
    expect(finish).to_be_enabled()
    expect(page.locator("#composerStatus")).to_contain_text("Recording from")
    expect(page.locator("#voiceWave")).to_be_visible()
    woke, listening = page.evaluate("[window.wokeAfter, window.listeningAfter]")
    assert woke <= listening < 3000
    finish.click()
    expect(page.get_by_role("textbox", name="Message")).to_have_value("Hello")

    # A microphone that stays silent still lets the user record after a short wait.
    expect(page.locator("#dictate")).to_be_visible()
    page.get_by_role("textbox", name="Message").fill("")
    page.evaluate("window.listeningAfter = undefined")
    page.get_by_role("button", name="Start recording").click()
    expect(finish).to_be_enabled(timeout=6000)
    assert page.evaluate("window.listeningAfter") >= 2900
    page.get_by_role("button", name="Cancel dictation").click()


def test_shortcut_dispatch_preserves_draft_and_available_dictation_keys(chat_page: Page):
    page = chat_page
    # The logical key, not the US key position, opens search in a browser.
    page.locator("#chat textarea").dispatch_event(
        "keydown", {"key": "k", "code": "KeyV", "ctrlKey": True}
    )
    expect(page.locator("#chatSearch")).to_be_visible()
    page.add_init_script("""(() => {
        Object.defineProperty(navigator, "platform", {value: "MacIntel"});
        localStorage["shortcut.search"] = "CommandOrControl+Enter CommandOrControl+1";
        localStorage.dictationShortcut = "CommandOrControl+Shift+Space Alt+Shift+B";
        window.reflexioShortcuts = {
          async setDictation(key) {
            if (!window.available && key.includes("CommandOrControl+Shift+Space")) return false;
            window.registered = key;
            return true;
          },
          onDictation() {},
        };
    })()""")
    page.reload()
    draft = page.locator("#chat textarea")
    page.evaluate("document.querySelector('#taskEditor').show()")
    draft.fill("Do not send")
    draft.press("Meta+Enter")
    expect(page.locator("#searchQuery")).to_be_focused()
    expect(draft).to_have_value("Do not send")
    expect(page.locator("#chat article")).to_be_empty()
    page.locator("#searchQuery").fill("Toggle sidebar")
    expect(page.locator("#searchResults [role=option]").first).to_contain_text("Toggle sidebar")
    page.keyboard.press("Meta+1")
    expect(page.locator("#sidebar")).to_be_hidden()
    page.keyboard.press("Meta+,")
    page.locator("#shortcutsNav").click()
    expect(page.locator("#dictationShortcut")).to_contain_text("Unavailable")
    page.locator("#newChatShortcut").click()
    page.keyboard.press("Meta+Shift+j")
    expect(page.locator("#dictationShortcutStatus")).to_have_text("Shortcut saved.")
    reset = page.get_by_role("region", name="Dictate to Reflexio").get_by_text("Reset to default")
    reset.click()
    expect(page.locator("#dictationShortcut")).to_contain_text("Unavailable")
    assert page.evaluate("registered") == "Alt+Shift+B"
    page.evaluate("window.available = true")
    reset.click()
    expect(reset).to_be_hidden()
    assert page.evaluate("registered") == "CommandOrControl+Shift+Space"
    page.locator("#voiceNav").click()
    expect(page.locator("#dictationUsage kbd")).to_have_text(["⌘", "⇧", "Space"])


def test_shortcuts_saved_binding_wins_over_displaced_default(chat_page: Page):
    page = chat_page
    page.add_init_script("""(() => {
        Object.defineProperty(navigator, "platform", {value: "MacIntel"});
        window.reflexioShortcuts = {
          setDictation: () => new Promise(resolve => { window.readyKeys = () => resolve(true); }),
          onDictation() {},
        };
    })()""")
    page.evaluate('localStorage["shortcut.search"] = "CommandOrControl+N"')
    page.reload()
    page.keyboard.press("Meta+,")
    page.locator("#shortcutsNav").click()
    expect(page.locator("#shortcutList")).to_have_attribute("inert", "")
    page.evaluate("readyKeys()")
    expect(page.locator("#shortcutList")).not_to_have_attribute("inert", "")
    expect(page.locator("#newChatShortcut")).to_have_text("Not set")
    page.locator("#shortcutSearch").dispatch_event(
        "keydown", {"key": "n", "code": "KeyL", "metaKey": True}
    )
    expect(page.locator("#searchQuery")).to_be_focused()
    page.keyboard.press("Escape")
    page.locator("#searchShortcut").click()
    page.keyboard.press("Meta+k")
    page.evaluate("readyKeys()")
    expect(page.locator("#newChatShortcut kbd")).to_have_text(["⌘", "N"])


def test_mac_shortcuts_editor_and_sidebar(chat_page: Page):
    page = chat_page
    page.add_init_script("""(() => {
        Object.defineProperty(navigator, "platform", {value: "MacIntel"});
        window.reflexioShortcuts = {
          async setDictation(key) { window.voiceKeys = key; return true; },
          onDictation() {},
        };
    })()""")
    page.reload()
    expect(page.get_by_role("navigation", name="Conversations")).to_be_visible()
    expect(page.locator(".chat-actions #openSearch, #findInChat")).to_have_count(0)
    page.locator(".sidebar-toolbar #sidebarToggle + #openSearch").click()
    expect(page.locator("#searchQuery")).to_be_focused()
    page.keyboard.press("Escape")
    page.keyboard.press("Meta+,")
    expect(page.locator("#preferences")).to_be_visible()
    assert (
        page.locator("#preferences .settings-content").evaluate("n => n.getBoundingClientRect().y")
        > 40
    )
    page.locator("#shortcutsNav").click()
    groups = page.locator("#shortcutGroups")
    query = page.get_by_role("searchbox", name="Search shortcuts")
    groups.get_by_text("Navigation").click()
    query.fill("new chat")
    expect(page.locator("#noShortcuts")).to_be_visible()
    groups.get_by_text("All").click()
    expect(page.locator(".shortcut-row:visible")).to_have_count(1)
    query.fill("Open search")
    row = page.locator(".shortcut-row:visible")
    add = row.get_by_role("button", name="Add shortcut")
    edit = page.locator("#searchShortcut")
    add.click()
    page.keyboard.press("Meta+n")
    expect(page.locator("#dictationShortcutStatus")).to_have_text("Shortcut already in use.")
    add.click()
    page.keyboard.press("Meta+c")
    expect(page.locator("#dictationShortcutStatus")).to_contain_text("unavailable")
    page.keyboard.press("Meta+Shift+p")
    expect(row.locator(".shortcut-controls")).to_have_count(2)
    edit.click()
    page.keyboard.press("Meta+Shift+j")
    expect(edit.locator("kbd")).to_have_text(["⌘", "⇧", "J"])
    page.reload()
    for key in ["Meta+Shift+p", "Meta+Shift+j"]:
        page.keyboard.press(key)
        expect(page.locator("#searchQuery")).to_be_focused()
        page.keyboard.press("Escape")
    page.keyboard.press("Meta+k")
    expect(page.locator("#chatSearch")).to_be_hidden()
    page.keyboard.press("Meta+,")
    page.locator("#shortcutsNav").click()
    query.fill("Open search")
    row.get_by_role("button", name="Clear shortcut").last.click()
    expect(row.locator(".shortcut-controls")).to_have_count(1)
    row.get_by_text("Reset to default").click()
    expect(edit.locator("kbd")).to_have_text(["⌘", "K"])
    query.fill("")
    groups.get_by_text("Voice").click()
    add.click()
    page.keyboard.press("Meta+Shift+d")
    assert page.evaluate("voiceKeys") == [
        "CommandOrControl+Shift+Space",
        "CommandOrControl+Shift+D",
    ]
    page.set_viewport_size({"width": 390, "height": 780})
    expect(row.locator(".shortcut-controls")).to_have_count(2)
    assert page.locator("#shortcutsPage").evaluate("n => n.scrollWidth === n.clientWidth")
    page.keyboard.press("Meta+n")
    expect(page.locator("#chat textarea")).to_be_focused()
    page.keyboard.press("Meta+Shift+s")
    expect(page.locator("#sidebar")).to_be_visible()
    page.keyboard.press("Meta+Shift+o")
    expect(page.locator("#chat textarea")).to_be_focused()


def test_desktop_dictation_shortcut_saves_and_submits_only_a_fresh_message(chat_page: Page):
    page = chat_page
    expect(page.get_by_role("button", name="Keyboard shortcuts")).to_have_count(0)
    page.add_init_script("""(() => {
        Object.defineProperty(navigator, "platform", {value: "Linux x86_64"});
        window.reflexioShortcuts = {
          async setDictation(key) {
            window.requestedShortcut = key;
            return key !== "CommandOrControl+Alt+Shift+D";
          },
          onDictation(callback) { window.pressDictation = callback; },
        };
    })()""")
    page.reload()
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Find the weather"}))
    # Shortcuts are always on: dictation starts on its default binding.
    page.wait_for_function("window.requestedShortcut === 'CommandOrControl+Shift+Space'")
    page.get_by_role("button", name="Open settings").click()
    page.get_by_role("button", name="Keyboard shortcuts").click()
    recorder = page.locator("#dictationShortcut")
    keys = page.locator("#dictationShortcutKeys kbd")
    status = page.locator("#dictationShortcutStatus")
    reset = page.get_by_role("button", name="Reset to default")
    expect(keys).to_have_text(["Ctrl", "Shift", "Space"])
    expect(page.locator("#searchShortcutKeys kbd")).to_have_text(["Ctrl", "K"])
    expect(reset).to_be_hidden()

    recorder.locator("../..").get_by_role("button", name="Clear shortcut").click()
    expect(recorder).to_have_text("Not set")
    page.wait_for_function("window.requestedShortcut === ''")
    assert page.evaluate("localStorage.dictationShortcut") == ""
    expect(reset).to_be_visible()

    recorder.click()
    expect(recorder).to_have_text("Press keys…")
    recorder.press("Shift+A")
    expect(status).to_have_text("Include a modifier key such as Ctrl or Alt.")
    expect(recorder).to_have_text("Press keys…")
    recorder.press("Control+Alt+Shift+KeyD")
    expect(status).to_contain_text("unavailable")
    expect(recorder).to_have_text("Not set")

    recorder.click()
    recorder.press("Escape")
    expect(recorder).to_have_text("Not set")
    recorder.click()
    recorder.press("Control+Shift+KeyK")
    expect(status).to_have_text("Shortcut saved.")
    expect(keys).to_have_text(["Ctrl", "Shift", "K"])
    assert page.evaluate("localStorage.dictationShortcut") == "CommandOrControl+Shift+K"
    reset.click()
    expect(keys).to_have_text(["Ctrl", "Shift", "Space"])
    assert page.evaluate("localStorage.dictationShortcut") is None
    expect(reset).to_be_hidden()
    recorder.click()
    recorder.press("Control+Shift+KeyK")
    expect(keys).to_have_text(["Ctrl", "Shift", "K"])

    page.locator("#voiceNav").click()
    usage = page.locator("#dictationUsage")
    expect(usage).to_contain_text("or press")
    expect(usage.locator("kbd")).to_have_text(["Ctrl", "Shift", "K"])
    usage.get_by_role("button", name="Change").click()
    expect(page.get_by_role("main", name="Keyboard shortcuts", exact=True)).to_be_visible()
    page.reload()
    page.wait_for_function("window.requestedShortcut === 'CommandOrControl+Shift+K'")
    capture_audio_chunks(page)

    page.evaluate("window.pressDictation()")
    expect(page.get_by_role("button", name="Stop and send")).to_be_enabled()
    page.wait_for_function("window.gotAudioChunk")
    page.evaluate("window.pressDictation()")
    expect(page.get_by_label("Your message", exact=True)).to_have_text("Find the weather")
    expect(page.get_by_label("Assistant reply")).to_be_visible()

    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Existing draft")
    page.evaluate("window.pressDictation()")
    expect(page.get_by_role("button", name="Stop and transcribe")).to_be_enabled()
    page.wait_for_function("window.gotAudioChunk")
    page.evaluate("window.pressDictation()")
    expect(draft).to_have_value("Existing draft Find the weather")
    expect(page.get_by_label("Your message", exact=True)).to_have_count(1)


def test_voice_settings_explain_dictation_choose_a_microphone_and_preview(chat_page: Page):
    page = chat_page
    page.set_viewport_size({"width": 1280, "height": 800})
    page.route(
        "**/speech",
        lambda route: route.fulfill(status=503, json={"error": "Speech unavailable for preview."}),
    )
    # Chromium only names input devices after the page has used the microphone.
    page.evaluate("""async () => {
        const stream = await navigator.mediaDevices.getUserMedia({audio: true});
        stream.getTracks().forEach(track => track.stop());
    }""")
    page.get_by_role("button", name="Open settings").click()
    page.locator("#voiceNav").click()
    usage = page.locator("#dictationUsage")
    expect(usage).to_have_text(
        "Click the microphone to record. Stop to review the text before sending."
    )
    expect(usage.get_by_role("button")).to_have_count(0)
    microphone = page.get_by_role("combobox", name="Microphone")
    expect(microphone.locator("option").first).to_have_text("System default")
    expect(page.locator("#microphoneHint")).to_be_empty()
    page.evaluate("localStorage.microphone = 'unplugged-device'")
    page.get_by_role("button", name="General").click()
    page.get_by_role("button", name="Voice").click()
    expect(microphone).to_have_value("unplugged-device")
    expect(page.locator("#microphoneHint")).to_have_text(
        "That microphone isn't connected. Reflexio uses the system default until it's back."
    )
    microphone.select_option("")
    expect(microphone.locator("option")).not_to_contain_text(["Saved microphone (not connected)"])
    assert page.evaluate("localStorage.microphone") is None

    page.get_by_role("button", name="Preview voice").click()
    expect(page.locator("#previewStatus")).to_have_text("Speech unavailable for preview.")
    for field in ("microphoneInput", "speechEngine"):
        label = page.locator(f'label[for="{field}"]').bounding_box()
        control = page.locator(f"#{field}").bounding_box()
        assert label and control and label["x"] + label["width"] < control["x"]
    page.set_viewport_size({"width": 390, "height": 780})
    expect(page.get_by_role("button", name="Preview voice")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def test_microphone_permission_error_keeps_composer_usable(chat_page: Page):
    page = chat_page
    page.evaluate("""() => { navigator.mediaDevices.getUserMedia = async () => {
      throw new DOMException("Permission denied", "NotAllowedError");
    }; }""")
    page.get_by_role("button", name="Start recording").click()
    expect(page.locator("#composerStatus")).to_have_text("Allow microphone access to record.")
    page.locator("#chat textarea").fill("Hello")
    expect(page.get_by_role("button", name="Send", exact=True)).to_be_enabled()


def test_usage_reports_show_current_windows_and_recover_from_refresh_failure(chat_page: Page):
    page = chat_page
    report = {
        "provider": "openai",
        "now": 1000,
        "revision": "r1",
        "providers": [
            {
                "provider": "openai",
                "status": "ready",
                "account_name": "Work",
                "limits_observed": 900,
                "tokens_observed": 0,
                "limits": [
                    {"used": 24, "label": "Hourly", "reset": 1300},
                    {"used": 60, "label": "Weekly", "reset": 602200},
                    {"used": 99, "label": "Expired", "reset": 999},
                ],
            }
        ],
    }
    page.clock.install()
    page.route("**/usage", lambda route: route.fulfill(json=report))
    page.route("**/usage?refresh=1", lambda route: route.fulfill(json=report))
    page.reload()
    page.locator("#refreshUsage").click()
    bar = page.locator("#usageValues")
    expect(bar.get_by_label("Weekly used")).to_have_attribute("value", "60")
    expect(bar).not_to_contain_text("OpenAI")
    expect(bar).to_contain_text("6d 23h")
    expect(bar).not_to_contain_text("Expired")
    bar.get_by_label("Weekly used").click()
    expect(page.locator("#usageRows")).to_contain_text("OpenAI · Work")
    page.locator("#usageRows button").click()
    expect(page.locator("#providerDetail")).to_be_visible()
    expect(page.locator("#detailBody")).to_contain_text("5m")
    expect(page.locator("#detailBody small")).to_contain_text("Last observed")
    page.keyboard.press("Escape")
    expect(page.locator("#usagePanel")).to_be_visible()
    page.route("**/usage?refresh=1", lambda route: route.fulfill(status=503), times=1)
    page.locator("#panelRefresh").click()
    expect(page.locator("#usageRows")).to_have_text("Usage unavailable")
    page.locator("#panelRefresh").click()
    expect(page.locator("#usageRows").get_by_label("Weekly used")).to_have_attribute("value", "60")
    expect(page.locator("#usageRows")).to_contain_text("6d 23h")
    page.route("**/usage?since=r1", lambda route: route.fulfill(json={"now": 1301}))
    with page.expect_response("**/usage?since=r1"):
        page.clock.fast_forward(15000)
    expect(bar.get_by_label("Hourly used")).to_have_count(0)
    expect(bar.get_by_label("Weekly used")).to_have_attribute("value", "60")
    report["providers"] = [
        {
            "provider": "chatgpt",
            "status": "ready",
            "limits": [],
            "requests": 7,
            "refresh_status": "no_quota",
        }
    ]
    page.locator("#panelRefresh").click()
    expect(bar).to_have_text("Quota unavailable")
    expect(page.locator("#usageRows")).to_contain_text("Quota unavailable")
    page.locator("#usageRows button").click()
    expect(page.get_by_role("link", name="View plan usage")).to_be_visible()
    report["providers"].append(
        {
            "provider": "codex",
            "status": "ready",
            "account_name": "Host account",
            "provider_observed": 1400,
            "details": {
                "email": "test@example.org",
                "workspaceName": "Personal",
                "planType": "promax",
                "availableCount": 1,
                "ordinaryUsageAllowed": True,
                "resetCredits": [
                    {
                        "title": "Weekly reset",
                        "description": "One reset",
                        "status": "available",
                        "grantedAt": 1200,
                        "expiresAt": 90000,
                    }
                ],
                "groups": [
                    {"name": "Codex", "primary": True, "credits": {"balance": "5741"}},
                    {
                        "name": "Reviews",
                        "normalModelSlug": "Review",
                        "planType": "pro",
                        "limits": [{"label": "5-hour", "used": 50, "reset": 99999}],
                        "credits": {"unlimited": True},
                        "spendControlReached": False,
                        "spending": {
                            "limit": "20",
                            "used": "10",
                            "remainingPercent": 50,
                            "resetsAt": 99999,
                        },
                    },
                ],
            },
            "limits": [{"used": 8, "label": "Weekly", "reset": 602200}],
        }
    )
    page.locator("#panelRefresh").click()
    expect(bar).not_to_contain_text("Quota unavailable")
    expect(page.locator("#usageRows button")).to_have_count(1)
    expect(page.locator("#usageRows")).to_contain_text("Codex · Host account")
    page.locator("#usageRows button").click()
    detail = page.locator("#providerDetail")
    for value in ("5741", "Weekly reset", "Expires", "promax", "Resets available", "Reviews"):
        expect(detail).to_contain_text(value)
    expect(detail.get_by_label("5-hour used")).to_have_attribute("value", "50")


def test_one_time_star_invitation_after_successful_desktop_conversation(chat_page: Page):
    page = chat_page
    invitation = page.get_by_role("region", name="Support Reflexio Agent")
    expect(invitation).to_be_hidden()
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Hello desktop")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Hello desktop")
    expect(invitation).to_be_visible()
    expect(invitation.get_by_role("link")).to_have_attribute(
        "href", "https://github.com/ReflexioAI/reflexio-agent"
    )
    page.get_by_role("button", name="Dismiss star invitation").click()
    page.get_by_role("button", name="New chat", exact=True).click()
    draft.fill("Another turn")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Another turn")
    expect(invitation).to_be_hidden()


def test_attachment_picker_validates_files_and_sends_text(chat_page: Page):
    page = chat_page
    picker = page.get_by_label("Attach file")
    status = page.locator("#attachmentStatus")
    for name, mime, content, message in [
        ("empty.png", "image/png", b"", "Choose a non-empty image."),
        ("long.txt", "text/plain", b"x" * 16_001, "Choose text up to 16 KB."),
    ]:
        picker.set_input_files({"name": name, "mimeType": mime, "buffer": content})
        expect(status).to_have_text(message)
        page.get_by_role("button", name="Remove attachment").click()
        expect(status).to_be_hidden()
    picker.set_input_files({"name": "binary.txt", "mimeType": "text/plain", "buffer": b"\xff"})
    page.get_by_role("button", name="Send", exact=True).click()
    dialog = page.get_by_role("dialog", name="Message")
    expect(dialog).to_contain_text("Choose a UTF-8 text file.")
    dialog.get_by_role("button", name="Close").click()
    picker.set_input_files({"name": "notes.txt", "mimeType": "text/plain", "buffer": b"First line"})
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Read")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Your message")).to_have_text(
        re.compile(
            r"Read\s+\[Attached file ([0-9a-f]{16}): notes\.txt\]\s+First line\s+"
            r"\[End of attached file \1\]"
        )
    )


def test_profile_save_and_photo_errors_are_retryable(chat_page: Page):
    page = chat_page
    page.get_by_role("button", name="Account menu").click()
    page.route("**/appearance", lambda route: route.fulfill(status=500, json={}))
    page.get_by_role("button", name="Dark", exact=True).click()
    dialog = page.get_by_role("dialog", name="Message")
    expect(dialog).to_contain_text("Could not save appearance.")
    dialog.get_by_role("button", name="Close").click()
    if not page.locator("#editProfile").is_visible():
        page.get_by_role("button", name="Account menu").click()
    page.locator("#editProfile").click()
    name = page.get_by_role("textbox", name="Name", exact=True)
    expect(name).to_be_enabled()
    save = page.get_by_role("button", name="Save profile")
    expect(save).to_be_hidden()
    page.get_by_label("Upload photo").set_input_files(
        {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"Hello"}
    )
    status = page.locator("#profileStatus")
    expect(status).to_contain_text("Choose a PNG, JPEG or WebP photo")
    page.route("**/profile", lambda route: route.fulfill(status=500, json={}), times=1)
    name.fill("Reader")
    page.get_by_role("button", name="Save profile").click()
    expect(status).to_have_text("Could not save profile. Please try again.")
    page.get_by_role("button", name="Save profile").click()
    expect(status).to_have_text("Profile saved.")
    expect(save).to_be_hidden()


@pytest.mark.parametrize("follow_up", [False, True])
def test_sent_message_is_visible_before_request_and_journal_finish(chat_page: Page, follow_up):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    prompts = page.get_by_label("Your message", exact=True)
    text = "Show this message immediately"
    if follow_up:
        draft.fill(text)
        draft.press("Enter")
        expect(page.get_by_role("region", name="Assistant reply")).to_be_visible()

    held_sends = []
    page.route("**/send", lambda route: held_sends.append(route), times=1)
    draft.fill(text)
    with page.expect_request("**/send"):
        page.locator("#chat button[type=submit]").click()
    expect(prompts).to_have_count(2 if follow_up else 1, timeout=1000)
    expect(prompts.last).to_have_text(text)
    expect(prompts.last).not_to_have_attribute("data-event-id", re.compile(".+"))
    expect(page.locator("#chat .empty")).to_be_hidden()

    response = held_sends[0].fetch()
    session = response.json()
    assert response.ok
    after = int(response.headers["x-reflexio-task-after"])
    path = f"**/{session}"

    def before_journal(poll):
        rows = poll.fetch().json()[:after]
        poll.fulfill(json=rows, headers={"X-Reflexio-Working": "1"})

    page.route(path, before_journal)
    with page.expect_response(path):
        held_sends[0].fulfill(response=response)
    expect(draft).to_be_empty()
    expect(prompts).to_have_count(2 if follow_up else 1)
    expect(prompts.last).not_to_have_attribute("data-event-id", re.compile(".+"))

    # Let an in-flight journal poll finish before the real journal takes over.
    page.unroute_all(behavior="wait")
    expect(prompts.last).to_have_attribute("data-event-id", re.compile(".+"))
    expect(prompts).to_have_count(2 if follow_up else 1)
    expect(page.get_by_role("region", name="Assistant reply")).to_have_count(2 if follow_up else 1)


def test_deleted_conversation_keeps_an_in_flight_draft(chat_page: Page, tmp_path, monkeypatch):
    from reflexio_agent.core.sessions import change_session

    page = chat_page
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Prior message")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_be_visible()
    expect(page.locator("#runActivity")).to_be_hidden()
    session = page.evaluate("localStorage.session")

    sends = []
    page.route("**/send", lambda route: sends.append(route), times=1)
    draft.fill("Unsaved follow-up")
    with page.expect_request("**/send"):
        draft.press("Enter")
    with page.expect_response(lambda r: r.url.endswith("/" + session) and r.status == 404):
        change_session(session, "delete")
    expect(draft).to_have_value("Unsaved follow-up")
    page.route(f"**/{session}", lambda route: route.fulfill(status=503))
    sends[0].continue_()
    expect(page.get_by_role("dialog", name="Message")).to_contain_text("Conversation not found.")
    page.wait_for_function("localStorage.session === ''")
    expect(draft).to_have_value("Unsaved follow-up")


def test_custom_model_and_failed_send_keep_draft(chat_page: Page):
    page = chat_page
    menu = {
        "provider": "openai",
        "custom": True,
        "endpoint": "http://localhost:12345/v1",
        "model": "local-model",
        "models": {"local-model": []},
    }
    page.route("**/models", lambda route: route.fulfill(json=menu))
    page.reload()
    page.locator("#chat textarea").fill("/model")
    page.locator("#chat textarea").press("Enter")
    page.locator("#pickModel").click()
    back = page.get_by_role("button", name="Back to model and effort")
    expect(back.locator("svg")).to_be_visible()
    back.click()
    expect(page.locator("#pickModel")).to_be_focused()
    page.locator("#pickModel").click()
    model = page.get_by_role("textbox", name="Model ID")
    model.fill("constructor")
    expect(page.locator("#pickEffort")).to_be_hidden()
    model.fill("local-chat")
    model.press("Enter")
    expect(page.locator("#modelName")).to_have_text("local-chat")
    expect(page.locator("#choicePanel")).to_be_hidden()
    page.locator("#saveModel").click()
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Please keep this draft")
    page.route("**/send", lambda route: route.fulfill(status=409, json={"error": "Busy session"}))
    with page.expect_request("**/send") as sent:
        draft.press("Enter")
    body = sent.value.post_data_json
    assert isinstance(body, dict) and body["selection"]["model"] == "local-chat"
    expect(page.get_by_role("dialog", name="Message")).to_contain_text("Busy session")
    expect(page.get_by_label("Your message", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Close", exact=True).click()
    expect(draft).to_have_value("Please keep this draft")
    expect(page.locator("#chatModel")).to_contain_text("local-chat")


@pytest.mark.parametrize("historical_image", [False, True])
def test_confirmed_send_allows_follow_up_while_image_loads(
    chat_page: Page, tmp_path, monkeypatch, historical_image
):
    from reflexio_agent.core.sessions import Session

    page = chat_page
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    draft = page.get_by_role("textbox", name="Message")
    image = b"\x89PNG\r\n\x1a\n"
    asset_path = "**/*.png"
    held_images = []

    def hold_image(route):
        held_images.append(route)

    page.route(asset_path, hold_image)
    with page.expect_request(asset_path):
        if historical_image:
            draft.fill("Previous message")
            draft.press("Enter")
            expect(page.get_by_role("region", name="Assistant reply")).to_be_visible()
            session = Session(page.evaluate("localStorage.session"))
            run = next(row["run"] for row in session.events() if row["kind"] == "user")
            artifact = session.artifact(image, ".png").name
            session.add(run, "attachment", {"artifact": artifact})
        else:
            page.locator("#attach").set_input_files(
                {"name": "image.png", "mimeType": "image/png", "buffer": image}
            )
        draft.fill("Message while the image loads")
        draft.press("Enter")
    sent = page.get_by_label("Your message").filter(has_text="Message while the image loads")
    expect(sent).to_have_attribute("data-event-id", re.compile(".+"))

    page.route("**/send", lambda route: route.fulfill(status=409, json={"error": "Intercepted"}))
    draft.fill("Next message")
    with page.expect_request("**/send", timeout=3000):
        draft.press("Enter")
    expect(page.get_by_role("dialog", name="Message")).to_contain_text("Intercepted")
    expect(sent).to_be_visible()
    assert held_images
    page.unroute(asset_path, hold_image)
    for route in held_images:
        route.continue_()
    expect(page.get_by_role("region", name="Assistant reply")).to_have_count(
        2 if historical_image else 1
    )


def test_search_keyboard_selection_after_server_error(chat_page: Page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("A keyboard-accessible conversation")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("keyboard")
    page.get_by_role("button", name="New chat", exact=True).click()
    page.route("**/search?*", lambda route: route.fulfill(status=503), times=1)
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.locator("#searchStatus strong")).to_have_text("Could not search chats.")
    # Beside usable local results, the error stays one compact line.
    expect(page.locator("#searchStatus")).to_have_class("compact")
    dialog = page.get_by_role("dialog", name="Search")
    # Local sections still work while chat search is unavailable.
    expect(dialog.get_by_role("option", name="New chat")).to_be_visible()
    query = page.get_by_role("combobox", name="Search")
    query.fill("keyboard accessible")
    chats = dialog.get_by_role("group", name="Chats")
    result = chats.get_by_role("option").first
    expect(result).to_contain_text("keyboard")
    expect(result.locator("mark").first).to_have_text("keyboard")
    expect(result).to_have_attribute("aria-selected", "true")
    expect(query).to_be_focused()
    query.press("Enter")
    expect(dialog).to_be_hidden()
    expect(draft).to_be_focused()
    expect(page.get_by_role("region", name="Your message")).to_have_text(
        "A keyboard-accessible conversation"
    )


def test_select_chevrons_have_a_shared_inset(chat_page: Page):
    selects = chat_page.locator("select")

    def chevrons() -> set[str]:
        styles = selects.evaluate_all(
            """controls => controls.map(control => {
              const style = getComputedStyle(control);
              return [style.appearance, style.backgroundPosition, style.paddingInlineEnd,
                style.backgroundImage];
            })"""
        )
        assert styles
        assert {tuple(style[:3]) for style in styles} == {("none", "calc(100% - 12px) 50%", "34px")}
        return {style[3] for style in styles}

    chat_page.evaluate("document.documentElement.dataset.theme = 'light'")
    light = chevrons()
    chat_page.evaluate("document.documentElement.dataset.theme = 'dark'")
    dark = chevrons()
    assert len(light) == len(dark) == 1
    assert light != dark and "none" not in light | dark
    chat_page.evaluate("document.documentElement.dataset.theme = 'system'")
    chat_page.emulate_media(color_scheme="dark")
    assert chevrons() == dark

    chat_page.emulate_media(forced_colors="active")
    expect(selects.first).to_have_css("appearance", "auto")
    expect(selects.first).to_have_css("background-image", "none")


def test_slash_search_tracks_the_page_and_respects_editors(chat_page: Page, tmp_path, monkeypatch):
    from reflexio_agent.tools import vault

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    root = vault.configure("create")
    assert root
    (root / "inventory.md").write_text("# Inventory\n\nBasil seedlings")
    page = chat_page
    query = page.locator("#searchQuery")
    active = page.locator('#searchScopes [aria-pressed="true"]')

    def slash(scope):
        page.keyboard.press("/")
        expect(query).to_be_focused()
        expect(query).to_have_value("")
        expect(active).to_have_attribute("data-scope", scope)

    draft = page.locator("#chat textarea")
    draft.press("/")
    expect(draft).to_have_value("/")
    expect(query).to_be_hidden()
    page.locator("#openSearch").focus()
    slash("all")
    query.press("/")
    expect(query).to_have_value("/")
    query.press("Escape")
    page.get_by_role("button", name="Open settings").click()
    slash("settings")
    query.fill("voice")
    page.locator("[data-scope=all]").click()
    expect(query).to_have_value("voice")
    query.press("Escape")
    page.keyboard.press("Control+k")
    expect(active).to_have_attribute("data-scope", "settings")
    query.press("Escape")
    page.get_by_role("button", name="Back to chat").click()
    page.locator("#sidebarDashboard").click()
    page.locator('[data-collection="sessions"]').click()
    slash("chats")
    query.press("Escape")
    page.locator("#dashboardBack").click()
    page.locator("#openTasks").click()
    expect(page.locator("[data-scope=tasks]")).not_to_have_attribute("hidden", "")
    slash("tasks")
    query.press("Escape")
    page.locator("#openNotes").click()
    expect(page.locator("#noteList")).to_contain_text("inventory")
    page.locator("#openSearch").click()
    expect(active).to_have_attribute("data-scope", "notes")
    query.press("Escape")
    slash("notes")
    query.fill("seedlings")
    expect(page.locator("#searchResults .palette-row")).to_contain_text("inventory")
    query.press("Enter")
    expect(page.locator("#noteReader")).to_contain_text("Basil seedlings")
    page.keyboard.press("/")
    expect(query).to_be_hidden()


def test_search_palette_finds_settings_actions_and_commands(chat_page: Page):
    page = chat_page
    installed = []
    page.route("**/skills", lambda route: route.fulfill(json=installed))
    dialog = page.get_by_role("dialog", name="Search")
    query = page.get_by_role("combobox", name="Search")
    page.keyboard.press("Control+k")
    expect(dialog).to_be_visible()
    expect(query).to_be_focused()
    # The shortcut starts compact. The filter button reveals the full palette.
    expect(dialog.locator("#searchResults")).to_be_hidden()
    page.locator("#searchTools").click()
    expect(dialog.get_by_role("group", name="Actions")).to_be_visible()
    expect(dialog.get_by_role("group", name="Settings")).to_be_hidden()

    query.fill("voice")
    settings = dialog.get_by_role("group", name="Settings")
    expect(settings.get_by_role("option").first).to_contain_text("Voice")
    query.press("Enter")
    expect(dialog).to_be_hidden()
    expect(page.get_by_role("main", name="Voice", exact=True)).to_be_visible()
    expect(page.locator("#speechEngine")).to_be_focused()
    page.get_by_role("button", name="Back to chat").click()

    page.get_by_role("button", name="Search", exact=True).click()
    query.press("Tab")
    expect(dialog.get_by_role("button", name="Chats", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    query.press("Shift+Tab")
    query.press("Shift+Tab")
    expect(dialog.get_by_role("button", name="Commands", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(dialog.get_by_role("option", name="/extract", exact=False)).to_be_visible()
    query.fill("tune")
    query.press("ArrowDown")
    query.press("ArrowUp")
    query.press("Enter")
    expect(page.get_by_role("textbox", name="Message")).to_have_value("/tune ")
    # A typed draft survives choosing a command.
    page.get_by_role("textbox", name="Message").fill("summarize this week")
    page.keyboard.press("Control+k")
    query.fill("library")
    query.press("Enter")
    expect(page.get_by_role("textbox", name="Message")).to_have_value(
        "/library summarize this week"
    )
    page.get_by_role("textbox", name="Message").fill("")

    def search_all_from_settings():
        page.get_by_role("button", name="Open settings").click()
        page.keyboard.press("Control+k")
        dialog.locator("[data-scope=all]").click()

    # Installed skills are listed, and choosing a command from Settings returns to chat.
    installed.append({"name": "weekly-review", "description": "Plan the week"})
    search_all_from_settings()
    query.fill("weekly")
    expect(dialog.get_by_role("option", name="/weekly-review", exact=False)).to_be_visible()
    query.press("Enter")
    expect(page.get_by_role("textbox", name="Message")).to_be_visible()
    expect(page.get_by_role("textbox", name="Message")).to_have_value("/weekly-review ")
    expect(page.get_by_role("textbox", name="Message")).to_be_focused()

    # Actions that need the chat leave Settings first.
    search_all_from_settings()
    query.fill("attach")
    with page.expect_file_chooser():
        query.press("Enter")
    expect(page.get_by_role("textbox", name="Message")).to_be_visible()
    search_all_from_settings()
    query.fill("new chat")
    query.press("Enter")
    expect(page.get_by_role("textbox", name="Message")).to_be_visible()
    search_all_from_settings()
    query.fill("view all chats")
    query.press("Enter")
    expect(page.get_by_role("heading", name="Sessions", level=1)).to_be_visible()
    expect(page.locator("#settingsSidebar")).to_be_hidden()
    page.get_by_role("button", name="Back to chat").click()
    search_all_from_settings()
    query.fill("toggle sidebar")
    query.press("Enter")
    expect(page.locator("#settingsSidebar")).to_be_hidden()
    expect(page.get_by_role("textbox", name="Message")).to_be_visible()
    expect(page.locator("#sidebar")).to_be_hidden()
    page.keyboard.press("Control+k")
    query.fill("toggle sidebar")
    query.press("Enter")
    expect(page.locator("#sidebar")).to_be_visible()

    page.get_by_role("button", name="Search", exact=True).click()
    query.fill("dark theme")
    expect(dialog.locator("#searchResults > [role=group]").first).to_have_accessible_name("Actions")
    page.keyboard.press("ControlOrMeta+1")
    expect(dialog).to_be_hidden()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")


def test_search_palette_see_more_reveals_hidden_chats(chat_page: Page):
    page = chat_page
    chats = [
        {"id": f"chat-{i}", "title": f"Topic {i}", "pinned": i == 0, "updated_ms": 0}
        for i in range(9)
    ]
    page.route("**/search?*", lambda route: route.fulfill(json=chats))
    page.get_by_role("button", name="Search", exact=True).click()
    dialog = page.get_by_role("dialog", name="Search")
    group = dialog.get_by_role("group", name="Recent chats")
    expect(group.locator(".palette-row")).to_have_count(6)
    expect(group.locator(".palette-row").first).to_contain_text("Pinned")
    more = group.locator(".palette-more")
    expect(more).to_contain_text("3 more")
    more.click()
    expect(group.locator(".palette-row")).to_have_count(9)
    expect(group.locator(".palette-row").nth(6)).to_have_attribute("aria-selected", "true")
    expect(dialog).to_be_visible()


def test_search_palette_rows_keys_and_empty_states(chat_page: Page):
    page = chat_page
    chats = [
        {
            "id": f"chat-{i}",
            "title": "Weather",
            "preview": f"Forecast for city {i}",
            "updated_ms": 0,
        }
        for i in range(9)
    ]
    page.route(
        "**/search?*",
        lambda route: route.fulfill(json=chats if "q=&" in route.request.url + "&" else []),
    )
    page.get_by_role("button", name="Search", exact=True).click()
    dialog = page.get_by_role("dialog", name="Search")
    query = page.get_by_role("combobox", name="Search")
    rows = dialog.locator(".palette-row")
    # The opening message tells apart chats that share a title.
    expect(rows.nth(1).locator(".palette-detail")).to_have_text("Forecast for city 1")
    expect(rows.first).to_have_attribute("aria-selected", "true")
    query.press("Control+n")
    expect(rows.nth(1)).to_have_attribute("aria-selected", "true")
    query.press("Control+p")
    expect(rows.first).to_have_attribute("aria-selected", "true")
    query.press("PageDown")
    expect(rows.nth(5)).to_have_attribute("aria-selected", "true")
    query.press("PageUp")
    query.press("PageUp")
    expect(rows.first).to_have_attribute("aria-selected", "true")
    # Hovering a partly hidden row selects it without scrolling the list.
    page.set_viewport_size({"width": 1000, "height": 520})
    results = dialog.locator("#searchResults")
    point = results.evaluate(
        """list => {
          const row = list.querySelectorAll('[role="option"]')[7];
          // Scroll so the lower half of the row sits below the list's bottom edge.
          const box = list.getBoundingClientRect();
          const before = row.getBoundingClientRect();
          list.scrollTop += before.bottom - before.height / 2 - box.bottom;
          const rect = row.getBoundingClientRect();
          return {top: list.scrollTop, x: rect.left + 40, y: (rect.top + box.bottom) / 2};
        }"""
    )
    assert point["top"] > 0
    page.mouse.move(point["x"], point["y"])
    expect(dialog.get_by_role("option").nth(7)).to_have_attribute("aria-selected", "true")
    assert results.evaluate("list => list.scrollTop") == point["top"]

    query.fill("zzzz")
    expect(dialog.locator("#searchStatus strong")).to_have_text("No results")
    expect(dialog.locator("#searchStatus")).to_contain_text("search for a setting or action")
    query.press("Tab")
    expect(dialog.locator("#searchStatus")).to_contain_text(
        "Choose All above to search everything."
    )


def test_accounts_requires_name_and_key_and_recovers_from_save_error(chat_page: Page):
    page = chat_page

    def show_saved_account(route):
        status = route.fetch().json()
        status["statuses"]["anthropic"][""] = "Saved"
        route.fulfill(json=status)

    page.route("**/settings", show_saved_account, times=1)
    page.get_by_role("button", name="Open settings").click()
    page.get_by_role("button", name="Add Claude API key account").click()
    save = page.get_by_role("button", name="Save key and use")
    save.click()
    name = page.get_by_role("textbox", name="Account name")
    expect(name).to_be_focused()
    name.fill("Testing")
    save.click()
    key = page.get_by_label("New API key")
    expect(key).to_be_focused()
    expect(page.locator("#accountFeedback")).to_have_text("Enter your API key.")
    page.route(
        "**/settings",
        lambda route: route.fulfill(status=409, json={"error": "Keychain locked."}),
        times=1,
    )
    key.fill("not-a-real-key")
    save.click()
    expect(page.locator("#accountFeedback")).to_have_text("Keychain locked.")
    expect(key).to_have_value("")
    expect(name).to_have_value("Testing")
    expect(save).to_be_enabled()


def test_picker_overlay_shows_discovery_errors_and_dismisses_to_current_chat(
    chat_page: Page, tmp_path, monkeypatch
):
    from urllib.parse import parse_qs, urlsplit

    from reflexio_agent.interfaces import connection, desktop

    # Use the same verified local endpoint for both the desktop chat and its picker.
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))

    def open_overlay(link):
        initial = urlsplit(link)
        picker_port = parse_qs(initial.query)["picker"][0]
        picker_key = initial.fragment.split(".")[-1]
        page = chat_page
        picker_url = f"http://127.0.0.1:{picker_port}/?overlay&theme=dark"
        page.goto(f"{picker_url}&language=es#{picker_key}")
        expect(page.get_by_role("heading", name="Cambiar de agente")).to_be_visible()
        # The native picker covers the chat with an independent Electron view.
        page.add_init_script(
            'Object.defineProperty(navigator, "userAgent", {value: "Macintosh Electron/45"})'
        )
        page.set_viewport_size({"width": 720, "height": 350})
        page.goto(f"{picker_url}#{picker_key}")
        expect(page.get_by_role("heading", name="Switch agent")).to_be_visible()
        assert page.evaluate("""() => {
            const strip = getComputedStyle(document.body, "::before");
            return strip.webkitAppRegion === "drag" &&
                document.body.getBoundingClientRect().top >= parseFloat(strip.height);
        }""")
        page.set_viewport_size({"width": 1120, "height": 780})
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        page.route("**/search", lambda route: route.fulfill(json=[]))
        search = page.get_by_role("button", name="Show nearby agents")
        search.click()
        expect(page.locator("#searchStatus")).to_contain_text("No agents found")
        page.keyboard.press("Escape")
        expect(search).to_be_focused()
        page.route("**/search", lambda route: route.fulfill(status=503), times=1)
        search.click()
        expect(page.locator("#searchStatus")).to_contain_text("Discovery unavailable")
        search.click()
        expect(page.locator("#nearby")).to_be_hidden()
        page.get_by_label("Agent URL").fill("http://192.168.1.2:8765")
        code = page.get_by_label("Pairing code", exact=True)
        code.fill("123-456")
        expect(code).to_have_value("123456")
        code.evaluate("(input) => input.setSelectionRange(0, 0)")
        code.click(position={"x": 5, "y": 5})
        assert code.evaluate("input => input.selectionEnd - input.selectionStart") == 1
        expect(page.locator(".code-cells span").first).to_have_text("1")
        page.route("**/connect", lambda route: route.fulfill(status=429))
        page.get_by_role("button", name="Connect", exact=True).click()
        expect(page.locator("#feedback")).to_contain_text("Too many attempts")
        # In Electron this navigation closes the native overlay instead of loading a page.
        page.route("**/dismiss", lambda route: route.fulfill(body="dismissed"))
        with page.expect_request("**/dismiss"):
            page.get_by_role("button", name="Close switch agent").click()

    monkeypatch.setattr(desktop, "open_window", open_overlay)
    connection.open_client()


def test_sidebar_keyboard_resizes_and_mobile_escape_restores_focus(chat_page: Page):
    page = chat_page
    divider = page.get_by_role("separator", name="Resize sidebar")
    minimum = int(divider.get_attribute("aria-valuemin") or 0)
    assert minimum > 0
    divider.press("Home")
    expect(divider).to_have_attribute("aria-valuenow", str(minimum))
    divider.press("ArrowRight")
    expect(divider).to_have_attribute("aria-valuetext", f"{minimum + 16} pixels")
    page.reload()
    expect(divider).to_have_attribute("aria-valuenow", str(minimum + 16))
    page.set_viewport_size({"width": 390, "height": 844})
    toggle = page.get_by_role("button", name="Show sidebar")
    toggle.click()
    page.locator("#recents").click()
    expect(page.locator("#sidebar")).to_be_visible()
    # Tapping outside the drawer closes it without triggering what lies underneath.
    page.mouse.click(380, 30)
    expect(page.locator("#sidebar")).to_be_hidden()
    expect(page.locator("#accountMenu")).to_be_hidden()
    expect(toggle).to_be_focused()
    # With the drawer closed, the account button falls back to the header.
    account = page.get_by_role("button", name="Account menu")
    expect(page.locator(".header-account")).to_be_visible()
    account.click()
    expect(page.locator("#accountMenu")).to_be_visible()
    page.keyboard.press("Escape")
    toggle.click()
    page.keyboard.press("Escape")
    expect(toggle).to_be_focused()
    expect(toggle).to_have_attribute("aria-expanded", "false")


def test_new_chat_is_available_from_the_collapsed_toolbar(chat_page: Page):
    page = chat_page
    page.evaluate("document.documentElement.classList.add('mac-window')")
    shortcut = page.locator("#toolbarNewChat")
    sidebar_action = page.locator("#newChat")
    draft = page.get_by_role("textbox", name="Message")
    heading = page.locator("#chatTitle")
    expect(shortcut).to_be_hidden()
    expect(sidebar_action).to_be_visible()
    draft.fill("A conversation with a title")
    draft.press("Enter")
    expect(heading).to_have_text("A conversation with a title")

    page.get_by_role("button", name="Hide sidebar").click()
    expect(shortcut).to_be_visible()
    expect(sidebar_action).to_be_hidden()
    button_bounds, title_bounds = shortcut.bounding_box(), heading.bounding_box()
    assert button_bounds and title_bounds
    assert button_bounds["x"] + button_bounds["width"] < title_bounds["x"]
    shortcut.press("Enter")
    expect(draft).to_be_focused()
    expect(page.locator("article")).to_be_empty()
    expect(page.locator("#sidebar")).to_be_hidden()

    page.set_viewport_size({"width": 390, "height": 844})
    expect(shortcut).to_be_visible()
    page.get_by_role("button", name="Show sidebar").click()
    expect(shortcut).to_be_hidden()
    expect(sidebar_action).to_be_visible()


def test_profile_clock_and_region(chat_page: Page):
    page = chat_page
    page.evaluate("Object.defineProperty(navigator, 'language', {value: 'en-GB'})")
    page.clock.install(time="2026-12-12T15:46:00")
    account = page.get_by_role("button", name="Account menu")
    account.click()
    clock = page.locator("#deviceTime")
    expect(clock).to_contain_text("Sat, Dec 12 · 3:46 PM")
    page.clock.fast_forward(60000)
    expect(clock).to_contain_text("Sat, Dec 12 · 3:47 PM")
    region = page.locator("#deviceRegion")
    expect(region).to_be_visible()
    expect(region).to_have_text("GBR")
    page.keyboard.press("Escape")
    page.evaluate("window.reflexioRegion = async () => 'US'")
    account.click()
    expect(region).to_have_text("USA")
    page.keyboard.press("Escape")
    page.evaluate("window.reflexioRegion = async () => ''")
    account.click()
    expect(region).to_be_hidden()


def test_profile_city_is_local_cached_and_optional(chat_page: Page):
    page = chat_page
    page.clock.install()
    page.context.grant_permissions(["geolocation"])
    page.context.set_geolocation({"latitude": 37.3688, "longitude": -122.0363})
    page.evaluate("window.reflexioRegion = async () => 'GB'")
    page.locator("#sidebarSettings").click()
    page.locator("#personalNav").click()
    toggle = page.locator("#profileCity")
    expect(toggle).to_have_value("off")
    toggle.select_option("city")
    expect(page.locator("#profileCityStatus")).to_have_text("Sunnyvale, CA, USA")
    expect(page.locator("#read-location")).to_have_value("block")
    page.locator("#back").click()
    page.context.set_geolocation({"latitude": 48.8566, "longitude": 2.3522})
    page.locator(".sidebar-account").click()
    region = page.locator("#deviceRegion")
    expect(region).to_have_text("Sunnyvale, CA, USA")
    page.clock.fast_forward(30 * 60 * 1000 + 1)
    expect(region).to_have_text("Paris, FRA")
    page.keyboard.press("Escape")
    page.locator("#sidebarSettings").click()
    page.locator("#personalNav").click()
    toggle.select_option("off")
    page.locator("#back").click()
    page.locator(".sidebar-account").click()
    expect(region).to_have_text("GBR")


def test_profile_weather_uses_city_center_only_when_enabled(chat_page: Page):
    page = chat_page
    page.context.grant_permissions(["geolocation"])
    page.context.set_geolocation({"latitude": 37.377, "longitude": -122.043})
    page.evaluate("window.reflexioRegion = async () => 'US'")
    requests = []

    def forecast(route):
        requests.append(route.request.url)
        route.fulfill(
            json={
                "current": {"temperature_2m": 51.2, "weather_code": 2, "is_day": 1},
                "daily": {"temperature_2m_min": [37.6], "temperature_2m_max": [56.8]},
            }
        )

    page.route("https://api.open-meteo.com/**", forecast)
    page.locator("#sidebarSettings").click()
    page.locator("#personalNav").click()
    mode = page.locator("#profileCity")
    expect(mode).to_have_value("off")
    mode.select_option("city")
    expect(page.locator("#profileCityStatus")).to_have_text("Sunnyvale, CA, USA")
    expect(mode).to_have_value("city")
    mode.select_option("weather")
    assert not requests
    page.locator("#back").click()
    account = page.locator(".sidebar-account")
    account.click()
    row = page.locator("#deviceWeather")
    expect(row).to_be_visible()
    expect(row).to_have_text("51°F↓38°↑57°")
    expect(row.locator("img")).to_have_attribute("alt", "Partly cloudy")
    assert "latitude=37.37&longitude=-122.04" in requests[0]
    assert "temperature_unit=fahrenheit" in requests[0]
    page.keyboard.press("Escape")
    account.click()
    expect(row).to_be_visible()
    assert len(requests) == 1
    page.context.clear_permissions()
    expect(row).to_be_hidden()
    expect(page.locator("#deviceRegion")).to_have_text("USA")


def test_profile_city_ignores_late_locations_and_denial(chat_page: Page):
    page = chat_page
    page.evaluate("""() => {
        window.reflexioRegion = async () => 'US';
        navigator.geolocation.getCurrentPosition = (success, fail) => {
          window.reply = () => success({coords: {latitude: 48.8566, longitude: 2.3522}});
          window.deny = fail;
        };
    }""")
    page.locator("#sidebarSettings").click()
    page.locator("#personalNav").click()
    toggle = page.locator("#profileCity")
    toggle.select_option("city")
    page.evaluate("window.deny()")
    status = page.locator("#profileCityStatus")
    expect(status).to_contain_text("City unavailable")
    toggle.select_option("off")
    toggle.select_option("city")
    toggle.select_option("off")
    page.evaluate("window.reply()")
    expect(status).to_be_empty()
    page.locator("#back").click()
    page.locator(".sidebar-account").click()
    expect(page.locator("#deviceRegion")).to_have_text("USA")


def test_account_button_moves_between_sidebar_footer_and_header(chat_page: Page):
    page = chat_page
    sidebar_account = page.locator(".sidebar-account")
    header_account = page.locator(".header-account")
    menu = page.locator("#accountMenu")
    expect(sidebar_account).to_be_visible()
    expect(sidebar_account).to_contain_text("Your profile")
    expect(header_account).to_be_hidden()
    sidebar_account.click()
    expect(menu).to_be_visible()
    expect(menu.get_by_role("button", name="Settings")).to_have_count(0)
    expect(menu.locator("#deviceTime")).to_have_attribute("datetime", re.compile(r".+T.+Z"))
    # The menu opens upward, beside the footer button that opened it.
    footer, popup = sidebar_account.bounding_box(), menu.bounding_box()
    assert footer and popup
    assert popup["y"] + popup["height"] <= footer["y"]
    assert abs(popup["x"] - footer["x"]) < 24
    page.keyboard.press("Escape")
    expect(sidebar_account).to_be_focused()

    page.get_by_role("button", name="Hide sidebar").click()
    expect(sidebar_account).to_be_hidden()
    expect(header_account).to_be_visible()
    header_account.click()
    expect(menu).to_be_visible()
    header, popup = header_account.bounding_box(), menu.bounding_box()
    assert header and popup
    assert popup["y"] >= header["y"] + header["height"]
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Show sidebar").click()
    expect(header_account).to_be_hidden()

    # The dashboard keeps the shared account footer while replacing the tabs.
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Something to list")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_be_visible()
    page.locator("#recents").get_by_role("button").first.wait_for()
    page.get_by_role("button", name="View all").click()
    expect(page.get_by_role("heading", name="Sessions", level=1)).to_be_visible()
    expect(sidebar_account).to_be_visible()
    expect(page.locator("#workspaceTabs")).to_be_hidden()
    page.get_by_role("button", name="Back to chat").click()
    sidebar_account.click()
    expect(menu).to_be_visible()
    page.keyboard.press("Escape")


def test_pin_failure_preserves_the_chat_and_allows_retry(chat_page: Page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Quarterly notes")
    draft.press("Enter")
    pin = page.get_by_role("button", name="Pin Quarterly notes")
    page.route("**/pin", lambda r: r.fulfill(status=503, json={"error": "Try again."}), times=1)
    page.get_by_role("button", name="Quarterly notes", exact=True).hover()
    pin.click()
    message = page.get_by_role("dialog", name="Message")
    expect(message).to_contain_text("Try again.")
    message.get_by_role("button", name="Close").click()
    page.get_by_role("button", name="Quarterly notes", exact=True).hover()
    pin.click()
    page.locator("#recents .session-row:has([aria-pressed=true]) .session-link").hover()
    expect(page.get_by_role("button", name="Unpin Quarterly notes")).to_be_visible()


def test_settings_reports_load_errors_without_repository_link(chat_page: Page):
    page = chat_page
    page.route("**/settings", lambda r: r.fulfill(status=503, json={}), times=1)
    page.get_by_role("button", name="Open settings").click()
    expect(page.locator("#feedback")).to_have_text("Could not load settings.")
    expect(
        page.locator('#settingsSidebar a[href="https://github.com/ReflexioAI/reflexio-agent"]')
    ).to_have_count(0)


def test_star_invitation_records_repository_visits(chat_page: Page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Hello desktop")
    draft.press("Enter")
    link = page.get_by_role("region", name="Support Reflexio Agent").get_by_role("link")
    expect(link).to_be_visible()
    url = "https://github.com/ReflexioAI/reflexio-agent"
    page.context.route(url, lambda r: r.fulfill(body="Project page"))
    page.route("**/visit-repository", lambda r: r.fulfill(status=503, json={}), times=1)
    with page.expect_popup() as popup:
        link.click()
    expect(popup.value).to_have_url(url)
    popup.value.close()
    dialog = page.get_by_role("dialog", name="Message")
    expect(dialog).to_contain_text(url)
    dialog.get_by_role("button", name="Close").click()
    with page.expect_response("**/visit-repository") as response:
        link.click(button="middle")
    assert response.value.ok


def test_model_choices_failure_does_not_show_stale_options(chat_page: Page):
    page = chat_page
    page.route("**/models", lambda r: r.fulfill(status=503))
    page.reload()
    expect(page.locator("#modelName")).to_have_text("Model unavailable")
    page.locator("#chat textarea").fill("/model")
    page.locator("#chat textarea").press("Enter")
    expect(page.locator("#pickModel")).to_be_disabled()
    expect(page.locator("#pickEffort")).to_be_hidden()
    expect(page.locator("#composerStatus")).to_have_text("Could not load model choices.")


def test_invitation_waits_to_retry_and_honors_another_windows_claim(chat_page: Page):
    page = chat_page
    page.clock.install()
    page.reload()
    claims = []

    def claim(route):
        claims.append(route.request)
        if len(claims) == 1:
            route.fulfill(status=503, json={})
        else:
            route.fulfill(json=False)

    page.route("**/star-prompt", claim)
    draft = page.get_by_role("textbox", name="Message")
    with page.expect_response("**/star-prompt") as first:
        draft.fill("First reply")
        draft.press("Enter")
    assert first.value.status == 503
    # Response headers arrive before the body has been read and the retry scheduled.
    page.wait_for_function("retryAfter > Date.now()")
    invitation = page.get_by_role("region", name="Support Reflexio Agent")
    expect(invitation).to_be_hidden()
    page.clock.fast_forward(5000)
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("First reply")
    assert len(claims) == 1
    with page.expect_response("**/star-prompt") as retry:
        page.clock.fast_forward(61000)
    assert retry.value.json() is False
    page.clock.fast_forward(61000)
    expect(invitation).to_be_hidden()
    assert len(claims) == 2


@pytest.mark.parametrize("launch_link", ["linux"], indirect=True)
def test_chat_command_menu_and_background_review(chat_page: Page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    menu = page.get_by_role("listbox", name="Chat commands")
    draft.fill("/")
    expect(menu.get_by_role("option")).to_have_count(14)
    expect(menu.get_by_role("option", name="/packages", exact=False)).to_be_visible()
    expect(menu.get_by_role("option", name="/setup", exact=True)).to_be_visible()
    expect(menu.get_by_role("option", name="/settings", exact=True)).to_be_visible()
    expect(menu.get_by_role("option", name="/notifications")).to_be_visible()
    expect(menu.get_by_role("option", name="/model", exact=False)).to_be_visible()
    expect(menu.get_by_role("option", name="/summarize", exact=False)).to_be_visible()
    draft.press("ArrowDown")
    draft.press("Tab")
    expect(draft).to_have_value("/tune")
    expect(menu).to_be_hidden()
    draft.fill("/sh")
    menu.get_by_role("option", name="/show TARGET", exact=False).click()
    expect(draft).to_have_value("/show ")
    draft.fill("/ex")
    draft.press("Escape")
    expect(menu).to_be_hidden()
    draft.fill("Use GPT-5 for this message")
    draft.press("Enter")
    page.locator("#saveModel").click()
    expect(page.locator("#chatModel")).to_contain_text("GPT-5 ·")
    draft.fill("/extract")
    session = "11111111-1111-4111-8111-111111111111"
    rows = [{"kind": "started", "run": "r", "data": {"command": "/extract"}}]
    page.route("**/" + session, lambda route: route.fulfill(json=rows))
    page.route("**/send", lambda route: route.fulfill(json=session))
    draft.press("Enter")
    transcript = page.locator("article")
    expect(page.locator("#chatModel")).to_contain_text("GPT-4o mini")
    expect(transcript.get_by_role("status")).to_have_text(
        "Extracting memories and skills from this conversation…"
    )
    rows.extend(
        [
            {
                "kind": "skill_updated",
                "run": "r",
                "data": {"skill": "answer-first", "removed": False, "change": "example-id"},
            },
            {"kind": "finished", "run": "r", "data": "complete"},
        ]
    )
    expect(transcript.get_by_role("status")).to_have_count(0)
    expect(transcript).to_contain_text("Saved skill · answer-first")
    expect(transcript).not_to_contain_text("/undo")
    expect(transcript).not_to_contain_text("example-id")


@pytest.mark.parametrize(
    "kind,removed", [("skill", False), ("skill", True), ("subagent", False), ("subagent", True)]
)
def test_skill_notice_undo_reverses_only_recorded_change(
    chat_page, tmp_path, monkeypatch, kind, removed
):
    from uuid import uuid4

    from reflexio_agent.components import digest, install_learned, target
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    name = "outfit-recommendation-images"
    body = (
        f"---\nname: {name}\ndescription: Use for outfit recommendations\n---\n"
        "Show the recommended layers in a full-body illustration.\n"
    )
    path = target(kind + "s", name)
    label = "specialist" if kind == "subagent" else "skill"
    session = Session(str(uuid4()))
    run = str(uuid4())
    session.add(run, "user", "Next time I ask about outfits, show me pictures.")
    session.add(run, "assistant", "I’ll show both looks.")
    for event in (
        "tool_used",
        "workflow_used",
        "memory_used",
        "tuning_attempted",
        "tuning_checked",
    ):
        session.add(run, event, {"revision": "internal-revision"})
    change = install_learned(kind + "s", name, body, ["u"], None, None, None)
    if removed:
        change = install_learned(kind + "s", name, None, ["u"], digest(body), None, None)
    assert change
    session.add(run, kind + "_updated", {kind: name, "removed": removed, "change": change})
    session.add(run, "finished", "complete")
    page = chat_page
    page.set_viewport_size({"width": 390, "height": 780})
    page.evaluate("(id) => localStorage.session = id", session.id)
    page.reload()
    notice = page.locator(f"article [data-kind={kind}_updated]")
    expect(notice).to_contain_text(("Removed " if removed else "Saved ") + label + " · " + name)
    expect(page.locator("body")).not_to_contain_text("internal-revision")
    expect(page.locator("article")).not_to_contain_text(change)
    undo = notice.get_by_role("button", name="Undo")
    draft = page.locator("#chat textarea")
    draft.fill("Unsent question")
    with session.run_lock():
        undo.click()
        expect(notice).to_contain_text("Wait for the current reply to finish.")
    expect(undo).to_be_enabled()
    undo.click()
    expect(notice).to_contain_text(label.title() + " change undone")
    expect(undo).to_have_count(0)
    expect(draft).to_have_value("Unsent question")
    assert (path.read_text() if path.exists() else None) == (body if removed else None)
    page.reload()
    expect(notice).to_have_text(label.title() + " change undone · " + name)
    expect(page.locator("article")).not_to_contain_text(change)
    assert [row["kind"] for row in session.events()].count("skill_undone") == 1


def test_skill_notice_preserves_newer_edits(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.components import install_learned_skill, target
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    name = "outfit-images"
    body = f"---\nname: {name}\ndescription: When discussing layers\n---\nDraw the outfit.\n"
    change = install_learned_skill(name, body, ["u"], None)
    session = Session(str(uuid4()))
    session.add("r", "skill_updated", {"skill": name, "removed": False, "change": change})
    newer = body + "Include sneakers."
    target("skills", name).write_text(newer)
    chat_page.evaluate("(id) => localStorage.session = id", session.id)
    chat_page.reload()
    row = chat_page.locator("[data-kind=skill_updated]")
    button = row.get_by_role("button", name="Undo")
    chat_page.route("**/undo-skill", lambda route: route.abort(), times=1)
    button.click()
    expect(row).to_contain_text("Couldn’t undo. Try again.")
    button.click()
    expect(row).to_contain_text("This change can no longer be undone.")
    expect(button).to_be_hidden()
    assert target("skills", name).read_text() == newer


def test_sidebar_section_labels(chat_page: Page):
    page = chat_page
    expect(page.locator("#history")).not_to_contain_text("Recent chats")
    labels = page.locator("#settingsSidebar h2, #dashboardSidebar h2")
    expect(labels).to_have_text(
        ["Preferences", "Connections & storage", "Monitor", "Agent knowledge"]
    )
    expect(labels.locator("svg")).to_have_count(0)
    styles = labels.evaluate_all("""headings => headings.map(heading => {
        const style = getComputedStyle(heading);
        const after = getComputedStyle(heading, '::after').content;
        return [style.font, style.color, style.textTransform, after];
    })""")
    assert all(style == styles[0] for style in styles)
    assert styles[0][2:] == ["none", "none"]
    items = page.locator("#newChat, #settingsSidebar nav button, #dashboardSidebar nav button")
    size = labels.first.evaluate("heading => getComputedStyle(heading).fontSize")
    for item in items.all():
        expect(item).to_have_css("font-size", size)
    assert styles[0][1] != items.first.evaluate("button => getComputedStyle(button).color")


def test_conversation_options(chat_page: Page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Dinner plans")
    draft.press("Enter")
    menu = page.locator("#sessionOptions")
    more = page.get_by_role("button", name="More options for Dinner plans")
    session = page.get_by_role("button", name="Dinner plans", exact=True)
    session.click()
    draft.hover()
    pin = page.get_by_role("button", name="Pin Dinner plans")
    expect(session).to_have_attribute("aria-current", "true")
    expect(pin.locator("svg")).to_have_css("fill", "none")
    expect(session).to_have_css(
        "font-size",
        page.locator("#newChat").evaluate("el => getComputedStyle(el).fontSize"),
    )
    for action in (pin, more):
        expect(action).to_have_css("opacity", "0")
    session.hover()
    for action in (pin, more):
        expect(action).to_have_css("opacity", "1")
    more.click()
    # A full refresh can arrive after the message and menu are already visible.
    page.evaluate("list()")
    page.keyboard.press("Escape")
    expect(more).to_be_focused()
    more.click()
    menu.get_by_text("Pin", exact=True).click()
    page.locator("#recents .session-row:has([aria-pressed=true]) .session-link").hover()
    page.locator("#recents").get_by_role("button", name="More options for Dinner plans").click()
    expect(menu.get_by_text("Unpin")).to_be_visible()
    menu.get_by_text("Rename").click()
    page.get_by_label("Chat name").fill("Sushi night")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#chatTitle")).to_have_text("Sushi night")
    page.reload()
    more = page.get_by_role("button", name="More options for Sushi night")
    page.get_by_role("button", name="Sushi night", exact=True).hover()
    more.click()
    menu.get_by_text("Delete").click()
    expect(page.get_by_role("dialog", name="Confirm action")).to_contain_text("workspace files")
    page.get_by_role("button", name="Cancel", exact=True).click()
    page.get_by_role("button", name="Sushi night", exact=True).hover()
    more.click()
    menu.get_by_text("Archive").click()
    expect(page.locator("#recents")).not_to_contain_text("Sushi night")
    page.get_by_role("button", name="Search", exact=True).click()
    page.get_by_role("combobox", name="Search").fill("Sushi night")
    page.locator("#searchResults").get_by_role("option", name="Sushi night").click()
    expect(page.locator("article")).to_contain_text("Dinner plans")


@pytest.mark.parametrize("launch_link", ["windows"], indirect=True)
def test_installed_skills_share_the_command_picker(chat_page: Page, tmp_path):
    for name in ("weekly-review", "tune", "notifications"):
        folder = tmp_path / "skills" / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Review this week's progress.\n---\nSummarize."
        )
    draft = chat_page.get_by_role("textbox", name="Message")
    draft.fill("/")
    menu = chat_page.get_by_role("listbox", name="Chat commands")
    skill = menu.get_by_role("option", name="/weekly-review", exact=True)
    expect(skill).to_be_visible()
    expect(skill.locator("svg")).to_have_count(1)
    expect(menu.get_by_role("option", name="/skill:tune", exact=True)).to_be_visible()
    skill.hover()
    tip = chat_page.get_by_role("tooltip")
    expect(tip).to_have_text("Review this week's progress.")
    expect(menu).not_to_contain_text("Review this week's progress.")
    expect(skill).to_have_css("font-weight", "400")
    skill.click()
    expect(draft).to_have_value("/weekly-review")
    expect(tip).to_be_hidden()
    draft.fill("/weekly-r")
    draft.press("Tab")
    expect(draft).to_have_value("/weekly-review")
    # Without host notifications this name belongs to the installed skill.
    draft.fill("/noti")
    menu.get_by_role("option", name="/notifications", exact=True).click()
    expect(draft).to_have_value("/notifications")
    expect(chat_page.locator("#chatAlerts")).to_be_hidden()


@pytest.mark.parametrize(
    ("reason", "guidance"),
    [
        ("Docker could not confirm sandbox cleanup", "Check Docker on the agent host"),
        ("ReadTimeout", "Check what changed before asking Reflexio to continue."),
        ("ConnectTimeout", "Check what changed before asking Reflexio to continue."),
        ("LimitsExceeded", "Verify their outcome before retrying."),
        ("Request budget exhausted", "Verify their outcome before retrying."),
    ],
)
def test_failed_turn_explains_recovery_without_showing_tool_journal(
    chat_page: Page, reason, guidance
):
    page = chat_page
    session = "11111111-1111-4111-8111-111111111111"
    rows = [
        {"kind": "user", "data": "Check this page."},
        {"kind": "context", "data": None},
        {"kind": "cache_read", "data": None},
        {"kind": "tool_started", "id": "internal-id", "data": "browser"},
        {
            "kind": "tool_result",
            "data": {"tool": "browser", "call": "internal-id", "result": {"error": "blocked"}},
        },
        {"kind": "tool_started", "id": "shell-id", "data": "shell"},
        {"kind": "learning_error", "data": "The model returned invalid JSON."},
        {"kind": "finished", "data": f"RuntimeError: {reason}"},
    ]
    for row in rows:
        row["run"] = "turn"
    page.route("**/" + session, lambda route: route.fulfill(json=rows))
    page.evaluate("(id) => localStorage.session = id", session)
    page.reload()
    transcript = page.locator("article")
    expect(transcript).to_contain_text(guidance)
    expect(transcript.locator("section")).to_have_count(3)
    expect(transcript).not_to_contain_text("internal-id")
    expect(transcript.get_by_text('"error": "blocked"', exact=False)).to_be_hidden()
    expect(transcript.locator('[data-kind="activity"] > details > summary')).to_contain_text(
        "Browser action, Workspace command · 1 failed"
    )
    transcript.get_by_text("Activity", exact=True).click()
    expect(transcript.get_by_text("Workspace command · Interrupted")).to_be_visible()
    transcript.get_by_text("Browser action · Failed").click()
    expect(transcript.get_by_text('"error": "blocked"', exact=False)).to_be_visible()


def test_forecast_reply_renders_markdown_from_session(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    run = str(uuid4())
    session.add(run, "user", "**Seven-day forecast?**")
    session.add(
        run,
        "assistant",
        "**Forecast**\n\n| Day | Conditions | High / Low | Rain |\n|---|---|---|---|\n"
        "| Wed | Sunny | 18 / 6°C | 0% |\n\n`weather`\n\n<script>ignored</script>\n\n"
        "[Source](https://example.org) [unsupported](file:///tmp/note)",
    )
    chat_page.evaluate("(id) => localStorage.session = id", session.id)
    chat_page.reload()
    reply = chat_page.get_by_label("Assistant reply")
    expect(reply.get_by_role("columnheader")).to_have_count(4)
    expect(reply.get_by_role("cell", name="Sunny")).to_be_visible()
    expect(reply.locator("strong")).to_have_text("Forecast")
    expect(reply.locator("code")).to_have_text("weather")
    expect(reply.locator("script")).to_have_count(0)
    expect(reply).to_contain_text("<script>ignored</script>")
    expect(reply.get_by_role("link")).to_have_count(1)
    expect(chat_page.get_by_label("Your message")).to_have_text("**Seven-day forecast?**")


def test_weather_tool_result_renders_in_web_and_terminal(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from rich.console import Console

    from reflexio_agent.core.sessions import Session
    from reflexio_agent.interfaces.terminal import tool_forecast_table
    from reflexio_agent.interfaces.weather import SOURCE

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    event = {
        "tool": "build_tool",
        "result": {
            "source": SOURCE,
            "label": "Sunnyvale",
            "data": {
                "latitude": 37.3,
                "longitude": -122,
                "daily_units": {"temperature_2m_min": "°F", "temperature_2m_max": "°F"},
                "daily": {
                    "time": ["2026-12-09", "2026-12-10"],
                    "weather_code": [0, 999],
                    "temperature_2m_min": [20, 25],
                    "temperature_2m_max": [25, 30],
                    "precipitation_probability_max": [0, None],
                },
            },
        },
    }
    table = tool_forecast_table(event)
    assert table is not None
    console = Console(width=80)
    with console.capture() as capture:
        console.print(table)
    assert "20 / 25°F" in capture.get() and "Unknown" in capture.get()
    session = Session(str(uuid4()))
    session.add(str(uuid4()), "tool_result", event)
    chat_page.evaluate("(id) => localStorage.session = id", session.id)
    chat_page.reload()
    card = chat_page.get_by_label("Weather forecast")
    expect(card).to_contain_text("Sunnyvale")
    expect(card.locator(".forecast-track")).to_have_count(2)
    assert card.locator(".forecast-track span").last.evaluate("el => el.style.left") == "50%"
    expect(card.locator(".forecast-day").last).to_contain_text("30°")
    expect(card.locator(".forecast-high")).to_have_text("25°F")
    expect(card).to_contain_text("Open-Meteo")
    assert card.locator("img").first.evaluate("el => el.complete && el.naturalWidth > 0")


def test_old_photo_cannot_block_progress_drafts_or_final_reply(chat_page):
    page = chat_page
    page.set_viewport_size({"width": 390, "height": 844})
    session = "11111111-1111-4111-8111-111111111111"
    rows = [
        {"kind": "user", "id": "first", "run": "a", "data": "An earlier photo"},
        {"kind": "attachment", "run": "a", "data": {"artifact": "old.jpg"}},
        {"kind": "guide", "run": "a", "data": [25, 50]},
        {"kind": "started", "run": "b", "data": {}},
        {"kind": "user", "id": "second", "run": "b", "data": "Describe the logo"},
    ]
    pending = []
    working = "1"
    page.route("**/old.jpg", pending.append)
    page.route(
        "**/" + session, lambda req: req.fulfill(json=rows, headers={"X-Reflexio-Working": working})
    )
    page.evaluate("(id) => localStorage.session = id", session)
    with page.expect_request("**/old.jpg"):
        page.reload()
    expect(page.locator("#runActivity")).to_be_visible()
    expect(page.locator("#stop")).to_be_visible()
    rows.append({"kind": "draft", "data": "Orange", "markdown_html": "<p>Orange</p>"})
    expect(page.locator("article")).to_contain_text("Orange")
    expect(page.locator("#runActivity")).to_have_text("Receiving reply…")
    rows[-1] = {
        "kind": "assistant",
        "id": "third",
        "run": "b",
        "data": "Orange square",
        "markdown_html": "<p>Orange square</p>",
    }
    rows.append({"kind": "finished", "run": "b", "data": "complete"})
    working = "0"
    expect(page.locator("#runActivity")).to_be_hidden()
    expect(page.locator("article")).to_contain_text("Orange square")
    expect(page.locator("[data-kind=draft]")).to_have_count(0)
    assert len(pending) == 1
    pending[0].abort()
    retry = page.locator(".sent-image")
    expect(retry).to_have_accessible_name("Try again")
    with page.expect_request("**/old.jpg"):
        retry.click()
    import base64

    data = page.evaluate("document.createElement('canvas').toDataURL().split(',')[1]")
    pending[1].fulfill(content_type="image/png", body=base64.b64decode(data))
    expect(page.locator(".location-guide img")).to_be_visible()
    expect(retry).to_be_enabled()
    expect(retry).to_have_accessible_name("View attached image")
    expect(page.locator("article")).to_contain_text("Orange square")


@pytest.mark.parametrize("interrupted", ["failed", "stalled"])
def test_open_chat_recovers_missed_final_answer(chat_page, interrupted):
    page = chat_page
    page.set_viewport_size({"width": 390, "height": 844})
    session = "11111111-1111-4111-8111-111111111111"
    rows = [
        {"kind": "started", "run": "a", "data": {}},
        {"kind": "user", "id": "one", "run": "a", "data": "Describe the logo"},
    ]
    polls = []

    def transcript(route):
        if route.request.headers.get("x-reply-version"):
            polls.append(route)
            if interrupted == "failed":
                route.abort()
        elif not polls:
            route.fulfill(
                json=rows, headers={"X-Reflexio-Working": "1", "X-Reply-Version": "2-a.b"}
            )
        else:
            answer = {"kind": "assistant", "id": "two", "run": "a", "data": "White letters"}
            finished = {"kind": "finished", "run": "a", "data": "complete"}
            route.fulfill(json=[*rows, answer, finished], headers={"X-Reflexio-Working": "0"})

    page.route("**/" + session, transcript)
    page.evaluate("(id) => localStorage.session = id", session)
    page.reload()
    expect(page.locator("article")).to_contain_text("Describe the logo")
    editor = page.get_by_role("textbox", name="Message")
    editor.fill("My next question")
    expect(page.locator("article")).to_contain_text("White letters", timeout=8000)
    expect(page.locator("#runActivity")).to_be_hidden()
    expect(page.locator("#stop")).to_be_hidden()
    expect(editor).to_have_value("My next question")
    assert len(polls) == 1


def test_chat_activity_follows_host_across_polls(chat_page):
    session = "11111111-1111-4111-8111-111111111111"
    working = "1"
    rows = [{"kind": "started", "run": "old", "data": {}}]
    chat_page.route(
        "**/" + session, lambda req: req.fulfill(json=rows, headers={"X-Reflexio-Working": working})
    )
    chat_page.evaluate("(id) => localStorage.session = id", session)
    chat_page.reload()
    indicator = chat_page.locator("#runActivity")
    expect(indicator).to_be_visible()
    expect(indicator).to_have_text("Waiting for reply…")
    icon = indicator.locator("svg")
    expect(icon).to_have_attribute("data-state", "scheduled")
    rows.append({"kind": "draft", "data": "partial", "markdown_html": "<p>partial</p>"})
    expect(indicator).to_have_text("Receiving reply…")
    expect(icon).to_have_attribute("data-state", "receiving")

    def disconnect(route):
        route.abort()

    chat_page.route("**/" + session, disconnect)
    expect(indicator).to_have_text("Reconnecting…")
    expect(icon).to_have_attribute("data-state", "reconnecting")
    chat_page.unroute("**/" + session, disconnect)
    expect(indicator).to_have_text("Receiving reply…")
    rows[-1] = {"kind": "assistant", "data": "done", "run": "old", "markdown_html": "<p>done</p>"}
    expect(indicator).to_have_text("Reply received")
    expect(icon).to_have_attribute("data-state", "completed")
    working = "0"
    expect(indicator).to_be_hidden()
    working = "1"
    expect(indicator).to_be_visible()
    chat_page.locator("#newChat").click()
    expect(indicator).to_be_hidden()


def test_open_turn_activity_follows_live_results(chat_page):
    from base64 import b64decode

    session = "11111111-1111-4111-8111-111111111111"
    capture = "00000000000000000000000000000001.png"
    capture_url = f"**/{session}/{capture}"
    working = "1"
    rows = [
        {"kind": "started", "run": "turn", "data": {}},
        {"kind": "trace", "run": "turn", "id": "trace-event", "data": "trace-id"},
        {"kind": "user", "run": "turn", "data": "Read this page."},
        {"kind": "tool_started", "run": "turn", "id": "browser-call", "data": "browser"},
    ]
    chat_page.route(
        "**/" + session, lambda req: req.fulfill(json=rows, headers={"X-Reflexio-Working": working})
    )
    captures = []

    def serve_capture(route):
        captures.append(route.request.url)
        if len(captures) == 1:
            route.fulfill(status=503)
            return
        route.fulfill(
            content_type="image/png",
            body=b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lfsAAAAASUVORK5CYII="
            ),
        )

    chat_page.route(capture_url, serve_capture)
    chat_page.evaluate("(id) => localStorage.session = id", session)
    chat_page.reload()
    indicator = chat_page.locator("#runActivity")
    expect(indicator).to_have_text("Using the browser…")
    expect(indicator.locator("svg")).to_have_attribute("data-state", "tool")
    expect(chat_page.locator("article > section").first).to_have_attribute("data-kind", "user")
    chat_page.get_by_text("Activity", exact=True).click()
    step = chat_page.get_by_text("Browser action · In progress", exact=True)
    step.click()
    expect(step).to_be_focused()
    working = "0"
    expect(chat_page.get_by_text("Browser action · No result recorded", exact=True)).to_be_focused()
    expect(indicator).to_be_hidden()
    working = "1"
    expect(step).to_be_focused()
    rows.append(
        {
            "kind": "tool_result",
            "run": "turn",
            "data": {
                "tool": "browser",
                "call": "browser-call",
                "result": {"page": "Page contents " * 1200, "artifact": capture},
            },
        }
    )
    completed = chat_page.get_by_text("Browser action", exact=True)
    expect(completed).to_be_focused()
    expect(chat_page.get_by_text("Image unavailable.")).to_be_visible()
    expect(indicator).to_have_text("Waiting for reply…")
    completed.click()
    completed.click()
    capture_image = chat_page.get_by_role("img", name="Tool result image")
    expect(capture_image).to_be_visible()
    output = chat_page.locator('[data-kind="activity"] pre')
    output.focus()
    expect(output).to_be_focused()
    output.evaluate(
        """element => {
            element.scrollTop = 200;
            window.getSelection().setBaseAndExtent(element.firstChild, 0, element.firstChild, 8);
        }"""
    )
    rows.append({"kind": "draft", "data": "Draft reply"})
    expect(chat_page.get_by_text("Draft reply", exact=True)).to_be_visible()
    expect(capture_image).to_be_visible()
    expect(output).to_be_focused()
    assert output.evaluate("element => element.scrollTop") == 200
    assert chat_page.evaluate("window.getSelection().toString()") == '{\n  "pag'
    assert len(captures) == 2


def test_streaming_reply_leaves_reader_in_place_until_they_jump(chat_page):
    page = chat_page
    session = "11111111-1111-4111-8111-111111111111"
    working = "0"
    rows = [
        {"kind": "started", "run": "turn", "data": {}},
        {"kind": "user", "run": "turn", "data": "Read this thread."},
        {"kind": "assistant", "id": "reply", "data": "\n".join(f"Line {i}" for i in range(100))},
        {"kind": "finished", "run": "turn", "data": "complete"},
    ]
    page.route(
        "**/" + session,
        lambda req: req.fulfill(json=rows, headers={"X-Reflexio-Working": working}),
    )
    page.evaluate("(id) => localStorage.session = id", session)
    page.reload()
    jump = page.get_by_role("button", name="Jump to latest")
    transcript = page.locator("article")
    expect(transcript).to_contain_text("Line 99")
    expect(jump).to_be_hidden()
    working = "1"
    rows.extend(
        [
            {"kind": "started", "run": "new", "data": {}},
            {"kind": "draft", "data": "New streamed reply"},
        ]
    )
    expect(transcript).to_contain_text("New streamed reply")
    expect(jump).to_be_hidden()
    transcript.evaluate("article => { article.scrollTop = 70; }")
    expect(jump).to_be_visible()
    expect(jump).to_have_text("")
    expect(jump).to_have_attribute("title", "Jump to latest")
    expect(jump.locator('svg[aria-hidden="true"]')).to_be_visible()
    rows[-1]["data"] += "\nNext line"
    expect(transcript).to_contain_text("Next line")
    assert transcript.evaluate("article => article.scrollTop") == 70
    jump.click()
    expect(jump).to_be_hidden()
    expect(transcript).to_be_focused()
    rows[-1]["data"] += "\nLater line"
    expect(transcript).to_contain_text("Later line")
    expect(jump).to_be_hidden()

    rows[-1:-1] = [
        {"kind": "tool_started", "run": "new", "id": "shell", "data": "shell"},
        {
            "kind": "tool_result",
            "run": "new",
            "data": {"tool": "shell", "call": "shell", "result": "\n".join(map(str, range(100)))},
        },
    ]
    page.get_by_text("Activity", exact=True).click()
    page.locator("article details details summary").click()
    expect(page.locator("article details details pre")).to_be_visible()
    transcript.evaluate("article => { article.scrollTop = 70; }")
    expect(jump).to_be_visible()
    opened_at = transcript.evaluate("article => article.scrollTop")
    rows[-1]["data"] = "New streamed reply\nNext line\nStreaming again"
    expect(transcript).to_contain_text("Streaming again")
    assert transcript.evaluate("article => article.scrollTop") == opened_at
    jump.click()
    expect(jump).to_be_hidden()
    rows[-1]["data"] += "\nFollowing again"
    expect(transcript).to_contain_text("Following again")
    expect(jump).to_be_hidden()


def test_text_drafts_stay_with_the_new_chat_or_conversation(chat_page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("My first conversation")
    draft.press("Enter")
    conversation = page.locator(".session-link").get_by_text("My first conversation", exact=True)
    expect(conversation).to_be_visible()
    expect(draft).to_be_empty()
    draft.fill("A follow-up draft")
    page.locator("#newChat").click()
    expect(draft).to_be_empty()
    draft.fill("A separate new chat draft")
    conversation.click()
    expect(draft).to_have_value("A follow-up draft")
    page.reload()
    expect(draft).to_have_value("A follow-up draft")
    page.locator("#newChat").click()
    expect(draft).to_have_value("A separate new chat draft")
    draft.press("Enter")
    expect(draft).to_be_empty()
    page.locator("#newChat").click()
    expect(draft).to_be_empty()
    conversation.click()
    expect(draft).to_have_value("A follow-up draft")


@pytest.mark.parametrize("switch_chats", [True, False])
def test_pending_send_preserves_newer_edits(chat_page, switch_chats):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    draft.fill("Original conversation")
    draft.press("Enter")
    conversation = page.locator(".session-link").get_by_text("Original conversation", exact=True)
    expect(page.get_by_role("region", name="Assistant reply")).to_be_visible()
    accepted = []
    page.route("**/send", lambda route: accepted.append(route), times=1)
    draft.fill("Submitted follow-up")
    with page.expect_request("**/send"):
        draft.press("Enter")
    if switch_chats:
        page.locator("#newChat").click()
        conversation.click()
    expect(draft).to_have_value("Submitted follow-up")
    draft.fill("A newer draft")
    if switch_chats:
        draft.press("Enter")
    else:
        page.evaluate(
            "text => localStorage.setItem('reflexioDraft:' + localStorage.session, text)",
            "Another tab saved this",
        )
    with page.expect_response("**/send"):
        accepted[0].continue_()
    expect(draft).to_have_value("A newer draft")
    expect(page.get_by_role("region", name="Your message")).to_have_count(2)
    page.reload()
    expect(draft).to_have_value("A newer draft" if switch_chats else "Another tab saved this")


def test_send_from_new_chat_preserves_a_draft_saved_by_another_tab(chat_page):
    page = chat_page
    draft = page.get_by_role("textbox", name="Message")
    held = []
    page.route("**/send", lambda route: held.append(route), times=1)
    draft.fill("Start a conversation")
    with page.expect_request("**/send"):
        draft.press("Enter")
    draft.fill("Follow up here")
    page.evaluate("localStorage.setItem('reflexioDraft:new', 'Unsaved text in another tab')")
    with page.expect_response("**/send"):
        held[0].continue_()
    expect(page.get_by_role("region", name="Assistant reply")).to_be_visible()
    expect(draft).to_have_value("Follow up here")
    page.locator("#newChat").click()
    expect(draft).to_have_value("Unsaved text in another tab")


def test_find_matches_and_quote_selection_in_the_current_chat(chat_page):
    from reflexio_agent.interfaces.rich_reply import render_reply

    page = chat_page
    session = "11111111-1111-4111-8111-111111111111"
    other = "22222222-2222-4222-8222-222222222222"
    code = "before match\n" * 100 + "find_in_code\n" + "after match\n" * 100
    rows = [
        {"kind": "user", "run": "turn", "data": "Can you explain the [plan]?"},
        {
            "kind": "assistant",
            "run": "turn",
            "id": "reply",
            "data": "The [plan] is simple.",
            "markdown_html": "<p>The [<strong>plan</strong>]<br>is\nsimple.</p>",
        },
        {
            "kind": "assistant",
            "run": "turn",
            "id": "code",
            "data": code,
            "markdown_html": render_reply(f"```python\n{code}```"),
        },
        {
            "kind": "assistant",
            "run": "turn",
            "id": "rich",
            "data": "Rich reply",
            "markdown_html": (
                '<div class="rich-reply">'
                + "<p>First paragraph</p>" * 75
                + '<div>separate</div><div>blocks</div><p style="display:none">Invisible word</p>'
                + "<dl><dt>Server</dt><dd>Online</dd></dl>"
                + "<details><summary>More</summary><p>Hidden match</p></details>"
                + "<p>Card match</p></div>"
            ),
        },
    ]
    page.route("**/sidebar", lambda req: req.fulfill(json=[{"id": other, "title": "Other chat"}]))
    page.route("**/" + session, lambda req: req.fulfill(json=rows))
    page.evaluate("(id) => localStorage.session = id", session)
    page.reload()
    reply = page.get_by_role("region", name="Assistant reply").filter(has_text="The [plan]")
    expect(reply).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 780})
    page.locator("#sidebarToggle").click()
    expect(page.locator("#sidebar")).to_be_visible()
    page.keyboard.press("Control+f")
    expect(page.locator("#sidebar")).to_be_hidden()
    page.set_viewport_size({"width": 1280, "height": 720})
    find = page.get_by_role("searchbox", name="Find in this chat")
    expect(find).to_be_focused()
    find.fill("absent")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("No matches")
    find.fill("[PLAN]")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("1 of 2")
    find.press("Enter")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("2 of 2")
    assert page.evaluate("Array.from(CSS.highlights.get('chat-current-match'))[0].toString()") == (
        "[plan]"
    )
    page.get_by_role("button", name="Previous match").click()
    expect(page.locator('#chatFind [role="status"]')).to_have_text("1 of 2")
    find.fill("[plan] is simple")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("1 of 1")
    find.fill("[plan]is")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("No matches")
    find.fill("Hidden match")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("No matches")
    find.fill("Invisible word")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("No matches")
    find.fill("separateblocks")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("No matches")
    find.fill("ServerOnline")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("No matches")
    find.fill("Hidden match")
    page.locator(".rich-reply summary").click()
    expect(page.locator('#chatFind [role="status"]')).to_have_text("1 of 1")
    find.fill("Card match")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("1 of 1")
    assert page.locator(".rich-reply").evaluate("card => card.scrollTop") > 0
    find.fill("find_in_code")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("1 of 1")
    assert page.locator(".code-card pre").evaluate("code => code.scrollTop") > 0
    assert page.evaluate(
        """() => {
          const match = [...CSS.highlights.get("chat-current-match")][0].getBoundingClientRect();
          const code = document.querySelector(".code-card pre").getBoundingClientRect();
          return match.top >= code.top - 1 && match.bottom <= code.bottom;
        }"""
    )
    page.get_by_role("button", name="Close chat find").click()
    expect(find).to_be_hidden()
    expect(page.locator("#chat textarea")).to_be_focused()
    assert not page.evaluate("CSS.highlights.has('chat-matches')")
    page.locator("#openSearch").click()
    page.get_by_role("option", name="Find in this chat").click()
    expect(find).to_be_focused()
    find.fill("Visible partial reply")
    expect(page.locator('#chatFind [role="status"]')).to_have_text("No matches")
    rows.append({"kind": "draft", "data": "Visible partial reply"})
    expect(page.locator('#chatFind [role="status"]')).to_have_text("1 of 1")
    page.keyboard.press("Escape")
    expect(find).to_be_hidden()

    message = page.get_by_role("textbox", name="Message")
    message.fill("Can you expand on this?")
    reply.locator("strong").evaluate("node => { window.getSelection().selectAllChildren(node); }")
    rows[-1]["data"] = "Another turn is streaming"
    expect(page.locator("article")).to_contain_text("Another turn is streaming")
    reply.get_by_role("button", name="Quote in reply").click()
    expect(message).to_have_value("> plan\n\nCan you expand on this?")
    expect(message).to_be_focused()
    page.reload()
    expect(message).to_have_value("> plan\n\nCan you expand on this?")
    reply.get_by_role("button", name="Quote in reply").click()
    expect(message).to_have_value("> The [plan] is simple.\n\n> plan\n\nCan you expand on this?")
    pending = []
    page.route("**/" + other, lambda req: pending.append(req))
    page.get_by_role("button", name="Other chat", exact=True).click()
    expect(reply).to_have_count(0)
    expect(message).to_be_empty()


def test_model_composed_html_replays_in_chat(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session
    from reflexio_agent.interfaces.rich_reply import terminal_reply

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    reply = (
        "Study plan\n\n```rich-html\n<section style='display:grid;position:fixed'>"
        "<h3>Afternoon</h3><p>Reading · 3 hours <progress max='4' value='3'></progress></p>"
        "<details><summary>Breakdown</summary><span style='color:#234567'>Practice</span>"
        "</details><img src='/unwanted'><script>ignored()</script></section>\n```\n\n"
        "```html\n<p>Example code</p>\n```"
    )
    session.add(str(uuid4()), "assistant", reply)
    assert "Reading · 3 hours" in terminal_reply(reply)
    assert "<section" not in terminal_reply(reply)
    assert "<p>Example code</p>" in terminal_reply(reply)
    chat_page.evaluate("(id) => localStorage.session = id", session.id)
    chat_page.reload()
    visual = chat_page.locator(".rich-reply")
    expect(visual.locator("section")).to_have_css("display", "grid")
    expect(visual.locator("section")).to_have_css("position", "static")
    expect(visual.locator("progress")).to_have_attribute("value", "3")
    visual.get_by_text("Breakdown").click()
    expect(visual.get_by_text("Practice")).to_have_css("color", "rgb(35, 69, 103)")
    expect(visual.locator("img, script")).to_have_count(0)
    expect(chat_page.locator(".markdown pre")).to_contain_text("<p>Example code</p>")
    card = chat_page.locator(".code-card")
    expect(card.locator(".code-language")).to_have_text("Preview")
    expect(card.locator(".code-preview-body > p")).to_have_text("Example code")
    expect(card.locator("pre")).to_be_hidden()
    card.get_by_role("button", name="Back to code").click()
    expect(card.locator(".code-language")).to_have_text("HTML")
    expect(card.locator("code .nt").first).to_be_visible()
    wrap = card.get_by_role("button", name="Wrap lines")
    wrap.click()
    expect(card.locator("pre")).to_have_css("white-space", "pre-wrap")
    wrap.click()
    expect(wrap).to_have_attribute("aria-pressed", "false")
    chat_page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    card.get_by_role("button", name="Copy code").click()
    expect(card.get_by_role("status")).to_have_text("Copied")
    assert chat_page.evaluate("navigator.clipboard.readText()") == "<p>Example code</p>\n"
    card.get_by_role("button", name="Preview").click()
    expect(card.locator(".code-preview-body > p")).to_have_text("Example code")
    expect(card.locator("pre")).to_be_hidden()
    with chat_page.expect_download() as pending:
        card.get_by_role("button", name="Download code").click()
    download = pending.value
    assert download.suggested_filename == "snippet.html"
    assert download.path().read_bytes() == b"<p>Example code</p>\n"
    card.get_by_role("button", name="Back to code").click()
    expect(card.locator("pre")).to_be_visible()


def test_code_preview_markdown_and_plain_source(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add(str(uuid4()), "assistant", "```md\n## Schedule\n```\n\n```unknown\n<a>\n```")
    chat_page.evaluate("(id) => localStorage.session = id", session.id)
    chat_page.reload()
    cards = chat_page.locator(".code-card")
    cards.first.get_by_role("button", name="Preview", exact=True).click()
    expect(cards.first.get_by_role("heading", name="Schedule")).to_be_visible()
    cards.last.get_by_role("button", name="Preview source").click()
    expect(cards.last.locator(".code-preview-body pre")).to_have_text("<a>")
    expect(cards.last.locator(".code-preview-body a")).to_have_count(0)


@pytest.mark.parametrize("theme,width", [("light", 1000), ("dark", 375)])
def test_rich_reply_preserves_segment_geometry_and_fill(chat_page, theme, width):
    from reflexio_agent.interfaces.rich_reply import render_reply

    reply = (
        "```rich-html\n<div style='display:flex;gap:2px'>"
        "<span style='flex:3 1 0;min-width:0;height:28px;background:#225588;color:white'>75</span>"
        "<span style='flex:1 1 0;min-width:0;background:rgb(50, 100, 70);color:white;"
        "box-shadow:var(--shadow)'>25</span></div>\n```"
    )
    chat_page.set_viewport_size({"width": width, "height": 700})
    chat_page.evaluate(
        """([theme, html]) => {
            document.documentElement.dataset.theme = theme;
            const section = document.createElement('section');
            section.className = 'markdown';
            section.innerHTML = html;
            document.querySelector('article').append(section);
        }""",
        [theme, render_reply(reply)],
    )
    left, right = chat_page.locator(".rich-reply span").all()
    expect(left).to_have_css("background-color", "rgb(34, 85, 136)")
    expect(right).to_have_css("background-color", "rgb(50, 100, 70)")
    expect(right).to_have_css("color", "rgb(255, 255, 255)")
    expect(left).to_have_css("height", "28px")
    assert left.evaluate("el => el.offsetWidth") == pytest.approx(
        3 * right.evaluate("el => el.offsetWidth"), abs=2
    )


def test_phone_rich_reply_scrolls_with_the_conversation(
    shared_chat_browser, launch_link, tmp_path, monkeypatch
):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    run = str(uuid4())
    session.add(run, "user", "Show my connection")
    rows = "".join(
        f"<tr><td>10:{i:02}</td><td>Boarding at the connecting gate {i}</td></tr>"
        for i in range(24)
    )
    session.add(
        run,
        "assistant",
        f"```rich-html\n<section><h2>Itinerary</h2><table>{rows}</table>"
        "<p>End of timeline</p></section>\n```",
    )
    with shared_chat_browser.new_context(
        viewport={"width": 390, "height": 780}, is_mobile=True, has_touch=True
    ) as context:
        page = context.new_page()
        page.add_init_script(f"localStorage.session = '{session.id}'")
        page.goto(launch_link)
        card = page.locator(".rich-reply")
        expect(card.get_by_text("Itinerary")).to_be_in_viewport()
        assert card.evaluate("c => c.scrollHeight <= c.clientHeight + 1")
        # End the swipe before scrolling in the opposite direction.
        prompt = page.locator("article [data-kind=user]")
        expect(prompt).not_to_be_in_viewport()
        # Anchor the swipe inside a visible table cell after the first paint.
        # Deliver each move even on runners that skip animation frames.
        cell = card.locator("td").nth(3)
        expect(cell).to_be_in_viewport()
        cell.tap(trial=True)
        expect(prompt).not_to_be_in_viewport()
        rect = cell.bounding_box()
        assert rect
        touch = context.new_cdp_session(page)
        for offset in range(0, 261, 20):
            touch.send(
                "Input.dispatchTouchEvent",
                {
                    "type": "touchMove" if offset else "touchStart",
                    "touchPoints": [
                        {
                            "x": rect["x"] + rect["width"] / 2,
                            "y": rect["y"] + rect["height"] / 2 + offset,
                        }
                    ],
                },
            )
        touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        expect(prompt).to_be_in_viewport()
        assert card.evaluate("c => c.scrollTop") == 0
        jump = page.get_by_role("button", name="Jump to latest")
        transcript = page.locator("article")
        height = transcript.evaluate("a => a.clientHeight")
        transcript.evaluate("a => a.scrollTop = a.scrollHeight")
        expect(jump).to_be_hidden()
        page.get_by_role("textbox", name="Message").fill("One\nTwo\nThree\nFour")
        page.wait_for_function(
            "h => document.querySelector('article').clientHeight < h", arg=height
        )
        expect(card.get_by_text("End of timeline")).to_be_in_viewport()

        transcript.evaluate("a => a.scrollTop = 0")
        jump.tap()
        expect(card.get_by_text("End of timeline")).to_be_in_viewport()
        expect(jump).to_be_hidden()
        read = page.get_by_role("button", name="Read aloud")
        read.dispatch_event("pointerenter", {"pointerType": "touch"})
        expect(read.locator(".reply-tip")).to_be_hidden()

        # Rebuilding the same reply with localized actions must keep its end visible.
        page.evaluate("""() => {
            Object.defineProperty(navigator, 'language', {value: 'es-MX', configurable: true});
            window.dispatchEvent(new Event('languagechange'));
        }""")
        expect(page.locator("article .markdown")).to_have_attribute("data-reply-language", "es")
        expect(card.get_by_text("End of timeline")).to_be_in_viewport()
        page.set_viewport_size({"width": 844, "height": 390})
        expect(card).to_have_css("max-height", "none")


def test_saved_rich_reply_grid_spacing_and_disclosure(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add(
        str(uuid4()),
        "assistant",
        "```rich-html\n<section style='border:1px solid #89919b66;padding:18px'>"
        "<h3 style='margin:0 0 4px'>Deep focus</h3>"
        "<div role='img' aria-label='Timeline'>90m</div>"
        "<div style='display:grid;grid-template-columns:repeat(3,1fr);gap:12px;"
        "border-top:1px solid #89919b66;padding:14px 0'>"
        "<div>210 min</div><div>30 min</div><div>87.5%</div></div>"
        "<details><summary>Trade-offs</summary><ul><li>More focus</li></ul></details>"
        "</section>\n```",
    )
    chat_page.evaluate("(id) => localStorage.session = id", session.id)
    chat_page.reload()
    visual = chat_page.locator(".rich-reply")
    expect(visual).to_have_css("border-top-width", "0px")
    expect(visual.locator("h3")).to_have_css("margin-bottom", "4px")
    expect(visual.get_by_role("img", name="Timeline")).to_be_visible()
    grid = visual.locator("section > div").filter(has=chat_page.get_by_text("87.5%", exact=True))
    expect(grid).to_have_css("border-top-width", "1px")
    cells = grid.locator(":scope > div")
    assert len(set(cells.evaluate_all("els => els.map(el => el.offsetTop)"))) == 1
    visual.get_by_text("Trade-offs").click()
    expect(visual.get_by_text("More focus")).to_be_visible()


@pytest.mark.parametrize("width,theme", [(1100, "light"), (390, "dark")])
def test_static_outfit_preview_streams_without_source_and_keeps_following(
    chat_page, tmp_path, monkeypatch, width, theme
):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    run = str(uuid4())
    session.add(run, "user", "Can you render a person with your recommended wearing?")
    source = (
        "<!doctype html><html><head><style>svg {display:block;margin:auto}</style></head>"
        '<body><svg viewBox="0 0 150 240" aria-label="Tomorrow’s outfit">'
        '<circle cx="75" cy="28" r="17" fill="#985c40"/>'
        '<path fill="#ffffff" d="M52 52H98V120H52Z"/>'
        '<path fill="#f3dfbd" d="M32 55L67 49V128H46V85L32 128L16 122Z"/>'
        '<path fill="#4477aa" d="M47 127H103L99 215H80L75 150L70 215H51Z"/>'
        "</svg></body></html>"
    )
    intro = "Here’s tomorrow’s outfit.\n\n```html\n"
    session.write_draft(intro + source[:120])
    page = chat_page
    page.set_viewport_size({"width": width, "height": 780})
    page.evaluate(
        "([id, theme]) => {localStorage.session=id;localStorage.theme=theme}", [session.id, theme]
    )
    page.reload()
    card = page.locator("article .code-card")
    expect(card).to_contain_text("Loading…")
    expect(card.locator("pre, iframe")).to_have_count(0)
    draft = page.locator("#chat textarea")
    draft.fill("Keep this draft")
    session.clear_draft()
    session.add(run, "assistant", intro + source + "\n```")
    frame = card.frame_locator("iframe")
    expect(frame.locator("svg")).to_be_visible()
    expect(frame.locator("path").last).to_have_css("fill", "rgb(68, 119, 170)")
    expect(card.locator("iframe")).to_have_attribute("sandbox", "")
    expect(card.locator("pre")).to_be_hidden()
    expect(draft).to_be_focused()
    expect(draft).to_have_value("Keep this draft")
    assert card.evaluate("n => n.getBoundingClientRect().width <= innerWidth")
    session.add(str(uuid4()), "assistant", "Next reply. " * 200 + "Still visible.")
    expect(page.get_by_text("Still visible.")).to_be_visible()
    page.wait_for_function(
        "() => {const a=document.querySelector('#chat article');"
        "return a.scrollHeight-a.clientHeight-a.scrollTop < 3}"
    )
    card.get_by_role("button", name="Back to code").click()
    assert card.locator("pre").text_content() == source + "\n"
    session.add(str(uuid4()), "assistant", "Later reply.")
    expect(page.get_by_text("Later reply.")).to_be_visible()
    expect(card.locator("pre")).to_be_visible()
    card.get_by_role("button", name="Preview", exact=True).click()
    expect(frame.locator("svg")).to_be_visible()


def test_styled_fragment_and_svg_preview_preserve_the_chat(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add(
        str(uuid4()),
        "assistant",
        "```html\n<style>p{color:#765432}.extra{display:none}"
        ".extra.active{display:block}</style><p class='extra active'>Fleece</p>"
        "<details><summary>More</summary>Hidden notes</details>"
        "<div class='extra'>Hidden notes</div>"
        "<span style='visibility:hidden'>Private</span>\n```\n\n"
        "```svg\n<svg viewBox='0 0 30 30'><title>Badge</title>"
        "<circle r='10' cx='15' cy='15'/></svg>\n```",
    )
    chat_page.evaluate("(id) => localStorage.session = id", session.id)
    chat_page.reload()
    cards = chat_page.locator(".code-card")
    expect(cards.first.frame_locator("iframe").locator("p")).to_have_css(
        "color", "rgb(118, 84, 50)"
    )
    expect(cards.last.frame_locator("iframe").locator("circle")).to_be_visible()
    expect(chat_page.locator("article style, article script")).to_have_count(0)
    chat_page.route("**/speech", lambda route: route.abort())
    with chat_page.expect_request("**/speech") as request:
        chat_page.get_by_role("button", name="Read aloud", exact=True).click()
    assert request.value.post_data_json["text"].split() == ["Fleece", "More", "Badge"]
    chat_page.keyboard.press("Control+f")
    find = chat_page.locator("#chatFind input")
    find.fill("Fleece")
    expect(chat_page.locator('#chatFind [role="status"]')).to_have_text("1 of 1")
    expect(chat_page.locator(".preview-caption:visible")).to_have_text("Fleece More")
    find.fill("Hidden notes")
    expect(chat_page.locator('#chatFind [role="status"]')).to_have_text("No matches")
    find.press("Escape")
    expect(chat_page.locator(".preview-caption")).to_have_count(0)


@pytest.mark.parametrize("end", ["\n```", ""])
def test_full_html_document_runs_inline_in_isolated_frame(chat_page, tmp_path, monkeypatch, end):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add(
        str(uuid4()),
        "assistant",
        "```html\n<!DOCTYPE html><html><head><style>"
        ":root {--ink:#527fca} #total {color:var(--ink)}"
        "@media(prefers-color-scheme:dark){:root {--ink:#ffffff}}"
        "</style></head><body><button>Calculate</button><output id='total'></output>"
        "<script>document.querySelector('button').onclick = () => {"
        "document.querySelector('output').textContent = (90 + 90 + 30) + ' min';"
        "};</script></body></html>" + end,
    )
    chat_page.evaluate("(id) => localStorage.session = id", session.id)
    chat_page.reload()
    # Let Chromium resolve embedded color schemes instead of forcing light in every frame.
    chat_page.emulate_media(color_scheme="null")
    button = chat_page.get_by_role("button", name="Preview", exact=True)
    expect(chat_page.locator(".code-card iframe")).to_be_visible()
    expect(button).to_be_hidden()
    frame = chat_page.frame_locator(".code-card iframe")
    chat_page.evaluate("document.documentElement.dataset.theme = 'light'")
    frame.get_by_text("Calculate").click()
    expect(frame.locator("output")).to_have_text("210 min")
    expect(frame.locator("output")).to_have_css("color", "rgb(82, 127, 202)")
    chat_page.evaluate("document.documentElement.dataset.theme = 'dark'")
    expect(frame.locator("output")).to_have_css("color", "rgb(255, 255, 255)")
    chat_page.emulate_media(color_scheme="light")
    chat_page.evaluate("document.documentElement.dataset.theme = 'system'")
    expect(frame.locator("output")).to_have_css("color", "rgb(82, 127, 202)")
    expect(chat_page.locator(".code-card iframe")).to_have_attribute("sandbox", "allow-scripts")
    assert frame.locator("body").evaluate("() => self.origin") == "null"
    session.add(str(uuid4()), "assistant", "Conversation updated.")
    expect(chat_page.get_by_text("Conversation updated.", exact=True)).to_be_visible()
    expect(frame.locator("output")).to_have_text("210 min")
    chat_page.get_by_role("button", name="Back to code").click()
    expect(chat_page.locator(".code-card iframe")).to_have_count(0)
    button.click()
    expect(button).to_be_hidden()
    expect(chat_page.locator(".code-card iframe")).to_have_count(1)


def test_reply_actions_copy_read_pause_resume_and_retry(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    source = Session(str(uuid4()))
    for prompt in ["first", "second", "third"]:
        run = str(uuid4())
        source.add(run, "user", prompt)
        source.add(run, "assistant", f"**Answer** to {prompt}")
        source.add(run, "finished", "complete")
    chat_page.add_init_script("""localStorage.speechEngine = "system";
    Object.defineProperty(window, "speechSynthesis", {value: {
        getVoices() {return [{name: "Basic", lang: navigator.language, localService: true},
            {name: "Enhanced", lang: navigator.language, localService: true}];},
        speak(u) { window.spoken = u; }, pause() {}, resume() {}, cancel() {}
    }});
    Object.defineProperty(window, "SpeechSynthesisUtterance", {value: class {
        constructor(text) {this.text = text;}
    }});""")
    chat_page.evaluate("(id) => localStorage.session = id", source.id)
    chat_page.reload()
    row = chat_page.get_by_role("group", name="Reply actions").nth(1)
    chat_page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    row.get_by_role("button", name="Copy reply").click()
    assert chat_page.evaluate("navigator.clipboard.readText()") == "**Answer** to second"
    chat_page.evaluate("""() => {
        Object.defineProperty(navigator, "clipboard", {value: undefined});
        document.execCommand = command => {
            window.copied = command === "copy" ? document.activeElement.value : "";
            return Boolean(window.copied);
        };
    }""")
    row.get_by_role("button", name="Copy reply").click()
    expect(row.get_by_text("Copied", exact=True)).to_be_attached()
    assert chat_page.evaluate("window.copied") == "**Answer** to second"
    expect(row.get_by_role("button", name="Copy reply")).to_be_focused()

    for name in ("Read aloud", "Pause reading", "Resume reading"):
        control = row.get_by_role("button", name=name)
        control.hover()
        expect(control.locator(".reply-tip")).to_be_visible()
        expect(control.locator(".reply-tip")).to_have_text(name)
        control.click()
    assert chat_page.evaluate("window.spoken.voice.name") == "Enhanced"
    assert chat_page.evaluate("window.spoken.text") == "Answer to second"
    chat_page.evaluate("window.spoken.onend()")
    expect(row.get_by_role("button", name="Read aloud")).to_be_visible()
    row.get_by_role("button", name="Read aloud").click()
    chat_page.evaluate("window.spoken.onerror()")
    expect(row.get_by_text("Read aloud unavailable")).to_be_visible()
    expect(row.get_by_role("button", name="Read aloud")).to_be_visible()
    retry_requests = []
    chat_page.route("**/retry", lambda route: retry_requests.append(route))
    row.get_by_role("button", name="Retry in a new chat").click()
    expect(chat_page.get_by_text("Regenerating…")).to_be_visible()
    expect(chat_page.get_by_text("Answer", exact=True)).to_have_count(3)
    expect(chat_page.get_by_text("Answer", exact=True).nth(1)).to_be_hidden()
    retry_requests[0].continue_()
    chat_page.wait_for_function("id => localStorage.session !== id", arg=source.id)
    branch = Session(chat_page.evaluate("localStorage.session"))
    expect(chat_page.get_by_role("group", name="Reply actions")).to_have_count(2)
    assert [e["data"] for e in branch.events() if e["kind"] == "user"] == ["first", "second"]
    assert len(source.events()) == 9


def test_stopped_turn_retry_reuses_prompt_and_attachment(chat_page, tmp_path, monkeypatch):
    from pathlib import Path
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    source = Session(str(uuid4()))
    prompt = "Use this weather card."
    image = (
        Path(__file__).parents[1] / "src/reflexio_agent/interfaces/assets/app-icon.png"
    ).read_bytes()
    artifact = source.artifact(image, ".png")
    source.add("weather", "user", prompt)
    source.add("weather", "attachment", {"artifact": artifact.name})
    stopped = source.add("weather", "finished", "KeyError")
    chat_page.evaluate("(id) => localStorage.session = id", source.id)
    chat_page.reload()
    failure = chat_page.locator('section[data-kind="finished"]').filter(has_text="KeyError")
    retry = failure.get_by_role("button", name="Retry in a new chat")
    expect(failure.get_by_text("Task stopped", exact=True)).to_be_visible()
    expect(failure.get_by_role("button")).to_have_count(1)
    expect(retry.locator("svg")).to_be_visible()
    retry.hover()
    expect(retry.locator(".reply-tip")).to_be_visible()
    expect(chat_page.get_by_role("button", name="View attached image")).to_be_enabled()
    draft = chat_page.locator("#chat textarea")
    for directive in ("Use GPT-5 for this chat", "Use low reasoning effort for this message"):
        draft.fill(directive)
        draft.press("Enter")
        chat_page.locator("#saveModel").click()
    with chat_page.expect_request("**/retry") as retry_request:
        retry.click()
    assert retry_request.value.post_data_json["reply"] == stopped["id"]
    assert retry_request.value.post_data_json["selection"]["effort"] == "low"
    expect(chat_page.get_by_role("region", name="Assistant reply")).to_be_visible()
    expect(chat_page.get_by_role("button", name="View attached image")).to_be_enabled()
    branch = Session(chat_page.evaluate("localStorage.session"))
    assert branch.id != source.id
    expect(chat_page.locator("#chatModel")).to_contain_text("GPT-5 · Medium")
    rows = branch.events()
    assert [e["data"] for e in rows if e["kind"] == "user"] == [prompt]
    reused = next(e["data"]["artifact"] for e in rows if e["kind"] == "attachment")
    assert branch.artifact_path(reused).read_bytes() == image
    assert source.events()[-1] == stopped


@pytest.mark.parametrize("scenario", ["pending", "failed", "later-turn"])
def test_retry_keeps_first_prompt_visible(chat_page, scenario):
    page = chat_page
    message = page.get_by_role("textbox", name="Message")
    message.fill("First prompt")
    message.press("Enter")
    retry = page.get_by_role("button", name="Retry in a new chat")
    expect(retry).to_be_visible()
    source = page.evaluate("localStorage.session")
    prompt = page.get_by_label("Your message")
    prompt.evaluate("(node) => { window.originalPrompt = node; }")
    branch = None
    pending = scenario == "pending"

    waiting = False
    page.evaluate("privateDesktop.presence({desktop: true})")

    def branch_poll(poll):
        rows = (
            []
            if pending
            else [{"kind": "finished", "run": "retry", "data": "Provider unavailable."}]
        )
        if scenario == "later-turn":
            rows.append(
                {"id": "later-prompt", "kind": "user", "run": "later", "data": "First prompt"}
            )
        headers = {"X-Reflexio-Working": "1" if pending else "0"}
        if waiting:
            headers["X-Reflexio-Waiting"] = "credentials"
        poll.fulfill(json=rows, headers=headers)

    def delay_branch_prompt(route):
        nonlocal branch
        response = route.fetch()
        branch = response.json()
        # A real retry can return its branch ID before the worker journals the first prompt.
        page.route(f"**/{branch}", branch_poll)
        if pending:
            page.route(f"**/{branch}", lambda poll: poll.fulfill(status=503), times=1)
        route.fulfill(response=response)

    page.route("**/retry", delay_branch_prompt, times=1)
    with page.expect_response(
        lambda response: response.ok and branch and response.url.endswith(f"/{branch}")
    ):
        retry.click()
    if not pending:
        expect(page.get_by_text("Provider unavailable.", exact=True)).to_be_visible()
        assert prompt.evaluate("(node) => node === window.originalPrompt") == (scenario == "failed")
        expect(page.locator("#chat .empty")).to_be_hidden()
        if scenario == "failed":
            expect(page.locator("article > section").first).to_have_text("First prompt")
            page.locator("#sidebarSettings").click()
            page.get_by_role("button", name="General", exact=True).click()
            page.locator("#interfaceLanguage").select_option("es")
            page.get_by_role("button", name="Configuración · Volver al chat", exact=True).click()
            assert page.get_by_label("Tu mensaje").evaluate(
                "(node) => node === window.originalPrompt"
            )
        return
    expect(page.get_by_text("Regenerating…", exact=True)).to_be_visible()
    expect(prompt).to_have_text("First prompt")
    expect(page.locator("#chat .empty")).to_be_hidden()
    expect(retry).to_be_hidden()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    with page.expect_response(lambda response: response.ok and response.url.endswith(f"/{branch}")):
        page.locator(f'.session-link[data-id="{branch}"]').click()
    expect(page.get_by_text("Regenerating…", exact=True)).to_be_visible()
    expect(prompt).to_have_text("First prompt")
    waiting = True
    expect(page.locator("#runActivity")).to_contain_text("Waiting for provider access")
    expect(page.locator("#controlRecovery")).to_be_visible()
    waiting = False
    expect(page.get_by_text("Regenerating…", exact=True)).to_be_visible()
    expect(page.locator("#controlRecovery")).to_be_hidden()
    # Hold an empty response until a newer poll has already shown the regenerated reply.
    late_polls = []
    page.route(f"**/{branch}", lambda poll: late_polls.append(poll), times=1)
    page.unroute(f"**/{branch}", branch_poll)

    expect(retry).to_be_visible()
    assert page.evaluate("localStorage.session") != source
    assert prompt.evaluate("(node) => node === window.originalPrompt")
    with page.expect_response(lambda response: response.url.endswith(f"/{branch}") and response.ok):
        branch_poll(late_polls[0])
    with page.expect_response(lambda response: response.url.endswith(f"/{branch}") and response.ok):
        pass
    assert prompt.evaluate("(node) => node === window.originalPrompt")
    first_branch = page.evaluate("localStorage.session")
    retry.click()
    page.wait_for_function("branch => localStorage.session !== branch", arg=first_branch)
    expect(retry).to_be_visible()
    assert prompt.evaluate("(node) => node === window.originalPrompt")


def test_code_palette_follows_appearance_and_preserves_contrast(chat_page):
    from reflexio_agent.interfaces.rich_reply import render_reply

    html = render_reply(
        '```python\ndef count():\n    # count entries\n    return len("abc") + 3\n```'
    )
    chat_page.evaluate(
        """html => {
          const section = document.createElement('section');
          section.className = 'markdown';
          section.innerHTML = html;
          document.body.append(section);
        }""",
        html,
    )
    code = chat_page.locator(".code-card pre code").last
    palettes = {}
    for theme, system in [
        ("light", "dark"),
        ("dark", "light"),
        ("system", "light"),
        ("system", "dark"),
    ]:
        chat_page.emulate_media(color_scheme=system)
        chat_page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
        background, *colors = code.evaluate(
            """code => [
              getComputedStyle(code.parentElement).backgroundColor,
              ...['.k', '.nf', '.c1', '.nb', '.s2', '.mi'].map(selector =>
                getComputedStyle(code.querySelector(selector)).color)
            ]"""
        )

        def luminance(color):
            channels = [
                int(n) / 255 for n in color.removeprefix("rgb(").removesuffix(")").split(",")
            ]
            linear = [n / 12.92 if n <= 0.04045 else ((n + 0.055) / 1.055) ** 2.4 for n in channels]
            return sum(n * w for n, w in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))

        assert len(set(colors)) == len(colors)
        for color in colors:
            low, high = sorted([luminance(background), luminance(color)])
            assert (high + 0.05) / (low + 0.05) >= 4.5
        if theme == "system":
            assert colors == palettes[system]
        else:
            palettes[theme] = colors
    assert palettes["light"] != palettes["dark"]


def test_neural_read_aloud_pauses_pending_clip_and_switches_provider(chat_page):
    page = chat_page
    page.evaluate("""() => {
      window.Audio = class {
        constructor() {window.testAudio = this; this.plays = 0;}
        play() {this.plays++; return Promise.resolve();}
        pause() {} load() {} removeAttribute() {}
      };
    }""")
    page.get_by_role("textbox", name="Message").fill("Hello there")
    page.get_by_role("button", name="Send", exact=True).click()
    read = page.get_by_role("button", name="Read aloud", exact=True)
    pending = []
    page.route("**/speech", lambda route: pending.append(route))
    read.click()
    expect(page.get_by_text("Preparing local voice…")).to_be_visible()
    page.get_by_role("button", name="Pause reading").click()
    assert pending[0].request.post_data_json["engine"] == "local"
    pending[0].fulfill(content_type="audio/wav", body=b"test")
    page.wait_for_function("window.testAudio.src?.startsWith('blob:')")
    assert page.evaluate("window.testAudio.plays") == 0
    page.get_by_role("button", name="Resume reading").click()
    assert page.evaluate("window.testAudio.plays") == 1
    page.evaluate("window.testAudio.onended()")
    expect(read).to_be_visible()
    page.evaluate("""() => {
      const select = document.querySelector('#speechEngine');
      select.value = 'elevenlabs'; select.dispatchEvent(new Event('change'));
    }""")
    read.click()
    expect(page.get_by_text("Preparing voice…")).to_be_visible()
    assert pending[1].request.post_data_json["engine"] == "elevenlabs"
    pending[1].fulfill(status=400, json={"error": "Set the host key."})
    expect(page.get_by_text("Set the host key.")).to_be_visible()
    expect(read).to_be_visible()


def test_read_aloud_recovers_from_autoplay_block_and_cleans_up_on_exit(chat_page):
    page = chat_page
    page.evaluate("""() => {
      window.Audio = class {
        constructor() { window.clip = this; }
        async play() {
          if (!this.blocked) {
            this.blocked = true;
            throw new DOMException("Playback needs a gesture", "NotAllowedError");
          }
          this.playing = true;
        }
        pause() { this.playing = false; }
        removeAttribute() { delete this.src; }
        load() {}
      };
    }""")
    page.route("**/speech", lambda route: route.fulfill(content_type="audio/wav", body=b"clip"))
    page.get_by_role("textbox", name="Message").fill("Read this aloud")
    page.get_by_role("button", name="Send", exact=True).click()
    read = page.get_by_role("button", name="Read aloud", exact=True)
    read.click()
    expect(page.get_by_text("Press Resume reading to play.")).to_be_visible()
    page.get_by_role("button", name="Resume reading").click()
    assert page.evaluate("window.clip.playing")
    page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    expect(read).to_be_visible()
    assert page.evaluate("!window.clip.playing && !window.clip.src && !window.clip.onended")


@pytest.mark.parametrize("launch_link", ["browser"], indirect=True)
def test_browser_permission_then_handoff_in_chat(chat_page):
    chat_page.add_init_script("""
      window.delivered = JSON.parse(sessionStorage.delivered || "[]");
      window.reflexioNotifications = {
        show: (session, kind) => {
          window.delivered.push({session, kind});
          sessionStorage.delivered = JSON.stringify(window.delivered);
        },
        onOpen: callback => { window.openNotificationChat = callback; },
        onMinimized: () => {},
      };
    """)
    chat_page.reload()
    chat_page.get_by_role("textbox", name="Message").fill("Open store")
    chat_page.locator("#chat button[type=submit]").click()
    expect(
        chat_page.get_by_text("Allow the agent to use https://store.example for this turn?")
    ).to_be_visible()
    session = chat_page.evaluate("localStorage.session")
    chat_page.wait_for_function("window.delivered.length === 1")
    chat_page.reload()
    chat_page.locator("#newChat").click()
    expect(chat_page.get_by_text("Allow the agent", exact=False)).to_be_hidden()
    message = chat_page.get_by_role("textbox", name="Message")
    message.fill("Unsent text")
    chat_page.evaluate("session => { void window.openNotificationChat(session); }", session)
    expect(message).to_be_empty()
    expect(chat_page.get_by_text("Allow the agent", exact=False)).to_be_visible()
    chat_page.locator("#newChat").click()
    expect(message).to_have_value("Unsent text")
    chat_page.evaluate("session => { void window.openNotificationChat(session); }", session)
    chat_page.get_by_role("button", name="Allow", exact=True).click()
    chat_page.wait_for_function("window.delivered.length === 2")
    chat_page.get_by_role("button", name="Resume", exact=True).click()
    chat_page.locator("#newChat").click()
    chat_page.wait_for_function("window.delivered.length === 3")
    assert chat_page.evaluate("window.delivered") == [
        {"session": session, "kind": "attention"},
        {"session": session, "kind": "attention"},
        {"session": session, "kind": "finished"},
    ]
    chat_page.evaluate("session => { void window.openNotificationChat(session); }", session)
    expect(chat_page.locator("article").get_by_text("Back in control")).to_be_visible()
    message.fill("Follow-up draft")
    chat_page.evaluate("session => { void window.openNotificationChat(session); }", session)
    expect(message).to_have_value("Follow-up draft")


def test_pair_host_chrome(chat_page: Page):
    page = chat_page
    page.get_by_role("button", name="Open settings").click()
    page.get_by_role("button", name="Browser", exact=True).click()
    browser = page.get_by_role("main", name="Browser", exact=True)
    expect(browser.locator(":scope > header")).to_have_count(0)
    expect(page.locator("#chromeStatus")).to_have_text("Using the isolated browser.")
    expect(page.locator("#sitePermissionsCard")).to_be_visible()
    expect(page.locator("#browserMode")).to_be_hidden()
    page.locator("#browserAdvanced summary").first.click()
    for mode in ("firefox", "personal-webkit", "auto"):
        with page.expect_response("**/chrome"):
            page.locator("#browserMode").select_option(mode)
        expect(page.locator("#browserMode")).to_be_enabled()
        expect(page.locator("#browserModeStatus")).to_have_text("Saved")
        assert page.locator("#chromeHeading").is_visible() == (mode == "auto")
        expect(page.locator("#sitePermissionsCard")).to_be_visible()
        assert page.evaluate("() => post('/chrome',{action:'status'}).then(r => r.mode)") == mode
    steps = page.locator("#chromeSetup .settings-steps")
    expect(steps).to_be_hidden()
    page.get_by_text("Set up connection", exact=True).click()
    expect(steps).to_be_visible()
    token = page.get_by_label("Extension token")
    expect(page.locator("#chromeConnect")).to_be_hidden()
    token.fill("invalid")
    page.get_by_role("button", name="Connect Chrome", exact=True).click()
    expect(token).to_have_value("")
    expect(page.locator("#chromeStatus")).to_contain_text("token")
    paired = {"paired": True, "profile": "", "token_hint": "ab12"}
    page.route("**/chrome", lambda r: r.fulfill(json=paired), times=1)
    token.fill("fixture-token")
    page.get_by_role("button", name="Connect Chrome", exact=True).click()
    expect(page.locator("#chromeStatus")).to_contain_text("verified")
    expect(page.locator("#chromeSummary")).to_have_text(
        "Token ending in ••••ab12 · Profile: Automatic"
    )
    expect(token).to_be_hidden()
    manage = page.get_by_text("Manage connection", exact=True)
    change = page.get_by_role("button", name="Change token or profile")
    expect(change).to_be_hidden()
    manage.click()
    change.click()
    expect(token).to_be_focused()
    expect(token).to_have_attribute("placeholder", "Leave blank to keep the saved token")
    page.get_by_label("Profile folder (optional)").fill("Profile 3")
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(token).to_be_hidden()
    expect(manage).to_be_focused()
    expect(page.locator("#chromeProfile")).to_have_value("")
    manage.click()
    change.click()
    expect(page.locator("#chromeConnect")).to_be_hidden()
    page.locator("#chromeProfile").fill("Profile 1")
    page.route("**/chrome", lambda r: r.fulfill(json={**paired, "profile": "Profile 1"}), times=1)
    page.get_by_role("button", name="Save changes").click()
    expect(page.locator("#chromeSummary")).to_contain_text("Profile: Profile 1")
    page.route("**/chrome", lambda r: r.fulfill(json={"paired": True}), times=1)
    page.get_by_role("button", name="Test connection").click()
    expect(page.locator("#chromeSummary")).to_have_text(
        "Token hint unavailable · Profile: Automatic"
    )
    disconnect = page.get_by_role("button", name="Disconnect Chrome")
    expect(disconnect).to_be_hidden()
    manage.click()
    disconnect.click()
    expect(page.locator("#chromeStatus")).to_contain_text("isolated")
    page.get_by_role("button", name="Back to chat").click()
    expect(page.locator("#browserPage")).to_be_hidden()


def test_settings_tabs_switch_pages_and_return_to_chat(chat_page: Page):
    page = chat_page
    page.get_by_role("button", name="Open settings").click()
    tabs = page.get_by_role("navigation", name="Settings pages")
    preferences = tabs.get_by_role("group", name="Preferences")
    connections = tabs.get_by_role("group", name="Connections & storage")
    providers = connections.get_by_role("button", name="AI providers")
    expect(page.get_by_role("main", name="AI providers", exact=True)).to_be_visible()
    expect(providers).to_have_attribute("aria-current", "page")
    expect(providers).to_be_focused()
    # Host-only destinations increase the width of the narrow navigation strip.
    page.locator("#alertsNav").evaluate("element => element.hidden = false")
    page.set_viewport_size({"width": 390, "height": 520})
    expect(providers).to_be_in_viewport(ratio=1)
    voice = preferences.get_by_role("button", name="Voice")
    voice.focus()
    voice.press("Enter")
    expect(voice).to_be_focused()
    expect(voice).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("main", name="Voice", exact=True)).to_be_visible()
    expect(page.get_by_label("Playback voice")).to_be_visible()
    expect(page.locator("#preferences")).to_be_hidden()
    expect(providers).not_to_have_attribute("aria-current", "page")
    notes = connections.get_by_role("button", name="Files", exact=True)
    notes.focus()
    notes.press("Enter")
    expect(notes).to_have_attribute("aria-current", "page")
    expect(notes).to_be_in_viewport(ratio=1)

    # A keyboard user can reach the switch before its account cards arrive.
    pending = []
    page.route("**/settings", pending.append, times=1)
    with page.expect_request("**/settings"):
        providers.click()
    page.set_viewport_size({"width": 390, "height": 760})
    usage = page.get_by_role("switch", name="Show provider usage bar")
    usage.focus()
    expect(usage).to_be_in_viewport(ratio=1)
    page.set_viewport_size({"width": 390, "height": 330})
    pending[0].continue_()
    expect(page.locator("#accountCards .provider-card").first).to_be_visible()
    expect(usage).to_be_focused()
    expect(usage).to_be_in_viewport(ratio=1)
    page.wait_for_function("document.querySelector('#preferences').scrollTop > 0")
    page.set_viewport_size({"width": 390, "height": 381})
    expect(usage).to_be_focused()
    expect(usage).to_be_in_viewport(ratio=1)

    page.get_by_role("button", name="Back to chat").click()
    expect(page.locator(".settings-page:visible")).to_have_count(0)
    expect(page.get_by_role("textbox", name="Message")).to_be_visible()


def test_sidebar_settings_button_opens_settings_and_restores_focus(chat_page: Page):
    page = chat_page
    gear = page.get_by_role("button", name="Open settings")
    gear.click()
    expect(page.get_by_role("navigation", name="Settings pages")).to_be_visible()
    expect(page.get_by_role("main", name="AI providers", exact=True)).to_be_visible()
    page.get_by_role("button", name="Back to chat").click()
    expect(gear).to_be_focused()
    page.get_by_role("button", name="Account menu").click()
    page.locator("#editProfile").click()
    page.get_by_role("button", name="Back to chat").click()
    expect(page.get_by_role("button", name="Account menu")).to_be_focused()


def test_interface_language_follows_system_and_preserves_manual_choice(chat_page: Page):
    page = chat_page
    page.add_init_script(
        "Object.defineProperty(navigator, 'language', {value: 'es-MX', configurable: true})"
    )
    page.reload()
    expect(page.locator("html")).to_have_attribute("lang", "es")
    expect(page.get_by_role("button", name="Nuevo chat", exact=True)).to_be_visible()
    draft = page.get_by_role("textbox", name="Mensaje", exact=True)
    draft.fill("My current draft")
    page.locator("#sidebarSettings").click()
    page.get_by_role("button", name="General", exact=True).click()
    expect(page.locator("#generalNav")).to_have_attribute("aria-current", "page")
    terminal = page.get_by_role("combobox", name="Permisos de la terminal", exact=True)
    expect(terminal).to_have_value("ask")
    expect(page.locator("#terminalHint")).to_contain_text("Revisa cada lote de comandos")
    language = page.get_by_role("combobox", name="Idioma", exact=True)
    expect(language).to_have_value("system")
    language.select_option("en")
    expect(page.locator("html")).to_have_attribute("lang", "en")
    expect(page.locator("#terminalHint")).to_contain_text("Review each batch")
    page.get_by_role("button", name="Settings · Back to chat", exact=True).click()
    draft = page.get_by_role("textbox", name="Message", exact=True)
    expect(draft).to_have_value("My current draft")

    page.reload()
    expect(page.locator("html")).to_have_attribute("lang", "en")
    page.locator("#sidebarSettings").click()
    page.get_by_role("button", name="General", exact=True).click()
    language = page.get_by_role("combobox", name="Language", exact=True)
    expect(language).to_have_value("en")
    language.select_option("es")
    expect(page.locator("html")).to_have_attribute("lang", "es")
    page.get_by_role("button", name="Configuración · Volver al chat", exact=True).click()
    page.get_by_role("textbox", name="Mensaje", exact=True).fill("/extract")
    expect(page.locator("#commandDescription")).to_have_text(
        "Extraer recuerdos de esta conversación"
    )
    page.locator("#sidebarSettings").click()
    page.get_by_role("button", name="General", exact=True).click()
    page.evaluate("""() => {
        Object.defineProperty(navigator, 'language', {value: 'de-DE', configurable: true});
        window.dispatchEvent(new Event('languagechange'));
    }""")
    expect(page.locator("html")).to_have_attribute("lang", "es")
    language = page.get_by_role("combobox", name="Idioma", exact=True)
    language.select_option("system")
    expect(page.locator("html")).to_have_attribute("lang", "de")
    page.evaluate("""() => {
        Object.defineProperty(navigator, 'language', {value: 'nl-NL'});
        Object.defineProperty(navigator, 'languages', {value: ['nl-NL']});
        window.dispatchEvent(new Event('languagechange'));
    }""")
    expect(page.locator("html")).to_have_attribute("lang", "en")


def test_desktop_agent_switch_applies_language_preference(chat_page: Page):
    page = chat_page
    page.goto(page.url.split("?", 1)[0] + "?client=desktop&language=zh-Hant")
    expect(page.get_by_role("textbox", name="訊息", exact=True)).to_be_visible()
    assert "language=" not in page.url
    page.reload()
    expect(page.locator("html")).to_have_attribute("lang", "zh-Hant")


def test_language_catalogs_and_responsive_select_rows(chat_page: Page):
    page = chat_page
    page.set_viewport_size({"width": 1280, "height": 800})
    page.locator("#sidebarSettings").click()
    page.locator("#generalNav").click()
    language = page.locator("#interfaceLanguage")
    for tag, label in [
        ("system", "System"),
        ("de", "Deutsch"),
        ("en", "English"),
        ("es", "Español"),
        ("fr", "Français"),
        ("it", "Italiano"),
        ("ja", "日本語"),
        ("ko", "한국어"),
        ("pt", "Português"),
        ("zh-Hans", "中文（简体）"),
        ("zh-Hant", "繁體中文（台灣）"),
    ]:
        expect(language.locator(f'option[value="{tag}"]')).to_have_text(label)
    for locale, tag, label, terminal in [
        ("de-AT", "de", "Sprache", "Terminalberechtigungen"),
        ("it-IT", "it", "Lingua", "Autorizzazioni del terminale"),
        ("pt-BR", "pt", "Idioma", "Permissões do terminal"),
        ("pt-PT", "pt", "Idioma", "Permissões do terminal"),
        ("zh-CN", "zh-Hans", "语言", "终端权限"),
        ("zh-HK", "zh-Hant", "語言", "終端機權限"),
        ("ja-JP", "ja", "言語", "ターミナルの権限"),
        ("ko-KR", "ko", "언어", "터미널 권한"),
        ("fr-CA", "fr", "Langue", "Autorisations du terminal"),
    ]:
        page.evaluate(
            """locale => {
              Object.defineProperty(navigator, 'language', {value: locale, configurable: true});
              window.dispatchEvent(new Event('languagechange'));
            }""",
            locale,
        )
        expect(page.locator("html")).to_have_attribute("lang", tag)
        expect(page.get_by_role("combobox", name=label, exact=True)).to_be_visible()
        expect(page.get_by_role("combobox", name=terminal, exact=True)).to_be_visible()
    for field in ("interfaceLanguage", "terminalMode"):
        label_box = page.locator(f'label[for="{field}"]').bounding_box()
        select_box = page.locator(f"#{field}").bounding_box()
        assert label_box and select_box
        assert label_box["x"] + label_box["width"] < select_box["x"]
        assert abs(label_box["y"] - select_box["y"]) < select_box["height"]

    language.select_option("zh-Hans")
    page.set_viewport_size({"width": 390, "height": 780})
    expect(page.get_by_role("combobox", name="语言", exact=True)).to_be_visible()
    for field in ("interfaceLanguage", "terminalMode"):
        box = page.locator(f"#{field}").bounding_box()
        label_box = page.locator(f'label[for="{field}"]').bounding_box()
        assert box and 0 <= box["x"] < box["x"] + box["width"] <= 390
        assert label_box and label_box["x"] + label_box["width"] < box["x"]
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    language.select_option("fr")
    for button in page.locator(".refresh-button").all():
        expect(button).to_have_attribute("aria-label", re.compile("^Actualiser"))
        expect(button).to_have_attribute("title", button.get_attribute("aria-label") or "")
    terminal = page.locator("#terminalMode")
    terminal.locator('option[value="review"]').evaluate("option => option.hidden = false")
    for field in ("interfaceLanguage", "terminalMode"):
        label_box = page.locator(f'label[for="{field}"]').bounding_box()
        select_box = page.locator(f"#{field}").bounding_box()
        assert label_box and select_box
        assert label_box["y"] + label_box["height"] <= select_box["y"]
        assert label_box["x"] == select_box["x"]
    assert terminal.evaluate("""select => {
      const style = getComputedStyle(select);
      const measure = document.createElement('canvas').getContext('2d');
      measure.font = style.fontSize + ' ' + style.fontFamily;
      const padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
      const width = select.clientWidth - padding;
      return width >= measure.measureText(select.querySelector('option[value=review]').text).width;
    }""")


def test_vault_settings_create_connect_and_disconnect(chat_page, tmp_path):
    existing = tmp_path.with_name(tmp_path.name + "-obsi\ndian ")
    existing.mkdir()
    note = existing / "Welcome.md"
    note.write_text("# Existing note\n", encoding="utf-8")
    default = tmp_path / "notes"

    def open_vault():
        chat_page.get_by_role("button", name="Open settings").click()
        chat_page.get_by_role("button", name="Files", exact=True).click()

    page = chat_page.locator("#vaultPage")
    dialog = chat_page.locator("#vaultDialog")
    choose = page.get_by_role("button", name="Choose folder")
    manage = page.get_by_role("button", name="Manage folder")
    field = dialog.get_by_role("textbox", name="Folder path")
    browse = dialog.get_by_role("button", name="Browse folders…")
    connect = dialog.get_by_role("button", name="Use this folder")
    current = page.locator("#vaultCurrent")

    chat_page.route("**/vault", lambda route: route.fulfill(status=503), times=1)
    open_vault()
    expect(page.get_by_text("Could not load the notes folder.")).to_be_visible()
    page.get_by_role("button", name="Reload folder status").click()
    expect(page.get_by_text("No folder connected")).to_be_visible()
    expect(page.get_by_role("button")).to_have_count(1)
    expect(field).to_be_hidden()
    choose.click()
    expect(dialog).to_have_accessible_name("Choose folder")
    expect(field).to_be_focused()
    field.press("Control+k")
    expect(chat_page.locator("#chatSearch")).to_be_hidden()
    expect(browse).to_be_hidden()
    expect(dialog.get_by_role("button", name="Disconnect folder")).to_be_hidden()
    field.fill("relative")
    connect.click()
    expect(dialog.get_by_text("Enter an absolute folder path.")).to_be_visible()
    dialog.get_by_role("button", name="Use default folder").click()
    expect(dialog).to_be_hidden()
    expect(current).to_have_text(str(default))
    expect(manage).to_be_focused()
    assert default.is_dir()
    mode = page.locator("#noteMode")
    expect(mode).to_have_value("suggest")
    expect(page.get_by_role("switch")).to_have_count(0)
    expect(page.locator("#vaultAccess")).to_have_text("Notes, documents and media")
    chat_page.route(
        "**/vault", lambda route: route.fulfill(status=503, json={"error": "Offline"}), times=1
    )
    mode.select_option("manual")
    expect(page.locator("#noteModeStatus")).to_have_text("Offline")
    expect(mode).to_have_value("suggest")
    for value in ["manual", "follow", "capture"]:
        mode.select_option(value)
        expect(mode).to_be_enabled()
        expect(mode).to_have_value(value)

    chat_page.add_init_script("""window.reflexioNotes = {
      chooseFolder: async () => {
        if (window.folderChoice === undefined) throw new Error();
        return window.folderChoice;
      }
    };""")
    chat_page.goto(chat_page.url.split("?", 1)[0] + "?client=desktop")
    open_vault()
    expect(current).to_have_text(str(default))
    expect(mode).to_have_value("capture")
    expect(page.get_by_role("button")).to_have_count(1)
    expect(field).to_be_hidden()
    manage.click()
    expect(dialog).to_have_accessible_name("Manage folder")
    expect(browse).to_be_focused()
    expect(field).to_be_hidden()
    dialog.get_by_text("Folder options", exact=True).click()
    expect(dialog.get_by_role("button", name="Use default folder")).to_be_hidden()
    browse.click()
    expect(dialog.get_by_text("Could not open the folder picker.")).to_be_visible()
    chat_page.evaluate("window.folderChoice = null")
    browse.click()
    expect(browse).to_be_focused()
    expect(dialog).to_be_visible()
    dialog.press("Escape")
    expect(manage).to_be_focused()
    expect(current).to_have_text(str(default))

    manage.click()
    chat_page.evaluate("path => { window.folderChoice = path; }", str(existing))
    with chat_page.expect_response(
        lambda response: response.url.endswith("/vault") and response.request.method == "POST"
    ) as connected:
        browse.click()
    assert connected.value.json()["path"] == str(existing.resolve())
    expect(dialog).to_be_hidden()
    chat_page.reload()
    open_vault()
    expect(current).to_have_text(str(existing.resolve()))
    expect(mode).to_have_value("manual")
    expect(page.locator("#vaultAccess")).to_have_text("Notes, documents and media")

    manage.click()
    dialog.get_by_text("Enter path manually", exact=True).click()
    chat_page.set_viewport_size({"width": 390, "height": 844})
    assert dialog.evaluate("(node) => node.scrollWidth <= node.clientWidth")
    manual = tmp_path.with_name(tmp_path.name + "-manual\ufeff")
    manual.mkdir()
    field.fill(" " + str(manual) + " ")
    connect.click()
    expect(dialog).to_be_hidden()
    expect(current).to_have_text(str(manual.resolve()))
    manage.click()
    expect(dialog.get_by_role("button", name="Disconnect folder")).to_be_hidden()
    dialog.get_by_text("Folder options", exact=True).click()
    dialog.get_by_role("button", name="Disconnect folder").click()
    expect(dialog).to_be_hidden()
    expect(current).to_be_hidden()
    expect(choose).to_be_focused()
    expect(page.get_by_text("Notes folder disconnected.")).to_be_visible()
    assert note.read_text(encoding="utf-8") == "# Existing note\n"


def test_notes_dialog_can_close_while_saving(chat_page):
    page = chat_page
    page.get_by_role("button", name="Open settings").click()
    notes = page.get_by_role("button", name="Files", exact=True)
    notes.click()
    page.get_by_role("button", name="Choose folder", exact=True).click()
    requests = []
    page.route("**/vault", lambda route: requests.append(route), times=1)
    dialog = page.get_by_role("dialog", name="Choose folder")
    dialog.get_by_role("button", name="Use default folder").click()
    expect(dialog.get_by_text("Updating notes folder…")).to_be_visible()
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(dialog).to_be_hidden()
    expect(notes).to_be_focused()
    general = page.get_by_role("button", name="General", exact=True)
    general.click()
    with page.expect_response(lambda response: response.url.endswith("/vault") and response.ok):
        requests[0].continue_()
    expect(general).to_be_focused()
    notes.click()
    expect(page.get_by_role("button", name="Manage folder", exact=True)).to_be_enabled()


def test_devices_keep_phone_identity_and_focus_across_updates(chat_page):
    page = chat_page
    phone = dict(id="first", name="iPhone", label="0123456789", seen=10000)
    other = dict(id="second", name="iPhone", label="A987654321", seen=10000, desktop=True)
    origin = "https://relay.example.test:9443"
    owner = dict(registered=True, origin=origin, devices=[phone, other], desktop="ready")
    page.route("**/sharing", lambda route: route.fulfill(json={"owner": owner}))
    page.evaluate("navigator.clipboard.writeText = async text => { window.copied = text; }")
    page.locator("#sidebarDevices").click()
    page.get_by_role("button", name="Copy server address").click()
    expect(page.locator("#passkeyCopyStatus")).to_have_text("Copied")
    assert page.evaluate("window.copied") == origin + "/owner"

    first = page.get_by_role("switch", name="Remote desktop · 0123456789")
    second = page.get_by_role("switch", name="Remote desktop · A987654321")
    expect(first).not_to_be_checked()
    expect(second).to_be_checked()
    menu = page.locator("#ownerDevices summary").first
    expect(menu).to_have_accessible_name("Manage connection · iPhone · 0123456789")
    menu.press("Enter")
    stamp = page.locator("#ownerDevices time").first
    before = stamp.get_attribute("datetime")
    phone["seen"] = 100000
    page.wait_for_function("!checkingDevices")
    page.evaluate("refreshDevices()")
    expect(stamp).not_to_have_attribute("datetime", str(before))
    expect(menu).to_be_focused()
    expect(page.get_by_role("button", name="Disconnect", exact=True)).to_be_visible()

    page.set_viewport_size({"width": 320, "height": 720})
    owner["desktop"] = "locked"
    page.evaluate("refreshDevices()")
    expect(first).to_be_disabled()
    expect(second).to_be_enabled()
    expect(page.locator("#desktopScope")).to_contain_text("Unlock this Mac")
    assert page.locator("#devicesPage").evaluate("el => el.scrollWidth === el.clientWidth")


def test_devices_recheck_connection_after_interruption(chat_page):
    page = chat_page
    page.route("**/host", lambda route: route.fulfill(json={"name": "Office Mac"}))
    page.locator("#sidebarDevices").click()
    status = page.locator("#machineStatus")
    expect(status).to_have_text("Connected")
    page.wait_for_function("!checkingDevices")
    page.route("**/device-presence", lambda route: route.abort(), times=1)
    page.route("**/host", lambda route: route.abort(), times=1)
    page.evaluate("refreshDevices(false)")
    expect(status).to_have_text("Unavailable")
    expect(page.locator("#machineName")).to_have_text("Office Mac")
    page.evaluate("refreshDevices()")
    expect(status).to_have_text("Connected")
    expect(page.locator("#devicesStatus")).to_be_empty()


def test_settings_displays_recent_devices(chat_page):
    chat_page.get_by_role("button", name="Open settings").click()
    chat_page.get_by_role("button", name="Devices", exact=True).click()
    page = chat_page.get_by_role("main", name="Devices")
    rows = page.get_by_role("listitem")
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("Reflexio desktop app")
    expect(rows.first).to_contain_text("This device")
    expect(rows.first).not_to_contain_text("On this computer")
    expect(page.locator("#deviceListHint")).to_be_hidden()
    expect(rows.first).to_contain_text("Last seen")
    expect(rows.first).to_contain_text("Active recently")
    chat_page.set_viewport_size({"width": 390, "height": 844})
    assert chat_page.evaluate("document.documentElement.scrollWidth === innerWidth")


def test_device_tracking_allows_chat_when_storage_is_full(chat_page):
    chat_page.evaluate('localStorage.removeItem("reflexioDeviceId")')
    chat_page.add_init_script("""() => {
      const save = Storage.prototype.setItem;
      Storage.prototype.setItem = function (key, value) {
        if (key === "reflexioDeviceId") {
          throw new DOMException("Storage full", "QuotaExceededError");
        }
        return save.call(this, key, value);
      };
    }""")
    chat_page.reload()
    message = chat_page.get_by_role("textbox", name="Message")
    message.fill("Hello from this device")
    message.press("Enter")
    expect(chat_page.get_by_text("Offline demo: Hello from this device")).to_be_visible()


def test_typing_on_chat_focuses_message_and_keeps_first_key(chat_page):
    draft = chat_page.get_by_role("textbox", name="Message")
    expect(draft).not_to_be_focused()
    chat_page.keyboard.press("Shift+H")
    expect(draft).to_be_focused()
    expect(draft).to_have_value("H")
    chat_page.keyboard.type("ello!")

    draft.evaluate("el => { el.setSelectionRange(0, 5); el.blur(); }")
    chat_page.keyboard.press("Space")
    chat_page.keyboard.type("Again")
    expect(draft).to_have_value("Hello! Again")
    draft.press("Enter")
    expect(chat_page.get_by_text("Offline demo: Hello! Again")).to_be_visible()
    transcript = chat_page.locator("article")
    transcript.evaluate("el => { el.tabIndex = 0; el.focus(); }")
    chat_page.keyboard.press("Space")
    expect(transcript).to_be_focused()
    expect(draft).to_have_value("")


def test_printable_mac_option_key_focuses_message(chat_page):
    chat_page.add_init_script('Object.defineProperty(navigator, "platform", {value: "MacIntel"})')
    chat_page.reload()
    draft = chat_page.get_by_role("textbox", name="Message")
    expect(draft).not_to_be_focused()
    chat_page.locator("body").dispatch_event("keydown", {"key": "£", "altKey": True})
    expect(draft).to_be_focused()


def test_type_to_chat_respects_search_settings_and_focused_controls(chat_page):
    draft = chat_page.get_by_role("textbox", name="Message", include_hidden=True)
    chat_page.keyboard.press("ControlOrMeta+k")
    dialog = chat_page.get_by_role("dialog", name="Search")
    expect(dialog).to_be_visible()
    chat_page.keyboard.type("browser")
    expect(dialog.get_by_role("combobox", name="Search")).to_have_value("browser")
    expect(draft).to_have_value("")
    chat_page.keyboard.press("Escape")

    chat_page.get_by_role("button", name="Devices", exact=True).focus()
    chat_page.keyboard.press("Space")
    expect(chat_page.locator("#hostDetails")).to_be_visible()
    chat_page.keyboard.press("x")
    expect(draft).to_have_value("")
    chat_page.locator("#back").click()

    chat_page.get_by_role("button", name="Open settings").click()
    chat_page.get_by_role("button", name="General", exact=True).click()
    chat_page.keyboard.press("h")
    expect(draft).to_have_value("")


def test_session_note_link_opens_notes_and_returns_to_source(chat_page, tmp_path, monkeypatch):
    from reflexio_agent.tools import vault

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    root = vault.configure("create")
    assert root is not None
    message = page.get_by_role("textbox", name="Message")
    link = page.get_by_role("button", name="View session note")
    message.fill("Plan a weekend bicycle workshop.")
    message.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_contain_text("Offline demo")
    expect(link).to_be_hidden()
    expect(page.locator("#runActivity")).to_be_hidden()
    message.fill("/summarize")
    message.press("Enter")
    expect(link).to_be_visible()
    message.fill("Keep this")
    link.click()
    expect(page.locator("#noteReader")).to_contain_text("Conversation summary")
    expect(page.locator("#notesPage")).to_be_visible()
    expect(page.locator("#dashboardSidebar")).to_be_hidden()
    page.locator("#noteMore").click()
    page.locator("#noteSource").click()
    expect(link).to_be_focused()
    expect(message).to_have_value("Keep this")
    expect(page.get_by_role("region", name="Your message")).to_contain_text("bicycle workshop")
    message.fill("")
    page.locator("#newChat").click()
    expect(link).to_be_hidden()


def test_chat_reads_a_pdf_attachment_and_reports_unreadable_files(chat_page, sample_report):
    picker = chat_page.get_by_label("Attach file")
    draft = chat_page.get_by_role("textbox", name="Message")
    picker.set_input_files(
        {"name": "report.pdf", "mimeType": "application/pdf", "buffer": b"Invalid"}
    )
    draft.fill("Explain this report")
    with chat_page.expect_response(lambda response: response.url.endswith("/send")) as rejected:
        draft.press("Enter")
    assert rejected.value.status == 400
    dialog = chat_page.get_by_role("dialog", name="Message")
    expect(dialog).to_contain_text("Choose a valid PDF or Word file.")
    dialog.get_by_role("button", name="Close").click()

    picker.set_input_files(
        {"name": "report.pdf", "mimeType": "application/pdf", "buffer": sample_report}
    )
    expect(chat_page.locator("#attachmentInfo")).to_contain_text("Document")
    with chat_page.expect_response(lambda response: response.url.endswith("/send")) as accepted:
        draft.press("Enter")
    assert accepted.value.ok
    reply = chat_page.get_by_role("region", name="Assistant reply")
    expect(reply).to_contain_text("[Page 1] Workshop report")
    expect(reply).to_contain_text("Bike repairs increased by 20 percent.")


def test_chat_pastes_image_data_as_an_attachment(chat_page):
    chat_page.evaluate("""async () => {
      const canvas = document.createElement("canvas");
      const png = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
      const data = new DataTransfer();
      data.items.add(new File([png], "image.png", {type: "image/png"}));
      document.querySelector("#chat textarea").dispatchEvent(new ClipboardEvent(
        "paste", {clipboardData: data, bubbles: true, cancelable: true}
      ));
    }""")
    expect(chat_page.locator("#attachmentPreview")).to_be_visible()
    chat_page.get_by_role("button", name="Send", exact=True).click()
    expect(chat_page.get_by_alt_text("Attached image", exact=True)).to_be_visible()


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_permissions_follow_service_owner_and_recheck_grants(chat_page: Page):
    page = chat_page
    page.add_init_script("""
        window.reflexioPrivacy = {microphone: async () => "granted"};
        window.reflexioNotifications = {show() {}, onOpen() {}, onMinimized() {}};
        history.replaceState(null, "", "/?client=desktop" + location.hash);
    """)
    page.reload()
    page.locator("#sidebarSettings").click()
    page.locator("#macPermissionsNav").click()
    rows = page.locator("#macPermissionList li")
    expect(rows.filter(has_text="Wave")).to_have_count(5)
    expect(rows.filter(has_text="Microphone")).not_to_contain_text("Wave")
    expect(rows.filter(has_text="Notifications")).to_contain_text("Reflexio Agent")
    files = rows.filter(has_text="Full Disk Access")
    expect(files.get_by_role("button")).to_have_accessible_name(
        "Request access · Full Disk Access · Wave"
    )
    expect(files.locator(".status-badge")).to_have_text("Denied")
    state: dict[str, str | None] = {
        "app": "Terminal",
        "files": "granted",
        "capture": "denied",
        "accessibility": "granted",
        "local_network": "unknown",
        "automation": "unknown",
    }
    page.route("**/mac-permissions", lambda route: route.fulfill(json={**state, "opened": True}))
    page.evaluate("dispatchEvent(new Event('focus'))")
    expect(files.get_by_role("button")).to_have_accessible_name(
        "Open settings · Full Disk Access · Terminal"
    )
    expect(files.locator(".status-badge")).to_have_text("Granted")
    expect(rows.filter(has_text="Accessibility").get_by_role("button")).to_have_text(
        "Open settings"
    )
    expect(rows.filter(has_text="Screen Recording").get_by_role("button")).to_have_text(
        "Request access"
    )
    network = rows.filter(has_text="Local network")
    network.get_by_role("button", name="Open settings").click()
    expect(page.locator("#macPermissionsStatus")).to_have_text("Opened System Settings.")
    expect(network.locator(".status-badge")).to_have_text("Managed by macOS")
    page.route("**/mac-permissions", lambda route: route.abort(), times=1)
    network.get_by_role("button").click()
    expect(page.locator("#macPermissionsStatus")).to_have_text("Could not reach macOS settings.")
    files.get_by_role("button").click()
    expect(page.locator("#macPermissionsStatus")).to_have_text("Opened System Settings.")
    state.update(files="denied", app=None)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(files.locator(".status-badge")).to_have_text("Denied")
    expect(files.get_by_role("button")).to_have_text("Request access")
    expect(files).not_to_contain_text("Terminal")
    accessibility = rows.filter(has_text="Accessibility")
    state.update(app="Reflexio Agent", accessibility="denied")
    page.evaluate("dispatchEvent(new Event('focus'))")
    expect(accessibility).to_contain_text("add it again from Applications")
    state.update(accessibility="granted")
    page.locator("#refreshMacPermissions").click()
    expect(accessibility.locator(".status-badge")).to_have_text("Granted")
    expect(accessibility).not_to_contain_text("add it again from Applications")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_mac_permissions_page_requests_access_and_opens_settings(chat_page: Page):
    page = chat_page
    page.get_by_role("button", name="Open settings").click()
    page.get_by_role("button", name="Permissions", exact=True).click()
    expect(page.locator("#macPermissionsPage .status-card")).to_have_count(0)
    refresh = page.get_by_role("button", name="Refresh", exact=True)
    expect(refresh.locator("svg")).to_be_visible()
    rows = page.locator("#macPermissionList > li")
    # A browser asks for its own microphone, and only the desktop app shows notifications.
    expect(rows).to_have_count(5)
    expect(rows.locator("button")).to_have_count(5)
    expect(
        rows.filter(has_text="Accessibility").get_by_role("button", name="Request access")
    ).to_be_visible()
    expect(
        rows.filter(has_text="Screen Recording").get_by_role("button", name="Open settings")
    ).to_be_visible()
    reminders = rows.filter(has_text="Automation for Reminders")
    expect(reminders.locator(".status-badge")).to_have_text("Not requested")
    files = rows.filter(has_text="Full Disk Access")
    expect(files.locator(".status-badge")).to_have_text("Denied")
    expect(files.locator(".status-badge")).to_have_class(re.compile("attention"))
    network = rows.filter(has_text="Local network")
    expect(network.locator(".status-badge")).to_have_text("Managed by macOS")

    reminders.get_by_role("button", name="Request").click()
    status = page.locator("#macPermissionsStatus")
    expect(status).to_have_text("Access granted.")
    expect(reminders.locator(".status-badge")).to_have_text("Granted")
    # Once macOS decides, only System Settings can change the answer.
    expect(reminders.get_by_role("button", name="Open settings")).to_be_focused()

    files.get_by_role("button", name="Request access").click()
    expect(status).to_have_text("Opened System Settings. Allow Wave there, then return here.")
    expect(network).to_contain_text("Privacy & Security → Local Network")
    with page.expect_request("**/mac-permissions") as opened:
        network.get_by_role("button", name="Open settings").click()
    assert opened.value.post_data_json == {"action": "open", "kind": "local_network"}
    expect(status).to_have_text("Could not reach macOS settings.")
    expect(network.get_by_role("button", name="Open settings")).to_be_enabled()
    held = []
    page.route("**/mac-permissions", held.append, times=1)
    with page.expect_request("**/mac-permissions"):
        refresh.click()
    expect(refresh).to_have_text("")
    expect(refresh).to_have_attribute("aria-busy", "true")
    expect(refresh.locator("svg")).to_have_css("animation-name", "refresh-spin")
    page.emulate_media(reduced_motion="reduce")
    expect(refresh.locator("svg")).to_have_css("animation-name", "none")
    held.pop().continue_()
    expect(refresh).not_to_have_attribute("aria-busy", "true")
    expect(status).to_be_empty()

    # While a request is pending, every action stays blocked and focus does not reload,
    # so the request's own reading and message are what the page shows afterwards.
    pending, readings = [], []

    def hold(route):
        if route.request.method == "POST":
            pending.append(route)
        else:
            readings.append(route.request.url)
            route.continue_()

    page.route("**/mac-permissions", hold)
    files.get_by_role("button", name="Request access").click()
    page.wait_for_function("document.querySelector('#macPermissionList button').disabled")
    expect(page.get_by_role("button", name="Refresh", exact=True)).to_be_disabled()
    page.evaluate("dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(300)
    assert readings == []
    assert page.locator("#macPermissionList button").evaluate_all(
        "buttons => buttons.length > 0 && buttons.every(button => button.disabled)"
    )
    assert len(pending) == 1
    pending[0].continue_()
    expect(status).to_have_text("Opened System Settings. Allow Wave there, then return here.")
    expect(files.get_by_role("button", name="Request access")).to_be_enabled()
    expect(page.get_by_role("button", name="Refresh", exact=True)).to_be_enabled()
    assert len(readings) == 1
    page.unroute("**/mac-permissions")

    # If the reading after a change fails, the page shows that instead of stale access.
    page.route(
        "**/mac-permissions",
        lambda route: (
            route.fulfill(status=503, json={})
            if route.request.method == "GET"
            else route.continue_()
        ),
    )
    files.get_by_role("button", name="Request access").click()
    expect(status).to_have_text("Could not load macOS permissions.")
    expect(rows).to_have_count(0)
    page.unroute("**/mac-permissions")
    # Returning to the window replaces the old error with a fresh reading.
    page.evaluate("dispatchEvent(new Event('focus'))")
    expect(rows).to_have_count(5)
    expect(status).to_have_text("")
    # A wide settings sidebar leaves a narrow pane even in a wide window, and French
    # action labels are among the longest.
    page.evaluate("localStorage.interfaceLanguage = 'fr'")
    page.reload()
    page.locator("#sidebarSettings").click()
    page.locator("#macPermissionsNav").click()
    expect(rows).to_have_count(5)
    for width, sidebar in ((390, None), (720, "300px"), (1280, None)):
        page.set_viewport_size({"width": width, "height": 800})
        if sidebar:
            page.evaluate(
                f"document.documentElement.style.setProperty('--sidebar-width', '{sidebar}')"
            )
        # Each description keeps a readable width, and nothing leaves its row.
        assert page.locator("#macPermissionList > li").evaluate_all(
            """rows => rows.every(row => {
              const box = row.getBoundingClientRect();
              const hint = row.querySelector(".settings-hint").getBoundingClientRect();
              return hint.width >= 160 &&
                [...row.querySelectorAll("strong, .status-badge, .settings-hint, button")]
                  .every(part => {
                    const inner = part.getBoundingClientRect();
                    return inner.left >= box.left - 1 && inner.right <= box.right + 1 &&
                      part.scrollWidth <= part.clientWidth + 1;
                  });
            })"""
        )


@pytest.mark.parametrize("legacy", ["weather", "off"])
def test_profile_location_migrates_once_and_respects_desktop_off(chat_page: Page, legacy):
    page = chat_page
    page.evaluate("enabled => localStorage.profileCity = String(enabled)", legacy == "weather")
    page.evaluate("localStorage.profileWeather = 'true'")
    page.add_init_script("""
        window.reflexioPrivacy = {
          profileLocationMode: async mode => {
            if (mode) sessionStorage.mode = mode;
            return sessionStorage.mode ?? null;
          },
          profilePosition: async () => {
            window.located = true;
            return {coords: {latitude: 37.37, longitude: -122.04, accuracy: 500}};
          }
        };
    """)
    page.route("https://api.open-meteo.com/**", lambda route: route.abort())
    mode = page.locator("#profileCity")
    page.reload()
    expect(mode).to_be_enabled()
    expect(mode).to_have_value(legacy)
    assert page.evaluate("sessionStorage.mode") == legacy
    if legacy == "weather":
        page.evaluate("delete localStorage.profileCity; delete localStorage.profileWeather")
        page.reload()
        expect(mode).to_have_value("weather")
        page.locator(".sidebar-account").click()
        expect(page.locator("#deviceRegion")).to_contain_text("Sunnyvale")
        page.keyboard.press("Escape")
        page.locator("#sidebarSettings").click()
        page.locator("#personalNav").click()
        mode.select_option("off")
        expect(mode).to_be_enabled()
        assert page.evaluate("sessionStorage.mode") == "off"
        assert page.evaluate("localStorage.profileCity") == "false"
    page.evaluate("localStorage.profileCity = localStorage.profileWeather = 'true'")
    page.reload()
    expect(mode).to_be_enabled()
    expect(mode).to_have_value("off")
    page.locator(".sidebar-account").click()
    expect(page.locator("#deviceRegion")).to_have_text("USA")
    assert not page.evaluate("window.located")
    assert page.evaluate("localStorage.profileCity") == "false"
    assert page.evaluate("localStorage.profileWeather") is None


@pytest.mark.parametrize("legacy", [True, False])
def test_profile_native_location_retry_preserves_weather(chat_page: Page, launch_link, legacy):
    page = chat_page
    page.add_init_script(
        """let attempts = 0;
        window.reflexioPrivacy = {profilePosition: async () => {
            if (++attempts === 1) return {code: 1};
            if (attempts === 2) return {code: 3};
            if (attempts === 3) return {cancelled: true};
            return {coords: {latitude: 37.37, longitude: -122.04, accuracy: 500}};
        }};
    """
        + ("" if legacy else "window.reflexioPrivacy.profileLocationMode = async () => 'off';")
    )
    page.goto("about:blank")
    page.goto(launch_link)
    page.locator("#sidebarSettings").click()
    page.locator("#personalNav").click()
    page.locator("#profileCity").select_option("city")
    status = page.locator("#profileCityStatus")
    retry = page.locator("#profileCityRetry")
    expect(status).to_contain_text("Allow Reflexio Location" if legacy else "Allow Reflexio Agent")
    page.locator("#profileCity").select_option("weather")
    retry.click()
    expect(status).to_contain_text("timed out")
    retry.click()
    expect(status).to_be_empty()
    expect(retry).to_be_visible()
    retry.click()
    expect(status).to_have_text("Sunnyvale, CA, USA")
    expect(retry).to_be_hidden()
    expect(page.locator("#profileCity")).to_have_value("weather")
    expect(page.locator("#read-location")).to_have_value("block")


def test_packaged_automatic_updates(chat_page):
    page = chat_page
    page.add_init_script("""
      window.enabled = true;
      window.reflexioUpdates = {
        automatic: async value => {
          if (window.fail) throw Error();
          return window.enabled = value ?? window.enabled;
        },
        onChange: callback => { window.trayChanged = callback; }
      };
    """)
    page.goto(page.url.split("?", 1)[0] + "?client=desktop")
    page.locator("#openSearch").click()
    page.locator("#searchQuery").fill("Automatic updates")
    page.locator("#searchResults").get_by_text("Automatic updates", exact=True).click()
    switch = page.get_by_role("switch", name="Automatic updates")
    expect(switch).to_be_focused()
    expect(switch).to_be_checked()
    switch.uncheck()
    expect(switch).to_be_enabled()
    assert not page.evaluate("window.enabled")
    page.evaluate("window.enabled = true; window.trayChanged()")
    expect(switch).to_be_checked()
    page.evaluate("window.fail = true")
    switch.click()
    expect(page.locator("#updatesStatus")).to_contain_text("Couldn’t save")
    expect(switch).to_be_checked()
    page.evaluate("window.trayChanged()")
    expect(switch).to_be_disabled()
    expect(page.locator("#updatesStatus")).to_contain_text("Couldn’t load")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_local_mac_awake_setting(chat_page, tmp_path):
    page = chat_page
    page.locator("#sidebarSettings").click()
    page.locator("#generalNav").click()
    expect(page.locator("#updatesRow")).to_be_hidden()
    picker = page.get_by_role("combobox", name="Keep Mac awake")
    expect(picker).to_be_enabled()
    expect(picker).to_have_value("off")
    picker.focus()
    picker.select_option("working")
    expect(picker).to_be_focused()
    expect(page.locator("#awakeStatus")).to_contain_text("Waiting for")
    assert (tmp_path / ".internal/state/keep-awake").read_text() == "working"
    page.reload()
    page.locator("#sidebarSettings").click()
    page.locator("#generalNav").click()
    expect(picker).to_have_value("working")
    page.route("**/keep-awake", lambda route: route.fulfill(status=409, json={}))
    picker.select_option("off")
    expect(page.locator("#awakeStatus")).to_contain_text("Couldn’t save")
    expect(picker).to_have_value("working")
    page.set_viewport_size({"width": 390, "height": 780})
    page.locator("#interfaceLanguage").select_option("zh-Hans")
    expect(page.get_by_label("保持 Mac 唤醒")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def test_specialist_progress(chat_page):
    session = "11111111-1111-4111-8111-111111111111"
    rows = [dict(kind="started", run="r", data={}), dict(kind="user", run="r", data="Audit")]

    def state(status):
        rows.append(
            dict(
                kind="specialist",
                run="r",
                id=status,
                data=dict(batch="a", id="check", name="auditor", status=status),
            )
        )

    state("waiting")
    chat_page.route(
        "**/" + session, lambda req: req.fulfill(json=rows, headers={"X-Reflexio-Working": "1"})
    )
    chat_page.evaluate("(id) => localStorage.session = id", session)
    chat_page.reload()
    chat_page.get_by_text("Activity", exact=True).click()
    summary = chat_page.locator('details[data-activity-key="step-waiting"] > summary')
    expect(summary).to_have_text("check · auditor · Waiting")
    state("running")
    expect(summary).to_have_text("check · auditor · In progress")
    state("completed")
    expect(summary).to_have_text("check · auditor · Completed")
    for key, status in [("broken", "failed"), ("downstream", "skipped")]:
        rows.append(
            dict(kind="specialist", run="r", id=key, data=dict(batch="a", id=key, status=status))
        )
    header = chat_page.locator('details[data-activity-key^="activity-"] > summary')
    expect(header).to_contain_text("Skipped ×1")
    expect(header).to_contain_text("1 failed")


def test_phone_alarm_confirmation(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session
    from reflexio_agent.tools.notifications import phone_proposal

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    proposal = phone_proposal(
        dict(op="alarm", message="Wake up", at="2030-01-01T08:00"), "2029-12-31T22:00"
    )
    session.add(str(uuid4()), "tool_result", dict(tool="notify", result=proposal))
    chat_page.evaluate("(id) => localStorage.session = id", session.id)
    chat_page.reload()
    expect(chat_page.get_by_text("Confirm on iPhone", exact=False)).to_be_visible()
    chat_page.add_init_script(
        "document.addEventListener('DOMContentLoaded',()=>document.documentElement.setAttribute('data-phone-alerts',''))"
    )
    chat_page.reload()
    button = chat_page.get_by_role("button", name=re.compile("Review alarm"))
    expect(button).to_be_visible()
    assert button.evaluate("el => JSON.parse(el.dataset.phoneAlert)") == proposal


def test_devices_model_follows_chat(chat_page: Page):
    page = chat_page
    page.add_init_script("""
        window.reflexioNotifications = {
            show() {}, onOpen(cb) { window.visit = cb; }, onMinimized() {}
        };
    """)
    page.reload()
    draft = page.locator("#chat textarea")
    draft.fill("Start a chat")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_be_visible()
    session = page.evaluate("localStorage.session")
    page.locator("#newChat").click()
    page.locator("#sidebarDevices").click()
    page.locator("#chatModel").click()
    expect(page.locator("#modelTarget")).to_have_text("New chat")
    page.evaluate("session => window.visit(session)", session)
    expect(page.locator("#modelPicker")).to_be_hidden()
    page.locator("#sidebarDevices").click()
    page.locator("#chatModel").click()
    page.locator("#modelScope").select_option("once")
    # Read after mutation observers run and before the next transcript poll.
    for title in ("", "Loaded title"):
        target = page.locator("#chatTitle").evaluate(
            """async (heading, title) => {
                heading.textContent = title;
                await Promise.resolve();
                return document.querySelector("#modelTarget").textContent;
            }""",
            title,
        )
        assert target == (title or "Conversation")
    page.locator("#saveModel").click()
    expect(page.locator("#devicesPage #undoModel")).to_be_visible()
    page.locator("#back").click()
    expect(page.locator("#chat #undoModel")).to_be_visible()
    page.locator("#undoModel").click()
    expect(page.locator("#modelNotice")).to_be_hidden()


@pytest.mark.parametrize("save_again", [True, False])
def test_delayed_default_save_leaves_new_picker_intact(chat_page: Page, save_again):
    page = chat_page
    page.add_init_script("""
        window.reflexioNotifications = {
            show() {}, onOpen(cb) { window.visit = cb; }, onMinimized() {}
        };
    """)
    page.reload()
    draft = page.locator("#chat textarea")
    draft.fill("Start another chat")
    draft.press("Enter")
    expect(page.get_by_role("region", name="Assistant reply")).to_be_visible()
    session = page.evaluate("localStorage.session")
    page.locator("#newChat").click()
    command = "Make GPT-5 mini my default model."
    draft.fill(command)
    draft.press("Enter")
    # For overlapping saves, delay delivery of the first successful response.
    # For a failed refresh, let the second picker load before the first write.
    page.evaluate(
        """delayResponse => {
        const original = window.fetch;
        const pause = () => new Promise(resolve => { window.releaseSave = resolve; });
        window.fetch = async (url, options) => {
            if (url !== "/model-default") return original(url, options);
            window.fetch = original;
            if (!delayResponse) await pause();
            const response = await original(url, options);
            if (delayResponse && response.ok) await pause();
            return response;
        };
    }""",
        save_again,
    )
    page.locator("#saveModel").click()
    page.wait_for_function("typeof window.releaseSave === 'function'")
    page.evaluate("session => window.visit(session)", session)
    draft.fill("Make GPT-5 my default model." if save_again else command)
    draft.press("Enter")
    scope = page.locator("#modelScope")
    if save_again:
        page.locator("#saveModel").click()
        expect(page.locator("#modelNotice")).to_contain_text("GPT-5 ·")
        # The previous save already painted GPT-5. Require a fresh render.
        page.locator("#chatModel").evaluate('el => { el.textContent = ""; }')
        with page.expect_response("**/models") as refreshed:
            page.evaluate("window.releaseSave()")
        assert refreshed.value.ok
        expect(page.locator("#chatModel")).to_contain_text("GPT-5 ·")
        page.locator("#sidebarDevices").click()
        expect(page.locator("#chatModel")).to_contain_text("GPT-5 ·")
        return
    scope.select_option("session")
    page.locator("#pickModel").click()
    page.route("**/models", lambda route: route.fulfill(status=503), times=1)
    page.evaluate("window.releaseSave()")
    expect(page.locator("#modelError")).to_contain_text("Could not load model choices.")
    expect(page.locator("#chatModel")).to_contain_text("GPT-5 mini")
    expect(page.locator("#choicePanel")).to_be_visible()
    expect(page.locator("#saveModel")).to_be_enabled()
    expect(scope).to_have_value("session")
    expect(draft).to_have_value(command)
    expect(page.locator("#modelNotice")).to_be_hidden()


def test_model_scopes_and_provider_confirmation(chat_page: Page):
    page = chat_page
    draft = page.locator("#chat textarea")
    scope = page.locator("#modelScope")
    save = page.locator("#saveModel")
    active = page.locator("#chatModel")
    undo = page.locator("#undoModel")

    def command(text):
        draft.fill(text)
        draft.press("Enter")
        expect(scope).to_be_enabled()

    expect(page.locator(".attach-tool")).to_be_visible()
    command("Make GPT-5 mini my default model.")
    expect(scope).to_have_value("default")
    save.click()
    expect(active).to_contain_text("GPT-5 mini")
    with page.expect_popup() as duplicate:
        page.evaluate("() => { window.open(location.href); }")
    other = duplicate.value
    expect(other.locator("#chatModel")).to_contain_text("GPT-5 mini")
    undo.click()
    expect(active).to_contain_text("GPT-4o mini")
    other.locator("#chat textarea").fill("/model")
    other.locator("#chat textarea").press("Enter")
    expect(other.locator("#pickModel")).to_be_enabled()
    expect(other.locator("#modelName")).to_have_text("GPT-4o mini")
    other.close()
    command("Make GPT-5 mini my default model.")
    save.click()
    expect(active).to_contain_text("GPT-5 mini")
    page.reload()
    expect(active).to_contain_text("GPT-5 mini")
    command("Use high reasoning effort for this analysis.")
    expect(scope).to_have_value("once")
    save.click()
    expect(active).to_contain_text("High")
    undo.click()
    expect(active).to_contain_text("Medium")
    command("Use GPT-5 for this chat")
    save.click()
    expect(draft).to_have_value("")
    page.reload()
    expect(active).to_contain_text("GPT-5 ·")
    command("/model")
    page.locator("#resetModel").click()
    expect(active).to_contain_text("mini")
    undo.click()
    expect(active).to_contain_text("GPT-5 ·")
    command("Switch to Claude for this conversation.")
    expect(save).to_be_disabled()
    page.locator("#cancelModel").click()
    expect(draft).to_have_value("Switch to Claude for this conversation.")
    claude = dict(
        provider="anthropic",
        endpoint="https://api.anthropic.com/v1",
        model="claude-sonnet-4-6",
        models={"claude-sonnet-4-6": ["medium"]},
    )
    page.route("**/model-options", lambda r: r.fulfill(json={"anthropic": claude}))
    command("Switch to Claude for this conversation.")
    expect(page.locator("#modelWarning")).to_contain_text("chat history")
    expect(active).to_contain_text("GPT-5 ·")
    save.click()
    expect(active).to_contain_text("Claude")
    undo.click()
    expect(active).to_contain_text("GPT-5 ·")
    page.locator("#sidebarSettings").click()
    page.locator("#connectionNav").click()
    page.locator("#modelSettingsButton").click()
    page.locator("#pickModel").click()
    page.get_by_role("button", name="GPT-4o mini", exact=True).click()
    save.click()
    expect(page.locator("#defaultModelName")).to_contain_text("GPT-4o mini")
    undo.click()
    expect(page.locator("#defaultModelName")).to_contain_text("GPT-5 mini")


def open_floating_chat(page):
    page.locator("#openSearch").click()
    page.locator("#searchQuery").fill("Floating chat")
    page.locator("#searchResults").get_by_text("Floating chat", exact=True).click()


def test_companion_stages_selection_and_restores_chat(chat_page: Page):
    page = chat_page
    expect(page.locator("#openCompanion")).to_be_hidden()
    page.add_init_script("""
      window.reflexioCompanion = {
        onToggle: fn => window.toggle = fn,
        request: async action => {
          if (action !== 'capture') return true;
          if (window.cancelCapture) return null;
          const png = document.createElement('canvas').toDataURL().split(',')[1];
          return Uint8Array.from(atob(png), c => c.charCodeAt(0));
        }
      };
    """)
    page.reload()
    draft = page.locator("#chat textarea")
    draft.fill("Where is Apply?")
    open_floating_chat(page)
    expect(page.locator("#sidebar")).to_be_hidden()
    page.locator("#liveChoose").click()
    page.locator("#captureArea").click()
    expect(page.locator("#attachment")).to_be_visible()
    expect(page.locator("article")).to_be_empty()
    page.locator("#removeAttachment").click()
    page.evaluate("window.cancelCapture = true")
    page.locator("#liveChoose").click()
    page.locator("#captureArea").click()
    expect(page.locator("#attachment")).to_be_hidden()
    page.evaluate("window.toggle()")
    expect(page.locator("#companionBar")).to_be_hidden()
    expect(draft).to_have_value("Where is Apply?")


def test_companion_guidance_and_redirects(chat_page: Page, tmp_path, monkeypatch):
    import base64

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    page.add_init_script("""
      window.reflexioCompanion = {onToggle() {}, request: async () => true};
    """)
    page.reload()
    open_floating_chat(page)
    draft = page.locator("#chat textarea")
    draft.fill("Show me the button")
    draft.press("Enter")
    expect(page.locator("section[data-kind=assistant]")).to_contain_text("Offline demo")
    # Finish the real run before appending the simulated run to the same journal.
    expect(page.locator("#runActivity")).to_have_js_property("hidden", True)
    session = Session(page.evaluate("localStorage.session"))
    run = next(row["run"] for row in session.events() if row["kind"] == "user")
    data = page.evaluate("document.createElement('canvas').toDataURL().split(',')[1]")
    image = session.artifact(base64.b64decode(data), ".png")
    session.add(run, "attachment", {"artifact": image.name})
    session.add(run, "guide", [75, 25])
    session.add(run, "attachment", {"artifact": image.name})
    session.add(run, "guide", [35, 40, 22, 31])
    session.add("next", "started", {})
    stop = page.get_by_role("button", name="Stop", exact=True)
    expect(stop).to_be_visible()
    page.keyboard.press("Tab")
    stop.focus()
    expect(stop).to_have_css("outline-style", "solid")
    page.emulate_media(forced_colors="active")
    assert stop.evaluate(
        "b=>getComputedStyle(b,'::before').backgroundColor!==getComputedStyle(b).backgroundColor"
    )
    page.emulate_media(forced_colors="none")
    guide = page.locator(".location-guide").first
    expect(guide.locator("span")).to_have_attribute("style", "left: 75%; top: 25%;")
    guide.click()
    expect(guide).to_have_attribute("aria-expanded", "true")
    expect(page.locator(".location-guide .region")).to_have_attribute(
        "style", "left: 35%; top: 40%; width: 22%; height: 31%;"
    )
    page.set_viewport_size({"width": 390, "height": 844})
    layer = page.locator(".location-guide .region-view")
    layer.click()
    expect(layer).not_to_have_css("transform", "none")
    layer.click()
    expect(layer).to_have_css("transform", "none")
    page.set_viewport_size({"width": 1280, "height": 720})
    draft.fill("/notifications")
    draft.press("Enter")
    expect(page.locator("#chatAlerts")).to_be_visible()
    page.locator("#chatAlerts").get_by_role("button", name="Close").click()
    draft.fill("Use the other window")
    page.locator("#redirect").click()
    popup = page.get_by_role("dialog", name="Message")
    expect(popup).to_contain_text("Could not redirect")
    popup.get_by_text("Close").click()
    expect(draft).to_have_value("Use the other window")
    expect(page.locator("#redirect")).to_be_enabled()
    page.route("**/steer", lambda route: route.fulfill(json={}))
    with page.expect_request("**/steer") as sent:
        page.locator("#redirect").click()
    assert sent.value.post_data_json == {
        "id": session.id,
        "run": "next",
        "text": "Use the other window",
    }
    expect(draft).to_have_value("")
    session.add("next", "direction", "Use the other window")
    expect(page.locator("article")).to_contain_text("Use the other window")
    with page.expect_request("**/stop"):
        draft.press("Escape")
        draft.press("Escape")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_live_companion_window(chat_page: Page):
    page = chat_page
    page.add_init_script("""
      window.calls = [];
      window.reflexioCompanion = {onToggle() {}, request: async (...args) => {
        calls.push(args);
        if (args[0] === "panel" && window.panelGone) return false;
        return args[0] === "panel" ? [10, 20, 510, 60, 1234] : true;
      }};
    """)
    page.reload()
    open_floating_chat(page)
    requests = []
    fail = False

    def share(route):
        data = route.request.post_data_json
        requests.append(data)
        if data["action"] == "list":
            return route.fulfill(json=[{"title": "TextEdit — Example", "id": "choice"}])
        if data["action"] == "poll":
            if fail:
                return route.fulfill(status=409, json={"error": "Window moved"})
            if data["revision"]:
                return route.fulfill(json={"revision": "a"})
            return route.fulfill(
                json={
                    "revision": "a",
                    "image": "AQ==",
                    "point": [50, 10, 20, 8],
                    "bounds": [-200, 50, 100, 200],
                }
            )
        route.fulfill(json={"key": "share-id"})

    page.route("**/window-share", share)
    choose = page.locator("#liveChoose")
    choose.click(timeout=3000)
    page.locator("#livePicker button[value=share]").click()
    expect(page.locator("#liveLabel")).to_contain_text("Example")
    page.wait_for_function(
        "calls.some(([a,x,y,w,h])=>a==='point' && x===-150 && y===70 && w===20 && h===16)"
    )
    assert page.evaluate("calls.filter(([a])=>a==='avoid').length") == 1
    page.wait_for_function("calls.some(([a])=>a==='clear')")
    assert requests[1] == {"action": "start", "key": "choice"}
    assert requests[3]["revision"] == "a"
    share_control = page.locator("#liveStrip")
    share_control.click(button="right")
    expect(page.locator("#liveImage")).to_be_visible()
    pause = page.locator("#livePause")
    pause.click()
    expect(pause).to_have_text("Resume")
    expect(page.locator("#liveImage")).to_be_hidden()
    fail = True
    share_control.click()
    pause.click()
    expect(share_control).to_have_attribute("title", "Window moved")
    share_control.click()
    expect(page.locator("#shareReason")).to_have_text("Window moved")
    page.locator("#liveEnd").click()
    expect(choose).to_be_visible()
    fail = False
    choose.click()
    page.locator("#livePicker button[value=share]").click()
    expect(share_control).to_be_visible()
    expect(share_control).to_be_enabled()
    share_control.press("Shift+F10")
    expect(page.locator("#shareActions")).to_be_visible()
    # A poll can detect a hidden native window before the hide event arrives.
    page.evaluate("window.panelGone = true")
    expect(share_control).to_be_hidden()
    expect(page.locator("#shareActions")).to_be_hidden()
    expect(choose).to_be_enabled()
    page.evaluate("window.panelGone = false")
    choose.click()
    page.locator("#livePicker button[value=share]").click()
    expect(share_control).to_be_visible()
    page.evaluate("document.querySelector('#newChat').click()")
    expect(page.locator("#liveStrip")).to_be_hidden()
    choose.click()
    page.locator("#livePicker button[value=share]").click()
    expect(share_control).to_be_visible()
    with page.expect_request(
        lambda req: (
            req.url.endswith("/window-share") and (req.post_data_json or {}).get("action") == "stop"
        )
    ):
        page.locator("#expandChat").click()
    expect(page.locator("#liveStrip")).to_be_hidden()
    open_floating_chat(page)
    page.route("**/window-share", lambda route: route.fulfill(status=409, json={"error": "Denied"}))
    choose.click()
    expect(page.get_by_text("Denied", exact=True).filter(visible=True)).to_be_visible()
    page.keyboard.press("Escape")
    page.route(
        "**/window-share",
        lambda route: (
            route.fulfill(json=[{"title": "Example", "id": "choice"}])
            if (route.request.post_data_json or {}).get("action") == "list"
            else route.fulfill(status=409, json={"error": "Unavailable"})
        ),
    )
    choose.click()
    page.locator("#livePicker button[value=share]").click()
    expect(page.get_by_text("Unavailable", exact=True).filter(visible=True)).to_be_visible()
    expect(choose).to_be_visible()


def prepare_voice(page):
    page.add_init_script("""
      localStorage.speechEngine = "system";
      window.reflexioCompanion = {onToggle(fn) {window.voiceShortcut = fn},
        onHidden(fn){window.hidePanel=fn},
        onOverlay(fn){window.switcher=fn},
        request: async () => true};
      if (localStorage.monitorLock) {
        window.reflexioCompanion.onScreenLock = fn => {window.lockNow = fn};
      }
      Object.defineProperty(window, 'voiceState', {get: () => {
        const stage = document.querySelector("#voiceStage");
        return stage.hidden ? 'off' : stage.dataset.state;
      }});
      window.AudioContext = class {
        createScriptProcessor() {return window.proc = {connect(){}, disconnect(){}}}
        createMediaStreamSource(){return {connect(){}}}
        async resume(){}
        async close(){}
      };
      navigator.mediaDevices.getUserMedia = async () => {
        const track = window.mic = {
          active:true, stop:()=>window.stopped=true,
          get enabled() {return this.active},
          set enabled(value) {
            if (value && !document.querySelector('#hostApproval').hidden) this.earlyResume = true;
            this.active = value;
          }
        };
        return {getTracks:()=>[track]};
      };
      window.spoken = [];
      Object.defineProperty(window, 'speechSynthesis', {value:{
        getVoices:()=>[{lang:"en-US",localService:true}],
        speak(u) { spoken.push(u.text); window.utterance = u; u.onstart(); },
        addEventListener(){},
        cancel:()=>window.cancelled=true
      }});
      window.SpeechSynthesisUtterance = class {constructor(text){this.text=text}};
      window.blocks = (n,v)=>{for(let i=0;i<n;i++)proc.onaudioprocess(
        {inputBuffer:{getChannelData:()=>new Float32Array(2048).fill(v)}})};
    """)
    page.reload()


def test_compact_companion_states(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    open_floating_chat(page)
    page.set_viewport_size({"width": 510, "height": 60})
    draft = page.locator("#chat form textarea")
    share = page.locator("#liveChoose")
    voice = page.locator("#liveVoice")
    expect(draft).to_have_attribute("placeholder", "Ask Reflexio…")
    expect(page.locator("#chat .empty")).to_be_hidden()
    assert page.evaluate("!window.mic && document.querySelector('#chat').scrollHeight === 60")
    left, right = share.bounding_box(), voice.bounding_box()
    assert left and right and left["y"] == right["y"]
    page.set_viewport_size({"width": 390, "height": 490})
    voice.click()
    page.get_by_text("Start voice chat", exact=True).click()
    page.wait_for_function("voiceState === 'listening'")
    expect(page.locator("#voiceSpeaker")).to_have_text("Listening…")
    expect(page.locator("#voiceSpeaker")).to_have_css("clip-path", "inset(50%)")
    expect(page.locator("#liveCaption")).to_be_hidden()
    expect(voice).to_have_accessible_name("End voice")
    narrow = voice.bounding_box()
    assert narrow and narrow["x"] + narrow["width"] < 390
    page.keyboard.type("First")
    expect(draft).to_have_value("First")
    assert page.evaluate("window.stopped")
    draft.press("Enter")
    answer = page.locator("article [data-kind=assistant]").last
    expect(answer).to_be_visible()
    page.locator("#dismissReply").click()
    expect(answer).to_be_hidden()
    page.locator("#expandChat").click()
    expect(answer).to_be_visible()
    expect(page.locator("#voiceStage")).to_be_hidden()


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_fast_question_waits_for_silence_and_keeps_continuations(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    utterances = iter(["What is", "What is the", "What is the capital?"])
    page.route("**/dictation", lambda r: r.fulfill(json={"text": next(utterances)}))
    sent = []
    page.on("request", lambda r: sent.append(r) if r.url.endswith("/send") else None)
    page.evaluate("void voiceShortcut()")
    page.wait_for_function("voiceState === 'listening'")
    page.clock.install(time="2026-12-12T15:46:00")
    page.clock.pause_at("2026-12-12T15:46:01")
    page.evaluate("blocks(4,.04); blocks(4,0)")
    expect(page.locator("#liveCaption")).to_have_text("What is")
    page.clock.fast_forward(800)
    assert not sent
    page.evaluate("blocks(4,.04); blocks(4,0)")
    expect(page.locator("#liveCaption")).to_have_text("What is the capital?")
    page.clock.fast_forward(100)
    assert not sent
    with page.expect_request("**/send", timeout=3000) as turn:
        page.clock.fast_forward(100)
    assert (turn.value.post_data_json or {})["text"] == "What is the capital?"
    assert len(sent) == 1


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_holds_pauses_and_discards_superseded_transcripts(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    pending = []
    words = iter(
        [
            "Open shop.example for Ma Yichen and.",
            "Open shop.example and show my cart.",
            "And.",
            "Do this.",
        ]
    )
    page.route("**/dictation", lambda route: route.fulfill(json={"text": next(words)}))
    page.route("**/dictation", pending.append, times=1)
    sent = []
    page.on(
        "request",
        lambda r: (
            sent.append((r.post_data_json or {})["text"]) if r.url.endswith("/send") else None
        ),
    )
    page.evaluate("void voiceShortcut()")
    page.wait_for_function("voiceState === 'listening'")
    # Soft onset, then a thinking pause. Keep capturing while recognition is in flight.
    with page.expect_request("**/dictation") as first:
        page.evaluate("blocks(2,.002); blocks(4,.007); blocks(7,0)")
    size = len(first.value.post_data_buffer or b"")
    assert size == 10 * 2048 * 2  # Two onset, four speech and four quiet blocks.
    page.wait_for_function("voiceState === 'transcribing' && mic.enabled")
    page.evaluate("blocks(4,.04); blocks(7,0)")
    with page.expect_request("**/dictation") as resumed:
        pending.pop().fulfill(json={"text": "Open the store."})
    assert len(resumed.value.post_data_buffer or b"") > size
    expect(page.locator("#liveCaption")).to_have_text("Open shop.example for Ma Yichen and.")
    # A trailing conjunction gives more time than a complete sentence.
    page.wait_for_timeout(950)
    assert not sent and page.evaluate("mic.enabled")
    with page.expect_request("**/dictation") as combined:
        page.evaluate("blocks(4,.04); blocks(7,0)")
    assert combined.value.headers["x-reflexio-terms"] == "shop"
    expect(page.locator("section[data-kind=user]")).to_have_count(1)
    assert sent == ["Open shop.example and show my cart."]
    expect(page.locator("section[data-kind=assistant]")).to_have_count(1)
    expect(page.locator("#stop")).to_be_hidden()
    with page.expect_request("**/dictation"):
        page.evaluate("blocks(4,.04); blocks(7,0)")
    expect(page.locator("#liveCaption")).to_have_text("And.")
    expect(page.locator("#liveCaption")).to_have_text("Listening…")
    assert len(sent) == 1
    # Switching to typing while a final is queued must not submit it later.
    with page.expect_request("**/dictation"):
        page.evaluate("blocks(4,.04); blocks(7,0)")
    expect(page.locator("#liveCaption")).to_have_text("Do this.")
    page.locator("#chat textarea").click()
    page.wait_for_timeout(850)
    assert len(sent) == 1 and page.evaluate("window.stopped")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_uses_recent_topic_in_clarification(chat_page: Page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    run = str(uuid4())
    session.add(run, "user", "Open transit.example? And ask Zoë Chen about Qwen.")
    session.add(run, "assistant", "Do you mean a Transit pass or your Transit account?")
    session.add(run, "finished", "complete")
    page = chat_page
    page.evaluate("(id) => localStorage.session = id", session.id)
    prepare_voice(page)
    expect(page.locator("section[data-kind=assistant]")).to_contain_text("Transit pass")
    page.route("**/dictation", lambda route: route.fulfill(json={"text": ""}))
    page.evaluate("void voiceShortcut()")
    page.wait_for_function("voiceState === 'listening'")
    with page.expect_request("**/dictation") as request:
        page.evaluate("blocks(15,.004); blocks(2,.014); blocks(7,.004)")
    assert request.value.headers["x-reflexio-terms"] == "Transit pass,Zo%C3%AB Chen,Qwen"
    page.locator("#voiceStage").click()


def test_companion_prepares_one_sentence_ahead_and_cancels_on_stop(chat_page: Page):
    page = chat_page
    page.evaluate("""() => {
      localStorage.removeItem("speechEngine");
      window.clips = [];
      window.syntheses = [];
      window.Audio = class {
        play() {clips.push(this); this.onplaying()}
        pause() {this.paused=true}
      };
      const service = createVoiceService(async (url, options) => {
        syntheses.push({text:JSON.parse(options.body).text, signal:options.signal});
        return new Response("audio");
      });
      window.player = service.playback(() => {throw new Error("unexpected fallback")});
      player.say("First sentence. Second sentence. Third sentence. Fourth sentence.");
    }""")
    page.wait_for_function("clips.length === 1")
    assert page.evaluate("syntheses.map(s=>s.text)") == ["First sentence.", "Second sentence."]
    page.evaluate("clips[0].onended()")
    page.wait_for_function("clips.length === 2")
    assert page.evaluate("syntheses.map(s=>s.text)") == [
        "First sentence.",
        "Second sentence.",
        "Third sentence.",
    ]
    page.evaluate("player.stop(); clips[1].onended()")
    assert page.evaluate("clips[1].paused && syntheses.every(s=>s.signal.aborted)")
    assert page.evaluate("!player.state() && clips.length === 2 && syntheses.length === 3")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_neural_default_and_fallback(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    page.evaluate("""() => {
      localStorage.removeItem('speechEngine');
      window.Audio = class {
        constructor(url) {window.clip=this}
        play() {this.onplaying()}
        pause() {this.paused=true}
      };
      speechSynthesis.getVoices=()=>[
        {name:'Basic',lang:'en-US',localService:true},
        {name:'English Premium',lang:'en-US',localService:true}
      ];
    }""")
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Read aloud."}))
    page.route("**/speech", lambda route: route.fulfill(body=b"audio", content_type="audio/wav"))
    with page.expect_request("**/dictation-prepare") as prepare:
        page.evaluate("void voiceShortcut()")
    assert (prepare.value.post_data_json or {})["localVoice"] is True
    page.wait_for_function("voiceState === 'listening'")
    with page.expect_request("**/speech") as neural:
        page.evaluate("blocks(4,.04); blocks(7,0)")
    assert (neural.value.post_data_json or {})["engine"] == "local"
    page.wait_for_function("voiceState === 'speaking' && !spoken.length")
    expect(page.locator("section[data-kind=assistant]")).to_have_count(1)
    expect(page.locator("#stop")).to_be_hidden()
    page.evaluate("clip.onended(); localStorage.speechEngine = 'elevenlabs'")
    page.route("**/speech", lambda route: route.fulfill(status=503, json={"error": "Unavailable"}))
    with page.expect_request("**/speech") as offline:
        page.evaluate("blocks(4,.04); blocks(7,0)")
    assert (offline.value.post_data_json or {})["engine"] == "local"
    page.wait_for_function("voiceState === 'speaking' && spoken.length === 1")
    assert page.evaluate("utterance.voice.name") == "English Premium"


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_spoken_replies_and_return_to_chat(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    draft = page.locator("#chat form textarea")
    draft.fill("Unsent")
    page.evaluate("void voiceShortcut()")
    expect(page.locator("dialog[open]:visible")).to_contain_text("Finish your draft")
    page.keyboard.press("Escape")
    expect(draft).to_have_value("Unsent")
    draft.fill("")
    words = iter(["Open Gmail.", "Return to chat."])
    page.route("**/dictation", lambda route: route.fulfill(json={"text": next(words)}))
    page.evaluate("void voiceShortcut()")
    page.wait_for_function("window.voiceState === 'listening'")
    expect(page.locator("#companionBar")).to_be_hidden()
    stage = page.locator("#voiceStage")
    expect(stage).to_be_visible()
    wave = page.locator("#endVoice")
    expect(wave).to_have_accessible_name("End voice")
    expect(wave).to_have_text("")
    expect(page.locator("#voiceBars i").first).to_have_css("animation-name", "none")
    expect(draft).to_be_visible()
    expect(page.locator("#voiceSpeaker")).to_have_text("Listening…")
    page.evaluate("document.querySelector('#hostApproval').hidden=false")
    page.wait_for_function("voiceState === 'paused' && !mic.enabled")
    page.evaluate("""() => {
      document.querySelector('#hostApproval').hidden=true;
      document.querySelector('#hostApproval').hidden=false;
    }""")
    assert not page.evaluate("mic.enabled || mic.earlyResume")
    page.evaluate("blocks(4,.05); blocks(7,0); document.querySelector('#hostApproval').hidden=true")
    page.wait_for_function("voiceState === 'listening' && mic.enabled")
    page.evaluate("blocks(4,.05)")
    expect(wave).to_have_accessible_description("You")
    expect(wave).to_have_text("")
    color = page.locator("#voiceBars").evaluate("el => getComputedStyle(el).color")
    with page.expect_request("**/send") as request:
        page.evaluate("blocks(7,0)")
    sent = request.value.post_data_json
    assert sent and sent["companion"] and sent["spoken_reply"] and "voice_task" not in sent
    expect(page.locator("section[data-kind=assistant]")).to_have_count(1)
    page.wait_for_function("voiceState === 'speaking'")
    expect(wave).to_have_accessible_description("Reflexio")
    expect(wave).to_have_text("")
    expect(page.locator("section[data-kind=assistant]")).to_be_visible()
    assert page.locator("#voiceBars").evaluate("el => getComputedStyle(el).color") != color
    assert "Open Gmail" in page.evaluate("spoken.join('')")
    # An approval mutes the microphone, but the current clip can still finish.
    page.evaluate("document.querySelector('#hostApproval').hidden=false")
    page.wait_for_function("!mic.enabled")
    expect(stage).to_have_attribute("data-state", "speaking")
    expect(wave).to_have_accessible_description("Reflexio")
    page.evaluate("utterance.onend()")
    page.wait_for_function("voiceState === 'paused' && !mic.enabled")
    page.evaluate("document.querySelector('#hostApproval').hidden=true")
    page.wait_for_function("voiceState === 'listening' && mic.enabled")
    session = page.evaluate("localStorage.session")
    page.evaluate("blocks(4,.05); blocks(7,0)")
    page.wait_for_function("window.voiceState === 'off' && window.stopped")
    assert session and page.evaluate("localStorage.session") == session
    expect(page.locator("section[data-kind=user]")).to_have_count(1)
    expect(draft).to_have_value("")
    # Clicking the composer while macOS is still opening the mic must stop a late stream.
    page.evaluate("""() => {
      window.stopped = false;
      navigator.mediaDevices.getUserMedia = () => new Promise(resolve =>
        window.grant = () => resolve({getTracks:()=>[{stop:()=>window.stopped=true}]}));
    }""")
    page.evaluate("void voiceShortcut()")
    page.wait_for_function("!!window.grant")
    draft.click()
    page.evaluate("grant()")
    page.wait_for_function("window.voiceState === 'off' && window.stopped")
    expect(page.locator("#liveCaption")).to_be_hidden()


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_retry_silences_playback_before_the_new_chat_opens(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    # Only ordinary turns offer Retry. It can be used while a later reply plays.
    draft = page.locator("#chat form textarea")
    draft.fill("First question")
    draft.press("Enter")
    retry = page.get_by_role("button", name="Retry in a new chat")
    expect(retry).to_be_visible()
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Read this."}))
    page.evaluate("void voiceShortcut()")
    page.wait_for_function("voiceState === 'listening'")
    page.evaluate("blocks(4,.05); blocks(7,0)")
    page.wait_for_function("voiceState === 'speaking'")
    pending = []
    page.route("**/retry", pending.append)
    retry.click()
    expect(page.get_by_text("Regenerating…")).to_be_visible()
    assert page.evaluate("window.cancelled && voiceState !== 'off'")
    pending[0].continue_()
    page.wait_for_function("voiceState === 'off'")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_voice_requires_visible_controls_and_keeps_the_wave_above_chat(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    draft = page.locator("#chat textarea")
    draft.focus()
    # A global shortcut can run while the native picker is covering the chat.
    page.evaluate("""() => {
      const request = reflexioCompanion.request;
      reflexioCompanion.request = (action, ...args) => {
        if (action !== 'present') return request(action, ...args);
        window.presentFocus = document.activeElement.id;
        document.activeElement.dispatchEvent(new FocusEvent('focus'));
        return !!window.canPresent;
      };
      void voiceShortcut();
    }""")
    page.wait_for_function("window.presentFocus === 'endVoice'")
    expect(page.locator("#voiceStage")).to_be_hidden()
    assert not page.evaluate("!!window.proc")
    draft.focus()
    page.evaluate("window.canPresent = true; void voiceShortcut()")
    stage = page.locator("#voiceStage")
    expect(stage).to_have_attribute("data-state", "listening")
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "A long chat. " * 90}))
    page.evaluate("blocks(4,.05); blocks(7,0)")
    expect(stage).to_have_attribute("data-state", "speaking")
    for width, theme in [(1100, "dark"), (390, "light")]:
        page.set_viewport_size({"width": width, "height": 640})
        page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
        assert page.evaluate("""() => {
          const stage = document.querySelector('#voiceStage');
          const chat = document.querySelector('article');
          const wave = stage.getBoundingClientRect();
          const box = chat.getBoundingClientRect();
          chat.scrollTop = 0;
          chat.scrollTop = chat.scrollHeight;
          return chat.scrollTop > 0 && wave.bottom <= box.top &&
            wave.top === stage.getBoundingClientRect().top &&
            Math.abs(wave.left + wave.width / 2 - box.left - box.width / 2) < 1 &&
            getComputedStyle(stage).getPropertyValue('--wave').trim() ===
              getComputedStyle(stage).getPropertyValue('--ring').trim();
        }""")
    # Electron with background throttling disabled can miss both hide events.
    page.evaluate("reflexioCompanion.request = async () => false")
    expect(stage).to_be_hidden()
    assert page.evaluate("window.stopped && window.cancelled")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_falls_back_locally_and_hands_off_to_typing(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Read this."}))
    page.route("**/speech", lambda route: route.fulfill(body=b"audio", content_type="audio/wav"))
    # The previous canceled synthesis may still hold the host's speech lock.
    page.route(
        "**/speech", lambda route: route.fulfill(status=409, json={"error": "Busy"}), times=1
    )
    page.evaluate("""() => {
      speechSynthesis.getVoices = () => [];
      window.Audio = class {
        constructor(url) {window.clip = this; this.url = url}
        play() { this.onplaying() }
        pause() { this.paused = true }
      }
    }""")
    page.evaluate("void voiceShortcut()")
    stage = page.locator("#voiceStage")
    expect(stage).to_have_attribute("data-state", "listening")
    with page.expect_request("**/speech") as fallback:
        page.evaluate("blocks(4,.05); blocks(7,0)")
    speech = fallback.value.post_data_json
    assert speech and speech["engine"] == "local" and "Read this." in speech["text"]
    expect(stage).to_have_attribute("data-state", "speaking")
    draft = page.locator("#chat textarea")
    draft.click()
    draft.press_sequentially("Typed instead")
    expect(stage).to_be_hidden()
    assert page.evaluate("clip.paused && window.stopped")
    with page.expect_request("**/send") as sent:
        draft.press("Enter")
    payload = sent.value.post_data_json
    assert payload and payload["text"] == "Typed instead"
    assert "companion" not in payload and "spoken_reply" not in payload
    expect(page.locator("section[data-kind=assistant]")).to_have_count(2)
    # The answer can render before the turn releases its controls.
    expect(page.locator("#stop")).to_be_hidden()
    page.evaluate("void voiceShortcut()")
    expect(stage).to_have_attribute("data-state", "listening")
    page.evaluate("blocks(4,.05); blocks(7,0)")
    expect(stage).to_have_attribute("data-state", "speaking")
    page.evaluate("clip.onended()")
    expect(stage).to_have_attribute("data-state", "listening")
    page.locator("#endVoice").click()
    expect(stage).to_be_hidden()
    expect(draft).to_be_focused()
    # No late clip may play after an exit while waiting on the host.
    page.evaluate("void voiceShortcut()")
    expect(stage).to_have_attribute("data-state", "listening")
    page.route(
        "**/speech", lambda route: route.fulfill(status=409, json={"error": "Busy"}), times=1
    )
    with page.expect_response("**/speech") as pending:
        page.evaluate("blocks(4,.05); blocks(7,0)")
    assert pending.value.status == 409
    page.evaluate("window.clip = null")
    page.keyboard.press("Escape")
    expect(stage).to_be_hidden()
    with page.expect_response("**/" + page.evaluate("localStorage.session")):
        pass
    assert page.evaluate("clip === null")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_voice_failure_is_visible(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Hello there."}))
    page.route("**/speech", lambda route: route.fulfill(status=503, json={"error": "No model"}))
    page.evaluate("() => {speechSynthesis.speak = u => u.onerror()}")
    page.evaluate("void voiceShortcut()")
    expect(page.locator("#voiceStage")).to_have_attribute("data-state", "listening")
    page.evaluate("blocks(4,.05); blocks(7,0)")
    expect(page.get_by_text("Audio playback failed", exact=True)).to_be_visible()
    page.wait_for_function("voiceState === 'listening' && mic.enabled")
    assert not page.evaluate("window.stopped")
    page.keyboard.press("Escape")
    expect(page.locator("#voiceStage")).to_be_hidden()
    expect(page.locator("section[data-kind=assistant]")).to_contain_text("Hello there.")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_recovers_after_dialog_switcher_and_rejected_send(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    words = iter(["Discard this.", "First request.", "Fresh request."])
    page.route("**/dictation", lambda r: r.fulfill(json={"text": next(words)}))
    page.route("**/send", lambda r: r.fulfill(status=503, json={"error": "Offline"}), times=1)
    page.evaluate("void voiceShortcut()")
    page.wait_for_function("voiceState === 'listening'")
    page.evaluate("blocks(4,.03);blocks(7,0)")
    expect(page.locator("#liveCaption")).to_have_text("Discard this.")
    page.evaluate("void showMessagePopup('Hold on')")
    page.wait_for_function("voiceState === 'paused' && !mic.enabled")
    page.evaluate("blocks(4,.03);blocks(7,0)")
    page.keyboard.press("Escape")
    page.wait_for_function("voiceState === 'listening' && mic.enabled")
    page.evaluate("switcher(true)")
    page.wait_for_function("voiceState === 'paused' && !mic.enabled")
    page.evaluate("blocks(4,.03);blocks(7,0);switcher(false)")
    page.wait_for_function("voiceState === 'listening' && mic.enabled")
    with page.expect_request("**/send") as failed:
        page.evaluate("blocks(4,.03);blocks(7,0)")
    assert (failed.value.post_data_json or {})["text"] == "First request."
    expect(page.locator("dialog[open]")).to_contain_text("First request.")
    page.wait_for_function("voiceState === 'paused' && !mic.enabled")
    page.keyboard.press("Escape")
    page.wait_for_function("voiceState === 'listening' && mic.enabled")
    expect(page.locator("#chat textarea")).to_have_value("")
    page.evaluate("blocks(4,.03);blocks(7,0)")
    expect(page.locator("article section[data-kind=user]")).to_have_text("Fresh request.")
    page.wait_for_function("voiceState === 'speaking' && mic.enabled")
    assert not page.evaluate("window.stopped")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_shared_microphone_keeps_heartbeat_and_converts_audio(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    page.evaluate("""
      window.AudioContext = class { constructor() { throw Error("blocking audio device"); } };
      const track = window.sharedMic = {enabled:true, stop: () => window.stopped = true};
      navigator.mediaDevices.getUserMedia = async () =>
        ({getAudioTracks:()=>[track], getTracks:()=>[track]});
      window.MediaStreamTrackProcessor = class {
        constructor() {
          this.readable = new ReadableStream({
            start(controller) { window.enqueue = f => controller.enqueue(f); },
            cancel() { window.cancelledReader = true; }
          });
        }
      };
      window.closedFrames = 0;
    """)

    def share(route):
        action = route.request.post_data_json["action"]
        if action == "list":
            return route.fulfill(json=[{"title": "Example", "id": "choice"}])
        if action == "poll":
            return route.fulfill(json={"revision": "a"})
        route.fulfill(json={"key": "shared"})

    page.route("**/window-share", share)
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Listening"}))
    open_floating_chat(page)
    page.locator("#liveChoose").click()
    expect(page.locator("#livePicker")).to_contain_text("four recent changes")
    page.locator("#livePicker button[value=share]").click()
    expect(page.locator("#liveLabel")).to_contain_text("Example")
    page.locator("#liveVoice").click()
    page.get_by_text("Start voice chat", exact=True).click()
    expect(page.locator("#liveCaption")).to_have_text("Listening…")
    with page.expect_request("**/dictation") as request:
        page.evaluate("""
          // Mono, left-only and right-only speech should produce the same PCM.
          for (let i=0; i<154; i++) {
            const planes = [[.25], [.5, 0], [0, .5]][i % 3];
            enqueue({
              numberOfFrames:441, sampleRate:44100, numberOfChannels:planes.length,
              copyTo(a, {planeIndex}) { a.fill(planes[planeIndex]); },
              close() { closedFrames++; }
            });
          }
        """)
    assert request.value.post_data_buffer == bytes([0, 32]) * (12 * 2048)
    page.wait_for_function("closedFrames === 154")
    with page.expect_request(
        lambda r: (
            r.url.endswith("/window-share") and (r.post_data_json or {}).get("action") == "poll"
        )
    ):
        expect(page.locator("#liveLabel")).to_contain_text("Example")
    page.evaluate("switcher(true)")
    page.wait_for_function("voiceState === 'paused' && !sharedMic.enabled")
    page.evaluate("switcher(false)")
    expect(page.locator("#livePause")).to_have_text("Resume")
    assert page.evaluate("!sharedMic.enabled && !window.cancelledReader")
    page.route(
        "**/window-share",
        lambda r: r.fulfill(status=409, json={"error": "Window unavailable"}),
        times=1,
    )
    page.locator("#liveStrip").click()
    page.locator("#livePause").click()
    expect(page.locator("dialog[open]")).to_contain_text("Window unavailable")
    page.keyboard.press("Escape")
    assert page.evaluate("!sharedMic.enabled && !window.cancelledReader")
    page.locator("#liveStrip").click()
    page.locator("#livePause").click()
    page.wait_for_function("voiceState === 'listening' && sharedMic.enabled")
    page.locator("#liveStrip").click()
    expect(page.locator("#liveChoose")).to_be_visible()
    assert page.evaluate("sharedMic.enabled && !window.cancelledReader")
    page.locator("#liveVoice").click()
    page.wait_for_function("window.stopped && window.cancelledReader")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_global_voice_conversations(chat_page: Page):
    page = chat_page
    page.add_init_script("""
      window.reflexioShortcuts = {
        setDictation: async () => true, onDictation() {},
        setVoiceChat: async key => { window.voiceKey = key; return true; },
        onVoiceChat: fn => { window.pressVoice = fn; }
      };
    """)
    prepare_voice(page)
    page.wait_for_function("window.voiceKey === 'CommandOrControl+Shift+K'")
    page.evaluate("""() => {
      const hiddenPage = document.createElement("div");
      hiddenPage.hidden = true;
      hiddenPage.innerHTML = "<dialog open>Inactive editor</dialog>";
      document.body.append(hiddenPage);
    }""")
    draft = page.locator("#chat form textarea")
    draft.fill("Unsent")
    page.evaluate("pressVoice()")
    expect(page.locator("dialog[open]:visible")).to_contain_text("Finish your draft")
    page.keyboard.press("Escape")
    expect(draft).to_have_value("Unsent")
    draft.fill("Previous conversation")
    draft.press("Enter")
    expect(page.locator("section[data-kind=assistant]")).to_have_count(1)
    previous = page.evaluate("localStorage.session")
    draft.fill("Keep this draft")
    page.evaluate("pressVoice()")
    expect(page.get_by_text("Start voice chat", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_text("Start voice chat", exact=True)).to_have_count(0)
    assert page.evaluate("localStorage.session") == previous
    assert not page.evaluate("window.proc")
    page.evaluate("pressVoice()")
    page.get_by_text("Start voice chat", exact=True).click()
    caption = page.locator("#liveCaption")
    expect(caption).to_have_text("Listening…")
    assert page.evaluate("localStorage.session") == ""
    assert page.evaluate("id => localStorage['reflexioDraft:' + id]", previous) == "Keep this draft"
    words = iter(["First question", "Follow up", "Separate chat"])
    page.route("**/dictation", lambda route: route.fulfill(json={"text": next(words)}))
    first = None
    for count in (1, 2):
        page.evaluate("blocks(4,.05); blocks(7,0)")
        expect(page.locator("section[data-kind=assistant]")).to_have_count(count)
        page.wait_for_function("n => spoken.length >= n", arg=count)
        if count == 1:
            first = page.evaluate("localStorage.session")
            assert first and first != previous
        else:
            assert page.evaluate("localStorage.session") == first
    page.evaluate("pressVoice()")
    expect(caption).to_be_hidden()
    assert page.evaluate("window.stopped")
    page.evaluate("document.querySelector('#connectionNav').click()")
    expect(page.locator("#chat")).to_be_hidden()
    page.evaluate("pressVoice()")
    expect(page.locator("#chat")).to_be_visible()
    expect(caption).to_have_text("Listening…")
    page.evaluate("blocks(4,.05); blocks(7,0)")
    expect(page.locator("section[data-kind=assistant]")).to_have_count(1)
    assert page.evaluate("localStorage.session") not in ("", previous, first)
    expect(page.locator("article")).not_to_contain_text("Follow up")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
@pytest.mark.parametrize("allow", [False, True])
def test_locked_companion_is_conversation_only(chat_page: Page, tmp_path, allow):
    page = chat_page
    page.evaluate("localStorage.monitorLock = 'true'")
    prepare_voice(page)
    if allow:
        page.get_by_role("button", name="Open settings").click()
        page.get_by_role("button", name="Computer Use").click()
        voice = page.locator("#macVoiceLocked")
        background = page.locator("#macBackground")
        expect(voice).not_to_be_checked()
        expect(background).not_to_be_checked()
        for control in (voice, background):
            control.check()
            expect(control).to_be_enabled()
            expect(control).to_be_checked()
        page.get_by_role("button", name="Back to chat").click()

    def voice_check(response):
        return (
            response.url.endswith("/window-share")
            and (response.request.post_data_json or {}).get("action") == "voice-check"
        )

    # The initial heartbeat can detect the simulated lock and stop the call
    # before the test starts watching for the lock response.
    with page.expect_response(voice_check) as initial:
        page.locator("#openCompanion").click()
    assert initial.value.json()["locked"] is False
    page.wait_for_function("voiceState === 'listening'")
    with page.expect_response(voice_check):
        (tmp_path / "test-lock").touch()
        page.evaluate("lockNow()")
    if allow:
        hold = tmp_path / "hold-voice-reply"
        hold.touch()
        page.route(
            "**/dictation", lambda route: route.fulfill(json={"text": "What is two plus two?"})
        )
        with page.expect_request("**/send") as sent:
            page.evaluate("blocks(4,.05); blocks(7,0)")
        message = sent.value.post_data_json or {}
        assert message["locked_voice"] and message["voice_call"] and "voice_focus" not in message
        expect(page.locator("#stop")).to_be_visible()
        # Speech during generation cannot redirect this turn or suppress its reply.
        page.evaluate("blocks(3,.05)")
        hold.unlink()
        expect(page.locator("section[data-kind=assistant]")).to_have_count(1)
        page.wait_for_function("spoken.length > 0", timeout=5000)
        (tmp_path / "test-lock").unlink()
    page.wait_for_function("voiceState === 'off' && stopped", timeout=5000)


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_one_click_and_late_correction(chat_page: Page, tmp_path, monkeypatch):
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    prepare_voice(page)
    page.evaluate("""() => {
      window.calls = [];
      reflexioCompanion.request = async (...args) => {
        calls.push(args);
        return args[0] === 'present' && args[1] === 'companion' ? "floating" : true;
      };
    }""")
    page.route(
        "**/window-share",
        lambda route: route.fulfill(json={"key": "opaque", "apps": ["Example-Pad", "Unrelated"]}),
    )
    words = iter(["example bad", "Draft this.", "Change the day.", "Stop."])
    page.route("**/dictation", lambda route: route.fulfill(json={"text": next(words)}))
    page.locator("#openCompanion").click()
    expect(page.locator("#companionBar")).to_be_visible()
    expect(page.locator("#liveChoose")).to_be_hidden()
    page.wait_for_function("voiceState === 'listening'")
    page.evaluate("blocks(12,.3)")
    expect(page.locator("#liveCaption")).to_have_text("example bad")
    with page.expect_request("**/send") as sent, page.expect_request("**/dictation") as final:
        page.evaluate("blocks(7,0)")
    assert final.value.headers["x-reflexio-terms"] == "Example-Pad"
    message = sent.value.post_data_json or {}
    assert message["voice_focus"] == "opaque" and message["companion"]
    assert "Example-Pad" not in str(message) and "Unrelated" not in str(message)
    expect(page.locator("section[data-kind=assistant]")).to_contain_text("Draft this.")
    # An assistant message can render before its turn finishes. Don't inject
    # speech into the previous run while the next journal update is pending.
    stop = page.locator("#stop")
    expect(stop).to_be_hidden()
    session = Session(page.evaluate("localStorage.session"))
    session.add("later", "started", {"companion": True})
    session.add("later", "user", "Please edit")
    expect(stop).to_have_attribute("data-run", "later")
    expect(stop).to_be_visible()
    page.evaluate("blocks(3,.3)")
    session.add("later", "finished", "complete")
    expect(page.locator("#stop")).to_be_hidden()
    with page.expect_request("**/send") as sent:
        page.evaluate("blocks(7,0)")
    message = sent.value.post_data_json or {}
    assert message["text"] == "Change the day." and "voice_focus" not in message
    expect(page.locator("section[data-kind=assistant]").last).to_contain_text("Change the day.")
    expect(stop).to_be_hidden()
    session.add("running", "started", {"companion": True})
    session.add("running", "user", "Wait for stop")
    expect(stop).to_have_attribute("data-run", "running")
    expect(stop).to_be_visible()
    with page.expect_request("**/stop") as stopped:
        page.evaluate("blocks(3,.3);blocks(7,0)")
    assert (stopped.value.post_data_json or {})["run"] == "running"
    page.evaluate("void voiceShortcut()")
    page.wait_for_function(
        "voiceState === 'off' && stopped && calls.some(([op]) => op === 'restore')"
    )
    expect(page.locator("#companionBar")).to_be_hidden()


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_live_companion_voice(chat_page: Page, tmp_path, monkeypatch):
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    prepare_voice(page)
    open_floating_chat(page)
    voice = page.locator("#liveVoice")
    caption = page.locator("#liveCaption")
    voice.click(timeout=3000)
    page.get_by_text("Start voice chat", exact=True).click()
    expect(caption).to_have_text("Listening…")
    page.wait_for_function("window.voiceState === 'listening'")
    page.evaluate("document.querySelector('#hostApproval').hidden=false")
    page.wait_for_function("window.voiceState === 'paused'")
    page.evaluate("document.querySelector('#hostApproval').hidden=true")
    page.wait_for_function("window.voiceState === 'listening'")
    words = iter(["Tentative", "Final message", "Change course", "Too late"])
    page.route("**/dictation", lambda route: route.fulfill(json={"text": next(words)}))
    page.evaluate("blocks(1,.3);blocks(8,0);blocks(12,.3)")
    expect(caption).to_have_text("Tentative")
    expect(page.locator("article")).to_be_empty()
    with page.expect_request("**/send") as spoken:
        page.evaluate("blocks(7,0)")
    assert (spoken.value.post_data_json or {})["spoken_reply"] is True
    expect(page.locator("section[data-kind=assistant]")).to_contain_text("Final message")
    page.wait_for_function("spoken.join('').includes('Final message')", timeout=4000)

    session = Session(page.evaluate("localStorage.session"))
    # An approved task preview can arrive during voice chat.
    page.route(
        "**/preview/demo", lambda route: route.fulfill(body=b"frame", content_type="image/png")
    )

    operation = "screenshot"

    def with_preview(route):
        response = route.fetch()
        route.fulfill(
            response=response,
            json=[
                *response.json(),
                {
                    "kind": "live_frame",
                    "data": {"key": "demo", "app": "Notes", "operation": operation},
                },
            ],
        )

    page.route("**/" + session.id, with_preview)
    # A control screenshot should not interrupt voice chat.
    for _ in range(2):
        with page.expect_response("**/" + session.id):
            pass
    expect(page.locator("#previewDock")).to_be_hidden()
    assert page.evaluate("window.voiceState") != "off"
    operation = "inspect"
    page.wait_for_function("!mic.enabled && voiceState === 'speaking'", timeout=4000)
    expect(page.locator("#previewDock")).to_be_visible()
    page.unroute("**/" + session.id, with_preview)
    page.wait_for_function("mic.enabled && voiceState === 'speaking'", timeout=4000)
    expect(page.locator("#previewDock")).to_be_hidden()
    session.add("next", "started", {})
    session.add("next", "user", "Original")
    session.write_draft("Old answer.")
    expect(page.locator("#stop")).to_be_visible()
    page.evaluate("blocks(1,.3);blocks(7,0)")
    assert not page.evaluate("window.cancelled")
    page.evaluate("blocks(3,.3)")
    assert page.evaluate("window.cancelled")
    page.route("**/steer", lambda route: route.fulfill(json={}))
    with page.expect_request("**/steer") as sent:
        page.evaluate("blocks(7,0)")
    assert (sent.value.post_data_json or {}).get("text") == "Change course"
    session.add("next", "direction", "Change course")
    expect(page.locator("article")).to_contain_text("Change course")
    assert not page.evaluate("spoken.join('').includes('Old answer')")
    session.clear_draft()
    session.add("next", "assistant", "**New** `answer`.")
    session.add("next", "finished", "complete")
    page.wait_for_function("spoken.join('').includes('New answer.')", timeout=4000)
    page.evaluate("utterance.onend()")
    session.add("failed", "started", {})
    session.add("failed", "user", "Try a task")
    session.add("failed", "finished", "LimitsExceeded")
    expect(page.get_by_text("Task stopped", exact=True)).to_be_visible()
    page.wait_for_function("voiceState === 'listening' && mic.enabled")
    session.add("later", "started", {})
    session.add("later", "user", "Another request")
    expect(page.locator("#stop")).to_be_visible()
    page.evaluate("blocks(3,.3)")
    session.add("later", "finished", "complete")
    expect(page.locator("#stop")).to_be_hidden()
    page.evaluate("blocks(7,0)")
    expect(page.get_by_text("Too late", exact=True)).to_be_visible()
    page.locator("dialog[open] button").last.click()
    page.wait_for_function("voiceState === 'listening' && mic.enabled")
    expect(caption).to_have_text("Listening…")
    page.evaluate("blocks(3,.3);hidePanel()")
    expect(caption).to_be_hidden()
    assert page.evaluate("window.stopped")
    page.evaluate("blocks(7,0)")
    voice.click()
    page.get_by_text("Start voice chat", exact=True).click()
    expect(caption).to_have_text("Listening…")
    draft = page.locator("#chat textarea")
    draft.fill("Typed while recording")
    page.evaluate("blocks(4,.3);blocks(7,0)")
    expect(page.locator("#voiceStage")).to_be_hidden()
    expect(page.locator("dialog[open]:visible")).to_have_count(0)
    expect(draft).to_have_value("Typed while recording")
    draft.fill("")
    voice.click()
    page.get_by_text("Start voice chat", exact=True).click()
    expect(caption).to_have_text("Listening…")
    page.route("**/dictation", lambda route: route.fulfill(json={"text": ""}))
    page.evaluate("blocks(235,.3)")
    expect(page.get_by_text("Please pause between requests.", exact=False)).to_be_visible()
    page.evaluate("blocks(7,0)")
    expect(page.locator("section[data-kind=user]")).to_have_count(5)
    expect(caption).to_have_text("Listening…")
    page.route(
        "**/dictation", lambda route: route.fulfill(status=503, json={"error": "No speech model"})
    )
    page.evaluate("blocks(4,.3);blocks(7,0)")
    expect(page.get_by_text("No speech model")).to_be_visible()
    expect(caption).to_be_hidden()
    page.wait_for_function("voiceState === 'listening' && mic.enabled")
    voice.click()
    voice.click()
    page.get_by_text("Cancel", exact=True).filter(visible=True).click()
    expect(caption).to_be_hidden()
    # Only final microphone submissions carry the ephemeral Gmail mode.
    words = iter(
        ["Open Chrome and go to Gmail.", "Compose a new email.", "Exit Gmail mode.", "End voice."]
    )
    page.route("**/dictation", lambda route: route.fulfill(json={"text": next(words)}))

    def accept(route):
        text = route.request.post_data_json["text"]
        session.add(text, "started", {"voice_task": True})
        session.add(text, "user", text)
        session.add(text, "assistant", "Done " + text)
        session.add(text, "finished", "complete")
        route.fulfill(json=session.id)

    page.route("**/send", accept)
    voice.click()
    page.get_by_text("Start voice chat", exact=True).click()
    expect(caption).to_have_text("Listening…")
    page.evaluate("""() => {
      const voices = speechSynthesis.getVoices;
      speechSynthesis.getVoices = () => [];
      speechSynthesis.addEventListener = (_, fn) => {
        window.voicesReady = () => {speechSynthesis.getVoices = voices; fn()};
      };
    }""")
    with page.expect_request("**/send") as opened:
        page.evaluate("blocks(4,.3);blocks(7,0)")
    key = (opened.value.post_data_json or {})["voice_task"]
    assert key.startswith("gmail:")
    expect(page.locator("article")).to_contain_text("Done Open Chrome")
    expect(caption).to_have_text("Gmail · Listening…")
    expect(page.locator("#liveChoose")).to_be_hidden()
    page.wait_for_function("!!window.voicesReady", timeout=4000)
    page.evaluate("voicesReady()")
    assert "Done Open Chrome" in page.evaluate("spoken.at(-1)")
    page.evaluate("utterance.onend()")
    session.add("pending", "started", {"voice_task": True})
    expect(page.locator("#stop")).to_be_visible()
    page.evaluate("blocks(3,.3)")
    expect(caption).to_have_text("Gmail · Waiting for reply…")
    page.wait_for_function("window.voiceState === 'working'")
    expect(page.locator("#endVoice")).to_have_text("")
    expect(page.locator("#voiceBars i").first).to_have_css("height", "4px")
    expect(page.locator("#voiceBars i").first).to_have_css("animation-name", "none")
    session.add("pending", "finished", "complete")
    expect(page.locator("#stop")).to_be_hidden()
    page.evaluate("blocks(3,.3);blocks(8,0)")
    expect(caption).to_have_text("Gmail · Listening…")
    with page.expect_request("**/send", timeout=5000) as followup:
        page.evaluate("blocks(4,.3);blocks(7,0)")
    assert (followup.value.post_data_json or {})["voice_task"] == key
    expect(page.locator("article")).to_contain_text("Done Compose")
    expect(
        page.locator("section").filter(has_text="Done Compose").locator("[data-retry]")
    ).to_be_hidden()
    expect(caption).to_have_text("Gmail · Listening…")
    page.evaluate("blocks(4,.3);blocks(7,0)")
    expect(caption).to_have_text("Listening…")
    page.evaluate("blocks(4,.3);blocks(7,0)")
    page.wait_for_function("voiceState === 'off'")
    expect(caption).to_be_hidden()
    page.unroute("**/send")
    page.evaluate("""() => {navigator.mediaDevices.getUserMedia = () =>
        new Promise(resolve => window.ready = () =>
          resolve({getTracks:()=>[{stop:()=>window.released=true}]}))}""")
    voice.click()
    page.get_by_text("Start voice chat", exact=True).click()
    expect(page.locator("#voiceSpeaker")).to_have_text("Starting microphone…")
    page.evaluate("document.querySelector('#chat').hidden=true")
    expect(caption).to_be_hidden()
    page.evaluate("ready();document.querySelector('#chat').hidden=false")
    assert page.evaluate("window.released")
    expect(page.locator("#companionBar")).to_be_hidden()
    open_floating_chat(page)
    page.evaluate("() => {navigator.mediaDevices.getUserMedia = async () => {throw Error()}}")
    voice.click()
    page.get_by_text("Start voice chat", exact=True).click()
    expect(page.get_by_text("Allow microphone access to record.")).to_be_visible()
    expect(caption).to_be_hidden()


def test_older_skill_response_cannot_erase_new_commands(chat_page: Page):
    page = chat_page
    held = []

    def respond(route):
        if not held:
            held.append(route)
        else:
            route.fulfill(json=[{"name": "weekly-review", "description": "Plan the week"}])

    page.route("**/skills", respond)
    with page.expect_request("**/skills"):
        page.evaluate("window.oldSkills = loadSkillCommands(); void 0")
    assert page.evaluate("loadSkillCommands()")
    held[0].fulfill(json=[])
    assert not page.evaluate("window.oldSkills")
    page.keyboard.press("Control+k")
    page.get_by_role("combobox", name="Search").fill("weekly")
    expect(page.get_by_role("option", name="/weekly-review", exact=False)).to_be_visible()


def test_context_diagnostics_switch(chat_page: Page):
    page = chat_page
    page.locator("#sidebarSettings").click()
    general = page.locator("#generalNav")
    general.click()
    page.locator("#diagnosticsRow summary").click()
    toggle = page.get_by_role("switch", name="Context diagnostics")
    expect(toggle).to_be_enabled()
    expect(toggle).not_to_be_checked()
    toggle.click()
    expect(toggle).to_be_enabled()
    expect(toggle).to_be_focused()
    page.reload()
    expect(page.locator("#sidebarSettings")).to_be_visible()
    page.keyboard.press("Control+k")
    query = page.get_by_role("combobox", name="Search")
    query.fill("context_diagnostics")
    query.press("Enter")
    expect(toggle).to_be_focused()
    expect(toggle).to_be_checked()
    page.route("**/context-diagnostics", lambda route: route.abort())
    toggle.click()
    expect(page.locator("#diagnosticsStatus")).to_have_text("Couldn’t save. Try again.")
    expect(toggle).to_be_checked()
    general.click()
    expect(page.locator("#diagnosticsStatus")).to_contain_text("Reopen General")
    expect(toggle).to_be_disabled()
    page.unroute("**/context-diagnostics")
    general.click()
    expect(toggle).to_be_enabled()
    toggle.click()
    expect(toggle).to_be_enabled()
    expect(toggle).not_to_be_checked()


def test_start_at_login_tracks_the_mac(chat_page):
    page = chat_page
    page.locator("#sidebarSettings").click()
    page.locator("#generalNav").click()
    expect(page.locator("#loginRow")).to_be_hidden()
    page.add_init_script("""
      window.loginState = false;
      window.reflexioLogin = {
        startAtLogin: async value => {
          if (window.failLogin) throw Error();
          if (window.approval) return "requires-approval";
          return window.loginState = value ?? window.loginState;
        },
        onChange: callback => { window.loginChanged = callback; }
      };
    """)
    page.goto(page.url.split("?", 1)[0] + "?client=desktop")
    page.set_viewport_size({"width": 810, "height": 480})
    page.evaluate("window.approval = true")
    page.locator("#openSearch").click()
    page.locator("#searchQuery").fill("startup")
    page.locator("#searchResults").get_by_text("Start at login", exact=True).click()
    expect(page.locator("#loginStatus")).to_be_focused()
    expect(page.locator("#loginStatus")).to_be_in_viewport()
    page.evaluate("window.approval = false")
    page.get_by_role("button", name="Back to chat").click()
    page.locator("#openSearch").click()
    page.locator("#searchQuery").fill("startup")
    page.locator("#searchResults").get_by_text("Start at login", exact=True).click()
    switch = page.get_by_role("switch", name="Start at login")
    status = page.locator("#loginStatus")
    expect(switch).to_be_focused()
    expect(switch).not_to_be_checked()
    switch.check()
    expect(switch).to_be_enabled()
    assert page.evaluate("window.loginState")
    page.evaluate("window.loginState = false; window.loginChanged()")
    expect(switch).not_to_be_checked()
    page.evaluate("window.approval = true")
    switch.click()
    page.locator("#interfaceLanguage").select_option("es")
    expect(status).to_contain_text("Ajustes del Sistema")
    page.locator("#interfaceLanguage").select_option("en")
    expect(status).to_contain_text("System Settings")
    expect(switch).to_be_disabled()
    expect(switch).not_to_be_checked()
    page.evaluate(
        "window.approval = false; window.loginState = true; dispatchEvent(new Event('focus'))"
    )
    expect(switch).to_be_checked()
    expect(status).to_be_empty()
    page.evaluate("window.failLogin = true")
    switch.click()
    expect(status).to_contain_text("Couldn’t save")
    expect(switch).to_be_checked()
    page.evaluate("window.loginChanged()")
    expect(switch).to_be_disabled()
    expect(status).to_contain_text("Couldn’t load")
    page.evaluate("window.failLogin = false; window.loginChanged()")
    switch.uncheck()
    expect(switch).to_be_enabled()
    assert not page.evaluate("window.loginState")


def test_launcher_dictation_is_reviewable_and_private(chat_page: Page):
    page = chat_page
    capture_audio_chunks(page)
    page.route("**/dictation", lambda r: r.fulfill(json={"text": "find my train"}))
    page.keyboard.press("Control+Alt+k")
    mic = page.locator("#searchMic")
    mic.click()
    expect(page.locator("#searchVoice")).to_contain_text("Recording from")
    page.wait_for_function("() => window.gotAudioChunk")
    mic.click()
    expect(page.locator("#searchQuery")).to_have_value("find my train")
    expect(page.locator("#searchMode")).to_be_hidden()
    expect(page.locator("#chat article [data-kind=user]")).to_have_count(0)
    page.locator("#closeSearch").click()
    expect(page.locator("#chat textarea")).to_have_value("")


def test_playable_phrases_and_saved_preview(chat_page, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    session.add(
        str(uuid4()),
        "assistant",
        "```speech en-US\ncarousel\n```\n\nStress the first syllable.\n\n"
        "```html\n<!doctype html><html><button>🔊 Play “bonjour”</button>"
        '<p role="status"></p><script>const s=new SpeechSynthesisUtterance("bonjour");'
        "s.lang='fr-FR';speechSynthesis.speak(s)</script></html>\n```",
    )
    page = chat_page
    page.evaluate(
        "(id) => {localStorage.session = id; localStorage.speechEngine='local'}", session.id
    )
    page.reload()
    buttons = page.locator(".spoken-phrase button")
    expect(buttons).to_have_count(2)
    assert page.evaluate("""() => {
      const card = document.querySelector(".code-card").cloneNode(true);
      const pre = card.querySelector("pre");
      pre.textContent = pre.textContent.replace("<button>", "<input type=range><button>");
      return legacyPhrase(card) === null;
    }""")
    page.route("**/speech", lambda route: route.fulfill(status=409, json={"error": "Busy"}))
    with page.expect_request("**/speech") as request:
        buttons.first.click()
    assert request.value.post_data_json == {"text": "carousel", "engine": "local", "lang": "en-US"}
    expect(page.locator(".spoken-phrase small").first).to_have_text("Busy")
    expect(page.locator(".code-card > pre")).to_contain_text("SpeechSynthesisUtterance")
    page.evaluate("""() => {
      speechSynthesis.speak = u => window.sample = u;
      speechSynthesis.getVoices = () => [{localService:false, lang:"fr-FR"}];
    }""")
    buttons.last.click()
    expect(page.locator(".spoken-phrase small").last).to_have_text("Read aloud unavailable")
    page.evaluate("""() => {
      window.SpeechSynthesisUtterance = class {constructor(text) {this.text = text}};
      speechSynthesis.getVoices = () => [];
    }""")
    buttons.last.click()
    buttons.last.click()
    page.evaluate("""() => {
      speechSynthesis.getVoices = () => [{localService:true, lang:"de-DE"}];
      speechSynthesis.dispatchEvent(new Event("voiceschanged"));
      speechSynthesis.getVoices = () => [{localService:true, lang:"fr-Latn-FR"}];
      speechSynthesis.dispatchEvent(new Event("voiceschanged"));
    }""")
    assert page.evaluate("!window.sample")
    expect(buttons.last).to_have_attribute("data-state", "resume")
    buttons.last.click()
    assert page.evaluate("[sample.text, sample.lang]") == ["bonjour", "fr-FR"]
    page.evaluate("sample.onend()")
    expect(buttons.last).to_have_attribute("data-state", "read")
    buttons.last.click()
    page.locator(".code-card [data-code=back]").click()
    page.locator(".code-card [data-code=preview]").click()
    expect(page.frame_locator(".code-card iframe").locator("button")).to_be_visible()


def test_local_result_disclosure(chat_page, tmp_path, monkeypatch):
    from reflexio_agent.core.sessions import Session

    page = chat_page
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    message = page.get_by_role("textbox", name="Message")
    message.fill("Show my report")
    message.press("Enter")
    expect(page.locator("section[data-kind=assistant]")).to_contain_text("Offline demo")
    session = Session(page.evaluate("localStorage.session"))
    file = session.artifact(b'{"text":"<img> report"}', ".local")
    session.add("test", "local_result", file.stem)
    page.reload()
    summary = page.locator(".local-result summary")
    report = page.locator(".local-result pre")
    expect(report).to_be_empty()
    summary.click()
    expect(report).to_have_text("<img> report")
    session.add("test", "assistant", "Report ready")
    expect(page.locator("section[data-kind=assistant]").last).to_contain_text("Report ready")
    expect(report).to_have_text("<img> report")
    summary.click()
    expect(report).to_be_empty()
    file.unlink()
    summary.click()
    expect(report).to_have_text("Unavailable")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_stream_waits_for_partial_domains_but_flushes_on_pause(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Read it."}))
    page.evaluate("""() => {
      document.addEventListener("submit",e=>{
        e.preventDefault();
        e.stopImmediatePropagation();
        window.stream = (data,kind="draft")=>companion.reply([
          {kind:"started",run:"voice"}, {kind:"user",run:"voice",data:"Read it."},
          {kind,run:"voice",data}]);
      },{capture:true,once:true});
      void voiceShortcut();
    }""")
    page.wait_for_function("voiceState === 'listening'")
    page.evaluate("blocks(4,.05); blocks(7,0)")
    page.wait_for_function("!!window.stream")
    page.evaluate("""() => {
      stream("See example.");
      stream("See example.com for 1.");
      stream("See example.com for 1.5 seconds.");
      stream("See example.com for 1.5 seconds.");
    }""")
    page.wait_for_function("spoken.length === 1")
    assert page.evaluate("spoken") == ["See example.com for 1.5 seconds."]
    page.evaluate("""() => {
      utterance.onend();
      stream("See example.com for 1.5 seconds. Done.");
      stream("See example.com for 1.5 seconds. Done.", "assistant");
    }""")
    page.wait_for_function("spoken.length === 2")
    assert page.evaluate("spoken.at(-1)") == "Done."


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_detached_companion_preserves_open_page_and_unsent_draft(chat_page: Page):
    page = chat_page
    prepare_voice(page)
    page.evaluate("""() => {
      window.statuses = [];
      reflexioCompanion.request = async (action, value) => {
        if (action === "status") statuses.push(value);
        return action === "present" && value === "companion" ? "detached" : true;
      };
      reflexioCompanion.onPanelAction = () => {};
    }""")
    draft = page.locator("#chat form textarea")
    draft.fill("Unsent notes to myself")
    page.locator("#openTasks").click()
    page.evaluate("connection.minimize(true); connection.lost()")
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Discuss these tasks."}))
    page.locator("#openCompanion").click()
    page.wait_for_function('statuses.at(-1)?.state==="listening"')
    assert page.evaluate("statuses.at(-1).target") == "Tasks"
    page.evaluate("connection.lost()")
    page.wait_for_function("!connection.offline")
    page.evaluate("connection.minimize(false)")
    with page.expect_request("**/send") as sent:
        page.evaluate("blocks(3,.3);blocks(7,0)")
    msg = sent.value.post_data_json or {}
    assert msg["text"] == "Discuss these tasks." and msg["working_context"]["page"] == "tasks"
    assert "Unsent" not in str(msg)
    expect(page.locator("section[data-kind=assistant]")).to_contain_text("Discuss these tasks.")
    expect(page.locator("#tasks")).to_be_visible()
    expect(draft).to_have_value("Unsent notes to myself")
    for control, target in [
        ("#openNotes", "Files"),
        ("#sidebarDashboard", "Dashboard"),
        ("#sidebarSettings", "Settings"),
    ]:
        page.locator(control).click()
        page.wait_for_function("target => statuses.at(-1)?.target===target", arg=target)
        expect(page.locator("#chat")).to_be_hidden()
    page.locator("#alertsNav").click()
    expect(page.locator("#alert-sound")).to_be_checked()
    with page.expect_request("**/send") as sent:
        page.evaluate("blocks(3,.3);blocks(7,0)")
    ref = (sent.value.post_data_json or {})["working_context"]
    assert ref["view"] == "alertsPage" and "alert-sound=true" in ref["summary"]
    expect(page.locator("section[data-kind=assistant]")).to_have_count(2)
    page.locator("#sidebarDashboard").click()
    nav = page.get_by_role("navigation", name="Dashboard pages")
    nav.get_by_role("button", name="Tools", exact=True).click()
    expect(page.locator("#dashboardStats")).to_contain_text("Updated this week")
    with page.expect_request("**/send") as sent:
        page.evaluate("blocks(3,.3);blocks(7,0)")
    ref = (sent.value.post_data_json or {})["working_context"]
    assert ref["view"] == "tools" and "Updated this week" in ref["summary"]
    page.locator("#openCompanion").click()
    page.wait_for_function("window.stopped")
    expect(draft).to_have_value("Unsent notes to myself")


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_follows_selected_record_not_draft_text(chat_page: Page, tmp_path, monkeypatch):
    from reflexio_agent.tools import tasks, vault

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    item = tasks.execute(
        {
            "op": "create",
            "title": "Book Kyoto hotel",
            "subtasks": [{"title": "Ask about breakfast"}],
        }
    )
    root = vault.configure("create")
    assert root
    note = vault.execute(
        root, {"op": "create", "path": "Garden.md", "content": "Private draft content"}
    )
    page = chat_page
    prepare_voice(page)
    page.evaluate("""() => {
      reflexioCompanion.onPanelAction=()=>{};
      reflexioCompanion.request=async(action, arg) =>
        action==="present" && arg==="companion" ? "detached":true;
    }""")
    q = page.locator
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Discuss this."}))

    def ask():
        page.wait_for_function(
            'window.proc && document.querySelector("#voiceStage").dataset.state==="listening"'
        )
        with page.expect_request("**/send") as sent:
            page.evaluate("blocks(3,.3);blocks(7,0)")
        return (sent.value.post_data_json or {})["working_context"]

    q("#openTasks").click()
    q(".task-body").filter(has_text="Kyoto").click()
    expect(q("#taskName")).to_have_value("Book Kyoto hotel")
    q("#openCompanion").click()
    ref = ask()
    assert ref["id"] == item["created"] and ref["revision"] == item["revision"]
    assert not ref["dirty"]
    expect(q("section[data-kind=assistant]")).to_have_count(1)
    q("#openCompanion").click()
    q("#taskChips").get_by_text("Details").click()
    q("#taskSteps").get_by_label("Remove subtask").click()
    q("#openCompanion").click()
    assert ask()["dirty"] is True
    expect(q("section[data-kind=assistant]")).to_have_count(2)
    expect(q("#taskSteps input")).to_have_count(0)
    q("#openCompanion").click()
    q("#taskCancel").click()
    q("#openNotes").click()
    q('#noteList [data-path="Garden.md"]').first.click()
    expect(q("#noteReader")).to_contain_text("Private draft content")
    q("#openCompanion").click()
    hold = tmp_path / "hold-voice-reply"
    hold.touch()
    ref = ask()
    assert ref["path"] == "Garden.md" and ref["revision"] == note["revision"]
    assert "Private draft" not in str(ref)
    updated = vault.execute(
        root,
        dict(op="update", path="Garden.md", revision=note["revision"], content="Choose rosemary."),
    )
    hold.unlink()
    expect(q("section[data-kind=assistant]")).to_have_count(3)
    expect(q("#noteReader")).to_contain_text("Choose rosemary.")
    page.evaluate("utterance.onend()")
    hold.touch()
    assert ask()["revision"] == updated["revision"]
    vault.execute(root, dict(op="delete", path="Garden.md", revision=updated["revision"]))
    hold.unlink()
    expect(q("#noteEditor")).to_be_hidden()
    expect(q("#notesPage")).to_be_visible()
    q("#openCompanion").click()


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_companion_protects_task_details_draft(chat_page: Page, tmp_path, monkeypatch):
    from reflexio_agent.tools import tasks

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    tasks.sidebar("create", "Review trip", fields={"owner": "reflexio", "review": True})
    page = chat_page
    prepare_voice(page)
    page.evaluate("""() => {
      reflexioCompanion.onPanelAction=()=>{};
      reflexioCompanion.request=async(action, arg) =>
        action==="present" && arg==="companion" ? "detached":true;
    }""")
    q = page.locator
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Discuss this."}))
    q("#openTasks").click()
    q("#taskLayouts [data-layout=details]").click()
    q("#taskGroups summary").first.click()
    child = q("#taskGroups").get_by_label("New child task")
    child.fill("Read terms")
    q("#openCompanion").click()
    page.wait_for_function(
        'window.proc && document.querySelector("#voiceStage").dataset.state==="listening"'
    )
    with page.expect_request("**/send") as sent:
        page.evaluate("blocks(3,.3);blocks(7,0)")
    message = sent.value.post_data_json or {}
    assert message["working_context"]["dirty"] is True
    assert "Read terms" not in str(message)
    expect(q("section[data-kind=assistant]")).to_have_count(1)
    expect(child).to_have_value("Read terms")
    q("#openCompanion").click()


@pytest.mark.parametrize("launch_link", ["privacy"], indirect=True)
def test_detached_companion_review_and_failed_correction(chat_page: Page, tmp_path, monkeypatch):
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    prepare_voice(page)
    q = page.locator
    page.evaluate("""() => {
      window.statuses = [];
      reflexioCompanion.onPanelAction = () => {};
      reflexioCompanion.request = async (action, arg) => {
        if (action === "status") statuses.push(arg);
        return action === "present" && arg === "companion" ? "detached" : true;
      };
    }""")
    draft = q("#chat form textarea")
    draft.fill("Keep my draft")
    q("#openTasks").click()
    q("#openCompanion").click()
    page.wait_for_function('window.proc && statuses.at(-1)?.state==="listening"')
    q("#openCompanion").focus()
    review = q("dialog.companion-review")
    approval = q("#hostApproval")
    approval.evaluate("""el => {
      el.replaceChildren(document.createElement('button'));
      el.hidden = false;
    }""")
    expect(review).to_be_visible()
    expect(approval).to_be_focused()
    page.keyboard.press("Tab")
    q("#openTasks").evaluate("el => el.focus()")
    assert review.evaluate("el => el.contains(document.activeElement)")
    approval.evaluate("el => el.hidden = true")
    expect(review).to_be_hidden()
    expect(q("#openCompanion")).to_be_focused()
    page.wait_for_function('statuses.at(-1)?.state==="listening" && mic.enabled')
    page.route("**/dictation", lambda r: r.fulfill(status=503, json={"error": "Try again"}))
    page.evaluate("blocks(3,.3);blocks(7,0)")
    page.wait_for_function("statuses.some(s => s.notice)", timeout=4000)
    page.route("**/dictation", lambda r: r.fulfill(json={"text": "Review this list."}))
    page.route("**/send", lambda r: r.fulfill(status=409, json={"error": "Focus lost"}), times=1)
    page.evaluate("blocks(3,.3);blocks(7,0)")
    expect(q("dialog[open]")).to_contain_text("Review this list.")
    expect(draft).to_have_value("Keep my draft")
    q("dialog[open] button").last.click()
    page.wait_for_function('statuses.at(-1)?.state==="listening" && mic.enabled')
    page.route("**/dictation", lambda r: r.fulfill(json={"text": "Discuss this."}))
    page.evaluate("blocks(3,.3);blocks(7,0)")
    expect(q("section[data-kind=assistant]")).to_have_count(1)
    page.evaluate("utterance.onend()")
    session = Session(page.evaluate("localStorage.session"))
    session.add("later", "started", {"companion": True})
    session.add("later", "user", "Please edit")
    expect(q("#stop")).to_have_attribute("data-run", "later")
    page.route("**/dictation", lambda r: r.fulfill(json={"text": "Change course."}))
    page.route("**/steer", lambda r: r.fulfill(status=503, json={"error": "Offline"}))
    with page.expect_request("**/steer", timeout=5000):
        page.evaluate("blocks(3,.3);blocks(7,0)")
    expect(q("dialog[open]")).to_contain_text("Change course.")
    expect(draft).to_have_value("Keep my draft")


def test_iphone_controls_follow_language(chat_page: Page):
    from pathlib import Path

    source = (Path(__file__).parents[1] / "ios/Reflexio/Connection.swift").read_text()
    layout = source.split('static let phoneLayout = """', 1)[1].split('"""', 1)[0]
    layout = layout.replace(r"\(phoneStyles)", "").replace(r"\(buildDescription)", "0.1.37")
    page = chat_page
    page.add_init_script(
        """document.addEventListener("DOMContentLoaded", () => {
          window.webkit = {messageHandlers: {phoneActions: {postMessage() {}}}};
        """
        + layout
        + "});"
    )
    page.evaluate("localStorage.setItem('interfaceLanguage', 'zh-Hans')")
    page.reload()
    permissions = page.locator("#phonePermissions")
    expect(permissions).to_have_text("权限")
    expect(page.locator("#phonePermissions + button")).to_have_text("闹钟与提醒")
    expect(page.locator("#phoneDisconnect")).to_have_text("断开与服务器的连接")
    expect(page.locator("#phoneDisconnect + details summary")).to_have_text(
        "关于 iPhone 版 Reflexio"
    )
    expect(page.locator("#phoneDisconnect + details")).to_contain_text("0.1.37")
    page.locator("#interfaceLanguage").select_option("en", force=True)
    expect(permissions).to_have_text("Permissions")
    expect(page.locator("#phoneDisconnect")).to_have_text("Disconnect from server")
