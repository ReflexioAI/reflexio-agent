import EventKit
import HealthKit
import UIKit

enum ImportError: LocalizedError {
    case denied, unavailable, empty, busy, invalidFile, fileSize(Int)

    var errorDescription: String? {
        switch self {
        case .denied: return String(localized: "Access is off. Check Reflexio permissions in Settings.")
        case .unavailable: return String(localized: "This source is unavailable on this device or connection.")
        case .empty: return String(localized: "No readable records. Check the source app and its permissions.")
        case .busy: return String(localized: "Open chat, wait for any reply to finish and remove any existing attachment first.")
        case .fileSize(let maximum):
            return String(localized: "Choose a nonempty file up to \(ByteCountFormatter.string(fromByteCount: Int64(maximum), countStyle: .file)).")
        case .invalidFile: return String(localized: "Choose a UTF-8 text file up to 16 KB.")
        }
    }
}

struct Records {
    static let limit = 16_000

    static func readText(_ url: URL) throws -> String {
        let data = try read(url, maximum: limit)
        guard !data.contains(0), let text = String(data: data, encoding: .utf8) else { throw ImportError.invalidFile }
        return text
    }

    static func read(_ url: URL, maximum: Int) throws -> Data {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        var failure: NSError?
        var result: Result<Data, Error> = .failure(ImportError.invalidFile)
        NSFileCoordinator().coordinate(readingItemAt: url, options: [], error: &failure) { local in
            result = Result {
                let file = try FileHandle(forReadingFrom: local)
                defer { try? file.close() }
                guard let data = try file.read(upToCount: maximum + 1), !data.isEmpty,
                      data.count <= maximum else { throw ImportError.fileSize(maximum) }
                return data
            }
        }
        if let failure { throw failure }
        return try result.get()
    }

    static func requestSteps() async throws -> HKHealthStore {
        guard HKHealthStore.isHealthDataAvailable() else { throw ImportError.unavailable }
        let store = HKHealthStore()
        let type = HKQuantityType(.stepCount)
        try await store.requestAuthorization(toShare: [], read: [type])
        return store
    }

    static func steps() async throws -> String {
        let store = try await requestSteps()
        let type = HKQuantityType(.stepCount)
        let now = Date()
        let start = Calendar.current.startOfDay(for: now)
        let period = HKQuery.predicateForSamples(withStart: start, end: now, options: .strictStartDate)
        let query = HKStatisticsQueryDescriptor(predicate: .quantitySample(type: type, predicate: period),
                                                options: .cumulativeSum)
        let stats = try await query.result(for: store)
        guard let total = stats?.sumQuantity() else { throw ImportError.empty }
        return String(localized: "Steps today: \(Int(total.doubleValue(for: .count())))")
    }

    static func events() async throws -> String {
        let store = EKEventStore()
        guard try await store.requestFullAccessToEvents() else { throw ImportError.denied }
        guard let day = Calendar.current.dateInterval(of: .day, for: Date()) else { throw ImportError.empty }
        let predicate = store.predicateForEvents(withStart: day.start, end: day.end, calendars: nil)
        let events = store.events(matching: predicate).sorted { $0.startDate < $1.startDate }
        guard !events.isEmpty else { throw ImportError.empty }
        return events.prefix(30).map { event in
            let time = event.isAllDay ? String(localized: "All day") :
                event.startDate.formatted(date: .abbreviated, time: .shortened)
            return "\(time) — \(event.title ?? "")"
        }.joined(separator: "\n")
    }

    static func reminders() async throws -> String {
        let store = EKEventStore()
        guard try await store.requestFullAccessToReminders() else { throw ImportError.denied }
        let predicate = store.predicateForIncompleteReminders(
            withDueDateStarting: nil, ending: nil, calendars: nil)
        return try await withCheckedThrowingContinuation { continuation in
            store.fetchReminders(matching: predicate) { [store] items in
                defer { withExtendedLifetime(store) {} }
                guard let items, !items.isEmpty else {
                    continuation.resume(throwing: ImportError.empty)
                    return
                }
                continuation.resume(returning: items.prefix(30).map { "• " + ($0.title ?? "") }
                    .joined(separator: "\n"))
            }
        }
    }

    @MainActor static func device() -> String {
        let phone = UIDevice.current
        return [phone.model, "\(phone.systemName) \(phone.systemVersion)",
                Locale.current.identifier, TimeZone.current.identifier].joined(separator: "\n")
    }
}
