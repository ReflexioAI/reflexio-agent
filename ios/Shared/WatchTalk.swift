import Foundation

// WidgetKit delivers this URL to its containing app. Deliberately don't
// register a public URL scheme for starting the microphone.
struct WatchTalk {
    static let url = URL(string: "reflexio-watch://talk")!
    private var requested: Date?

    mutating func request(_ url: URL, at now: Date = Date()) {
        requested = url == Self.url ? now : nil
    }

    mutating func consume(active: Bool, restored: Bool, ready: Bool, at now: Date = Date()) -> Bool {
        guard active, restored, let requested else { return false }
        self.requested = nil
        return ready && (0..<10).contains(now.timeIntervalSince(requested))
    }
}
