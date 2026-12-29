import SwiftUI
import WidgetKit

struct Entry: TimelineEntry {
    let date: Date
    let text: String?
    let saved: Date?
}

struct Snapshots: TimelineProvider {
    func placeholder(in context: Context) -> Entry {
        Entry(date: .now, text: "Today's plan", saved: .now)
    }

    func getSnapshot(in context: Context, completion: @escaping (Entry) -> Void) {
        completion(context.isPreview ? placeholder(in: context) : timeline()[0])
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<Entry>) -> Void) {
        completion(Timeline(entries: timeline(), policy: .never))
    }

    private func timeline() -> [Entry] {
        let now = Date()
        let empty = Entry(date: now, text: nil, saved: nil)
        guard let snapshot = SavedSnapshot.read(SavedSnapshot.group, now: now) else { return [empty] }
        return [Entry(date: now, text: snapshot.text, saved: snapshot.date),
                Entry(date: snapshot.expires, text: nil, saved: nil)]
    }
}

@main
struct Snapshot: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "Snapshot", provider: Snapshots()) { entry in
            VStack(alignment: .leading, spacing: 8) {
                Label("Reflexio", systemImage: "bookmark").font(.caption.bold()).foregroundStyle(.secondary)
                Text(entry.text ?? "Save a snapshot from Reflexio.").font(.subheadline).privacySensitive()
                if let saved = entry.saved {
                    Text(saved, style: .relative).font(.caption2).foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .containerBackground(.background, for: .widget)
        }
        .configurationDisplayName("Saved snapshot")
        .description("An item you chose to display for six hours.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}
