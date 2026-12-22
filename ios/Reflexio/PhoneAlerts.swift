import AlarmKit
import SwiftUI
import UserNotifications

struct PhoneAlert: Identifiable {
    enum Kind: String, CaseIterable { case alarm, reminder }

    let id: UUID
    var kind: Kind
    var title: String
    var date: Date
    var revision: String?
    var cancelling = false

    // Keep receipt metadata only, never the server credential or notification text.
    @MainActor static var receipts: [String: [String: String]] {
        get { UserDefaults.standard.dictionary(forKey: "alertReceipts") as? [String: [String: String]] ?? [:] }
        set { UserDefaults.standard.set(newValue, forKey: "alertReceipts") }
    }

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
        if let revision = data["revision"] {
            guard UUID(uuidString: revision) != nil, let action = data["action"],
                  ["cancel", "set"].contains(action), let seconds = Int(data["time"] ?? ""),
                  (1...253402300799).contains(seconds) else { return nil }
            var item = PhoneAlert(id: id, kind: kind, title: title, date: Date(timeIntervalSince1970: Double(seconds)))
            item.revision = revision
            item.cancelling = action == "cancel"
            return item
        }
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
        case past, denied, unsupported, duplicate, busy
        var errorDescription: String? {
            switch self {
            case .past: return "Choose a future date and time."
            case .busy: return "Finish the current action, then review this alert."
            case .denied: return "Access is off. Open iPhone Settings to allow this alert."
            case .unsupported: return "Alarms require iOS 26. Use Clock to set a wake-up alarm."
            case .duplicate: return "Already scheduled. Cancel the existing alert before scheduling it again."
            }
        }
    }

    @MainActor func requestAccess() async throws {
        guard date > .now else { throw Failure.past }
        if kind == .alarm {
            guard #available(iOS 26, *) else { throw Failure.unsupported }
            guard try await AlarmManager.shared.requestAuthorization() == .authorized else { throw Failure.denied }
        } else {
            guard try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
            else { throw Failure.denied }
        }
    }

    // Preserve the exact instant even during the repeated hour at the end of daylight saving.
    var reminderTrigger: UNCalendarNotificationTrigger {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .gmt
        let fields = calendar.dateComponents([.year, .month, .day, .hour, .minute, .second, .timeZone, .calendar], from: date)
        return UNCalendarNotificationTrigger(dateMatching: fields, repeats: false)
    }

    @MainActor func scheduleAuthorized() async throws {
        if let existing = try await Self.pending().first(where: { $0.id == id }) {
            guard revision != nil, kind == existing.kind else { throw Failure.duplicate }
            if existing.date == date && existing.label == label { return }
        }
        if kind == .alarm {
            guard #available(iOS 26, *) else { throw Failure.unsupported }
            try await scheduleAlarm()
        } else {
            let center = UNUserNotificationCenter.current()
            let content = UNMutableNotificationContent()
            content.title = label
            content.sound = .default
            guard date > .now else { throw Failure.past }
            try await center.add(UNNotificationRequest(identifier: id.uuidString, content: content, trigger: reminderTrigger))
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
        let before = receipts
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
        let ids = Set(result.map { $0.id.uuidString })
        for (id, record) in before where !ids.contains(id) && record["action"] == nil {
            // A save may have replaced this schedule while inventory was in flight.
            guard receipts[id] == record else { continue }
            if let time = Double(record["time"] ?? ""), time <= Date.now.timeIntervalSince1970 {
                receipts[id] = nil
            } else {
                // No alarm list is available after permission is revoked.
                // An unreadable schedule isn't evidence of cancellation.
                if record["kind"] == "alarm" {
                    guard #available(iOS 26, *), AlarmManager.shared.authorizationState == .authorized else { continue }
                }
                receipts[id]?["action"] = "removed"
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
        Self.receipts[id.uuidString]?["action"] = "removed"
    }
}

extension Connection {
    /// Manual and hands-free requests share the same revision check and offline receipt.
    @MainActor func install(_ draft: PhoneAlert, handoff: String? = nil) async throws {
        guard let revision = draft.revision else { throw URLError(.badServerResponse) }
        let key = draft.id.uuidString
        let origin = server.url.absoluteString
        // A system prompt can outlive the original turn or device grant. Check
        // the server's current decision only after that prompt has closed.
        if !draft.cancelling { try await draft.requestAccess() }
        let existing = try await PhoneAlert.pending().first { $0.id == draft.id }
        if existing != nil && (handoff != nil || PhoneAlert.receipts[key]?["origin"] != origin) {
            throw PhoneAlert.Failure.duplicate
        }
        try await decision("begin", id: key.lowercased(), revision: revision, automatic: handoff.map { ($0, draft) })
        do {
            if draft.cancelling { try existing?.cancel() }
            else { try await draft.scheduleAuthorized() }
        } catch {
            try? await decision("release", id: key.lowercased(), revision: revision)
            throw error
        }
        PhoneAlert.receipts[key] = ["origin": origin, "revision": revision, "action": "confirm",
                                    "cancel": draft.cancelling ? "1" : "0", "kind": draft.kind.rawValue,
                                    "time": String(draft.date.timeIntervalSince1970)]
        await flushAlerts()
    }
}

struct PhoneAlerts: View {
    @Environment(\.scenePhase) private var phase
    @State var draft: PhoneAlert
    var connection: Connection?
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
                if draft.revision != nil {
                    LabeledContent(draft.kind == .alarm ? "Alarm" : "Reminder", value: draft.label)
                } else {
                    Picker("Type", selection: $draft.kind) {
                        Text("Alarm").tag(PhoneAlert.Kind.alarm)
                        Text("Reminder").tag(PhoneAlert.Kind.reminder)
                    }.pickerStyle(.segmented)
                    TextField("Label", text: $draft.title)
                    DatePicker("When", selection: $draft.date, displayedComponents: [.date, .hourAndMinute])
                }
                Text(draft.date.formatted(date: .complete, time: .shortened)).foregroundStyle(.secondary)
                if draft.date <= .now && !draft.cancelling {
                    Text("Choose a future time.").foregroundStyle(.red)
                }
                Button(draft.cancelling ? "Confirm cancellation" : (draft.kind == .alarm ? "Set alarm" : "Set reminder")) {
                    save()
                }.disabled(!supported || (!draft.cancelling && draft.date <= .now) || draft.title.count > 120)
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
            if !pending.isEmpty && draft.revision == nil {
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
                                    Task { await connection?.flushAlerts() }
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

    private func save() {
        busy = true
        Task {
            do {
                if let revision = draft.revision {
                    guard let connection else { throw URLError(.notConnectedToInternet) }
                    try await connection.install(draft)
                    if connection.phoneAlert?.id == draft.id && connection.phoneAlert?.revision == revision {
                        connection.phoneAlert = nil
                    }
                } else {
                    try await draft.requestAccess()
                    try await draft.scheduleAuthorized()
                    saved = "Scheduled on this iPhone for \(draft.date.formatted(date: .abbreviated, time: .shortened))."
                    draft = PhoneAlert(kind: draft.kind)
                    await refresh()
                }
            } catch { self.error = error.localizedDescription }
            busy = false
        }
    }

    private func refresh() async {
        do {
            pending = try await PhoneAlert.pending()
            await connection?.flushAlerts()
        }
        catch { self.error = error.localizedDescription }
    }
}
