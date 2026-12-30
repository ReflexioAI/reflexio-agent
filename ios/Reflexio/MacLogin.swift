import LocalAuthentication
import Security
import WebKit

protocol MacPasswordStore {
    func forget() -> Bool
    func save(_ password: String, scope: String) -> Bool
    func has(_ scope: String) -> Bool
    func read(_ scope: String, context: LAContext) async -> String?
}

// A single device-bound entry for the owner connection. Grant rotation makes
// the old entry unreachable, even with the same server and Mac short name.
struct MacPassword: MacPasswordStore {
    let service: String
    init(service: String = "ai.reflexio.iphone.screen-sharing") { self.service = service }
    private var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service]
    }
    func forget() -> Bool {
        let status = SecItemDelete(query as CFDictionary)
        return status == errSecSuccess || status == errSecItemNotFound
    }
    func save(_ password: String, scope: String) -> Bool {
        guard !password.isEmpty,
              let acl = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly,
                                                        .userPresence, nil) else { return false }
        var item = query
        item[kSecAttrAccessControl as String] = acl
        item[kSecAttrAccount as String] = scope
        item[kSecValueData as String] = Data(password.utf8)
        return forget() && SecItemAdd(item as CFDictionary, nil) == errSecSuccess
    }
    func has(_ scope: String) -> Bool {
        var item = query
        item[kSecAttrAccount as String] = scope
        item[kSecReturnAttributes as String] = true
        let context = LAContext()
        context.interactionNotAllowed = true
        item[kSecUseAuthenticationContext as String] = context
        let status = SecItemCopyMatching(item as CFDictionary, nil)
        return status == errSecSuccess || status == errSecInteractionNotAllowed
    }
    func read(_ scope: String, context: LAContext) async -> String? {
        // Authenticate once using the system's biometric or passcode policy.
        // Reuse that context for the Keychain item without a second prompt.
        guard (try? await context.evaluatePolicy(.deviceOwnerAuthentication,
            localizedReason: context.localizedReason)) == true else { return nil }
        context.interactionNotAllowed = true
        return await Task.detached {
            var item = query
            item[kSecAttrAccount as String] = scope
            item[kSecReturnData as String] = true
            item[kSecUseAuthenticationContext as String] = context
            var result: CFTypeRef?
            guard SecItemCopyMatching(item as CFDictionary, &result) == errSecSuccess,
                  let data = result as? Data else { return nil }
            return String(data: data, encoding: .utf8)
        }.value
    }
}

// Only the bundled, nonpersistent WebView has the password handler. The
// server-supplied page receives the same opaque packet as the web viewer.
@MainActor
final class MacLogin: NSObject, WKScriptMessageHandlerWithReply, WKNavigationDelegate {
    weak var connection: Connection?
    private(set) var panel: WKWebView?
    private var lease: String?
    private var presentation = UUID()
    private var scope = ""
    private var reply: ((Any?, String?) -> Void)?
    private var authentication: LAContext?
    private var lastAutomaticLease: String?
    var password: MacPasswordStore = MacPassword()

    func close() {
        authentication?.invalidate()
        authentication = nil
        panel?.configuration.userContentController.removeScriptMessageHandler(forName: "credential", contentWorld: .page)
        panel?.removeFromSuperview()
        panel = nil
        lease = nil
        scope = ""
        form = [:]
        let completion = reply
        reply = nil
        completion?(nil, nil)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame, let connection, connection.server == .owner,
              connection.ready, let url = connection.browser.url, connection.server.permits(url),
              url.path != "/owner", let args = message.body as? [String: String] else {
            replyHandler(nil, nil); return
        }
        if message.name == "credential", let panel, message.webView === panel {
            switch args["action"] {
            case "cancel":
                close()
            case "manual":
                panel.alpha = 1
                panel.accessibilityElementsHidden = false
                replyHandler(nil, nil); return
            case "forget":
                authentication?.invalidate()
                authentication = nil
                replyHandler(password.forget(), nil); return
            case "save":
                guard let value = args["value"], value.utf8.count <= 63 else { break }
                replyHandler(password.save(value, scope: scope), nil); return
            case "read":
                guard authentication == nil else { break }
                let context = LAContext()
                context.localizedReason = String(localized: "Use your saved Mac password for Screen Sharing")
                authentication = context
                Task {
                    let value = await password.read(scope, context: context)
                    guard self.panel === panel, self.authentication === context else {
                        replyHandler(nil, nil); return
                    }
                    self.authentication = nil
                    replyHandler(value, nil)
                }
                return
            case "submit":
                let completion = reply
                reply = nil
                close()
                completion?(args["response"], nil)
            default: break
            }
        } else if message.name == "macLogin", message.webView === connection.browser,
                  let id = args["lease"], !id.isEmpty {
            if args["action"] == "close", lease == id { close() }
            if args["action"] == "open", lease == nil {
                lease = id
                let token = UUID()
                presentation = token
                reply = replyHandler
                let manual = args["manual"] == "yes" || id == lastAutomaticLease
                Task { await present(connection.browser, id, token, manual: manual) }
                return
            }
        }
        replyHandler(nil, nil)
    }

