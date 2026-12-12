import SwiftUI
import WidgetKit

/// Who's home, anything open, and their next event.
struct HouseholdWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "Household", provider: HomeProvider(widgets: ["household"])) { entry in
            HouseholdView(entry: entry)
        }
        .configurationDisplayName(Text("widget.household.name", comment: "The household widget's name in the widget gallery."))
        .description(Text("widget.household.description", comment: "The household widget's description in the widget gallery."))
        .families(home: [.systemMedium], lock: [.rectangular])
    }
}

struct HouseholdView: View {
    let entry: HomeEntry
    @Environment(\.widgetFamily) private var family

    private var snapshot: WidgetSnapshot? {
        if case .ready(let snapshot) = entry.content { return snapshot }
        return nil
    }

    private var nextLine: String {
        guard let event = snapshot?.nextEvent else { return SharedL10n.householdNoEvent }
        return SharedL10n.householdNext(
            [event.title, event.line()].filter { !$0.isEmpty }.joined(separator: " · "))
    }

    var body: some View {
        if LockFamily.of(family) != nil {
            VStack(alignment: .leading, spacing: 1) {
                if let house = snapshot?.household {
                    Text(house.homeLine).font(.headline).lineLimit(1)
                    if let open = house.openLine { Text(open).font(.caption).lineLimit(2) }
                } else {
                    Text(snapshot == nil ? SharedL10n.setup : SharedL10n.householdTitle)
                        .font(.headline).lineLimit(2)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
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
        if let snapshot {
            VStack(alignment: .leading, spacing: 6) {
                Text(SharedL10n.householdTitle)
                    .font(.caption.weight(.semibold))
                    .textCase(.uppercase)
                    .foregroundColor(WidgetTheme.accent)
                if let house = snapshot.household {
                    Text(house.homeLine).font(.headline).foregroundColor(WidgetTheme.ink).lineLimit(2)
                    if let open = house.openLine {
                        Text(open)
                            .font(.subheadline)
                            .foregroundColor(house.openCount > 0 ? WidgetTheme.accent : WidgetTheme.dim)
                            .lineLimit(2)
                    }
                }
                Spacer(minLength: 0)
                Text(nextLine).font(.subheadline).foregroundColor(WidgetTheme.dim).lineLimit(1)
            }
        } else {
            SetupFace()
        }
    }
}
