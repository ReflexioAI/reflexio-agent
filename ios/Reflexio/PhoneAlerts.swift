import AlarmKit
import SwiftUI
import UserNotifications

struct PhoneAlert: Identifiable {
    enum Kind: String, CaseIterable { case alarm, reminder }

    let id: UUID
    var kind: Kind
    var title: String
    var date: Date

    init(id: UUID = UUID(), kind: Kind = .alarm, title: String = "", date: Date? = nil) {
        self.id = id
        self.kind = kind
        self.title = title
        self.date = date ?? Calendar.current.nextDate(after: .now, matching: DateComponents(hour: 8, minute: 0),
                                                      matchingPolicy: .nextTime) ?? .now
    }

    static func proposal(_ data: [String: String]) -> PhoneAlert? {
        guard let kind = Kind(rawValue: data["kind"] ?? ""),
              let id = data["id"].map({ UUID(uuidString: $0) }) ?? UUID(),
              let title = data["title"], title.count <= 120, let at = data["at"] else { return nil }
        if at.isEmpty && data["id"] == nil { return PhoneAlert(id: id, kind: kind, title: title) }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = .current
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm"
        guard let date = formatter.date(from: at), formatter.string(from: date) == at else { return nil }
        return PhoneAlert(id: id, kind: kind, title: title, date: date)
    }

    var label: String {
        let text = title.trimmingCharacters(in: .whitespacesAndNewlines)
        return text.isEmpty ? (kind == .alarm ? "Wake up" : "Reminder") : text
    }

    enum Failure: LocalizedError {
        case past, denied, unsupported, duplicate
        var errorDescription: String? {
            switch self {
            case .past: return "Choose a future date and time."
            case .denied: return "Access is off. Open iPhone Settings to allow this alert."
            case .unsupported: return "Alarms require iOS 26. Use Clock to set a wake-up alarm."
            case .duplicate: return "Already scheduled. Cancel the existing alert before scheduling it again."
            }
        }
    }

    func schedule() async throws {
        guard date > .now else { throw Failure.past }
        guard try await !Self.pending().contains(where: { $0.id == id }) else { throw Failure.duplicate }
        if kind == .alarm {
            guard #available(iOS 26, *) else { throw Failure.unsupported }
            try await scheduleAlarm()
        } else {
            let center = UNUserNotificationCenter.current()
            guard try await center.requestAuthorization(options: [.alert, .sound]) else { throw Failure.denied }
            let content = UNMutableNotificationContent()
            content.title = label
            content.sound = .default
            guard date > .now else { throw Failure.past }
            let fields = Calendar.current.dateComponents(in: .current, from: date)
            let parts = DateComponents(timeZone: .current, year: fields.year, month: fields.month,
                                       day: fields.day, hour: fields.hour, minute: fields.minute, second: fields.second)
            let trigger = UNCalendarNotificationTrigger(dateMatching: parts, repeats: false)
            try await center.add(UNNotificationRequest(identifier: id.uuidString, content: content, trigger: trigger))
        }
    }

    @available(iOS 26, *)
    private struct Metadata: AlarmMetadata {}

    // AlarmKit exposes the schedule and ID, but not the presentation title.
    @MainActor static var alarmLabels: [String: String] {
        get { UserDefaults.standard.dictionary(forKey: "alarmLabels") as? [String: String] ?? [:] }
        set { UserDefaults.standard.set(newValue, forKey: "alarmLabels") }
    }

