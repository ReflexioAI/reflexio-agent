import Combine
import CoreLocation
import Network
import UniformTypeIdentifiers
import SwiftUI
import WebKit
#if SNAPSHOT_WIDGET
import WidgetKit
#endif

struct Server: Equatable {
    let url: URL
    static let owner = Server(ownerURL: URL(string: "https://relay.reflexio.ai:9443")!)
    private init(ownerURL: URL) { self.url = ownerURL }
    var secure: Bool { url.scheme == "https" }

    init?(_ input: String) {
        let raw = input.trimmingCharacters(in: .whitespacesAndNewlines)
        let address = raw.contains("://") ? raw : "http://" + raw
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
            (self == .owner ? ["/owner", "/", ""] : ["/pair", "/", ""]).contains(destination.path)
    }
}

struct PairingLink {
    let server: Server
    let invitation: String

    init?(_ url: URL) {
        let parts = url.absoluteString.components(separatedBy: "/pair#invite=")
        guard parts.count == 2, let server = Server(parts[0]),
              server.url.absoluteString == parts[0] else { return nil }
        let token = parts[1]
        guard token.wholeMatch(of: /[0-9]{6}\.[A-Za-z0-9_-]{32}/) != nil else { return nil }
        self.server = server
        self.invitation = token
    }
}

