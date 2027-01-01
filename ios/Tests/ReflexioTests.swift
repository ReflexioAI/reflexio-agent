import LocalAuthentication
import UserNotifications
import XCTest
import WebKit
@testable import Reflexio

final class ReflexioTests: XCTestCase {
    private final class SignInPage: NSObject, WKNavigationDelegate {
        var finished: WKNavigation?
        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            finished = navigation
        }
    }

    private final class TestPasswords: MacPasswordStore {
        var entries: [String:String] = [:]
        func forget() -> Bool { entries.removeAll(); return true }
        func save(_ password: String, scope: String) -> Bool { entries[scope] = password; return true }
        func has(_ scope: String) -> Bool { entries[scope] != nil }
        @MainActor var decision: CheckedContinuation<Bool, Never>?
        @MainActor func read(_ scope: String, context: LAContext) async -> String? {
            let granted = await withCheckedContinuation { decision = $0 }
            decision = nil
            return granted ? entries[scope] : nil
        }
    }

    @MainActor func testIsolatedMacSignIn() async throws {
        let connection = Connection(.owner)
        let store = TestPasswords()
        connection.macLogin.password = store
        let browser = connection.browser
        // Saved sign-in requires a visible WebView.
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIViewController()
        window.rootViewController?.view.addSubview(browser)
        browser.frame = window.bounds
        window.isHidden = false
        defer { window.isHidden = true; browser.removeFromSuperview() }
        let pageLoad = SignInPage()
        browser.navigationDelegate = pageLoad
        let navigation = try XCTUnwrap(browser.loadHTMLString("<p>Chat</p>", baseURL: Server.owner.url))
        let deadline = ContinuousClock.now + .seconds(60)
        while pageLoad.finished !== navigation {
            guard ContinuousClock.now < deadline else { return XCTFail("Chat page did not load") }
            try await Task.sleep(for: .milliseconds(50))
        }
        connection.ready = true
        let offer = Data("RFB 003.889\n\u{1}\u{1e}\u{0}".utf8).base64EncodedString()
        _ = try await browser.callAsyncJavaScript("""
            window.fetch = async (path, options) => {
                const args = JSON.parse(options.body);
                if (path !== "/private-desktop" || args.action !== "phone-login" || !args.lease.startsWith("demo")) throw Error();
                return {ok:true,json:async () => ({offer, account:"sample", scope:"disposable"})};
            };
            """, arguments:["offer":offer], in:nil, contentWorld:.defaultClient)
        let missing = try await browser.evaluateJavaScript("typeof webkit.messageHandlers.credential")
        XCTAssertEqual(missing as? String, "undefined")
        func openForm(_ lease: String = "demo") async throws -> WKWebView {
            _ = try await browser.evaluateJavaScript("""
                delete window.packet;
                void webkit.messageHandlers.macLogin.postMessage({action:"open",lease:"\(lease)"})
                    .then(value => window.packet = value)
                """)
            for _ in 0..<200 {
                if let panel = connection.macLogin.panel,
                   (try? await panel.evaluateJavaScript("document.querySelector('main')?.hidden === false")) as? Bool == true {
                    _ = try await panel.evaluateJavaScript("""
                        void (window.ScreenClient.prototype.sendCredentials = function(credentials) {
                            if (credentials.username === "sample" && credentials.password === "disposable")
                                this._sock._websocket.send(new TextEncoder().encode("sample"));
                        });
                        """)
                    return panel
                }
                try await Task.sleep(for: .milliseconds(50))
            }
            return try XCTUnwrap(connection.macLogin.panel)
        }
        func checkPacket() async throws {
            for _ in 0..<100 {
                if try await browser.evaluateJavaScript("Object.hasOwn(window, 'packet')") as? Bool == true { break }
                try await Task.sleep(for: .milliseconds(50))
            }
            let packet = try await browser.evaluateJavaScript("window.packet")
            XCTAssertEqual(packet as? String, "c2FtcGxl")
            XCTAssertNil(connection.macLogin.panel)
        }
        let panel = try await openForm()
        let name = try await panel.evaluateJavaScript("document.querySelector('#account').value")
        XCTAssertEqual(name as? String, "sample")
        let checked = try await panel.evaluateJavaScript("document.querySelector('input[type=checkbox]').checked")
        XCTAssertEqual(checked as? Bool, false)
        _ = try await panel.evaluateJavaScript("""
            document.querySelector('input[type=checkbox]').click();
            document.querySelector('#secret').value = 'disposable';
            document.querySelector('main button[type=button]').click();
            """)
        try await checkPacket()
        XCTAssertEqual(store.entries.count, 1)
        XCTAssertTrue(store.has("disposable:sample"))
        func respond(_ granted: Bool, panel: WKWebView) async throws {
            for _ in 0..<100 where store.decision == nil { try await Task.sleep(for: .milliseconds(50)) }
            let decision = try XCTUnwrap(store.decision)
            defer { decision.resume(returning: granted) }
            XCTAssertEqual(panel.alpha, 0)
            XCTAssertTrue(panel.accessibilityElementsHidden)
        }
        let saved = try await openForm("demo2")
        try await respond(true, panel: saved)
        try await checkPacket()
        let settings = try await openForm("demo3")
        try await respond(false, panel: settings)
        for _ in 0..<100 {
            if settings.alpha == 1 { break }
            try await Task.sleep(for: .milliseconds(50))
        }
        XCTAssertEqual(settings.alpha, 1)
        XCTAssertFalse(settings.accessibilityElementsHidden)
        let manual = try await settings.evaluateJavaScript("""
            document.querySelector('main').offsetWidth > 0 && document.querySelector('#secret').value === ''
            """)
        XCTAssertEqual(manual as? Bool, true)
        let submitted = try await browser.evaluateJavaScript("Object.hasOwn(window, 'packet')")
        XCTAssertEqual(submitted as? Bool, false)
        connection.macLogin.close()
        let resumed = try await openForm("demo3")
        XCTAssertEqual(resumed.alpha, 1)
        XCTAssertNil(store.decision)
        _ = try await resumed.evaluateJavaScript("document.querySelector('main button:last-child').click()")
        for _ in 0..<100 where !store.entries.isEmpty { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(store.entries.isEmpty)
        connection.macLogin.close()
    }

    @MainActor func testLaunchWordmarkIsTransparent() throws {
        let storyboard = UIStoryboard(name: "LaunchScreen", bundle: .main)
        let controller = try XCTUnwrap(storyboard.instantiateInitialViewController())
        let label = try XCTUnwrap(controller.view.subviews.compactMap { $0 as? UILabel }.first)
        XCTAssertEqual(label.text, "Reflexio")
        XCTAssertFalse(label.isOpaque)
        XCTAssertEqual(label.backgroundColor?.cgColor.alpha ?? 0, 0)
    }

    func testHostDictationWaitsForSpeechThenAPause() {
        for noise: Float in [0, 0.001, 0.006] {
            var pause = DictationPause()
            XCTAssertFalse(pause.consumeSpeech(rms: 0, duration: 4))
            XCTAssertFalse(pause.consumeSpeech(rms: 0.1, duration: 0.05))
            XCTAssertFalse(pause.consumeSpeech(rms: noise, duration: 2))
            for _ in 0..<8 { XCTAssertFalse(pause.consumeSpeech(rms: 0.07, duration: 0.05)) }
            XCTAssertFalse(pause.consumeSpeech(rms: noise, duration: 1.2))
            XCTAssertFalse(pause.consumeSpeech(rms: 0.07, duration: 0.05))
            XCTAssertFalse(pause.consumeSpeech(rms: noise, duration: 1.4))
            XCTAssertTrue(pause.consumeSpeech(rms: noise, duration: 0.11))
        }
    }

    func testHostPauseThresholdStaysAboveRoomNoise() {
        for rate in [16000, 44100, 48000] {
            var pause = DictationPause()
            let step = 2048 / Double(rate)
            for _ in 0..<Int(1 / step) {
                XCTAssertFalse(pause.consumeSpeech(rms: 0.07, duration: step))
            }
            let blocks = Int(ceil(1.5 / step))
            for _ in 1..<blocks {
                XCTAssertFalse(pause.consumeSpeech(rms: 0.009, duration: step))
            }
            XCTAssertTrue(pause.consumeSpeech(rms: 0.009, duration: step))
        }
    }

    func testQuietSpeechAndSoftFollowUp() {
        var pause = DictationPause()
        let step = 2048.0 / 48000
        for _ in 0..<20 { XCTAssertFalse(pause.consumeSpeech(rms: 0.02, duration: step)) }
        for _ in 0..<30 { XCTAssertFalse(pause.consumeSpeech(rms: 0.006, duration: step)) }
        var steady = pause
        for _ in 0..<5 { XCTAssertFalse(steady.consumeSpeech(rms: 0.006, duration: step)) }
        XCTAssertTrue(steady.consumeSpeech(rms: 0.006, duration: step))
        for _ in 0..<5 { XCTAssertFalse(pause.consumeSpeech(rms: 0.001, duration: step)) }
        XCTAssertFalse(pause.consumeSpeech(rms: 0.006, duration: step))
        XCTAssertFalse(pause.consumeSpeech(rms: 0.001, duration: 1.4))
        XCTAssertTrue(pause.consumeSpeech(rms: 0.001, duration: 0.11))
    }

    func testHostDictationPCM() throws {
        XCTAssertThrowsError(try PhoneClip().pcm16())
        for rate in [16000, 44100, 48000] {
            let samples = (0..<rate).map { Float(sin(440 * Double($0) * 2 * .pi / Double(rate))) * 0.5 }
            let pcm = try PhoneClip(samples: samples, rate: Double(rate)).pcm16()
            XCTAssertEqual(pcm.count, 32000, accuracy: 4)
            XCTAssertTrue(pcm.contains { $0 != 0 })
        }
    }

    @MainActor func testNotificationResponsesCompleteOnMainEvenWithoutReview() async {
        let push = PhonePush()
        // Keep both explicit UIKit completion handlers. An async delegate
        // implementation moves the final callback outside our main actor.
        _ = push.userNotificationCenter(_:didReceive:withCompletionHandler:)
        _ = push.userNotificationCenter(_:willPresent:withCompletionHandler:)
        let tap = UNNotificationDefaultActionIdentifier
        let category = PhonePush.assistanceCategory
        for (action, remote, kind, review) in [
            (tap, true, "", false),
            (tap, false, category, false),
            (UNNotificationDismissActionIdentifier, true, category, false),
            (tap, true, category, true)
        ] {
            let done = expectation(description: "Notification response completed")
            done.assertForOverFulfill = true
            await Task.detached {
                push.handleResponse(action: action, remote: remote, category: kind) {
                    XCTAssertTrue(Thread.isMainThread)
                    done.fulfill()
                }
            }.value
            await fulfillment(of: [done], timeout: 3)
            XCTAssertEqual(push.reviewRequested, review)
        }
    }

    @MainActor func testAssistanceTapOpensReviewOnceAndPreservesEdits() async throws {
        let browser = WKWebView()
        _ = try await browser.evaluateJavaScript("""
            document.body.innerHTML = '<button id="chatAssistance" hidden></button><dialog id="assistance"><input><div data-review hidden></div></dialog>';
            document.querySelector('#chatAssistance').onclick = () => {
                document.querySelector('input').value = '';
                document.querySelector('#assistance').showModal();
            };
            true;
            """)
        for index in 0..<2 {
            let opened = try await browser.callAsyncJavaScript(Connection.reviewAssistance,
                arguments: [:], in: nil, contentWorld: .defaultClient)
            XCTAssertEqual(opened as? Bool, true)
            let value = try await browser.evaluateJavaScript("document.querySelector('input').value += 'x'")
            XCTAssertEqual(value as? String, index == 0 ? "x" : "xx")
        }
        _ = try await browser.evaluateJavaScript("document.querySelector('[data-review]').hidden = false")
        _ = try await browser.callAsyncJavaScript(Connection.reviewAssistance,
            arguments: [:], in: nil, contentWorld: .defaultClient)
        let refreshed = try await browser.evaluateJavaScript("document.querySelector('input').value")
        XCTAssertEqual(refreshed as? String, "")
        let connection = Connection(.owner)
        XCTAssertFalse(connection.ownerChatReady)
        do {
            _ = try await connection.assistanceStatus()
            XCTFail("An unsigned session cannot enroll for alerts")
        } catch {
            XCTAssertEqual((error as? URLError)?.code, .notConnectedToInternet)
        }
    }

    @MainActor func testAssistanceRenewalStaysWithOriginalConnection() async throws {
        let connection = Connection(.owner)
        let browser = connection.browser
        browser.navigationDelegate = nil
        let url = Server.owner.url.appendingPathComponent("")
        browser.loadHTMLString("""
            <button id="assistancePhone"></button>
            <script>
            sessionStorage.reflexioConnection = "first";
            window.api = async (_, options) => {
                if (options.body !== '{}') throw Error('Unexpected enrollment');
                sessionStorage.access = 'fresh';
                return {ok:true};
            };
            </script>
            """, baseURL: url)
        let deadline = ContinuousClock.now + .seconds(60)
        while browser.isLoading || browser.url != url {
            guard ContinuousClock.now < deadline else { return XCTFail("Test page did not load") }
            try await Task.sleep(for: .milliseconds(50))
        }
        connection.ready = true
        _ = try await browser.callAsyncJavaScript("""
            window.fetch = async (_, options) => {
                if (sessionStorage.access !== 'fresh') return {status:401};
                const {token,refresh} = JSON.parse(options.body);
                if (token === 'test') window.current = 'initial';
                if (token === 'new' && refresh === 'initial') window.current = 'rotated';
                return {ok:true, json:async()=>({enabled:!!window.current,configured:true,registration:window.current})};
            };
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        let initial = try await connection.assistanceStatus()
        XCTAssertFalse(initial.enabled)
        await connection.refreshAssistanceToken { XCTFail("Disabled alerts asked for a token"); return "new" }
        let result = try await connection.assistanceStatus(initial, token: "test")
        XCTAssertTrue(result.enabled)
        await connection.refreshAssistanceToken { "new" }
        let refreshed = try await connection.assistanceStatus()
        XCTAssertEqual(refreshed.registration, "rotated")
        _ = try await browser.evaluateJavaScript("sessionStorage.reflexioConnection='replaced'")
        do {
            _ = try await connection.assistanceStatus(result, token: "")
            XCTFail("Changed connection accepted the old decision")
        } catch {
            XCTAssertEqual((error as? URLError)?.code, .badServerResponse)
        }
    }

    @MainActor func testChatCanPlayInlineVideoOnBothConnections() throws {
        let paired = try XCTUnwrap(Server("http://192.168.1.4:8765"))
        for server in [Server.owner, paired] {
            let config = Connection(server).browser.configuration
            XCTAssertTrue(config.allowsInlineMediaPlayback)
            XCTAssertEqual(config.mediaTypesRequiringUserActionForPlayback,
                           WKWebViewConfiguration().mediaTypesRequiringUserActionForPlayback)
        }
    }

    @MainActor func testSecureChatReservesOnlyNativeMicrophone() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 790))
        let result = try await browser.callAsyncJavaScript("""
            document.body.innerHTML = `<main id="chat"><form><textarea></textarea><footer>
                <div class="compose-actions" style="display:flex"><button id="dictate"></button>
                <button id="stop" hidden></button></div></footer></form></main>`;
            const location = {protocol: 'https:'};
            \(Connection.phoneLayout)
            const width = id => document.querySelector(id).getBoundingClientRect().width;
            const remoteMic = document.querySelector('#dictate');
            remoteMic.hidden = false;
            await Promise.resolve();
            const idle = [Number(remoteMic.hidden), width('#dictate'), width('#phoneMicSlot')];
            document.querySelector('#stop').hidden = false;
            return [...idle, width('#phoneMicSlot')];
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? [Int], [1, 0, 44, 0])
    }

    @MainActor func testScriptedSubmitCannotArmAnAlert() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 790))
        let result = try await browser.callAsyncJavaScript("""
            document.body.innerHTML = '<main id="chat"><form><textarea></textarea><button type="submit">Send</button></form></main>';
            const location = {protocol: 'https:'};
            \(Connection.phoneLayout)
            document.querySelector('form').onsubmit = event => event.preventDefault();
            document.querySelector('button').click();
            document.querySelector('textarea').dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true}));
            return !document.documentElement.dataset.alertRequest;
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? Bool, true)
    }

    func testPauseNeedsWordsAndContinuousQuiet() {
        var pause = DictationPause()
        XCTAssertFalse(pause.consume(rms: 0, duration: 5))
        pause.wordsChanged()
        XCTAssertFalse(pause.consume(rms: 0, duration: 1))
        XCTAssertFalse(pause.consume(rms: 0.1, duration: 0.1))
        XCTAssertFalse(pause.consume(rms: 0, duration: 1))
        pause.wordsChanged()
        XCTAssertFalse(pause.consume(rms: 0, duration: 1.4))
        XCTAssertTrue(pause.consume(rms: 0, duration: 0.1))
    }

    func testPauseWithSteadyBackgroundNoise() {
        var pause = DictationPause()
        for _ in 0..<50 { XCTAssertFalse(pause.consume(rms: 0.01, duration: 0.1)) }
        pause.wordsChanged()
        for _ in 0..<14 { XCTAssertFalse(pause.consume(rms: 0.01, duration: 0.1)) }
        XCTAssertTrue(pause.consume(rms: 0.01, duration: 0.1))
    }

    @MainActor func testIndependentAlarmLabels() {
        let first = UUID().uuidString
        let second = UUID().uuidString
        defer {
            PhoneAlert.alarmLabels.removeValue(forKey: first)
            PhoneAlert.alarmLabels.removeValue(forKey: second)
        }
        PhoneAlert.alarmLabels[first] = "School"
        PhoneAlert.alarmLabels[second] = "Flight"
        XCTAssertEqual(PhoneAlert.alarmLabels[first], "School")
        PhoneAlert.alarmLabels.removeValue(forKey: first)
        XCTAssertEqual(PhoneAlert.alarmLabels[second], "Flight")
    }

    func testReminderKeepsBothOccurrencesOfRepeatedHour() throws {
        let iso = ISO8601DateFormatter()
        for offset in ["-07:00", "-08:00"] {
            let when = try XCTUnwrap(iso.date(from: "2032-11-07T01:30:17" + offset))
            let alert = PhoneAlert(kind: .reminder, date: when)
            XCTAssertEqual(alert.reminderTrigger.nextTriggerDate(), when)
        }
    }

    func testRoutedAlertUsesResolvedInstant() throws {
        let id = UUID(), revision = UUID()
        let request = ["kind": "alarm", "title": "Get up", "id": id.uuidString, "at": "2030-01-01T08:00",
                       "action": "set", "revision": revision.uuidString, "time": "1893513600"]
        let item = try XCTUnwrap(PhoneAlert.proposal(request))
        XCTAssertEqual(item.id, id)
        XCTAssertEqual(item.date.timeIntervalSince1970, 1893513600)
        XCTAssertEqual(item.revision, revision.uuidString)
        var cancel = request
        cancel["action"] = "cancel"
        XCTAssertEqual(PhoneAlert.proposal(cancel)?.cancelling, true)
        for field in ["time", "revision", "action"] {
            var invalid = request
            invalid[field] = "bad"
            XCTAssertNil(PhoneAlert.proposal(invalid))
        }
    }

    func testPhoneProposal() throws {
        let id = UUID()
        let args = ["kind": "alarm", "title": "Wake up", "at": "2030-01-17T08:00", "id": id.uuidString]
        let alert = try XCTUnwrap(PhoneAlert.proposal(args))
        XCTAssertEqual(alert.id, id)
        XCTAssertEqual(alert.kind, .alarm)
        XCTAssertEqual(Calendar.current.component(.hour, from: alert.date), 8)
        for (key, value) in [("id", "bad"), ("at", ""), ("at", "2030-02-30T08:00"), ("kind", "other")] {
            var invalid = args
            invalid[key] = value
            XCTAssertNil(PhoneAlert.proposal(invalid))
        }
        XCTAssertNotNil(PhoneAlert.proposal(["kind": "reminder", "title": "Read", "at": ""]))
    }

    @MainActor func testCancelOwnerConnection() {
        let connection = Connection(.owner)
        connection.resumeOwner()
        XCTAssertTrue(connection.loading)
        connection.cancelOwnerConnection()
        XCTAssertFalse(connection.loading)
        XCTAssertNotNil(connection.failure)
        connection.resumeOwner()
        XCTAssertNil(connection.failure)
        connection.cancelOwnerConnection()
    }

    @MainActor func testOwnerRecoveryNeedsForegroundAndConnectivity() throws {
        let connection = Connection(.owner)
        let browser = connection.browser
        browser.navigationDelegate = nil
        let first = try XCTUnwrap(browser.loadHTMLString("first", baseURL: nil))
        connection.begin(first)
        connection.networkChanged(false)
        connection.webView(browser, didFailProvisionalNavigation: first, withError: URLError(.cannotConnectToHost))
        connection.setForeground(true)
        XCTAssertFalse(connection.loading)
        connection.setForeground(false)
        connection.networkChanged(true)
        XCTAssertFalse(connection.loading)
        connection.setForeground(true)
        XCTAssertTrue(connection.loading)
        connection.cancelOwnerConnection()
        connection.networkChanged(true)
        XCTAssertFalse(connection.loading)
        let invalid = try XCTUnwrap(browser.loadHTMLString("invalid", baseURL: nil))
        connection.begin(invalid)
        connection.webView(browser, didFailProvisionalNavigation: invalid, withError: URLError(.serverCertificateUntrusted))
        connection.networkChanged(true)
        XCTAssertFalse(connection.loading)
    }

    @MainActor func testOwnerRestartsAfterTerminationAndStopsCrashLoop() {
        let connection = Connection(.owner)
        let browser = connection.browser
        browser.navigationDelegate = nil
        connection.setForeground(true)
        connection.webViewWebContentProcessDidTerminate(browser)
        XCTAssertTrue(connection.loading)
        XCTAssertTrue(connection.recovering)
        XCTAssertNil(connection.failure)
        connection.webViewWebContentProcessDidTerminate(browser)
        XCTAssertFalse(connection.loading)
        XCTAssertTrue(connection.recovering)
        connection.networkChanged(true)
        XCTAssertTrue(connection.loading)
        connection.webViewWebContentProcessDidTerminate(browser)
        XCTAssertFalse(connection.recovering)
        connection.networkChanged(true)
        XCTAssertFalse(connection.loading)
        XCTAssertNotNil(connection.failure)
        connection.resumeOwner()
        XCTAssertTrue(connection.loading)
        connection.cancelOwnerConnection()
    }

    @MainActor func testChatRecoveryWaitsAndHonorsCancellation() throws {
        let connection = Connection(.owner)
        let browser = connection.browser
        browser.navigationDelegate = nil
        connection.webViewWebContentProcessDidTerminate(browser)
        XCTAssertFalse(connection.loading)
        XCTAssertTrue(connection.recovering)
        connection.networkChanged(false)
        connection.setForeground(true)
        XCTAssertFalse(connection.loading)
        connection.networkChanged(true)
        XCTAssertTrue(connection.loading)
        connection.networkChanged(false)
        connection.webViewWebContentProcessDidTerminate(browser)
        connection.cancelOwnerConnection()
        connection.webViewWebContentProcessDidTerminate(browser)
        connection.networkChanged(true)
        XCTAssertFalse(connection.loading)
        XCTAssertFalse(connection.recovering)
        let pairing = Connection(try XCTUnwrap(Server("http://192.168.1.4:8765")))
        pairing.setForeground(true)
        pairing.webViewWebContentProcessDidTerminate(pairing.browser)
        XCTAssertFalse(pairing.recovering)
        XCTAssertFalse(pairing.loading)
    }

    func testOwnerOrigin() {
        let host = Server.owner
        XCTAssertTrue(host.permits(host.url.appendingPathComponent("owner")))
        XCTAssertFalse(host.permits(URL(string: "https://relay.reflexio.ai/owner")!))
        XCTAssertFalse(host.permits(URL(string: "https://other.example.com:9443/owner")!))
        XCTAssertFalse(host.permits(host.url.appendingPathComponent("pair")))
        XCTAssertNil(Server(host.url.absoluteString))
    }

    func testPairingLink() throws {
        let token = "012345." + String(repeating: "a", count: 32)
        let target = "http://192.168.1.4:8765/pair#invite="
        let link = try XCTUnwrap(PairingLink(URL(string: target + token)!))
        XCTAssertEqual(link.server, Server("192.168.1.4:8765"))
        XCTAssertEqual(link.invitation, token)
        for bad in ["https://other.test/pair#" + target + token, target + "bad",
                    "http://8.8.8.8:80/pair#invite=" + token, target + token + "?extra"] {
            XCTAssertNil(PairingLink(URL(string: bad)!))
        }
    }

    func testServerAddress() throws {
        let host = try XCTUnwrap(Server(" https://192.168.1.4:8766/ "))
        XCTAssertTrue(host.secure)
        let standard = try XCTUnwrap(Server("https://192.168.1.4:443"))
        let normalized = try XCTUnwrap(URL(string: "https://192.168.1.4/"))
        XCTAssertTrue(standard.permits(normalized))
        XCTAssertFalse(host.permits(normalized))
        XCTAssertTrue(host.permits(URL(string: "https://192.168.1.4:8766/pair")!))
        XCTAssertTrue(host.permits(URL(string: "https://192.168.1.4:8766/")!))
        for other in ["http://192.168.1.4:8766/", "https://192.168.1.4:8765/",
                      "https://192.168.1.5:8766/", "https://192.168.1.4:8766/other"] {
            XCTAssertFalse(host.permits(URL(string: other)!))
        }
        XCTAssertNotNil(Server("http://10.0.0.2:8765"))
        XCTAssertNotNil(Server("http://172.31.0.1:8765"))
        for bad in ["172.16.0.1", "http://10.1:80", "http://172.32.0.1:80",
                    "http://192.168.1.1:0", "http://127.0.0.1:8765", "http://10.0.0.1:8765#secret",
                    "http://10.0.0.1@outside.example:80", "https://10.0.0.1:8766/pair"] {
            XCTAssertNil(Server(bad), bad)
        }
    }

    @MainActor func testLaunchWaitsForActionableSignIn() async throws {
        let connection = Connection(.owner)
        let browser = connection.browser
        let pageLoad = SignInPage()
        browser.navigationDelegate = pageLoad
        let url = Server.owner.url.appendingPathComponent("owner")
        let page = """
            <button id="unlock" disabled>Connecting…</button>
            <script>window.resumeOwner = () => {};</script>
            """
        let navigation = try XCTUnwrap(browser.loadHTMLString(page, baseURL: url))
        // Wait for WebKit to commit the fixture before starting the sign-in check.
        // Evaluating JavaScript during navigation can target the initial blank page.
        // A cold simulator may spend over 20 seconds starting WebKit.
        let deadline = ContinuousClock.now + .seconds(60)
        while pageLoad.finished !== navigation {
            guard ContinuousClock.now < deadline else { return XCTFail("Sign-in page did not load") }
            try await Task.sleep(for: .milliseconds(50))
        }
        XCTAssertEqual(browser.url, url)
        connection.begin(navigation)
        connection.webView(browser, didFinish: navigation)
        let disabled = try await browser.evaluateJavaScript("document.getElementById('unlock').disabled")
        XCTAssertEqual(disabled as? Bool, true)
        XCTAssertTrue(connection.loading)
        XCTAssertFalse(connection.ready)
        _ = try await browser.evaluateJavaScript("document.getElementById('unlock').disabled = false")
        for _ in 0..<100 where connection.loading {
            try await Task.sleep(for: .milliseconds(10))
        }
        XCTAssertFalse(connection.loading)
        XCTAssertTrue(connection.ready)
        XCTAssertNil(connection.failure)
    }

    @MainActor func testInterruptedConnection() async throws {
        let connection = Connection(try XCTUnwrap(Server("http://192.168.1.4:8765")))
        let browser = connection.browser
        // Hold delegate callbacks to model a load that never completes.
        browser.navigationDelegate = nil
        let first = try XCTUnwrap(browser.loadHTMLString("first", baseURL: nil))
        connection.begin(first, timeout: .zero)
        for _ in 0..<100 where connection.loading {
            try await Task.sleep(for: .milliseconds(10))
        }
        XCTAssertFalse(connection.loading)
        XCTAssertNotNil(connection.failure)
        connection.webView(browser, didStartProvisionalNavigation: first)
        XCTAssertFalse(connection.loading)
        XCTAssertNotNil(connection.failure)
        let retry = try XCTUnwrap(browser.loadHTMLString("retry", baseURL: nil))
        connection.begin(retry)
        connection.webView(browser, didStartProvisionalNavigation: first)
        connection.webView(browser, didFailProvisionalNavigation: first, withError: URLError(.cancelled))
        XCTAssertTrue(connection.loading)
        XCTAssertNil(connection.failure)
        connection.webView(browser, didFailProvisionalNavigation: retry, withError: URLError(.cancelled))
        XCTAssertFalse(connection.loading)
        XCTAssertNotNil(connection.failure)
        let replacement = try XCTUnwrap(browser.loadHTMLString("replacement", baseURL: nil))
        connection.webView(browser, didStartProvisionalNavigation: replacement)
        XCTAssertNil(connection.failure)
        connection.webView(browser, didFinish: replacement)
        XCTAssertFalse(connection.loading)
        XCTAssertNil(connection.failure)
    }

    @MainActor func testHiddenPageDiscardsPendingDictation() async throws {
        let web = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 790))
        _ = try await web.callAsyncJavaScript("""
            document.body.innerHTML = '<main id="chat"><textarea>Keep me</textarea></main>';
            \(Connection.phoneLayout)
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        let started = await Connection.updateDraft(in: web)
        XCTAssertTrue(started)
        _ = try await web.callAsyncJavaScript("""
            Object.defineProperty(document, 'hidden', {value:true, configurable:true});
            document.dispatchEvent(new Event('visibilitychange'));
            delete document.hidden;
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        let inserted = await Connection.updateDraft(in: web, text: "late result")
        XCTAssertFalse(inserted)
        let draft = try await web.evaluateJavaScript("document.querySelector('textarea').value")
        XCTAssertEqual(draft as? String, "Keep me")
    }

    @MainActor func testNativeDictationRequiresSameEditableDraft() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 790))
        _ = try await browser.evaluateJavaScript("""
            document.body.innerHTML = '<main id="chat"><textarea>My draft</textarea><button id="stop" hidden></button></main>';
            window.changes = 0;
            document.addEventListener('input', () => changes++);
            """)
        let started = await Connection.updateDraft(in: browser)
        XCTAssertTrue(started)
        let inserted = await Connection.updateDraft(in: browser, text: "it’s sunny ☀️")
        XCTAssertTrue(inserted)
        let repeated = await Connection.updateDraft(in: browser, text: "again")
        XCTAssertFalse(repeated)
        let value = try await browser.evaluateJavaScript("document.querySelector('textarea').value + changes")
        XCTAssertEqual(value as? String, "My draft it’s sunny ☀️1")
        _ = await Connection.updateDraft(in: browser)
        _ = try await browser.evaluateJavaScript("document.querySelector('textarea').value = 'Changed'")
        let changed = await Connection.updateDraft(in: browser, text: "stale")
        XCTAssertFalse(changed)
        _ = try await browser.evaluateJavaScript("document.querySelector('#stop').hidden = false")
        let busy = await Connection.updateDraft(in: browser)
        XCTAssertFalse(busy)
    }

    @MainActor func testHTTPReservesMicSpaceWithoutEnablingWebRecording() async throws {
        let connection = Connection(try XCTUnwrap(Server("http://192.168.1.4:8765")))
        let web = connection.browser
        web.frame = CGRect(x: 0, y: 0, width: 390, height: 790)
        let sizes = try await web.callAsyncJavaScript("""
            document.head.innerHTML = '<meta name="viewport" content="width=device-width">';
            document.body.innerHTML = `<main id="chat"><form><textarea></textarea><footer>
                <div style="display:flex"><button id="dictate" hidden></button><button id="stop" hidden></button></div>
                </footer></form></main>`;
            const location = {protocol: 'http:'};
            \(Connection.phoneLayout)
            const slot = document.querySelector('#phoneMicSlot');
            const width = () => slot.getBoundingClientRect().width;
            const empty = width();
            document.querySelector('textarea').value = 'draft';
            const editing = width();
            document.querySelector('#stop').hidden = false;
            return [empty, editing, width(), document.querySelector('#dictate').offsetWidth];
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(sizes as? [Int], [44, 44, 0, 0])
    }

    @MainActor func testPhoneComposerTracksChatScrollWithoutMovingThePage() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 790))
        let result = try await browser.callAsyncJavaScript("""
            document.head.innerHTML = '<meta name="viewport" content="width=device-width">';
            document.body.innerHTML = `<main id="chat" style="height:320px;overflow:auto">
                <div style="height:150px"></div><article></article>
                <form><textarea placeholder="Message"></textarea>
                <footer style="display:flex"><button id="dictate" hidden></button></footer></form>
                <div style="height:320px"></div></main>`;
            const frames = [], positions = [];
            const requestAnimationFrame = fn => frames.push(fn);
            window.webkit = {messageHandlers: {phoneActions: {postMessage(value) {positions.push(value)}}}};
            \(Connection.phoneLayout)
            const pane = document.querySelector('#chat');
            const policy = el => getComputedStyle(el).overscrollBehaviorY;
            frames.shift()();
            pane.scrollTop = 80;
            pane.dispatchEvent(new Event('scroll'));
            frames.shift()?.();
            const [start, end] = positions;
            return [policy(document.documentElement), policy(pane), policy(pane.querySelector('article')),
                    String(start?.[1] - end?.[1]), String(start?.[4] - end?.[4])];
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? [String], ["none", "none", "auto", "80", "80"])
    }

    @MainActor func testNativeMicFrameAndVisibility() throws {
        let connection = Connection(try XCTUnwrap(Server("http://192.168.1.4:8765")))
        connection.browser.frame = CGRect(x: 0, y: 0, width: 390, height: 790)
        XCTAssertTrue(connection.microphone.isHidden)
        connection.positionMicrophone([348, 730, 2, 10, 700, 370, 58])
        XCTAssertEqual(connection.composerFrame, CGRect(x: 10, y: 700, width: 370, height: 58))
        XCTAssertEqual(connection.microphone.overrideUserInterfaceStyle, .dark)
        XCTAssertEqual(connection.microphone.frame, CGRect(x: 326, y: 708, width: 44, height: 44))
        XCTAssertFalse(connection.microphone.isHidden)
        for point: [Double] in [[], [10], [500, 700, 0, 10, 700, 370, 58], [Double.nan, 15, 0, 10, 700, 370, 58], [348, 730, 2, 10, 70, 370, 58]] {
            connection.positionMicrophone(point)
            XCTAssertTrue(connection.microphone.isHidden)
        }
    }

    @MainActor func testDraftSpansPhoneAboveControls() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 790))
        let result = try await browser.callAsyncJavaScript("""
            document.head.innerHTML = `<meta name="viewport" content="width=device-width">
                <style>* { box-sizing:border-box } footer,.compose-actions { display:flex }
                .compose-actions { margin-left:auto } #composerStatus { grid-column:1 / -1 }</style>`;
            document.body.innerHTML = `<main id="chat"><form>
                <label class="attach-tool phone-file"></label>
                <textarea placeholder="Message" rows="1"></textarea>
                <p id="composerStatus"></p>
                <footer><button class="phone-action" type="button"></button>
                <div class="compose-actions"><button id="dictate"></button>
                <button type="submit" hidden></button></div></footer></form></main>`;
            const style = document.createElement('style');
            style.textContent = `\(Connection.phoneStyles)`;
            document.head.append(style);
            const box = s => document.querySelector(s).getBoundingClientRect();
            const compact = box('textarea').top === box('footer').top;
            document.querySelector('textarea').value = 'Can you open the target website and add this product to the cart?';
            document.querySelector('[type=submit]').hidden = false;
            document.querySelector('#composerStatus').textContent = 'Status';
            const fits = plus => box('textarea').width === box('form').width - 14 &&
                box('textarea').bottom <= box(plus).top && box(plus).top === box('#dictate').top &&
                box(plus).left === box('textarea').left && box('[type=submit]').right === box('textarea').right &&
                box('#composerStatus').top >= box('footer').bottom;
            const native = fits('.phone-action');
            document.querySelector('.phone-action').remove();
            return [compact, native, fits('.phone-file')];
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? [Bool], [true, true, true])
    }

    @MainActor func testComposerControlsShareOneSize() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 844))
        let result = try await browser.callAsyncJavaScript("""
            document.head.innerHTML = '<meta name="viewport" content="width=device-width">';
            // Reproduce the shared chat button spacing around the zero-sized label.
            document.head.insertAdjacentHTML('beforeend',
                '<style>.compose-actions button { display:inline-flex; align-items:center; justify-content:center; gap:6px }</style>');
            document.body.innerHTML = `<main id="chat"><form>
                <label class="phone-file"></label><button class="phone-action"></button>
                <button id="dictate"></button><div class="compose-actions"><button id="stop">Stop</button></div>
                <button type="submit"></button><div id="voiceBar" hidden>
                <button id="discardRecording">×</button><button id="finishRecording">■</button>
                </div></form></main>`;
            \(Connection.phoneLayout)
            const stopButton = document.querySelector('#stop');
            if (getComputedStyle(stopButton).columnGap !== '0px') return 'Stop square offset by label gap';
            const disc = selector => getComputedStyle(document.querySelector(selector)).backgroundImage;
            for (const theme of ['light', 'dark']) {
                document.documentElement.style.colorScheme = theme;
                const add = disc('.phone-file'), send = disc('button[type=submit]'), stop = disc('#stop');
                const square = getComputedStyle(document.querySelector('#stop'), '::before').backgroundColor;
                if (add !== disc('#dictate') || add !== disc('.phone-action') ||
                    new Set([add, send, stop]).size !== 3 || stop.includes(square)) {
                    return [theme, add, disc('#dictate'), disc('.phone-action'), send, stop, square];
                }
            }
            return [...document.querySelectorAll('label,button')].every(item => {
                document.querySelector('#voiceBar').hidden = !item.closest('#voiceBar');
                const box = item.getBoundingClientRect();
                return box.width === 44 && box.height === 44 &&
                    getComputedStyle(item).backgroundImage.includes('radial-gradient');
            });
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? Bool, true, String(describing: result))
    }

    @MainActor func testOnlyQRConfirmationAppearsOnPhone() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 844))
        let states = try await browser.callAsyncJavaScript("""
            document.body.innerHTML = `<form><div id="address"><input id="url" readonly></div>
                <input id="code" readonly><button class="primary">Confirm</button>
                <button type="button">Enter manually</button></form>`;
            \(Connection.phoneLayout)
            const visible = selector => !!document.querySelector(selector).getClientRects().length;
            const qr = ['#address', '#code', '.primary', 'button[type=button]'].map(visible);
            document.querySelector('#code').readOnly = false;
            return [...qr, visible('form')];
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(states as? [Bool], [false, true, true, false, false])
    }

    @MainActor func testPhoneLayout() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 375, height: 812))
        XCTAssertNotNil(Connection.buildDescription.range(
            of: #"^[0-9]+\.[0-9]+\.[0-9]+ \([0-9]+\.[0-9]+\.[0-9]+\) · [0-9a-f]{12}$"#,
            options: .regularExpression))
        for secure in [false, true] {
            let result = try await browser.callAsyncJavaScript("""
                document.body.innerHTML = `<div id="address"><input id="url" readonly></div>
                    <button id="generalNav">General</button><main id="generalPage"><div class="settings-content"></div></main>
                    <input id="code"><main id="chat"><header><div id="shortcuts"></div></header><form><footer><label><input type="file" id="attach"></label></footer><div id="attachment" hidden></div></form></main>`;
                const location = {protocol: scheme};
                \(Connection.phoneLayout)
                const address = document.querySelector('#address');
                const hidden = !address.getClientRects().length;
                document.querySelector('#url').readOnly = false;
                const add = document.querySelector('[aria-label="From iPhone"]');
                const plus = document.querySelector('.phone-plus').getBoundingClientRect();
                if (plus.width !== 24 || plus.height !== 24) return [];
                const enabled = add?.disabled === false;
                document.querySelector('#attachment').hidden = false;
                await Promise.resolve();
                return [hidden, !!address.getClientRects().length, !!document.querySelector('#code').getClientRects().length,
                        document.querySelector('#generalPage details')?.textContent.endsWith(expected),
                        !!document.querySelector('#generalPage #phoneDisconnect'), !document.querySelector('#shortcuts #phoneDisconnect'),
                        !!document.querySelector('#phonePermissions'), !!document.querySelector('.phone-file #attach'), enabled, add?.disabled === true];
                """, arguments: ["scheme": secure ? "https:" : "http:", "expected": Connection.buildDescription], in: nil, contentWorld: .defaultClient)
            XCTAssertEqual(result as? [Bool], [true, true, true, true, true, true, true, !secure, secure, secure])
        }
    }

    @MainActor func testPhoneWithoutSettings() async throws {
        let browser = WKWebView(frame: .zero)
        let result = try await browser.callAsyncJavaScript("""
            document.body.innerHTML = `<div id="hostDetails"><button id="switchAgent"></button></div>
                <main id="chat"><div id="shortcuts"></div><textarea></textarea></main>`;
            \(Connection.phoneLayout)
            return ['phoneDisconnect', 'phonePermissions'].every(id =>
                document.querySelector('#hostDetails #' + id) !== null);
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? Bool, true)
    }

    @MainActor func testRemoteDesktopStaysInsideTheOwnerPage() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 790))
        let result = try await browser.callAsyncJavaScript("""
            document.body.innerHTML = '<button id="phoneRemoteDesktop">Remote desktop…</button>';
            const messages = [];
            window.webkit = {messageHandlers: {phoneActions: {postMessage(value) {messages.push(value)}}}};
            \(Connection.phoneLayout)
            const remoteButton = document.querySelector('#phoneRemoteDesktop');
            remoteButton.click();
            return !remoteButton.dataset.available && !messages.includes('remoteDesktop');
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? Bool, true)
    }

    @MainActor func testPhoneControls() async throws {
        XCTAssertFalse(Connection.phoneStyles.isEmpty)
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 790))
        let result = try await browser.callAsyncJavaScript("""
            document.head.innerHTML = '<meta name="viewport" content="width=device-width">';
            document.body.innerHTML = `<div class="sidebar-toolbar"><button id="sidebarToggle"></button>
                <button id="openSearch"></button></div><aside id="sidebar" hidden></aside>
                <main id="chat"><header><button id="agentHost"></button><div id="shortcuts"></div></header>
                <form><textarea placeholder="Message"></textarea><footer></footer></form></main>`;
            \(Connection.phoneLayout)
            const large = selector => {
                const rect = document.querySelector(selector).getBoundingClientRect();
                return rect.width >= 44 && rect.height >= 44;
            };
            let submitted = false;
            document.querySelector('#chat form').onsubmit = event => {
                event.preventDefault();
                submitted = true;
            };
            document.querySelector('textarea').value = 'Unfinished draft';
            document.querySelector('footer .phone-action').click();
            return [!submitted, large('#sidebarToggle'), large('footer .phone-action'),
                    !!document.querySelector('.sidebar-toolbar #agentHost')];
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? [Bool], [true, true, true, true])
    }

    @MainActor func testPhoneWorkspacesAndNoteReturn() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 320, height: 660))
        let result = try await browser.callAsyncJavaScript("""
            document.head.innerHTML = `<meta name="viewport" content="width=device-width">
                <style>* { box-sizing: border-box } [hidden] { display:none !important }
                #workspaceTabs { display:flex } #sidebar { display:flex; flex-direction:column }
                .sidebar-footer { display:flex }</style>`;
            document.body.innerHTML = `<aside id="sidebar">
                <nav id="workspaceTabs"><button>Sessions</button><button>Tasks</button>
                    <button aria-current="page">Notes</button></nav>
                <nav class="chat-actions"><button id="newChat">New chat</button></nav>
                <nav id="history"><div id="recents">
                    <button class="session-link"><svg class="activity-icon" data-state="chat"></svg>Saved</button>
                    <button class="session-link"><svg class="activity-icon" data-state="attention"></svg>Review</button>
                </div></nav>
                <section id="settingsSidebar" hidden></section>
                <div class="sidebar-footer"><button>Settings</button></div>
                </aside><main id="notesPage"><header id="fileHeading"><h1 id="notesTitle">Notes</h1></header>
                    <section id="noteEditor" hidden><button id="noteClose">Close</button></section>
                </main>`;
            \(Connection.phoneLayout)
            const tabs = document.querySelector('#workspaceTabs');
            const buttons = [...tabs.querySelectorAll('button')];
            const targets = buttons.every(b => b.offsetHeight >= 44 && b.offsetWidth >= 44);
            const chatFirst = document.querySelector('#newChat').offsetTop < document.querySelector('#history').offsetTop;
            const [idle, active] = document.querySelectorAll('#recents svg');
            const activity = [idle, active].every(icon =>
                icon.getBoundingClientRect().width > 0 && getComputedStyle(icon).float === 'none');
            const drawer = document.querySelector('#sidebar');
            const footer = drawer.querySelector('.sidebar-footer');
            drawer.querySelector('#settingsSidebar').hidden = false;
            const clear = getComputedStyle(footer).paddingTop === '0px';
            drawer.hidden = true;
            const link = document.querySelector('#phoneNoteBack');
            const editor = document.querySelector('#noteEditor');
            const initiallyHidden = !link.offsetHeight;
            const heading = document.querySelector('#fileHeading');
            heading.hidden = true;
            editor.hidden = false;
            const reachable = link.offsetHeight >= 44;
            heading.hidden = false;
            const title = document.querySelector('#notesTitle');
            const oneHeading = !title.offsetHeight && link.offsetHeight >= 44;
            const notes = document.querySelector('#notesPage');
            notes.classList.add('file-overview');
            const gallery = !link.offsetHeight && title.offsetHeight > 0;
            notes.classList.remove('file-overview');
            let requested = 0;
            document.querySelector('#noteClose').onclick = () => requested++;
            link.click();
            document.querySelector('#notesTitle').textContent = 'Notas';
            document.dispatchEvent(new Event('interface-language-change'));
            return [targets, chatFirst, activity, clear, initiallyHidden, reachable, oneHeading, gallery,
                    requested === 1 && !editor.hidden, link.textContent === 'Notas'];
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? [Bool], Array(repeating: true, count: 10))
    }

    @MainActor func testPhoneTaskAndFileControls() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 844))
        let result = try await browser.callAsyncJavaScript("""
            document.head.innerHTML = `<meta name="viewport" content="width=device-width">
                <style>* { box-sizing: border-box } [hidden] { display:none !important }
                #fileRows { display:grid }</style>`;
            document.body.innerHTML = `<main id="tasks">
                <button id="taskBack" hidden>Tasks</button>
                <div id="taskViews"><select id="taskKind"><option>All tasks</option></select></div>
                <ul id="taskGroups"><li><input type="checkbox"><button class="task-body">Task</button></li></ul>
                </main><main id="notesPage">
                <button data-files="gallery" aria-pressed="true">Gallery</button>
                <div id="fileRows"><div>Photo A</div><div>Photo B</div></div></main>`;
            \(Connection.phoneLayout)
            const q = s => document.querySelector(s);
            const touch = s => q(s).offsetHeight >= 44 && q(s).offsetWidth >= 44;
            const controls = touch('#taskKind') && touch('#taskGroups input');
            q('#taskBack').hidden = false;
            const [a,b] = q('#fileRows').children;
            return [document.documentElement.hasAttribute('data-phone-layout'), controls,
                    touch('#taskBack') && !q('#taskViews').offsetHeight,
                    a.offsetTop === b.offsetTop && a.offsetLeft < b.offsetLeft];
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? [Bool], [true, true, true, true])
    }

    @MainActor func testSidebarSwipe() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 800))
        let result = try await browser.callAsyncJavaScript("""
            document.head.innerHTML = '<meta name="viewport" content="width=device-width">';
            document.body.innerHTML = `<button id="sidebarToggle" aria-expanded="false">Menu</button>
                <main id="chat">Conversation</main><dialog>Search</dialog>
                <main id="tasks"><div data-layout="board"></div><div class="time-grid"></div></main>
                <main id="notesPage"><div contenteditable="plaintext-only">Draft</div></main>`;
            \(Connection.phoneLayout)
            const toggle = document.querySelector('#sidebarToggle');
            let clicks = 0;
            toggle.onclick = () => { clicks++; toggle.setAttribute('aria-expanded', 'true'); };
            function swipe(x, dx, dy, end = 'touchend', target = chat) {
                const point = (clientX, clientY) => ({clientX, clientY});
                const send = (type, touches, changedTouches) => target.dispatchEvent(
                    Object.assign(new Event(type, {bubbles: true}), {touches, changedTouches}));
                send('touchstart', [point(x, 90)], []);
                send(end, [], [point(x + dx, 90 + dy)]);
            }
            swipe(100, 100, 0);
            swipe(2, 8, 0);
            swipe(2, 80, 130);
            swipe(2, 100, 0, 'touchcancel');
            document.querySelector('dialog').open = true;
            swipe(2, 100, 0);
            document.querySelector('dialog').open = false;
            const before = clicks;
            swipe(2, 100, 0);
            swipe(2, 100, 0);
            const inChat = clicks;
            toggle.setAttribute('aria-expanded', 'false');
            for (const target of document.querySelectorAll('[data-layout], .time-grid, [contenteditable]')) {
                swipe(2, 90, 0, 'touchend', target);
            }
            const inEditors = clicks;
            for (const pane of document.querySelectorAll('#tasks, #notesPage')) {
                toggle.setAttribute('aria-expanded', 'false');
                swipe(2, 90, 0, 'touchend', pane);
            }
            return [before, inChat, inEditors, clicks];
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? [Int], [0, 1, 1, 3])
    }

    @MainActor func testWebKitAttachment() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 800))
        _ = try await browser.evaluateJavaScript("""
            document.body.innerHTML = `<div id="chat"><textarea>draft</textarea><div id="runActivity"></div>
                <input id="attach" type="file"><div id="attachment" hidden></div></div>`;
            document.querySelector('#attach').onchange = () => {
                document.querySelector('#attachment').hidden = false;
            };
            true
            """)
        do {
            try await Connection.stage(nil, photo: false, in: browser)
            XCTFail("Should block imports while sending")
        } catch ImportError.busy {}
        _ = try await browser.evaluateJavaScript("document.querySelector('#runActivity').hidden = true")
        try await Connection.stage(nil, photo: false, in: browser)
        let content = "Morning • 09:00"
        try await Connection.stage(Data(content.utf8), photo: false, in: browser)
        do {
            try await Connection.stage(Data("replacement".utf8), photo: false, in: browser)
            XCTFail("Should preserve the first attachment")
        } catch ImportError.busy {}
        let result = try await browser.callAsyncJavaScript("""
            const file = document.querySelector('#attach').files[0];
            return [file.name, await file.text(), document.querySelector('textarea').value];
            """, arguments: [:], in: nil, contentWorld: .page)
        XCTAssertEqual(result as? [String], ["iPhone.txt", content, "draft"])
        _ = try await browser.evaluateJavaScript("document.querySelector('#attachment').hidden = true")
        try await Connection.stage(nil, photo: false, in: browser)
        try await Connection.stage(Data([0, 255]), photo: false, filename: "My notes.pdf", in: browser)
        let document = try await browser.callAsyncJavaScript("""
            const pdf = document.querySelector('#attach').files[0];
            return [pdf.name, pdf.type, String(pdf.size), document.querySelector('textarea').value];
            """, arguments: [:], in: nil, contentWorld: .page)
        XCTAssertEqual(document as? [String], ["My notes.pdf", "application/pdf", "2", "draft"])
    }

    @MainActor func testDirectDraftImports() async throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let image = UIGraphicsImageRenderer(size: CGSize(width: 32, height: 24)).image {
            UIColor.red.setFill()
            $0.fill(CGRect(x: 0, y: 0, width: 32, height: 24))
        }
        let photo = try DraftAttachment.image(image)
        XCTAssertTrue(photo.photo)
        XCTAssertNil(photo.filename)
        XCTAssertTrue(photo.data.starts(with: [0xff, 0xd8]))
        let png = folder.appendingPathComponent("photo.PNG")
        try XCTUnwrap(image.pngData()).write(to: png)
        let converted = try await DraftAttachment.file(png)
        XCTAssertTrue(converted.photo)
        XCTAssertTrue(converted.data.starts(with: [0xff, 0xd8]))
        for name in ["Notes.txt", "Table.csv", "Trip.pdf", "Trip.docx"] {
            let url = folder.appendingPathComponent(name)
            let bytes = Data("Hello, world".utf8)
            try bytes.write(to: url)
            let file = try await DraftAttachment.file(url)
            XCTAssertEqual(file.filename, name)
            XCTAssertEqual(file.data, bytes)
            XCTAssertFalse(file.photo)
        }
        let csv = try await DraftAttachment.file(folder.appendingPathComponent("Table.csv"), finance: true)
        XCTAssertNil(csv.filename)
        for name in ["blank.txt", "broken.jpg"] {
            let url = folder.appendingPathComponent(name)
            try Data("   ".utf8).write(to: url)
            do {
                _ = try await DraftAttachment.file(url)
                XCTFail("Refuse empty text or invalid images")
            } catch is ImportError {}
        }
    }

    func testBoundedImport() throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        try Data("name,value\nexample,1".utf8).write(to: url)
        XCTAssertEqual(try Records.readText(url), "name,value\nexample,1")
        try Data([0, 255]).write(to: url)
        XCTAssertEqual(try Records.read(url, maximum: 2), Data([0, 255]))
        XCTAssertThrowsError(try Records.read(url, maximum: 1))
        for data in [Data(), Data([0]), Data([255]), Data(repeating: 65, count: 16_001)] {
            try data.write(to: url)
            XCTAssertThrowsError(try Records.readText(url))
        }
    }

    @MainActor func testCameraScalesPhoto() throws {
        let image = UIGraphicsImageRenderer(size: CGSize(width: 1800, height: 100)).image {
            $0.fill(CGRect(x: 0, y: 0, width: 1800, height: 100))
        }
        XCTAssertNil(Camera.thumbnail(Data([0, 255])))
        let preview = try XCTUnwrap(Camera.thumbnail(try XCTUnwrap(image.pngData())))
        XCTAssertLessThanOrEqual(preview.size.width, 1600)
        let data = try XCTUnwrap(Camera.jpeg(image))
        XCTAssertLessThanOrEqual(data.count, 1_000_000)
        XCTAssertLessThanOrEqual(try XCTUnwrap(UIImage(data: data)).size.width, 1600)
    }
}