    @available(iOS 26, *)
    @MainActor private func scheduleAlarm() async throws {
        let manager = AlarmManager.shared
        guard try await manager.requestAuthorization() == .authorized else { throw Failure.denied }
        let snooze = AlarmButton(text: "Snooze", textColor: .white, systemImageName: "zzz")
        let alert: AlarmPresentation.Alert
        if #available(iOS 26.1, *) {
            alert = .init(title: "\(label)", secondaryButton: snooze, secondaryButtonBehavior: .countdown)
        } else {
            let stop = AlarmButton(text: "Stop", textColor: .white, systemImageName: "stop.fill")
            alert = .init(title: "\(label)", stopButton: stop, secondaryButton: snooze, secondaryButtonBehavior: .countdown)
        }
        let presentation = AlarmPresentation(alert: alert, countdown: .init(title: "\(label)"))
        let attributes = AlarmAttributes<Metadata>(presentation: presentation, tintColor: .orange)
        guard date > .now else { throw Failure.past }
        _ = try await manager.schedule(id: id, configuration: .init(
            countdownDuration: .init(preAlert: nil, postAlert: 540), schedule: .fixed(date),
            attributes: attributes, sound: .default))
        Self.alarmLabels[id.uuidString] = label
    }

    @MainActor static func pending() async throws -> [PhoneAlert] {
        let requests = await UNUserNotificationCenter.current().pendingNotificationRequests()
        var result = requests.compactMap { request -> PhoneAlert? in
            guard let id = UUID(uuidString: request.identifier),
                  let trigger = request.trigger as? UNCalendarNotificationTrigger,
                  let date = trigger.nextTriggerDate() else { return nil }
            return PhoneAlert(id: id, kind: .reminder, title: request.content.title, date: date)
        }
        if #available(iOS 26, *), AlarmManager.shared.authorizationState == .authorized {
            let alarms = try AlarmManager.shared.alarms
            let ids = Set(alarms.map { $0.id.uuidString })
            let labels = alarmLabels
            let current = labels.filter { ids.contains($0.key) }
            if current.count != labels.count { alarmLabels = current }
            for alarm in alarms {
                if case .fixed(let date) = alarm.schedule {
                    result.append(PhoneAlert(id: alarm.id, title: labels[alarm.id.uuidString] ?? "Alarm", date: date))
                }
            }
        }
        return result.sorted { $0.date < $1.date }
    }

    @MainActor func cancel() throws {
        if kind == .alarm {
            if #available(iOS 26, *) {
                try AlarmManager.shared.cancel(id: id)
                Self.alarmLabels.removeValue(forKey: id.uuidString)
            }
        } else {
            UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: [id.uuidString])
        }
    }
}

struct PhoneAlerts: View {
    @Environment(\.scenePhase) private var phase
    @State var draft: PhoneAlert
    @State private var pending: [PhoneAlert] = []
    @State private var busy = false
    @State private var error: String?
    @State private var saved: String?

    private var supported: Bool {
        if #available(iOS 26, *) { return true }
        return draft.kind == .reminder
    }

    var body: some View {
        Form {
            Section {
                Picker("Type", selection: $draft.kind) {
                    Text("Alarm").tag(PhoneAlert.Kind.alarm)
                    Text("Reminder").tag(PhoneAlert.Kind.reminder)
                }.pickerStyle(.segmented)
                TextField("Label", text: $draft.title)
                DatePicker("When", selection: $draft.date, displayedComponents: [.date, .hourAndMinute])
                Text(draft.date.formatted(date: .complete, time: .shortened)).foregroundStyle(.secondary)
                if draft.date <= .now {
                    Text("Choose a future time.").foregroundStyle(.red)
                }
                Button(draft.kind == .alarm ? "Set alarm" : "Set reminder") {
                    busy = true
                    Task {
                        do {
                            try await draft.schedule()
                            saved = "Scheduled on this iPhone for \(draft.date.formatted(date: .abbreviated, time: .shortened))."
                            draft = PhoneAlert(kind: draft.kind)
                            await refresh()
                        } catch { self.error = error.localizedDescription }
                        busy = false
                    }
                }.disabled(!supported || draft.date <= .now || draft.title.count > 120)
            } footer: {
                if draft.kind == .alarm {
                    if #available(iOS 26, *) {
                        Text("Rings on this iPhone with a 9-minute snooze. Uses iPhone time.")
                    } else {
                        Text("Alarms require iOS 26. Use Clock for a wake-up alarm.")
                    }
                } else {
                    Text("A single notification on this iPhone. Focus or silent mode may silence it.")
                }
                if draft.kind == .reminder || supported {
                    Text("Changing a task won’t change this alert. Cancel it here.")
                }
            }
            if let saved { Label(saved, systemImage: "checkmark.circle") }
            if !pending.isEmpty {
                Section("Scheduled on this iPhone") {
                    ForEach(pending) { item in
                        HStack {
                            VStack(alignment: .leading) {
                                Text(item.label)
                                Text(item.date.formatted(date: .abbreviated, time: .shortened)).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button("Cancel", role: .destructive) {
                                do {
                                    try item.cancel()
                                    pending.removeAll { $0.id == item.id }
                                    saved = nil
                                } catch { self.error = error.localizedDescription }
                            }
                        }
                    }
                }
            }
        }
        .disabled(busy)
        .onChange(of: draft.date) { _, _ in if !busy { saved = nil } }
        .navigationTitle("Alarms & reminders")
        .navigationBarTitleDisplayMode(.inline)
        .task { await refresh() }
        .onChange(of: phase) { _, state in if state == .active { Task { await refresh() } } }
        .alert("iPhone alerts", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
            Button("OK", role: .cancel) {}
            Button("Open Settings") { if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) } }
        } message: { Text(error ?? "") }
    }

    private func refresh() async {
        do { pending = try await PhoneAlert.pending() }
        catch { self.error = error.localizedDescription }
    }
}
