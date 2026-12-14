import UIKit
import UserNotifications
import WebKit

@MainActor
final class PhonePush: NSObject, UIApplicationDelegate, ObservableObject, UNUserNotificationCenterDelegate {
    private var timeout: Task<Void, Never>?
    private var registration: CheckedContinuation<String, Error>?

    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        notification.request.trigger is UNPushNotificationTrigger ? [] : [.banner, .sound]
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

    func register() async throws -> String {
        guard try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
        else { throw PhoneAlert.Failure.denied }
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
