import SwiftUI
import WidgetKit

/// Their latest messages from the last week (#241), newest first, wherever they
/// went: the Android app's messages widget. A tap on one not seen yet opens the
/// board and marks it seen, as its notification does; any other tap opens the app.
struct MessagesWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "Messages", provider: HomeProvider(widgets: ["messages"])) { entry in
            MessagesView(entry: entry)
        }
        .configurationDisplayName(Text("widget.messages.name", comment: "The messages widget's name in the widget gallery."))
        .description(Text("widget.messages.description", comment: "The messages widget's description in the widget gallery."))
        .families(home: [.systemMedium, .systemLarge], lock: [.rectangular])
    }
}

struct MessagesView: View {
    let entry: HomeEntry
    @Environment(\.widgetFamily) private var family
    @Environment(\.dynamicTypeSize) private var typeSize

    private var snapshot: WidgetSnapshot? {
        if case .ready(let snapshot) = entry.content { return snapshot }
        return nil
    }

    /// How many fit: a large widget takes three, a medium one two (one at a
    /// large text size: a widget cannot scroll).
    private var room: Int {
        if typeSize >= .accessibility1 { return 1 }
        return family == .systemLarge ? RecentMessage.shown : 2
    }

    private var shown: [RecentMessage] { Array((snapshot?.messages ?? []).prefix(room)) }

    private var emptyLine: String {
        guard snapshot != nil else { return SharedL10n.setup }
        return snapshot?.messages == nil ? SharedL10n.messagesWaiting : SharedL10n.messagesNone
    }

    var body: some View {
        if LockFamily.of(family) != nil {
            // The Lock Screen: the newest one.
            let newest = snapshot?.messages?.first
            VStack(alignment: .leading, spacing: 1) {
                Text(newest?.text ?? emptyLine).font(.headline).lineLimit(2)
                if let newest { Text(newest.meta(now: entry.date)).font(.caption).lineLimit(1) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessoryGround()
            .widgetURL(newest?.link ?? WidgetTheme.open)
        } else {
            home
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .widgetGround()
                .widgetURL(WidgetTheme.open)
        }
    }

    @ViewBuilder private var home: some View {
        if snapshot == nil {
            SetupFace()
        } else {
            VStack(alignment: .leading, spacing: 8) {
                Text(SharedL10n.messagesTitle)
                    .font(.caption.weight(.semibold))
                    .textCase(.uppercase)
                    .foregroundColor(WidgetTheme.accent)
                    .accessibilityAddTraits(.isHeader)
                if shown.isEmpty {
                    Text(emptyLine).font(.subheadline).foregroundColor(WidgetTheme.dim)
                }
                ForEach(shown) { message in
                    Link(destination: message.link ?? WidgetTheme.open) { row(message) }
                }
                Spacer(minLength: 0)
            }
        }
    }

    private func row(_ message: RecentMessage) -> some View {
        let meta = message.meta(now: entry.date)
        return VStack(alignment: .leading, spacing: 1) {
            Text(message.text)
                // Not seen yet: bold, as an unread one is in any messages app.
                .font(message.live ? .subheadline.weight(.semibold) : .subheadline)
                .foregroundColor(WidgetTheme.ink)
                .lineLimit(2)
            Text(meta)
                .font(.caption)
                .foregroundColor(message.urgent ? WidgetTheme.accent : WidgetTheme.dim)
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: message.live ? SharedL10n.messageNew(message.text, meta) : "\(message.text). \(meta)"))
    }
}
