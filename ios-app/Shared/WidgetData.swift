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

/// A chore up for grabs (#136): one for anyone, or an away person's
/// (`fromName`). A tap claims it: it becomes theirs, with its points. The
/// poll's `grabs` with `widgets=chores` (backend panels/quick.py `my_grabs`;
/// Android `GrabItem`).
struct GrabItem: Codable, Equatable, Identifiable {
    var id: String
    var name: String
    var points: Int
    var fromName: String?

    static func parseAll(_ value: Any?) -> [GrabItem]? {
        guard let rows = value as? [Any] else { return nil }
        return rows.compactMap { row in
            guard let object = row as? [String: Any], let id = object["id"] as? String,
                  !id.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
            let from = (object["from_name"] as? String).flatMap { $0.isEmpty ? nil : $0 }
            return GrabItem(id: id, name: object["name"] as? String ?? id,
                            points: (object["points"] as? NSNumber)?.intValue ?? 0, fromName: from)
        }
    }
}

/// One feeding: when (ISO 8601, with its offset) and by whom (nil: not said,
/// or this phone's, still waiting to be sent).
struct Feeding: Codable, Equatable {
    var at: String
    var byName: String?
}

/// A pet and today's feedings (#136), for the chores widget: the poll's
/// `pets` (backend panels/quick.py `widget_pets`; Android `PetItem`).
/// `meals`: the times the house set ("HH:MM").
struct PetItem: Codable, Equatable, Identifiable {
    var id: String
    var name: String
    var fed: [Feeding]
    var meals: [String] = []

    static func parseAll(_ value: Any?) -> [PetItem]? {
        guard let rows = value as? [Any] else { return nil }
        return rows.compactMap { row in
            guard let object = row as? [String: Any], let id = object["id"] as? String,
                  !id.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
            let fed: [Feeding] = ((object["fed"] as? [Any]) ?? []).compactMap { item in
                guard let feeding = item as? [String: Any], let at = feeding["at"] as? String else { return nil }
                let by = (feeding["by_name"] as? String).flatMap { $0.isEmpty ? nil : $0 }
                return Feeding(at: at, byName: by)
            }
            return PetItem(id: id, name: object["name"] as? String ?? id, fed: fed,
                           meals: (object["meals"] as? [Any])?.compactMap { $0 as? String } ?? [])
        }
    }
}

/// Where a pet's day stands (the board's core/pets.js `petMeal`; Android
/// `PetMeal`): fed for the meal it is on now (or today, with no meal times),
/// that feeding, the next meal time today, and whether no meal is due yet. A
/// feeding up to an hour early counts for the meal it comes before.
struct PetMeal: Equatable {
    var fed: Bool
    var last: Feeding?
    var next: String?
    var waiting: Bool

    static let earlyMinutes = 60

    static func date(_ at: String) -> Date? {
        let format = ISO8601DateFormatter()
        if let date = format.date(from: at) { return date }
        format.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return format.date(from: at)
    }

    private static func minutes(_ hhmm: String) -> Int? {
        let parts = hhmm.split(separator: ":")
        guard parts.count == 2, let h = Int(parts[0]), let m = Int(parts[1]) else { return nil }
        return h * 60 + m
    }

    static func of(_ pet: PetItem, now: Date, calendar: Calendar = .current) -> PetMeal {
        let meals = pet.meals.compactMap(minutes).sorted()
        guard !meals.isEmpty else {
            let last = pet.fed.last
            return PetMeal(fed: last != nil, last: last, next: nil, waiting: false)
        }
        func minuteOfDay(_ date: Date) -> Int {
            let parts = calendar.dateComponents([.hour, .minute], from: date)
            return (parts.hour ?? 0) * 60 + (parts.minute ?? 0)
        }
        let at = minuteOfDay(now)
        var on = -1
        for (index, meal) in meals.enumerated() where at >= meal - earlyMinutes { on = index }
        let from = on < 0 ? 0 : max(0, meals[on] - earlyMinutes)
        let last = pet.fed.last { feeding in
            guard let when = date(feeding.at) else { return false }
            return minuteOfDay(when) >= from
        }
        let ahead = meals.first { $0 > at }
        return PetMeal(fed: last != nil, last: last,
                       next: ahead.map { String(format: "%02d:%02d", $0 / 60, $0 % 60) },
                       waiting: last == nil && (on < 0 || at < meals[on]))
    }

    /// "Fed 7:12 AM · Sam", "Next meal 6:00 PM", "Not fed yet".
    func words(locale: Locale = .current, timeZone: TimeZone = .current) -> String {
        let format = DateFormatter()
        format.locale = locale
        format.timeZone = timeZone
        format.dateStyle = .none
        format.timeStyle = .short
        if fed, let last, let when = PetMeal.date(last.at) {
            let time = format.string(from: when)
            return last.byName.map { SharedL10n.petFedBy(time, $0) } ?? SharedL10n.petFed(time)
        }
        if waiting, let next, let minutes = PetMeal.minutes(next) {
            var calendar = Calendar(identifier: .gregorian)
            calendar.timeZone = timeZone
            let start = calendar.startOfDay(for: Date())
            return SharedL10n.petNext(format.string(from: start.addingTimeInterval(TimeInterval(minutes * 60))))
        }
        return SharedL10n.petNotFed
    }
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
    /// The chores up for grabs and the pets (#136), with the chores. Nil: never asked for.
    var grabs: [GrabItem]?
    var pets: [PetItem]?
    var updatedAt: Date?

    /// The snapshot after an answer of `GET /api/agent/personal`. The next
    /// event is in every answer; chores and the household only when asked for
    /// (`widgets=`), so what an answer leaves out is kept.
    func merged(_ object: [String: Any], at now: Date) -> WidgetSnapshot {
        var next = self
        next.nextEvent = NextEvent.from(object["next_event"] as? [String: Any])
        if let chores = ChoreItem.parseAll(object["chores"]) { next.chores = chores }
        if let grabs = GrabItem.parseAll(object["grabs"]) { next.grabs = grabs }
        if let pets = PetItem.parseAll(object["pets"]) { next.pets = pets }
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