    private func present(_ browser: WKWebView, _ id: String, _ token: UUID, manual: Bool) async {
        // Fetch the offer independently. Chat scripts cannot substitute a
        // challenge or select a saved credential for a different grant.
        let result = try? await browser.callAsyncJavaScript("""
            const headers = {"Content-Type":"application/json", Authorization:"Bearer "+sessionStorage.access};
            if (sessionStorage.reflexioConnection) headers["X-Reflexio-Connection"] = sessionStorage.reflexioConnection;
            const r = await fetch("/private-desktop",{method:"POST", headers, redirect:"error",
                body:JSON.stringify({action:"phone-login",lease}), signal:AbortSignal.timeout(8000)});
            return r.ok ? {...await r.json(),language:document.documentElement.lang} : null;
            """, arguments: ["lease":id], in: nil, contentWorld: .defaultClient)
        guard lease == id, presentation == token else { return }
        guard let fields = result as? [String:String], let grant = fields["scope"],
              let account = fields["account"], let offer = fields["offer"],
              let file = Bundle.main.url(forResource: "MacLogin", withExtension: "html"),
              let html = try? String(contentsOf: file, encoding: .utf8) else { close(); return }
        scope = grant + ":" + account
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "credential")
        let view = WKWebView(frame: browser.bounds, configuration: config)
        panel = view
        view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.accessibilityViewIsModal = true
        browser.addSubview(view)
        view.navigationDelegate = self
        let saved = password.has(scope)
        let automatic = saved && !manual
        if automatic {
            // Leave the existing connection status and Disconnect control visible.
            lastAutomaticLease = id
            view.alpha = 0
            view.accessibilityElementsHidden = true
        }
        form = ["language":fields["language"] ?? "en", "offer":offer, "account":account,
                "saved":saved, "automatic":automatic]
        view.loadHTMLString(html, baseURL: URL(string:"https://reflexio.invalid/"))
    }

    private var form: [String:Any] = [:]
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard panel === webView else { return }
        webView.callAsyncJavaScript(Self.configure, arguments: form, in: nil, in: .page) { [weak self, weak webView] result in
            if case .failure = result, let self, let webView, self.panel === webView { self.close() }
        }
    }

    static let configure = """
        const [title,username,password,signIn,disconnect,hint,rememberText,reuse,remove,
               forgetError,saveError,proceed] = Object.hasOwn(loginLabels, language) ? loginLabels[language] : loginLabels.en;
        const call = (action, extra={}) => webkit.messageHandlers.credential.postMessage({action,...extra});
        const channel = new MessageChannel(), main = document.querySelector("main");
        const secret = document.querySelector("#secret"), name = document.querySelector("#account");
        const submit = main.querySelector("button");
        const button = (title, run) => {
            const b = document.createElement("button");
            b.textContent = title; b.onclick = run; main.append(b); return b;
        };
        const cancel = button(disconnect, () => call("cancel"));
        document.body.append(cancel);
        cancel.style.cssText = "background:transparent;color:inherit";
        const remember = document.createElement("input");
        remember.type = "checkbox"; remember.style.cssText="width:auto;display:inline";
        const label = document.createElement("label");
        label.append(remember," "+rememberText);
        submit.before(label);
        const status = document.createElement("p"); status.role="status"; main.append(status);
        async function useSaved() {
            if (use.disabled || submit.disabled) return;
            use.disabled = true;
            const value = await call("read").catch(() => null);
            use.disabled = false;
            if (!value || document.hidden || submit.disabled) {
                await call("manual");
                return;
            }
            name.value = account; secret.value = value; remember.checked = false; submit.click();
        }
        const use = button(reuse, useSaved);
        const forget = button(remove, async () => {
            if (await call("forget")) {
                use.hidden = forget.hidden = true;
                label.hidden = false;
            }
            else status.textContent = forgetError;
        });
        use.hidden = forget.hidden = !saved;
        label.hidden = saved;
        forget.style.cssText = "background:transparent;color:inherit";
        if (saved) main.querySelector("p").after(use);
        name.oninput = () => { remember.disabled = name.value !== account; if (remember.disabled) remember.checked=false; };
        let saving;
        submit.addEventListener("click", () => {
            if (remember.checked && name.value === account && secret.value && !submit.disabled) {
                saving = call("save",{value:secret.value});
            }
        },true);
        channel.port1.onmessage = async ({data}) => {
            if (data === true) {
                if (automatic) await useSaved();
                return;
            }
            if (!data) return call("cancel");
            if (saving && !await saving) {
                status.textContent = saveError;
                button(proceed, () => call("submit",{response:data}));
                return;
            }
            await call("submit",{response:data});
        };
        window.postMessage({account,offer,labels:{title,name:username,password,submit:signIn,hint}}, "*", [channel.port2]);
        """
}