@MainActor
final class Connection: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    let server: Server
    let browser: WKWebView
    let macLogin = MacLogin()
    let microphone = UIButton(type: .system)
    @Published var composerFrame = CGRect.zero
    @Published var dictating = false
    @Published var confirmDisconnect = false
    @Published var notice: String?
    @Published var pushEnabled = false
    @Published var phoneAlert: PhoneAlert?
    @Published var importing = false
    @Published var permissions = false
    @Published var ready = false
    @Published var loading = true
    @Published var failure: String?
    private let retired = NSHashTable<WKNavigation>.weakObjects()
    private var activeNavigation: WKNavigation? {
        willSet { if let activeNavigation { retired.add(activeNavigation) } }
    }
    private var deadline: Task<Void, Never>?
    private let monitor = NWPathMonitor()
    @Published private var reachable: Bool?
    var offline: Bool { reachable == false }
    var recovering: Bool { failures > 0 }
    private var terminations: [ContinuousClock.Instant] = []
    private var foreground = false
    private var retry: Task<Void, Never>?
    @Published private var failures = 0
    private var outage = Date()

    // Native recovery is needed when no live page can reconnect itself.
    // Once loaded, let the page keep the current chat and its unsent work.
    func observeNetwork() {
        monitor.pathUpdateHandler = { [weak self] path in
            let available = path.status != .unsatisfied
            Task { @MainActor in self?.networkChanged(available) }
        }
        monitor.start(queue: .main)
    }

    deinit { monitor.cancel() }

    func networkChanged(_ available: Bool) {
        reachable = available
        retry?.cancel()
        if !available { return }
        if foreground && ready {
            browser.evaluateJavaScript("window.dispatchEvent(new Event('reflexio-network'))")
        }
        recover()
    }

    func setForeground(_ active: Bool) {
        foreground = active
        if active {
            recover()
            refreshCityPermission()
        } else { retry?.cancel() }
    }

    // The LAN web view is ephemeral. Persist the choice for this server only,
    // never the fix or the city. Reading authorization does not prompt.
    fileprivate var cityPreference: String { "chatCity." + server.url.absoluteString }

    static func locationState(_ status: CLAuthorizationStatus) -> String {
        switch status {
        case .authorizedAlways: return "always"
        case .authorizedWhenInUse: return "inUse"
        case .notDetermined: return "prompt"
        case .restricted: return "restricted"
        default: return "denied"
        }
    }

    fileprivate func refreshCityPermission() {
        guard ready, let url = browser.url, server.permits(url), url.path != "/owner" else { return }
        browser.callAsyncJavaScript("""
            const root = document.documentElement;
            root.dataset.locationState = systemState;
            root.dataset.cityChoice = choice;
            document.dispatchEvent(new Event('reflexio-location'));
            """, arguments: [
                "systemState": Self.locationState(CLLocationManager().authorizationStatus),
                "choice": UserDefaults.standard.string(forKey: cityPreference) ?? "auto"
            ], in: nil, in: .defaultClient) { _ in }
    }

    private func recover() {
        if foreground, reachable != false, failures > 0, failure != nil {
            resumeOwner()
        }
    }

    private static let timeoutMessage = String(localized: "The server took too long to load.")

    init(_ server: Server) {
        self.server = server
        let config = WKWebViewConfiguration()
        // Honor playsinline on chat clips and keep WebKit's user gesture policy.
        config.allowsInlineMediaPlayback = true
        config.websiteDataStore = server == .owner ? .default() : .nonPersistent()
        // Seed the chat preference before its first render, without persisting the paired session.
        // LAN web views have ephemeral storage. Keep only the per-server alert installation
        // across connections. Pairing, workspace grants and push tokens stay independent.
        let name = "alertInstallation." + server.url.absoluteString
        let installation = UserDefaults.standard.string(forKey: name) ??
            (UUID().uuidString + UUID().uuidString).replacingOccurrences(of: "-", with: "").lowercased()
        UserDefaults.standard.set(installation, forKey: name)
        let showUsage = UserDefaults.standard.bool(forKey: "showUsageBar")
        config.userContentController.addUserScript(WKUserScript(
            source: "if (localStorage.showUsageBar == null) localStorage.showUsageBar = '\(showUsage)';",
            injectionTime: .atDocumentStart, forMainFrameOnly: true, in: .defaultClient))
        config.userContentController.addUserScript(WKUserScript(
            source: "document.documentElement.dataset.alertInstall = '\(installation)';" + Self.phoneLayout,
            injectionTime: .atDocumentEnd,
            forMainFrameOnly: true, in: .defaultClient))
        #if SNAPSHOT_WIDGET
        config.userContentController.addUserScript(WKUserScript(
            source: """
            document.documentElement.dataset.snapshotWidget = "true";
            document.addEventListener("click", event => {
                const target = event.target.closest?.("button[data-widget-snapshot]");
                if (target && event.isTrusted) {
                    window.webkit.messageHandlers.phoneActions.postMessage({snapshot: target.dataset.widgetSnapshot});
                }
            }, true);
            """, injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: .defaultClient))
        #endif
        browser = WKWebView(frame: .zero, configuration: config)
        super.init()
        if server == .owner {
            macLogin.connection = self
            config.userContentController.addScriptMessageHandler(macLogin, contentWorld: .page, name: "macLogin")
        }
        installMicrophone()
        config.userContentController.add(PhoneActions(self), contentWorld: .defaultClient, name: "phoneActions")
        browser.navigationDelegate = self
        browser.uiDelegate = self
    }

    // Keep the browser layout unchanged outside the app.
    static let phoneStyles: String = {
        guard let url = Bundle.main.url(forResource: "Phone", withExtension: "css") else { return "" }
        return (try? String(contentsOf: url, encoding: .utf8)) ?? ""
    }()

    static let buildDescription: String = {
        let info = Bundle.main.infoDictionary
        guard let version = info?["CFBundleShortVersionString"] as? String,
              let build = info?["CFBundleVersion"] as? String,
              let revision = info?["ReflexioRevision"] as? String else { return "" }
        return "\(version) (\(build)) · \(revision.prefix(12))"
    }()

    static let phoneLayout = """
        const style = document.createElement("style");
        style.textContent = `\(phoneStyles)`;
        document.head.append(style);
        const search = document.querySelector('#openSearch');
        const host = document.querySelector('#agentHost');
        if (search && host) search.after(host);
        // A delayed transcription must not outlive a trip to the app switcher.
        document.addEventListener('visibilitychange', () => {
            if (document.hidden) delete window.phoneDraft;
        });
        const chat = document.querySelector('#chat');
        const draft = chat?.querySelector('textarea');
        if (draft?.placeholder === 'Message reflexio agent') draft.placeholder = 'Message';
        // WebKit blurs the field before activating a tapped footer control.
        // Keep the expanded footer in place until the user leaves the composer.
        if (draft?.form) {
            const form = draft.form;
            draft.addEventListener('focus', () => form.classList.add('phone-editing'));
            const leave = event => {
                if (!form.contains(event.target)) form.classList.remove('phone-editing');
            };
            document.addEventListener('click', leave, true);
            document.addEventListener('focusin', leave);
        }
        // Reserve the same footer slot when WebKit cannot capture audio.
        // Keep the web recorder hidden. Only a native tap can start dictation.
        draft?.form?.querySelector('button[type=submit] svg path')?.setAttribute('d', 'M12 21V3m-8 8 8-8 8 8');
        const mic = draft?.form?.querySelector('#dictate');
        if (mic) {
            // Search and keyboard actions check the DOM flag, not the CSS.
            // Web recorder initialization may finish after the user script.
            const hideWebMic = () => { if (!mic.hidden) mic.hidden = true; };
            hideWebMic();
            new MutationObserver(hideWebMic).observe(mic, {attributeFilter: ['hidden']});
            const slot = document.createElement('span');
            slot.id = 'phoneMicSlot';
            slot.setAttribute('aria-hidden', 'true');
            mic.after(slot);
            let previous = '', pending = false;
            const position = () => {
                pending = false;
                const box = slot.getBoundingClientRect();
                const form = draft.form.getBoundingClientRect();
                const x = box.left + box.width / 2, y = box.top + box.height / 2;
                const view = window.visualViewport;
                const theme = document.documentElement.dataset.theme;
                const style = theme === 'dark' ? 2 : theme === 'light' ? 1 : 0;
                const point = box.width && box.height && document.elementFromPoint(x, y) === slot
                    ? [(x - view.offsetLeft) * view.scale, (y - view.offsetTop) * view.scale, style,
                       (form.left - view.offsetLeft) * view.scale, (form.top - view.offsetTop) * view.scale,
                       form.width * view.scale, form.height * view.scale] : [];
                if (previous === JSON.stringify(point)) return;
                previous = JSON.stringify(point);
                window.webkit.messageHandlers.phoneActions.postMessage(point);
            };
            const schedule = () => {
                if (!pending) requestAnimationFrame(position);
                pending = true;
            };
            new MutationObserver(schedule).observe(document.body, {subtree: true, attributes: true, childList: true});
            new MutationObserver(schedule).observe(document.documentElement, {attributeFilter: ['data-theme']});
            new ResizeObserver(schedule).observe(draft.form);
            for (const target of [window, window.visualViewport]) {
                target.addEventListener('resize', schedule);
                target.addEventListener('scroll', schedule);
            }
            // On short screens the empty chat can scroll the form itself.
            chat.addEventListener('scroll', schedule);
            draft.addEventListener('input', schedule);
            document.addEventListener('transitionend', schedule);
            schedule();
        }
        const disconnect = () => { location.href = 'reflexio-client://switch'; };
        document.querySelector('#switchAgent')?.addEventListener('click', event => {
            event.stopImmediatePropagation();
            disconnect();
        }, true);
        document.querySelector('#showUsageBar')?.addEventListener('change', event => {
            if (event.isTrusted) window.webkit.messageHandlers.phoneActions.postMessage(
                event.target.checked ? 'usageOn' : 'usageOff');
        });
        const permissions = () => window.webkit.messageHandlers.phoneActions.postMessage('permissions');
        document.documentElement.setAttribute('data-phone-layout', '');
        document.documentElement.setAttribute('data-phone-alerts', '');
        const sendCity = choice => window.webkit.messageHandlers.phoneActions.postMessage({cityChoice: choice});
        let pendingCity = '';
        document.addEventListener('change', event => {
            if (event.isTrusted && event.target.id === 'phoneCityMode') {
                pendingCity = '';
                sendCity(event.target.value);
            }
        }, true);
        document.addEventListener('click', event => {
            if (!event.isTrusted) return;
            const button = event.target.closest?.('button');
            if (button?.id === 'phoneCitySettings') window.webkit.messageHandlers.phoneActions.postMessage('locationSettings');
            if (button?.id === 'forgetPhoneCity') {
                pendingCity = '';
                sendCity('auto');
            }
            if (button?.dataset.rememberCity) pendingCity = button.dataset.rememberCity;
        }, true);
        document.addEventListener('reflexio-city-shared', () => {
            if (pendingCity && pendingCity === document.documentElement.dataset.cityChoice) sendCity(pendingCity);
            pendingCity = '';
        });
        document.addEventListener('reflexio-check-location', () => {
            window.webkit.messageHandlers.phoneActions.postMessage('locationStatus');
        });
        // Only the isolated script can register a real send and consume it
        // once. Loading a transcript or clicking a task never arms an alert.
        const alertSends = new Set();
        const armAlert = event => {
            if (!event.isTrusted) return;
            if (event.type === 'click' ? !event.target.closest?.('#chat button[type=submit]')
                : event.key !== 'Enter' || event.shiftKey || event.isComposing || event.target !== draft) return;
            const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2,'0')).join('');
            alertSends.add(key);
            document.documentElement.dataset.alertRequest = key;
            setTimeout(() => {
                if (document.documentElement.dataset.alertRequest === key) delete document.documentElement.dataset.alertRequest;
            }, 0);
            setTimeout(() => alertSends.delete(key), 180000);
        };
        document.addEventListener('click', armAlert, true);
        document.addEventListener('keydown', armAlert, true);
        document.addEventListener('reflexio-schedule-alert', () => {
            const data = JSON.parse(document.documentElement.dataset.scheduleAlert || '{}');
            if (data.action === 'set' && alertSends.delete(data.handoff)) {
                window.webkit.messageHandlers.phoneActions.postMessage(data);
            }
        });
        document.addEventListener('click', event => {
            const button = event.target.closest?.('button[data-phone-alert]');
            if (event.isTrusted && button) {
                const data = JSON.parse(button.dataset.phoneAlert);
                delete data.handoff;
                window.webkit.messageHandlers.phoneActions.postMessage(data);
            }
        });
        const assistance = document.querySelector('#assistancePhone');
        if (assistance) {
            assistance.dataset.native = 'true';
            assistance.addEventListener('click', event => { if (event.isTrusted) permissions(); });
        }
        const general = document.querySelector('#generalNav') || document.querySelector('#switchAgent');
        if (general) {
            const button = document.createElement('button');
            button.type = 'button';
            button.id = 'phonePermissions';
            const icon = document.querySelector('#macPermissionsNav svg');
            if (icon) button.append(icon.cloneNode(true));
            button.append('Permissions');
            button.onclick = event => { if (event.isTrusted) permissions(); };
            general.after(button);
            const alerts = document.createElement('button');
            alerts.type = 'button';
            alerts.textContent = 'Alarms & reminders';
            alerts.onclick = event => { if (event.isTrusted) window.webkit.messageHandlers.phoneActions.postMessage('alerts'); };
            button.after(alerts);
        }
        // Use the host's drawer action, preserving the current workspace and its selection.
        const drawerToggle = document.querySelector('#sidebarToggle');
        if (drawerToggle) {
            let start;
            const blocked = pane => !matchMedia('(max-width: 700px)').matches ||
                !pane.getClientRects().length || drawerToggle.getAttribute('aria-expanded') !== 'false' ||
                document.querySelector('dialog[open], :popover-open, #modelPicker[open]');
            document.addEventListener('touchstart', event => {
                start = null;
                const point = event.touches[0];
                if (event.touches.length !== 1 || point.clientX > 24) return;
                const pane = event.target.closest('#chat, #tasks, #notesPage');
                if (!pane || blocked(pane) || event.target.isContentEditable || event.target.closest(
                    'input, textarea, select, [draggable=true], [data-layout=board], .time-grid'
                )) return;
                start = {point, pane};
            }, {passive: true});
            document.addEventListener('touchcancel', () => { start = null; }, {passive: true});
            document.addEventListener('touchend', event => {
                const from = start;
                start = null;
                if (!from || event.touches.length || blocked(from.pane)) return;
                const to = event.changedTouches[0];
                const dx = to.clientX - from.point.clientX;
                if (dx >= 48 && dx > Math.abs(to.clientY - from.point.clientY) * 1.5) drawerToggle.click();
            }, {passive: true});
        }
        const shortcuts = document.querySelector('#chat > header #shortcuts');
        function plusIcon() {
            const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
            svg.setAttribute('viewBox', '0 0 24 24');
            svg.setAttribute('aria-hidden', 'true');
            svg.classList.add('phone-plus');
            const path = document.createElementNS(svg.namespaceURI, 'path');
            path.setAttribute('d', 'M12 3v18M3 12h18');
            path.setAttribute('stroke', 'currentColor');
            path.setAttribute('stroke-width', '2');
            path.setAttribute('stroke-linecap', 'round');
            svg.append(path);
            return svg;
        }
        function action(label, onTap) {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'phone-action';
            button.setAttribute('aria-label', label);
            button.append(plusIcon());
            button.onclick = event => { if (event.isTrusted) onTap(); };
            const footer = document.querySelector('#chat form footer');
            if (footer) footer.prepend(button);
            else shortcuts.append(button);
            return button;
        }
        if (shortcuts) {
            if (location.protocol === 'https:') {
                const add = action('From iPhone', () => window.webkit.messageHandlers.phoneActions.postMessage('import'));
                const blockers = document.querySelectorAll('#runActivity, #attachment, #voiceBar');
                const update = () => { add.disabled = Array.from(blockers).some(item => !item.hidden); };
                const observer = new MutationObserver(update);
                for (const item of blockers) observer.observe(item, {attributeFilter: ['hidden']});
                update();
            } else if (document.querySelector('#attach')) {
                // Keep the standard WebKit file picker on unencrypted connections.
                const label = document.querySelector('#attach').closest('label');
                if (label) {
                    label.classList.add('phone-file');
                    label.prepend(plusIcon());
                }
            } else {
                action('iPhone access requires HTTPS', permissions);
            }
        }
        const settings = document.querySelector('#generalPage .settings-content') || document.querySelector('#hostDetails');
        if (settings) {
            const exit = document.createElement('button');
            exit.type = 'button';
            exit.id = 'phoneDisconnect';
            exit.textContent = 'Disconnect from server';
            exit.onclick = event => { if (event.isTrusted) disconnect(); };
            settings.append(exit);
            const about = document.createElement('details');
            about.className = 'settings-card';
            const summary = document.createElement('summary');
            summary.textContent = 'About Reflexio for iPhone';
            about.append(summary, "\(buildDescription)");
            settings.append(about);
        }
        """

    func cancelOwnerConnection() {
        guard server == .owner, loading || recovering else { return }
        fail(String(localized: "Connection cancelled."))
        browser.stopLoading()
    }

    func resumeOwner() {
        guard server == .owner else { return }
        failure = nil
        let url = server.url.appendingPathComponent("owner")
        guard let navigation = browser.load(URLRequest(url: url, timeoutInterval: 20)) else {
            fail(String(localized: "Couldn’t connect to Reflexio."))
            return
        }
        begin(navigation)
    }

    func connect(invitation: String) {
        var destination = URLComponents(url: server.url.appendingPathComponent("pair"), resolvingAgainstBaseURL: false)
        destination?.fragment = "invite=" + invitation
        guard let url = destination?.url,
              let navigation = browser.load(URLRequest(url: url, timeoutInterval: 20)) else {
            fail(String(localized: "Couldn’t open the pairing page."))
            return
        }
        begin(navigation)
    }

    func begin(_ navigation: WKNavigation, timeout: Duration = .seconds(20)) {
        if activeNavigation === navigation || retired.contains(navigation) { return }
        deadline?.cancel()
        retry?.cancel()
        activeNavigation = navigation
        failure = nil
        loading = true
        ready = false
        dictating = false
        microphone.isHidden = true
        // URLRequest's timeout alone doesn't cover a stalled page or missing delegate callback.
        deadline = Task { [weak self] in
            do { try await Task.sleep(for: timeout) } catch { return }
            guard let self, self.activeNavigation === navigation else { return }
            self.fail(Self.timeoutMessage, transient: true)
            self.browser.stopLoading()
        }
    }

    private func finishLoading() {
        deadline?.cancel()
        deadline = nil
        activeNavigation = nil
        loading = false
    }

    private func fail(_ message: String, transient: Bool = false) {
        finishLoading()
        ready = false
        dictating = false
        microphone.isHidden = true
        failure = message
        retry?.cancel()
        guard transient, server == .owner else { failures = 0; return }
        if failures == 0 { outage = Date() }
        failures += 1
        guard foreground, reachable != false else { return }
        let age = Date().timeIntervalSince(outage)
        let seconds = age >= 1800 ? 300 : age >= 300 ? 120 : min(30, 1 << min(5, failures - 1))
        retry = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(Double(seconds) * Double.random(in: 0.9...1.1))) }
            catch { return }
            self?.recover()
        }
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
                notice = String(localized: "To change servers, use Disconnect from server in General or the server menu.")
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
        macLogin.close()
        // A replacement can start after WebKit reports the previous load as canceled.
        if let navigation { begin(navigation) }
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
            let status = (response.response as? HTTPURLResponse)?.statusCode ?? 0
            fail(String(localized: "The server did not return a Reflexio page."), transient: [502, 503, 504].contains(status))
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let navigation, navigation === activeNavigation else { return }
        guard let url = webView.url, server.permits(url) else {
            finishLoading()
            return
        }
        if url.path == "/owner" {
            // The owner page resumes asynchronously after didFinish. Keep the cover
            // until it navigates to chat or needs an explicit passkey / retry tap.
            webView.callAsyncJavaScript(Self.waitForSignIn, arguments: [:], in: nil, in: .page) { [weak self] result in
                guard let self, navigation === self.activeNavigation else { return }
                guard (try? result.get()) as? Bool == true else {
                    self.fail(String(localized: "Couldn’t load sign-in. Try again."))
                    return
                }
                self.failures = 0
                self.ready = true
                self.finishLoading()
            }
            return
        }
        let pairing = url.path == "/pair"
        let check = pairing ? "document.querySelector('#code')?.readOnly === true"
            : "!!document.querySelector('#chat textarea') && !!document.querySelector('#phoneDisconnect')"
        webView.evaluateJavaScript(check) { [weak self] found, _ in
            guard let self, navigation === self.activeNavigation else { return }
            if pairing && found as? Bool != true {
                self.fail("On the computer running Reflexio, open Settings → Devices and scan a new QR code.")
                return
            }
            // Keep the native exit available on pairing and unfamiliar pages.
            self.failures = 0
            self.ready = !pairing && found as? Bool == true
            self.refreshCityPermission()
            self.finishLoading()
            if self.ready { Task { await self.flushAlerts() } }
        }
    }

    private static let waitForSignIn = """
        const button = document.getElementById("unlock");
        if (!button || typeof window.resumeOwner !== "function") return false;
        if (button.disabled) await new Promise(resolve => {
            const observer = new MutationObserver(() => {
                if (!button.disabled) { observer.disconnect(); resolve(); }
            });
            observer.observe(button, {attributeFilter: ["disabled"]});
        });
        return true;
        """

    func decision(_ action: String, id: String, revision: String, automatic: (String, PhoneAlert)? = nil) async throws {
        guard ready, let url = browser.url, server.permits(url) else { throw URLError(.notConnectedToInternet) }
        var args = ["action": action, "id": id, "revision": revision]
        if let (handoff, _) = automatic { args["handoff"] = handoff }
        let ok = try await browser.callAsyncJavaScript(
            "return await window.phoneAlertDecision(action,id,revision,typeof handoff === 'string' ? handoff : undefined)",
            arguments: args, in: nil, contentWorld: .page)
        if let (_, draft) = automatic {
            guard let data = ok as? [String: String], let current = PhoneAlert.proposal(data),
                  !current.cancelling, current.id == draft.id, current.revision == revision,
                  current.kind == draft.kind, current.title == draft.title, current.date == draft.date else {
                throw URLError(.badServerResponse)
            }
            return
        }
        guard ok as? Bool == true else { throw URLError(.badServerResponse) }
    }

    func scheduleRequestedAlert(_ draft: PhoneAlert, handoff: String) async {
        guard let revision = draft.revision, !draft.cancelling else { return }
        do {
            guard phoneAlert == nil, !dictating, !importing, !permissions else {
                throw PhoneAlert.Failure.busy
            }
            try await install(draft, handoff: handoff)
        } catch {
            guard ready, let url = browser.url, server.permits(url) else { return }
            _ = try? await browser.callAsyncJavaScript(
                "window.phoneAlertFailed(revision,reason)",
                arguments: ["revision": revision, "reason": error.localizedDescription],
                in: nil, contentWorld: .page)
        }
    }

    func flushAlerts() async {
        if !PhoneAlert.receipts.isEmpty { _ = try? await PhoneAlert.pending() }
        for (id, entry) in PhoneAlert.receipts where entry["origin"] == server.url.absoluteString {
            guard let action = entry["action"], let revision = entry["revision"] else { continue }
            do {
                try await decision(action, id: id.lowercased(), revision: revision)
                guard PhoneAlert.receipts[id] == entry else { continue }
                if action == "removed" || entry["cancel"] == "1" {
                    PhoneAlert.receipts[id] = nil
                } else {
                    PhoneAlert.receipts[id]?.removeValue(forKey: "action")
                }
            } catch { /* Try again on reconnect. The OS schedule survives a missed reply. */ }
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) {
        webViewFailed(navigation, error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        webViewFailed(navigation, error)
    }

    private func webViewFailed(_ navigation: WKNavigation?, _ error: Error) {
        guard let navigation, navigation === activeNavigation else { return }
        let code = (error as? URLError)?.code
        let temporary: [URLError.Code] = [.notConnectedToInternet, .networkConnectionLost, .cannotConnectToHost,
                                          .cannotFindHost, .dnsLookupFailed, .timedOut]
        fail(code == .timedOut ? Self.timeoutMessage : error.localizedDescription,
             transient: code.map(temporary.contains) ?? false)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard webView === browser, failure == nil else { return }
        macLogin.close()
        // Sign-in can finish successfully before chat crashes again. Keep this
        // separate from network backoff, which resets on successful navigation.
        let now = ContinuousClock.now
        terminations.removeAll { $0.duration(to: now) >= .seconds(60) }
        let automatic = server == .owner && terminations.count < 2
        if automatic { terminations.append(now) }
        fail(String(localized: "Chat closed unexpectedly."), transient: automatic)
        if automatic && terminations.count == 1 { recover() }
    }

    // No handlers callable by page scripts. Stage through the
    // shared attachment input so size limits and the normal Send step apply.
    func prepareAttachment(_ data: Data? = nil, photo: Bool = false, filename: String? = nil) async throws {
        guard ready, server.secure, let url = browser.url, server.permits(url) else {
            throw ImportError.unavailable
        }
        try await Self.stage(data, photo: photo, filename: filename, in: browser)
    }

    static func stage(_ data: Data?, photo: Bool, filename: String? = nil, in browser: WKWebView) async throws {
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
                             "name": filename ?? (photo ? "Camera.jpg" : "iPhone.txt"),
                             "mime": filename.flatMap { UTType(filenameExtension: ($0 as NSString).pathExtension)?.preferredMIMEType } ?? (photo ? "image/jpeg" : "text/plain")],
            in: nil, contentWorld: .defaultClient)
        guard result as? Bool == true else { throw ImportError.busy }
    }
}

