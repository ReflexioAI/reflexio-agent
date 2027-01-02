import AVFoundation
import CoreLocation
import EventKit
import HealthKit
import Speech
import SwiftUI
import UserNotifications

@MainActor
final class PhoneLocation: NSObject, ObservableObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    @Published private(set) var status: CLAuthorizationStatus = .notDetermined
    private var pending: CheckedContinuation<String, Error>?

    override init() {
        super.init()
        status = manager.authorizationStatus
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyKilometer
    }

    func requestAccess() { manager.requestWhenInUseAuthorization() }

    func preview() async throws -> String {
        guard pending == nil else { throw ImportError.busy }
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                pending = continuation
                if manager.authorizationStatus == .notDetermined { requestAccess() }
                else { locate() }
            }
        } onCancel: {
            Task { @MainActor in self.finish(.failure(CancellationError())) }
        }
    }

    private func locate() {
        guard pending != nil else { return }
        switch manager.authorizationStatus {
        case .authorizedAlways, .authorizedWhenInUse: manager.requestLocation()
        case .notDetermined: break
        default: finish(.failure(ImportError.denied))
        }
    }

    private func finish(_ result: Result<String, Error>) {
        let continuation = pending
        pending = nil
        continuation?.resume(with: result)
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        Task { @MainActor in
            status = self.manager.authorizationStatus
            locate()
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let point = locations.last?.coordinate else { return }
        let text = String(format: "Approximate location: %.2f, %.2f", locale: Locale(identifier: "en_US_POSIX"),
                          point.latitude, point.longitude)
        Task { @MainActor in finish(.success(text)) }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        Task { @MainActor in finish(.failure(error)) }
    }
}

