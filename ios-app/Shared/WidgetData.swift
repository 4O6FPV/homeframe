import Foundation

/// What the personal app's widgets show, as the server says it
/// (`GET /api/agent/personal`, backend api/agent.py `agent_personal`,
/// panels/quick.py). The same fields the Android app's widgets read
/// (tv-app/tablet PersonalLogic.kt, QuickLogic.kt). Compiled into the app and
/// into its widget extension.

/// The person's next event today.
struct NextEvent: Codable, Equatable {
    var title: String
    var startMs: Double
    var allDay: Bool
    var location: String

    var start: Date { Date(timeIntervalSince1970: startMs / 1000) }

    static func from(_ object: [String: Any]?) -> NextEvent? {
        guard let object, let title = object["title"] as? String,
              !title.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
        return NextEvent(
            title: title,
            startMs: (object["start_ms"] as? NSNumber)?.doubleValue ?? 0,
            allDay: object["all_day"] as? Bool ?? false,
            location: object["location"] as? String ?? "")
    }

    /// "9:30 AM · Clinic", "All day", or the time alone.
    func line(locale: Locale = .current, timeZone: TimeZone = .current) -> String {
        let time: String
        if allDay {
            time = SharedL10n.allDay
        } else {
            let format = DateFormatter()
            format.locale = locale
            format.timeZone = timeZone
            format.dateStyle = .none
            format.timeStyle = .short
            time = format.string(from: start)
        }
        return [time, location]
            .filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }
            .joined(separator: " · ")
    }
}

/// One of their chores today.
struct ChoreItem: Codable, Equatable, Identifiable {
    var id: String
    var name: String
    var points: Int
    var done: Bool

    static func parseAll(_ value: Any?) -> [ChoreItem]? {
        guard let rows = value as? [Any] else { return nil }
        return rows.compactMap { row in
            guard let object = row as? [String: Any], let id = object["id"] as? String,
                  !id.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
            return ChoreItem(
                id: id, name: object["name"] as? String ?? id,
                points: (object["points"] as? NSNumber)?.intValue ?? 0,
                done: object["done"] as? Bool ?? false)
        }
    }

    /// What a widget shows: still to do first, then the done ones.
    static func shown(_ chores: [ChoreItem]) -> [ChoreItem] {
        chores.filter { !$0.done } + chores.filter(\.done)
    }

    static func left(_ chores: [ChoreItem]) -> Int { chores.filter { !$0.done }.count }
}

/// Who is home and what is open. `open` is nil for someone who is not told
/// (a Kid's or a Guest's app: the server leaves it out).
struct Household: Codable, Equatable {
    var home: [String]
    var away: [String]
    var open: [String]?
    var openCount: Int

    static func from(_ object: [String: Any]?) -> Household? {
        guard let object else { return nil }
        func names(_ key: String) -> [String]? { (object[key] as? [Any])?.compactMap { $0 as? String } }
        let open = names("open")
        return Household(
            home: names("home") ?? [], away: names("away") ?? [], open: open,
            openCount: (object["open_count"] as? NSNumber)?.intValue ?? open?.count ?? 0)
    }

    /// "Home: Ada, Sam" or "Nobody's home".
    var homeLine: String {
        home.isEmpty ? SharedL10n.nobodyHome : SharedL10n.home(home.joined(separator: ", "))
    }

    /// "Open: Back door", "Open: Back door and 2 more", "Doors and windows closed"; nil when not told.
    var openLine: String? {
        guard let open else { return nil }
        if openCount == 0 { return SharedL10n.allClosed }
        let named = open.joined(separator: ", ")
        if openCount > open.count { return SharedL10n.openMore(named, openCount - open.count) }
        return SharedL10n.open(named)
    }
}

/// One of their latest messages, for the messages widget (#241): the poll's
/// `recent_messages` with `widgets=messages` (backend panels/personal.py
/// `recent_messages`; Android `RecentMessage`). `live`: not seen yet anywhere,
/// so a tap opens it and marks it seen, as its notification does.
struct RecentMessage: Codable, Equatable, Identifiable {
    var id: String
    var text: String
    var from: String
    var urgent: Bool
    var sentAt: Double
    var live: Bool

    /// How many a widget shows, at most.
    static let shown = 3

    static func parseAll(_ value: Any?) -> [RecentMessage]? {
        guard let rows = value as? [Any] else { return nil }
        return rows.compactMap { row in
            guard let object = row as? [String: Any], let id = object["id"] as? String, !id.isEmpty,
                  let text = object["text"] as? String,
                  !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
            return RecentMessage(
                id: id, text: text, from: object["from"] as? String ?? "",
                urgent: object["urgent"] as? Bool ?? false,
                sentAt: (object["sent_at"] as? NSNumber)?.doubleValue ?? 0,
                live: object["live"] as? Bool ?? false)
        }
    }

