import SwiftUI
import WidgetKit

private struct Entry: TimelineEntry { let date = Date() }
private struct Source: TimelineProvider {
    func placeholder(in context: Context) -> Entry { Entry() }
    func getSnapshot(in context: Context, completion: @escaping (Entry) -> Void) { completion(Entry()) }
    func getTimeline(in context: Context, completion: @escaping (Timeline<Entry>) -> Void) {
        completion(Timeline(entries: [Entry()], policy: .never))
    }
}

@main struct TalkWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "ReflexioTalk", provider: Source()) { _ in
            Image(systemName: "mic.fill")
                .font(.title2)
                .widgetAccentable()
                .accessibilityLabel("Talk to Reflexio")
                .containerBackground(.fill.tertiary, for: .widget)
        }
        .configurationDisplayName("Talk to Reflexio")
        .description("Open the microphone on your Watch.")
        .supportedFamilies([.accessoryCircular])
    }
}
