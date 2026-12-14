import XCTest
import WebKit
@testable import Reflexio

final class ReflexioTests: XCTestCase {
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

    @MainActor func testPhoneLayout() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 375, height: 812))
        for secure in [false, true] {
            let result = try await browser.callAsyncJavaScript("""
                document.body.innerHTML = `<div id="address"><input id="url" readonly></div>
                    <input id="code"><div id="attachment" hidden></div><main id="chat"><header><div id="shortcuts"></div></header></main>`;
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
                        !!document.querySelector('#phoneDisconnect'), enabled, add?.disabled === true];
                """, arguments: ["scheme": secure ? "https:" : "http:"], in: nil, contentWorld: .defaultClient)
            XCTAssertEqual(result as? [Bool], [true, true, true, true, secure, secure])
        }
    }

    @MainActor func testSidebarSwipe() async throws {
        let browser = WKWebView(frame: CGRect(x: 0, y: 0, width: 390, height: 800))
        _ = try await browser.evaluateJavaScript("""
            document.head.innerHTML = '<meta name="viewport" content="width=device-width">';
            document.body.innerHTML = `<button id="sidebarToggle" aria-expanded="false">Menu</button>
                <main id="chat">Conversation</main><dialog>Search</dialog>`;
            const toggle = document.querySelector('#sidebarToggle');
            let clicks = 0;
            toggle.addEventListener('click', () => { clicks++; toggle.setAttribute('aria-expanded', 'true'); });
            """)
        let swipe = CGPoint(x: 90, y: 8)
        for move in [CGPoint(x: 10, y: 0), CGPoint(x: 70, y: 120), CGPoint(x: -90, y: 0)] {
            try await Connection.revealSidebar(in: browser, translation: move)
        }
        _ = try await browser.evaluateJavaScript("document.querySelector('dialog').open = true")
        try await Connection.revealSidebar(in: browser, translation: swipe)
        _ = try await browser.evaluateJavaScript("document.querySelector('dialog').open = false; document.querySelector('#chat').hidden = true")
        try await Connection.revealSidebar(in: browser, translation: swipe)
        let before = try await browser.evaluateJavaScript("clicks")
        XCTAssertEqual(before as? Int, 0)

        _ = try await browser.evaluateJavaScript("document.querySelector('#chat').hidden = false")
        try await Connection.revealSidebar(in: browser, translation: swipe)
        try await Connection.revealSidebar(in: browser, translation: swipe)
        let after = try await browser.evaluateJavaScript("clicks")
        XCTAssertEqual(after as? Int, 1)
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
    }

    func testBoundedImport() throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        try Data("name,value\nexample,1".utf8).write(to: url)
        XCTAssertEqual(try Records.csv(url), "name,value\nexample,1")
        for data in [Data([0]), Data([255]), Data(repeating: 65, count: 16_001)] {
            try data.write(to: url)
            XCTAssertThrowsError(try Records.csv(url))
        }
    }

    @MainActor func testCameraScalesPhoto() throws {
        let image = UIGraphicsImageRenderer(size: CGSize(width: 1800, height: 100)).image {
            $0.fill(CGRect(x: 0, y: 0, width: 1800, height: 100))
        }
        let data = try XCTUnwrap(Camera.jpeg(image))
        XCTAssertLessThanOrEqual(data.count, 1_000_000)
        XCTAssertLessThanOrEqual(try XCTUnwrap(UIImage(data: data)).size.width, 1600)
    }
}
