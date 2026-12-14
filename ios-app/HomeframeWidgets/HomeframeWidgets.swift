import SwiftUI
import WidgetKit

/// The personal app's widgets: the Android app's four (tv-app/tablet
/// `NextEventWidget`, `ChoresWidget`, `HouseholdWidget`, `MessagesWidget`), on
/// the Home Screen and, from iOS 16, the Lock Screen; and from iOS 18 its two
/// quick-settings tiles as controls (Control Center, the Lock Screen, the
/// Action button).
@main
struct HomeframeWidgets: WidgetBundle {
    var body: some Widget {
        NextEventWidget()
        ChoresWidget()
        HouseholdWidget()
        MessagesWidget()
        controls
    }

    @WidgetBundleBuilder private var controls: some Widget {
        if #available(iOS 18.0, *) {
            SceneControl()
            QuickAddControl()
        }
    }
}

/// One moment of a widget.
struct HomeEntry: TimelineEntry {
    let date: Date
    let content: WidgetContent
}

/// Asks the server itself (`WidgetLoader`), so a widget is current without
/// the app being opened; iOS decides how often it really may.
struct HomeProvider: TimelineProvider {
    /// What to bring beside the next event: "chores", "household", "messages".
    let widgets: [String]

    private static let sample = WidgetSnapshot(
        nextEvent: NextEvent(title: "Dentist", startMs: 0, allDay: true, location: ""),
        chores: [ChoreItem(id: "1", name: "Feed the cat", points: 1, done: true),
                 ChoreItem(id: "2", name: "Take out the recycling", points: 2, done: false)],
        household: Household(home: ["Ada", "Sam"], away: [], open: [], openCount: 0),
        messages: [RecentMessage(id: "0123456789ab", text: "Dinner’s ready", from: "Ada",
                                 urgent: false, sentAt: 0, live: true)])

    func placeholder(in context: Context) -> HomeEntry {
        HomeEntry(date: Date(), content: .ready(Self.sample))
    }

    func getSnapshot(in context: Context, completion: @escaping (HomeEntry) -> Void) {
        if context.isPreview {
            // The widget gallery: the person's own data when there is some, else a sample.
            let files = SharedFiles.group
            let kept = files.snapshot
            let own = files.link.personal && kept.updatedAt != nil
            completion(HomeEntry(date: Date(), content: .ready(own ? kept : Self.sample)))
            return
        }
        Task { completion(HomeEntry(date: Date(), content: await WidgetLoader().load(widgets: widgets))) }
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<HomeEntry>) -> Void) {
        Task {
            let content = await WidgetLoader().load(widgets: widgets)
            let now = Date()
            var event: NextEvent?
            if case .ready(let snapshot) = content { event = snapshot.nextEvent }
            completion(Timeline(
                entries: [HomeEntry(date: now, content: content)],
                policy: .after(WidgetSchedule.nextRefresh(now: now, event: event))))
        }
    }
}

/// Homeframe's dark board look, as the app wears it (UI/Theme.swift).
enum WidgetTheme {
    static let paper = Color(red: 0x0B / 255, green: 0x0E / 255, blue: 0x13 / 255)
    static let ink = Color(red: 0xEA / 255, green: 0xEE / 255, blue: 0xF4 / 255)
    static let dim = Color(red: 0x8E / 255, green: 0x9A / 255, blue: 0xA8 / 255)
    static let accent = Color(red: 0xED / 255, green: 0xA6 / 255, blue: 0x3F / 255)

    /// A tap anywhere on a widget opens the app.
    static let open = URL(string: "homeframe://open")!
}

extension View {
    /// The widget's ground: iOS 17 wants it said this way, older ones as a background.
    @ViewBuilder func widgetGround() -> some View {
        if #available(iOS 17.0, *) {
            containerBackground(for: .widget) { WidgetTheme.paper }
        } else {
            padding(14).background(WidgetTheme.paper)
        }
    }

    /// The Lock Screen's widgets have no ground of their own.
    @ViewBuilder func accessoryGround() -> some View {
        if #available(iOS 17.0, *) {
            containerBackground(for: .widget) { Color.clear }
        } else {
            self
        }
    }
}

extension WidgetConfiguration {
    /// The Home Screen's sizes, and the Lock Screen's from iOS 16.
    func families(home: [WidgetFamily], lock: [LockFamily]) -> some WidgetConfiguration {
        var all = home
        if #available(iOS 16.0, *) {
            all += lock.map(\.family)
        }
        return supportedFamilies(all)
    }
}

/// The Lock Screen's widget shapes, nameable on iOS 15 too.
enum LockFamily {
    case circular, rectangular, inline

    @available(iOS 16.0, *)
    var family: WidgetFamily {
        switch self {
        case .circular: return .accessoryCircular
        case .rectangular: return .accessoryRectangular
        case .inline: return .accessoryInline
        }
    }

    /// Which Lock Screen shape this is, or nil on the Home Screen.
    static func of(_ family: WidgetFamily) -> LockFamily? {
        guard #available(iOS 16.0, *) else { return nil }
        switch family {
        case .accessoryCircular: return .circular
        case .accessoryRectangular: return .rectangular
        case .accessoryInline: return .inline
        default: return nil
        }
    }
}

/// "Open Homeframe to set up", on a device that is not someone's own app.
struct SetupFace: View {
    var body: some View {
        Text(SharedL10n.setup)
            .font(.subheadline.weight(.medium))
            .foregroundColor(WidgetTheme.dim)
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }
}
