import SwiftUI
import WebKit

struct Server: Equatable {
    let url: URL
    var secure: Bool { url.scheme == "https" }

    init?(_ input: String) {
        let address = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let parts = URLComponents(string: address),
              let scheme = parts.scheme, ["http", "https"].contains(scheme),
              let host = parts.host, let port = parts.port, (1...65535).contains(port),
              address == "\(scheme)://\(host):\(port)" || address == "\(scheme)://\(host):\(port)/",
              let url = URL(string: "\(scheme)://\(host):\(port)") else { return nil }
        let bytes = host.components(separatedBy: ".").compactMap(UInt8.init)
        guard bytes.count == 4, bytes.map({ String($0) }).joined(separator: ".") == host,
              bytes[0] == 10 || (bytes[0] == 172 && (16...31).contains(bytes[1]))
                || (bytes[0] == 192 && bytes[1] == 168) else { return nil }
        self.url = url
    }

    func matchesPort(_ port: Int?) -> Bool {
        (port ?? (secure ? 443 : 80)) == url.port
    }

    func permits(_ destination: URL) -> Bool {
        destination.scheme == url.scheme && destination.host == url.host &&
            matchesPort(destination.port) && destination.user == nil && destination.password == nil &&
            ["/pair", "/", ""].contains(destination.path)
    }
}

@MainActor
final class Connection: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    let server: Server
    let browser: WKWebView
    @Published var confirmDisconnect = false
    @Published var notice: String?
    @Published var ready = false
    @Published var loading = true
    @Published var failure: String?

    init(_ server: Server) {
        self.server = server
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        // Blob downloads need a Files destination, which this client lacks.
        config.userContentController.addUserScript(WKUserScript(source: """
            const style = document.createElement("style");
            style.textContent = '#exportTasks, [data-code="download"] { display: none !important; }';
            document.head.append(style);
            document.querySelector('#switchAgent')?.addEventListener('click', event => {
                event.stopImmediatePropagation();
                location.href = 'reflexio-client://switch';
            }, true);
            """, injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: .defaultClient))
        browser = WKWebView(frame: .zero, configuration: config)
        super.init()
        browser.navigationDelegate = self
        browser.uiDelegate = self
        connect()
    }

    func connect() {
        failure = nil
        loading = true
        ready = false
        browser.load(URLRequest(url: server.url.appendingPathComponent("pair"), timeoutInterval: 20))
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if action.targetFrame?.isMainFrame == false {
            decisionHandler(.allow)
            return
        }
        guard action.targetFrame != nil, let url = action.request.url, server.permits(url) else {
            decisionHandler(.cancel)
            if action.sourceFrame.isMainFrame, action.request.url?.absoluteString == "reflexio-client://switch" {
                confirmDisconnect = true
            } else if action.navigationType == .linkActivated, action.sourceFrame.isMainFrame,
               let target = action.request.url, ["https", "http"].contains(target.scheme ?? "") {
                UIApplication.shared.open(target)
            } else if action.targetFrame?.isMainFrame == true {
                notice = String(localized: "To change servers, disconnect using × and enter the new address.")
            }
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        if frame.isMainFrame { notice = message }
        completionHandler()
    }

    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        let trusted = ready && server.secure && frame.isMainFrame && origin.protocol == "https"
            && origin.host == server.url.host && server.matchesPort(origin.port == 0 ? nil : origin.port)
        decisionHandler(trusted && type == .microphone ? .prompt : .deny)
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        ready = false
        loading = true
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        guard response.isForMainFrame else {
            decisionHandler(.allow)
            return
        }
        guard let http = response.response as? HTTPURLResponse,
              let url = http.url, server.permits(url), (200...299).contains(http.statusCode),
              http.mimeType == "text/html" else {
            ready = false
            loading = false
            failure = String(localized: "The server did not return a Reflexio page. Check the address.")
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        loading = false
        guard let url = webView.url, server.permits(url) else { return }
        ready = url.path != "/pair"
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { failure = error.localizedDescription }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        failure = error.localizedDescription
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        failure = String(localized: "Chat closed unexpectedly. Connect again.")
    }

    // One way only. No handlers callable by page scripts. Stage through the
    // shared attachment input so size limits and the normal Send step apply.
    func prepareAttachment(_ data: Data? = nil, photo: Bool = false) async throws {
        guard ready, server.secure, let url = browser.url, server.permits(url) else {
            throw ImportError.unavailable
        }
        try await Self.stage(data, photo: photo, in: browser)
    }

    static func stage(_ data: Data?, photo: Bool, in browser: WKWebView) async throws {
        let result = try await browser.callAsyncJavaScript("""
            const input = document.querySelector('#attach');
            if (!input || !document.querySelector('#runActivity')?.hidden ||
                document.querySelector('dialog[open], :popover-open, #modelPicker[open], #voiceBar:not([hidden])') ||
                (matchMedia('(max-width: 700px)').matches && document.querySelector('#sidebar:not([hidden])')) ||
                !document.querySelector('#attachment')?.hidden ||
                !document.querySelector('#chat textarea')?.getClientRects().length) return false;
            // The isolated WebKit world is discarded on navigation. The shared
            // chat also updates session when a deleted conversation is reset.
            const session = location.protocol === 'about:' ? '' : localStorage.session || '';
            if (!encoded) {
                window.reviewedSession = session;
                return true;
            }
            if (window.reviewedSession !== session) return false;
            const bytes = Uint8Array.from(atob(encoded), ch => ch.charCodeAt(0));
            const transfer = new DataTransfer();
            transfer.items.add(new File([bytes], name, {type: mime}));
            input.files = transfer.files;
            input.dispatchEvent(new Event('change', {bubbles: true}));
            return !document.querySelector("#attachment").hidden;
            """, arguments: ["encoded": data?.base64EncodedString() ?? "",
                             "name": photo ? "Camera.jpg" : "iPhone.txt",
                             "mime": photo ? "image/jpeg" : "text/plain"],
            in: nil, contentWorld: .defaultClient)
        guard result as? Bool == true else { throw ImportError.busy }
    }
}

struct ChatBrowser: UIViewRepresentable {
    let connection: Connection
    func makeUIView(context: Context) -> WKWebView { connection.browser }
    func updateUIView(_ view: WKWebView, context: Context) {}
}
