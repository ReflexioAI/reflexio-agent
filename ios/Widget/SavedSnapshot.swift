import Foundation

/// Shared text only, with no connection details, identifiers or executable content.
struct SavedSnapshot {
    let text: String
    let date: Date
    var expires: Date { date.addingTimeInterval(6 * 60 * 60) }

    static var group: UserDefaults? { UserDefaults(suiteName: "group.ai.reflexio.iphone") }

    static func read(_ store: UserDefaults?, now: Date = .now) -> SavedSnapshot? {
        guard let data = store?.dictionary(forKey: "snapshot"),
              let text = data["text"] as? String, !text.isEmpty, text.count <= 200,
              let date = data["date"] as? Date, date <= now else { return nil }
        let snapshot = SavedSnapshot(text: text, date: date)
        return now < snapshot.expires ? snapshot : nil
    }

    func write(to store: UserDefaults) {
        store.set(["text": text, "date": date] as [String: Any], forKey: "snapshot")
    }

    static func clear(_ store: UserDefaults) {
        store.removeObject(forKey: "snapshot")
    }
}