// Only the isolated user script can request the native picker. Never
// expose records to the page until the user confirms the reviewed copy.
@MainActor
private final class PhoneActions: NSObject, WKScriptMessageHandler {
    weak var connection: Connection?

    init(_ connection: Connection) { self.connection = connection }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, let connection,
              let url = connection.browser.url, connection.server.permits(url), url.path != "/pair", url.path != "/owner" else { return }
        if let position = message.body as? [Double] {
            connection.positionMicrophone(position)
            return
        }
        if let data = message.body as? [String: String], connection.ready {
            if let choice = data["cityChoice"] {
                guard ["auto", "ask", "block"].contains(choice) ||
                    choice.wholeMatch(of: /[a-f0-9]{64}/) != nil else { return }
                UserDefaults.standard.set(choice, forKey: connection.cityPreference)
                connection.refreshCityPermission()
                return
            }
            #if SNAPSHOT_WIDGET
            if let text = data["snapshot"] {
                guard !text.isEmpty, text.count <= 200,
                      let host = connection.browser.window?.rootViewController,
                      host.presentedViewController == nil else { return }
                let prompt = UIAlertController(title: "Show on your Home Screen for six hours?",
                                               message: text, preferredStyle: .alert)
                guard let store = SavedSnapshot.group else { return }
                prompt.addAction(UIAlertAction(title: "Show snapshot", style: .default) { _ in
                    guard connection.ready, connection.browser.url == url else { return }
                    SavedSnapshot(text: text, date: .now).write(to: store)
                    WidgetCenter.shared.reloadTimelines(ofKind: "Snapshot")
                })
                if store.object(forKey: "snapshot") != nil {
                    prompt.addAction(UIAlertAction(title: "Clear previous snapshot", style: .destructive) { _ in
                        SavedSnapshot.clear(store)
                        WidgetCenter.shared.reloadTimelines(ofKind: "Snapshot")
                    })
                }
                prompt.addAction(UIAlertAction(title: "Cancel", style: .cancel))
                host.present(prompt, animated: true)
                return
            }
            #endif
            if let proposal = PhoneAlert.proposal(data) {
                if let handoff = data["handoff"] {
                    Task { await connection.scheduleRequestedAlert(proposal, handoff: handoff) }
                } else if connection.phoneAlert == nil, !connection.dictating, !connection.importing, !connection.permissions {
                    connection.phoneAlert = proposal
                }
            } else {
                connection.notice = "Check the date and time. This time may not exist in your time zone."
            }
            return
        }
        guard connection.phoneAlert == nil, !connection.dictating, let action = message.body as? String else { return }
        if action == "usageOn" || action == "usageOff" {
            UserDefaults.standard.set(action == "usageOn", forKey: "showUsageBar")
            return
        }
        guard connection.ready, !connection.importing, !connection.permissions else { return }
        if action == "locationStatus" {
            connection.refreshCityPermission()
            return
        }
        if action == "locationSettings", let settings = URL(string: UIApplication.openSettingsURLString) {
            UIApplication.shared.open(settings)
            return
        }
        if action == "alerts" {
            connection.phoneAlert = PhoneAlert()
            return
        }
        if action == "permissions" {
            connection.permissions = true
            return
        }
        guard action == "import" else { return }
        Task {
            do {
                try await connection.prepareAttachment()
                connection.importing = true
            } catch {
                connection.notice = error.localizedDescription
            }
        }
    }
}

struct ChatBrowser: UIViewRepresentable {
    let connection: Connection
    func makeUIView(context: Context) -> WKWebView { connection.browser }
    func updateUIView(_ view: WKWebView, context: Context) {}
}
