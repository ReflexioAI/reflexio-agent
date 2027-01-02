import Combine
import UIKit
import UserNotifications
import WebKit

@MainActor
final class PhonePush: NSObject, UIApplicationDelegate, ObservableObject, UNUserNotificationCenterDelegate {
    nonisolated static let assistanceCategory = "REFLEXIO_ASSISTANCE"
    @Published var reviewRequested = false
    private var timeout: Task<Void, Never>?
    private var registration: CheckedContinuation<String, Error>?

    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    // UIKit updates its snapshot when the callback finishes. The async delegate
    // bridge can invoke that completion off the main thread and crash on iOS 27.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping @Sendable (UNNotificationPresentationOptions) -> Void
    ) {
        let content = notification.request.content
        let options: UNNotificationPresentationOptions
        if content.categoryIdentifier == Self.assistanceCategory {
            options = content.sound == nil ? [.banner] : [.banner, .sound]
        } else {
            options = notification.request.trigger is UNPushNotificationTrigger ? [] : [.banner, .sound]
        }
        Task { @MainActor in completionHandler(options) }
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping @Sendable () -> Void
    ) {
        let request = response.notification.request
        handleResponse(action: response.actionIdentifier, remote: request.trigger is UNPushNotificationTrigger,
                       category: request.content.categoryIdentifier, completionHandler: completionHandler)
    }

    nonisolated func handleResponse(
        action: String, remote: Bool, category: String, completionHandler: @escaping @Sendable () -> Void
    ) {
        Task { @MainActor in
            if action == UNNotificationDefaultActionIdentifier, remote, category == Self.assistanceCategory {
                reviewRequested = true
            }
            completionHandler()
        }
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken token: Data) {
        finish(.success(token.map { String(format: "%02x", $0) }.joined()))
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        finish(.failure(error))
    }

    private func finish(_ result: Result<String, Error>) {
        timeout?.cancel()
        timeout = nil
        registration?.resume(with: result)
        registration = nil
    }

    func register(prompt: Bool = true) async throws -> String {
        let center = UNUserNotificationCenter.current()
        if prompt {
            guard try await center.requestAuthorization(options: [.alert, .sound]) else { throw PhoneAlert.Failure.denied }
        } else {
            guard await center.notificationSettings().authorizationStatus == .authorized else { throw PhoneAlert.Failure.denied }
        }
        guard registration == nil else { throw URLError(.resourceUnavailable) }
        return try await withCheckedThrowingContinuation { continuation in
            registration = continuation
            UIApplication.shared.registerForRemoteNotifications()
            timeout = Task {
                try? await Task.sleep(for: .seconds(15))
                if !Task.isCancelled { finish(.failure(URLError(.timedOut))) }
            }
        }
    }
}

extension Connection {
    struct AssistanceStatus {
        let key: String
        let enabled: Bool
        let configured: Bool
        let registration: String
        let remembered: Bool
    }

    var ownerChatReady: Bool {
        guard server == .owner, ready, let url = browser.url else { return false }
        return server.permits(url) && url.path != "/owner"
    }

    func refreshAssistanceToken(_ register: () async throws -> String) async {
        guard let status = try? await assistanceStatus(), status.configured, status.enabled,
              !status.registration.isEmpty, !Task.isCancelled,
              let token = try? await register(), !token.isEmpty, !Task.isCancelled else { return }
        _ = try? await assistanceStatus(status, token: token, refresh: true)
    }

    func assistanceStatus(_ previous: AssistanceStatus? = nil, token: String? = nil,
                          refresh: Bool = false, renewed: Bool = false) async throws -> AssistanceStatus {
        guard ownerChatReady else {
            throw URLError(.notConnectedToInternet)
        }
        let response = try await browser.callAsyncJavaScript("""
            const key = sessionStorage.reflexioConnection;
            if (!key || (change && previousKey !== key)) return null;
            const response = await fetch('/assistance-push', {
                method:'POST', redirect:'error', credentials:'omit',
                headers:{'Content-Type':'application/json', Authorization:'Bearer ' + sessionStorage.access,
                    'X-Reflexio-Connection':key},
                body:JSON.stringify(refresh ? {token, refresh} : change ? {token} : {})
            });
            if (key !== sessionStorage.reflexioConnection) return null;
            if (response.status === 401) return "expired";
            if (!response.ok) return null;
            const {enabled, configured, registration = "", remembered = false} = await response.json();
            const button = document.querySelector('#assistancePhone');
            if (button) {
                button.dataset.enabled = String(enabled);
                button.dispatchEvent(new Event('push-status'));
            }
            return {key,enabled,configured,registration,remembered};
            """, arguments: ["previousKey": previous?.key ?? "", "change": token != nil, "token": token ?? "",
                              "refresh": refresh ? (previous?.registration ?? "") : ""],
            in: nil, contentWorld: .defaultClient)
        // Renew through the chat client only after an explicit rejection. The
        // Apple token stays in the isolated world and is bound to the original key.
        if !renewed, response as? String == "expired", ownerChatReady {
            let ok = try await browser.callAsyncJavaScript("""
                const response = await api('/assistance-push', {method:'POST',
                    headers:{'Content-Type':'application/json'}, body:'{}'});
                return response.ok;
                """, arguments: [:], in: nil, contentWorld: .page)
            if ok as? Bool == true {
                return try await assistanceStatus(previous, token: token, refresh: refresh, renewed: true)
            }
        }
        guard let data = response as? [String: Any],
              let key = data["key"] as? String, let enabled = data["enabled"] as? Bool,
              let configured = data["configured"] as? Bool else {
            throw URLError(.badServerResponse)
        }
        return AssistanceStatus(key: key, enabled: enabled, configured: configured,
                                registration: data["registration"] as? String ?? "",
                                remembered: data["remembered"] as? Bool ?? false)
    }

    static let reviewAssistance = """
        const panel = document.querySelector('#assistance');
        const reviewing = panel?.querySelector('[data-review]:not([hidden])');
        if (panel && (!panel.open || (reviewing && !reviewing.querySelector('section details[open]')))) {
            document.querySelector('#chatAssistance')?.click();
        }
        return !!panel?.open;
        """

    func openAssistance() async -> Bool {
        guard ownerChatReady else { return false }
        let result = try? await browser.callAsyncJavaScript(Self.reviewAssistance,
            arguments: [:], in: nil, contentWorld: .defaultClient)
        return result as? Bool == true
    }

    func setPush(token: String) async throws {
        guard server.secure, ready, let url = browser.url, server.permits(url) else { throw URLError(.badURL) }
        let result = try await browser.callAsyncJavaScript("""
            const response = await fetch('/iphone-push', {
                method: 'POST', redirect: 'error', credentials: 'omit',
                headers: {'Content-Type':'application/json', Authorization:'Bearer ' + sessionStorage.access,
                          'X-Reflexio-Connection': sessionStorage.reflexioConnection || ''},
                body: JSON.stringify({token})
            });
            return response.status;
            """, arguments: ["token": token], in: nil, contentWorld: .defaultClient)
        guard let status = result as? Int, status == 200 else {
            let message = result as? Int == 403 ? "This connection needs workspace access." : "Check Apple push configuration on the server."
            throw NSError(domain: "Reflexio", code: 1, userInfo: [NSLocalizedDescriptionKey: message])
        }
        pushEnabled = !token.isEmpty
    }
}
