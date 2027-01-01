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

private struct TalkFace: View {
    @Environment(\.widgetFamily) private var family

    private var mark: some View {
        Image("ReflexioMark").resizable().scaledToFit().widgetAccentable()
    }

    var body: some View {
        Group {
            switch family {
            case .accessoryInline:
                Label("Talk to Reflexio", systemImage: "mic.fill")
            case .accessoryRectangular:
                HStack(spacing: 7) {
                    mark.frame(width: 28)
                    Text("Talk to Reflexio").font(.headline).minimumScaleFactor(0.8)
                }
            case .accessoryCorner:
                mark.widgetLabel("Reflexio")
            default:
                mark.padding(5)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Talk to Reflexio")
        .widgetURL(WatchTalk.url)
        .containerBackground(.fill.tertiary, for: .widget)
    }
}

@main struct TalkWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "ReflexioTalk", provider: Source()) { _ in
            TalkFace()
        }
        .configurationDisplayName("Talk to Reflexio")
        .description("Tap to start listening. Choose Send when ready.")
        .supportedFamilies([.accessoryCircular, .accessoryCorner, .accessoryRectangular, .accessoryInline])
    }
}