    /// "9:30 AM" today, else "Mon" within the week, else a short date.
    func time(now: Date, locale: Locale = .current, timeZone: TimeZone = .current) -> String {
        guard sentAt > 0 else { return "" }
        let sent = Date(timeIntervalSince1970: sentAt)
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = timeZone
        let format = DateFormatter()
        format.locale = locale
        format.timeZone = timeZone
        if calendar.isDate(sent, inSameDayAs: now) {
            format.dateStyle = .none
            format.timeStyle = .short
        } else if now.timeIntervalSince(sent) < 6 * 86_400 {
            format.setLocalizedDateFormatFromTemplate("EEE")
        } else {
            format.dateStyle = .short
            format.timeStyle = .none
        }
        return format.string(from: sent)
    }

    /// "From Alex · 9:30 AM · Urgent".
    func meta(now: Date, locale: Locale = .current, timeZone: TimeZone = .current) -> String {
        [from.isEmpty ? "" : SharedL10n.messageFrom(from), time(now: now, locale: locale, timeZone: timeZone),
         urgent ? SharedL10n.messagesUrgent : ""]
            .filter { !$0.isEmpty }
            .joined(separator: " · ")
    }

    /// Where a tap on it goes: the message itself while it is new (the board
    /// opens and it is marked seen), else the app.
    var link: URL? { live ? MessageLink.url(id) : nil }
}

/// What the widgets were last told, kept in the app group so a widget has
/// something to show before (or without) an answer from the server.
struct WidgetSnapshot: Codable, Equatable {
    var nextEvent: NextEvent?
    /// Nil: never asked for.
    var chores: [ChoreItem]?
    var household: Household?
    /// Their latest messages (#241). Nil: never asked for.
    var messages: [RecentMessage]?
    var updatedAt: Date?

    /// The snapshot after an answer of `GET /api/agent/personal`. The next
    /// event is in every answer; chores and the household only when asked for
    /// (`widgets=`), so what an answer leaves out is kept.
    func merged(_ object: [String: Any], at now: Date) -> WidgetSnapshot {
        var next = self
        next.nextEvent = NextEvent.from(object["next_event"] as? [String: Any])
        if let chores = ChoreItem.parseAll(object["chores"]) { next.chores = chores }
        if let household = Household.from(object["household"] as? [String: Any]) {
            next.household = household
        }
        if let messages = RecentMessage.parseAll(object["recent_messages"]) { next.messages = messages }
        next.updatedAt = now
        return next
    }

    /// The same, with this message seen (opened in the app): no longer new on the widget.
    func seen(_ messageId: String) -> WidgetSnapshot {
        var next = self
        next.messages = messages?.map { message in
            var message = message
            if message.id == messageId { message.live = false }
            return message
        }
        return next
    }
}

/// What the app tells its widgets about itself: whether it is someone's own
/// app at all, where its server is, and the scene its control runs. Never the
/// device key: that is the keychain's (`SharedCredentials`).
struct AppLink: Codable, Equatable {
    /// Paired, and someone's own app (a room's screen has no widgets).
    var personal = false
    var lan = ""
    var publicURL = ""
    var lastGood = ""
    var person = ""
    /// The scene or script the control runs, and its name.
    var tileEntity = ""
    var tileName = ""

    /// The addresses to try, the one that answered last first.
    var bases: [String] {
        var all: [String] = []
        for base in [lastGood, lan, publicURL] where !base.isEmpty && !all.contains(base) {
            all.append(base)
        }
        // Only the server's own two addresses: a stale "last good" is not one.
        return all.filter { $0 == lan || $0 == publicURL }
    }
}

/// What a widget has to show.
enum WidgetContent: Equatable {
    /// Not paired, or a room's screen: "Open Homeframe to set up".
    case setup
    case ready(WidgetSnapshot)
}

/// When a widget asks again.
enum WidgetSchedule {
    /// iOS decides in the end; this is the soonest worth asking for.
    static let refreshSeconds: TimeInterval = 20 * 60

    /// The next ask: in twenty minutes, or just after the next event has
    /// started when that is sooner (the widget then shows the one after it).
    static func nextRefresh(now: Date, event: NextEvent?) -> Date {
        let regular = now.addingTimeInterval(refreshSeconds)
        guard let event, !event.allDay else { return regular }
        let after = event.start.addingTimeInterval(60)
        return after > now && after < regular ? after : regular
    }
}