struct PhonePermissions: View {
    let secure: Bool?
    var connection: Connection? = nil
    @EnvironmentObject private var push: PhonePush
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var phase
    @StateObject private var location = PhoneLocation()
    @State private var notifications: UNAuthorizationStatus = .notDetermined
    @State private var notificationHint: String?
    @State private var camera = AVCaptureDevice.authorizationStatus(for: .video)
    @State private var speech = SFSpeechRecognizer.authorizationStatus()
    @State private var microphone = AVCaptureDevice.authorizationStatus(for: .audio)
    @State private var events = EKEventStore.authorizationStatus(for: .event)
    @State private var reminders = EKEventStore.authorizationStatus(for: .reminder)
    @State private var message: String?
    @State private var working = false
    @State private var assistance: Connection.AssistanceStatus?
    @State private var retryAssistance = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Button("Open iPhone Settings") { settings() }
                } header: {
                    Text("Control what Reflexio can use on this iPhone.")
                        .textCase(nil)
                } footer: {
                    if secure != true {
                        Text("Dictation on this iPhone keeps audio on the device. Connect over trusted HTTPS for computer transcription and From iPhone attachments.")
                    } else {
                        Text("Use + in chat to attach a photo or file, or review a phone record. Granting access does not attach anything.")
                    }
                }
                if let connection, connection.server == .owner, let status = assistance {
                    Section {
                        if status.configured || status.enabled {
                            Button(status.enabled ? "Turn off alerts and briefs" : "Enable alerts and briefs") {
                                run {
                                    let token = status.enabled ? "" : try await push.register()
                                    do {
                                        assistance = try await connection.assistanceStatus(status, token: token)
                                    } catch {
                                        // A lost response can mean the host already saved the change.
                                        assistance = nil
                                        retryAssistance = true
                                        try? await loadAssistance()
                                        throw error
                                    }
                                }
                            }
                        } else {
                            Text("Set up Apple push on the host first.")
                        }
                    } header: {
                        Text("Proactive assistance")
                    } footer: {
                        if status.enabled && !status.configured {
                            Text("Set up Apple push on the host to resume alerts.")
                        } else if status.remembered {
                            Text("This iPhone stays enrolled after host restarts. Turn off alerts or disconnect to remove it.")
                        } else {
                            Text("Details stay in Reflexio. Alerts end on disconnect or host restart.")
                        }
                    }
                }
                if retryAssistance {
                    Section("Proactive assistance") {
                        Button("Retry loading iPhone alerts") {
                            run { try await loadAssistance() }
                        }
                    }
                }
                Section("Voice and photos") {
                    access("Microphone", "mic", microphone == .notDetermined, microphone == .authorized) {
                        _ = await AVCaptureDevice.requestAccess(for: .audio)
                    }
                    access("Speech Recognition", "waveform", speech == .notDetermined, speech == .authorized) {
                        _ = await PhoneDictation.authorization()
                    }
                    if UIImagePickerController.isSourceTypeAvailable(.camera) {
                        access("Camera", "camera", camera == .notDetermined, camera == .authorized) {
                            _ = await AVCaptureDevice.requestAccess(for: .video)
                        }
                    } else {
                        LabeledContent("Camera", value: "Unavailable")
                    }
                    LabeledContent("Photos", value: "Choose each time")
                    Text("For iPhone dictation, enable Settings → General → Keyboard → Enable Dictation. Tap the microphone on the keyboard in chat. The chat microphone sends the finished recording to your computer over HTTPS. On HTTP, it uses on-device speech recognition.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Section("Personal data") {
                    access("Location", "location", location.status == .notDetermined,
                           location.status == .authorizedWhenInUse || location.status == .authorizedAlways) {
                        location.requestAccess()
                    }
                    access("Calendar", "calendar", events == .notDetermined, events == .fullAccess) {
                        _ = try await EKEventStore().requestFullAccessToEvents()
                    }
                    access("Reminders", "checklist", reminders == .notDetermined, reminders == .fullAccess) {
                        _ = try await EKEventStore().requestFullAccessToReminders()
                    }
                    if HKHealthStore.isHealthDataAvailable() {
                        Button("Review Health access for steps") {
                            run(success: "To review or change access, open Health → profile → Apps and Services → Reflexio. Apple keeps read access private.") {
                                _ = try await Records.requestSteps()
                            }
                        }
                    } else {
                        LabeledContent("Health", value: "Unavailable")
                    }
                    LabeledContent("Finance", value: "CSV from Files")
                    Text("Only selected photos and files are imported. Reflexio can’t read Wallet or bank accounts directly.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Section {
                    NavigationLink("Alarms & reminders") { PhoneAlerts(draft: PhoneAlert(), connection: connection) }
                    access("Notifications", "bell", notifications == .notDetermined,
                           notifications != .denied && notifications != .notDetermined, notification: true) {
                        _ = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
                    }
                    if let notificationHint {
                        Text(notificationHint)
                            .font(.footnote).foregroundStyle(.secondary)
                    } else if notifications == .authorized {
                        Button("Send test notification") {
                            run(success: "Return to the Home Screen now. The test is scheduled in 10 seconds. Focus may silence it.") {
                                let content = UNMutableNotificationContent()
                                content.title = "Reflexio"
                                content.body = "Test notification from your iPhone."
                                content.sound = .default
                                let trigger = UNTimeIntervalNotificationTrigger(timeInterval: 10, repeats: false)
                                try await UNUserNotificationCenter.current().add(
                                    UNNotificationRequest(identifier: "permission-test", content: content, trigger: trigger))
                            }
                        }
                    }
                } footer: {
                    Text("The test checks local notifications. Alarms have a separate permission, requested when you first set one.")
                }
                if let connection, secure == true {
                    Section {
                        Button(connection.pushEnabled ? "Turn off chat updates" : "Enable chat updates") {
                            run {
                                let token = connection.pushEnabled ? "" : try await push.register()
                                try await connection.setPush(token: token)
                            }
                        }
                    } footer: {
                        Text("Shares a push token with this server for this connection. Sends a generic alert when a chat finishes in the background. Requires Apple push setup on the server and in the app.")
                    }
                }

            }
            .disabled(working)
            .alert("Reflexio", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) {
                Button("OK", role: .cancel) {}
            } message: { Text(message ?? "") }
            .navigationTitle("Permissions")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Done") { dismiss() } }
            .task(id: phase) { if phase == .active { await refresh() } }
        }
    }

    private func access(_ title: LocalizedStringKey, _ icon: String, _ ask: Bool, _ allowed: Bool,
                        notification: Bool = false, request: @escaping @MainActor () async throws -> Void) -> some View {
        Button {
            if ask { run(request) } else { settings(notification) }
        } label: {
            HStack {
                Label(title, systemImage: icon).foregroundStyle(.primary)
                Spacer()
                Text(ask ? "Request" : (allowed ? "Allowed" : "Off"))
                Image(systemName: "chevron.right").font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private func settings(_ notification: Bool = false) {
        let address = notification ? UIApplication.openNotificationSettingsURLString : UIApplication.openSettingsURLString
        if let url = URL(string: address) { UIApplication.shared.open(url) }
    }

    private func run(success: String? = nil, _ action: @escaping @MainActor () async throws -> Void) {
        working = true
        message = nil
        Task {
            let result: String?
            do {
                try await action()
                result = success
            } catch {
                result = error.localizedDescription
            }
            await refresh()
            working = false
            message = result
        }
    }

    private func loadAssistance() async throws {
        guard let connection, connection.ownerChatReady else { return }
        do {
            assistance = try await connection.assistanceStatus()
            retryAssistance = false
        } catch {
            assistance = nil
            retryAssistance = true
            throw error
        }
    }

    private func refresh() async {
        camera = AVCaptureDevice.authorizationStatus(for: .video)
        microphone = AVCaptureDevice.authorizationStatus(for: .audio)
        speech = SFSpeechRecognizer.authorizationStatus()
        events = EKEventStore.authorizationStatus(for: .event)
        reminders = EKEventStore.authorizationStatus(for: .reminder)
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        notifications = settings.authorizationStatus
        notificationHint = nil
        if notifications == .authorized && settings.scheduledDeliverySetting == .enabled {
            notificationHint = "Scheduled Summary may delay alerts. Tap Notifications to choose immediate delivery."
        } else if notifications == .provisional || (notifications == .authorized &&
                    (settings.alertSetting != .enabled || settings.alertStyle == .none)) {
            notificationHint = "Banners are off or delivered quietly. Tap Notifications to change alert delivery."
        }
        if !working { try? await loadAssistance() }
    }
}
