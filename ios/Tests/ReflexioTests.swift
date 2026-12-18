import AVFoundation
import XCTest
import WebKit
@testable import Reflexio

final class ReflexioTests: XCTestCase {
    func testFaceTapRequiresOneFreshRequestAndActiveRestoredChat() {
        let now = Date()
        var tap = WatchTalk()
        XCTAssertFalse(tap.consume(active: true, restored: true, ready: true))
        tap.request(WatchTalk.url, at: now)
        XCTAssertFalse(tap.consume(active: false, restored: true, ready: true))
        XCTAssertFalse(tap.consume(active: true, restored: false, ready: true))
        XCTAssertTrue(tap.consume(active: true, restored: true, ready: true))
        XCTAssertFalse(tap.consume(active: true, restored: true, ready: true))
        tap.request(WatchTalk.url)
        XCTAssertFalse(tap.consume(active: true, restored: true, ready: false))
        XCTAssertFalse(tap.consume(active: true, restored: true, ready: true))
        tap.request(WatchTalk.url, at: now)
        XCTAssertFalse(tap.consume(active: true, restored: true, ready: true, at: now.addingTimeInterval(11)))
        tap.request(URL(string: "reflexio-watch://other")!)
        XCTAssertFalse(tap.consume(active: true, restored: true, ready: true))
    }

    func testReplyOutputAuthorization() {
        let manual = ReplyOutput.once("watch")
        XCTAssertTrue(manual.accepts("watch", saved: ""))
        XCTAssertTrue(manual.accepts("watch", saved: "buds"))
        XCTAssertFalse(manual.accepts("buds", saved: "buds"))
        XCTAssertFalse(ReplyOutput.once(nil).accepts("watch", saved: ""))
        let idle = ReplyOutput.once("local:watch")
        XCTAssertTrue(idle.accepts("buds", saved: "buds"))
        XCTAssertFalse(idle.accepts("other", saved: "buds"))
        XCTAssertFalse(ReplyOutput.once("buds").accepts("local:watch", saved: "local:watch"))
        XCTAssertFalse(ReplyOutput.automatic("buds").accepts("local:watch", saved: "buds"))
        let automatic = ReplyOutput.automatic("buds")
        XCTAssertFalse(automatic.accepts("watch", saved: "buds"))
        XCTAssertFalse(automatic.accepts("buds", saved: ""))
        XCTAssertFalse(automatic.accepts("buds", saved: "watch"))
        XCTAssertTrue(automatic.accepts("buds", saved: "buds"))
    }

    @MainActor func testSpeechCompletionAndReplay() async throws {
        final class Speech: AVSpeechSynthesizer {
            var last: AVSpeechUtterance?
            override var isSpeaking: Bool { true }
            override func speak(_ utterance: AVSpeechUtterance) { last = utterance }
            override func stopSpeaking(at boundary: AVSpeechBoundary) -> Bool { true }
        }
        let synth = Speech()
        let reader = VoiceReader(synth: synth)
        reader.read("Sample")
        let first = try XCTUnwrap(synth.last)
        XCTAssertTrue(reader.reading)
        reader.speechSynthesizer(synth, didFinish: first)
        await withCheckedContinuation { done in DispatchQueue.main.async { done.resume() } }
        XCTAssertFalse(reader.reading)

        reader.read("Sample")
        let second = try XCTUnwrap(synth.last)
        reader.speechSynthesizer(synth, didCancel: first)
        await withCheckedContinuation { done in DispatchQueue.main.async { done.resume() } }
        XCTAssertTrue(reader.reading)
        reader.speechSynthesizer(synth, didCancel: second)
        await withCheckedContinuation { done in DispatchQueue.main.async { done.resume() } }
        XCTAssertFalse(reader.reading)
        reader.read("Replay")
        reader.stop()
        XCTAssertFalse(reader.reading)
    }

    func testVoicePacketAndRetryBounds() throws {
        let link = try VoiceLink("https://example.invalid#rx1-" + String(repeating: "4", count: 64))
        let recording = Data(repeating: 1, count: 960000)
        let turn = try link.recording(recording)
        XCTAssertEqual(turn.packet.count, recording.count + 40)
        XCTAssertEqual(turn.voice, true)
        XCTAssertNil(link.draft(for: turn))
        let retry = try JSONDecoder().decode(VoiceLink.Turn.self, from: JSONEncoder().encode(turn))
        XCTAssertEqual(turn.packet, retry.packet)
        XCTAssertEqual(retry.voice, true)
        XCTAssertThrowsError(try link.recording(Data()))
        XCTAssertThrowsError(try link.recording(recording.dropLast()))
        XCTAssertThrowsError(try link.recording(recording + Data([0, 0])))
        XCTAssertNil(try link.request("Hello").voice)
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

    @MainActor func testPhoneLayout() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 375, height: 812))
        XCTAssertNotNil(Connection.buildDescription.range(
            of: #"^[0-9]+\.[0-9]+\.[0-9]+ \([0-9]+\.[0-9]+\.[0-9]+\) · [0-9a-f]{12}$"#,
            options: .regularExpression))
        for secure in [false, true] {
            let result = try await browser.callAsyncJavaScript("""
                document.body.innerHTML = `<div id="address"><input id="url" readonly></div>
                    <button id="generalNav">General</button><main id="generalPage"><div class="settings-content"></div></main>
                    <input id="code"><label><input type="file" id="attach"></label><div id="attachment" hidden></div><main id="chat"><header><div id="shortcuts"></div></header></main>`;
                const location = {protocol: scheme};
                \(Connection.phoneLayout)
                const address = document.querySelector('#address');
                const hidden = !address.getClientRects().length;
                document.querySelector('#url').readOnly = false;
                const add = document.querySelector('[aria-label="From iPhone"]');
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

    @MainActor func testSidebarSwipe() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 800))
        let result = try await browser.callAsyncJavaScript("""
            document.head.innerHTML = '<meta name="viewport" content="width=device-width">';
            document.body.innerHTML = `<button id="sidebarToggle" aria-expanded="false">Menu</button>
                <main id="chat">Conversation</main><dialog>Search</dialog>`;
            \(Connection.phoneLayout)
            const toggle = document.querySelector('#sidebarToggle');
            let clicks = 0;
            toggle.onclick = () => { clicks++; toggle.setAttribute('aria-expanded', 'true'); };
            function swipe(x, dx, dy, end = 'touchend') {
                const point = (clientX, clientY) => ({clientX, clientY});
                const send = (type, touches, changedTouches) => chat.dispatchEvent(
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
            return [before, clicks];
            """, arguments: [:], in: nil, contentWorld: .defaultClient)
        XCTAssertEqual(result as? [Int], [0, 1])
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
