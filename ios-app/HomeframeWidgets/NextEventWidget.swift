import SwiftUI
import WidgetKit

/// Their next event today, from their own calendars.
struct NextEventWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "NextEvent", provider: HomeProvider(widgets: [])) { entry in
            NextEventView(entry: entry)
        }
        .configurationDisplayName(Text("widget.next.name", comment: "The next event widget's name in the widget gallery."))
        .description(Text("widget.next.description", comment: "The next event widget's description in the widget gallery."))
        .families(home: [.systemSmall], lock: [.rectangular, .inline])
    }
}

struct NextEventView: View {
    let entry: HomeEntry
    @Environment(\.widgetFamily) private var family

    private var event: NextEvent? {
        if case .ready(let snapshot) = entry.content { return snapshot.nextEvent }
        return nil
    }

    private var title: String {
        switch entry.content {
        case .setup: return SharedL10n.setup
        case .ready(let snapshot): return snapshot.nextEvent?.title ?? SharedL10n.nothing
        }
    }

    var body: some View {
        switch LockFamily.of(family) {
        case .inline:
            // One line beside the date: "9:30 AM Dentist".
            Text([event?.line(), title].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " "))
                .accessoryGround()
                .widgetURL(WidgetTheme.open)
        case .rectangular, .circular:
            VStack(alignment: .leading, spacing: 1) {
                Text(SharedL10n.next).font(.caption2.weight(.semibold)).textCase(.uppercase)
                Text(title).font(.headline).lineLimit(1)
                if let line = event?.line(), !line.isEmpty {
                    Text(line).font(.caption).lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessoryGround()
            .widgetURL(WidgetTheme.open)
        case nil:
            VStack(alignment: .leading, spacing: 4) {
                Text(SharedL10n.next)
                    .font(.caption.weight(.semibold))
                    .textCase(.uppercase)
                    .foregroundColor(WidgetTheme.accent)
                Text(title)
                    .font(.headline)
                    .foregroundColor(event == nil ? WidgetTheme.dim : WidgetTheme.ink)
                    .lineLimit(3)
                    .minimumScaleFactor(0.8)
                if let line = event?.line(), !line.isEmpty {
                    Text(line).font(.subheadline).foregroundColor(WidgetTheme.dim).lineLimit(2)
                }
                Spacer(minLength: 0)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .widgetGround()
            .widgetURL(WidgetTheme.open)
        }
    }
}
