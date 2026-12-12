import AppIntents
import SwiftUI
import WidgetKit

/// Their chores today. From iOS 17 each is ticked on the widget itself; before
/// that a tap opens the app.
struct ChoresWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "Chores", provider: HomeProvider(widgets: ["chores"])) { entry in
            ChoresView(entry: entry)
        }
        .configurationDisplayName(Text("widget.chores.name", comment: "The chores widget's name in the widget gallery."))
        .description(Text("widget.chores.description", comment: "The chores widget's description in the widget gallery."))
        .families(home: [.systemMedium, .systemLarge], lock: [.circular])
    }
}

/// A chore ticked on the widget (`POST /api/agent/personal/do`). The widget
/// is drawn again from the server's answer.
@available(iOS 17.0, *)
struct TickChoreIntent: AppIntent {
    static let title: LocalizedStringResource = "intent.tickChore"
    static let isDiscoverable = false

    @Parameter(title: "intent.tickChore.chore") var choreId: String
    @Parameter(title: "intent.tickChore.done") var done: Bool

    init() {}

    init(choreId: String, done: Bool) {
        self.choreId = choreId
        self.done = done
    }

    func perform() async throws -> some IntentResult {
        _ = await WidgetLoader().tick(choreId: choreId, done: done)
        return .result()
    }
}

struct ChoresView: View {
    let entry: HomeEntry
    @Environment(\.widgetFamily) private var family

    private var chores: [ChoreItem]? {
        if case .ready(let snapshot) = entry.content { return ChoreItem.shown(snapshot.chores ?? []) }
        return nil
    }

    var body: some View {
        if LockFamily.of(family) != nil {
            // The Lock Screen: how many are left, in a ring's place.
            VStack(spacing: 0) {
                Image(systemName: "checklist").font(.caption)
                Text("\(ChoreItem.left(chores ?? []))").font(.title2.weight(.semibold))
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(SharedL10n.choresTitle + ": " + SharedL10n.choresLeft(ChoreItem.left(chores ?? []))))
            .accessoryGround()
            .widgetURL(WidgetTheme.open)
        } else {
            home
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .widgetGround()
                .widgetURL(WidgetTheme.open)
        }
    }

    @ViewBuilder private var home: some View {
        if let chores {
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .firstTextBaseline) {
                    Text(SharedL10n.choresTitle)
                        .font(.caption.weight(.semibold))
                        .textCase(.uppercase)
                        .foregroundColor(WidgetTheme.accent)
                    Spacer(minLength: 8)
                    if !chores.isEmpty {
                        Text(SharedL10n.choresLeft(ChoreItem.left(chores)))
                            .font(.caption)
                            .foregroundColor(WidgetTheme.dim)
                    }
                }
                if chores.isEmpty {
                    Text(SharedL10n.choresNone).font(.subheadline).foregroundColor(WidgetTheme.dim)
                } else {
                    ForEach(chores.prefix(family == .systemLarge ? 8 : 3)) { chore in
                        row(chore)
                    }
                }
                Spacer(minLength: 0)
            }
        } else {
            SetupFace()
        }
    }

    @ViewBuilder private func row(_ chore: ChoreItem) -> some View {
        if #available(iOS 17.0, *) {
            Button(intent: TickChoreIntent(choreId: chore.id, done: !chore.done)) { label(chore) }
                .buttonStyle(.plain)
        } else {
            label(chore)
        }
    }

    private func label(_ chore: ChoreItem) -> some View {
        HStack(spacing: 8) {
            Image(systemName: chore.done ? "checkmark.circle.fill" : "circle")
                .foregroundColor(chore.done ? WidgetTheme.accent : WidgetTheme.dim)
            Text(chore.name)
                .font(.subheadline)
                .foregroundColor(chore.done ? WidgetTheme.dim : WidgetTheme.ink)
                .strikethrough(chore.done)
                .lineLimit(1)
            Spacer(minLength: 0)
        }
        .frame(minHeight: 22)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(chore.done ? SharedL10n.choreDone(chore.name) : SharedL10n.choreTodo(chore.name)))
    }
}
