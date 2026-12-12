import Foundation

/// The personal app's quick add: the pure parts (the Android app's
/// QuickLogic.kt). The server is backend panels/quick.py: what is offered is
/// `GET /api/agent/personal/quick`, and each thing added is one action of
/// `POST /api/agent/personal/do`, sent through the offline queue
/// (Shared/Outbox.swift).

/// What can be added in two taps: an event, a task (a to-do with a due date), a list item, a meal.
enum QuickKind: String, CaseIterable, Identifiable {
    case event, task, todo, meal

    var id: String { rawValue }

    /// From a link's or the app's own memory; a list item when it says nothing.
    static func of(_ said: String?) -> QuickKind { said.flatMap(QuickKind.init(rawValue:)) ?? .todo }
}

/// One choice in a list: a calendar or a list.
struct QuickChoice: Equatable, Identifiable {
    var id: String
    var name: String
}

/// What quick add offers, with the defaults.
struct QuickChoices: Equatable {
    var calendars: [QuickChoice] = []
    var calendar: String?
    var lists: [QuickChoice] = []
    var list: String?
    /// The lists a task can go to, those that keep a due date first.
    var taskLists: [QuickChoice] = []
    var taskList: String?
    /// Ids of `taskLists` that keep a due date.
    var dueLists: Set<String> = []
    var meals = false
    var slots = ["breakfast", "lunch", "dinner", "side"]
    var slot = "dinner"
    /// Whether this person may share to the household inbox, and so sees it.
    var inbox = true

    /// The kinds this person may add: a Kid's phone has no calendar to add
    /// to. Before the server has said (`known` false), all of them.
    func kinds(known: Bool) -> [QuickKind] {
        guard known else { return QuickKind.allCases }
        var out: [QuickKind] = []
        if !calendars.isEmpty { out.append(.event) }
        if !taskLists.isEmpty { out.append(.task) }
        if !lists.isEmpty { out.append(.todo) }
        if meals { out.append(.meal) }
        return out
    }

    /// Whether a task's due date reaches the list (one that keeps none adds the item alone).
    func keepsDue(_ id: String?) -> Bool { (id ?? taskList).map(dueLists.contains) ?? false }

    static func from(_ o: [String: Any]) -> QuickChoices {
        func rows(_ key: String) -> [[String: Any]] { ((o[key] as? [Any]) ?? []).compactMap { $0 as? [String: Any] } }
        func choices(_ key: String) -> [QuickChoice] {
            rows(key).compactMap { row in
                guard let id = row["id"] as? String, !id.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
                return QuickChoice(id: id, name: row["name"] as? String ?? id)
            }
        }
        let slots = ((o["slots"] as? [Any]) ?? []).compactMap { $0 as? String }
        return QuickChoices(
            calendars: choices("calendars"), calendar: o["calendar"] as? String,
            lists: choices("lists"), list: o["list"] as? String,
            taskLists: choices("task_lists"), taskList: o["task_list"] as? String,
            dueLists: Set(rows("task_lists").filter { $0["due"] as? Bool == true }.compactMap { $0["id"] as? String }),
            meals: o["meals"] as? Bool == true,
            slots: slots.isEmpty ? ["breakfast", "lunch", "dinner", "side"] : slots,
            slot: o["slot"] as? String ?? "dinner",
            inbox: o["inbox"] as? Bool != false)
    }
}

/// The smart defaults: today, the next half hour, an hour long.
enum QuickDefaults {
    /// The next whole half hour at least 15 minutes away (2:10 → 2:30, 2:20 → 3:00).
    static func start(now: Date, calendar: Calendar = .current) -> Date {
        let parts = calendar.dateComponents([.year, .month, .day, .hour, .minute], from: now)
        var hour = parts
        hour.minute = 0
        guard let top = calendar.date(from: hour) else { return now }
        let floor = top.addingTimeInterval((parts.minute ?? 0) < 30 ? 1800 : 3600)
        return floor.timeIntervalSince(now) < 15 * 60 ? floor.addingTimeInterval(1800) : floor
    }

    /// An event's `start` and `end` as the server takes them: with the phone's offset.
    static func timed(start: Date, minutes: Int = 60, timeZone: TimeZone = .current) -> (String, String) {
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.timeZone = timeZone
        format.dateFormat = "yyyy-MM-dd'T'HH:mm':00'xxx"
        return (format.string(from: start), format.string(from: start.addingTimeInterval(Double(minutes) * 60)))
    }

    /// A day as the server takes it ("2026-03-12"), on the phone's calendar.
    static func day(_ date: Date, calendar: Calendar = .current) -> String {
        let parts = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", parts.year ?? 0, parts.month ?? 0, parts.day ?? 0)
    }

    /// An all-day event: the day, and the next (the end is exclusive).
    static func allDay(_ date: Date, calendar: Calendar = .current) -> (String, String) {
        let next = calendar.date(byAdding: .day, value: 1, to: date) ?? date.addingTimeInterval(86_400)
        return (day(date, calendar: calendar), day(next, calendar: calendar))
    }
}

/// What is being added, and the action it becomes.
struct QuickDraft: Equatable {
    var kind = QuickKind.todo
    var title = ""
    /// An event's start (with `allDay`: its day), and a meal's day.
    var when = Date()
    var allDay = false
    var calendar: String?
    var list: String?
    var taskList: String?
    /// A task's due date; nil is none.
    var due: Date?
    var slot = "dinner"

    var ready: Bool { !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    /// The action as `POST /api/agent/personal/do` takes it (without its `client_id`).
    func body(calendar clock: Calendar = .current) -> [String: Any] {
        var out: [String: Any] = ["kind": kind.rawValue,
                                  "title": String(title.trimmingCharacters(in: .whitespacesAndNewlines).prefix(200))]
        switch kind {
        case .event:
            if let calendar { out["calendar"] = calendar }
            let (start, end) = allDay ? QuickDefaults.allDay(when, calendar: clock)
                : QuickDefaults.timed(start: when, timeZone: clock.timeZone)
            out["all_day"] = allDay
            out["start"] = start
            out["end"] = end
        case .task:
            if let taskList { out["list"] = taskList }
            if let due { out["due"] = QuickDefaults.day(due, calendar: clock) }
        case .todo:
            if let list { out["list"] = list }
        case .meal:
            out["date"] = QuickDefaults.day(when, calendar: clock)
            out["slot"] = slot
        }
        return out
    }

    /// The draft as one thing waiting in the queue.
    func pending(at now: Date, calendar clock: Calendar = .current) -> Pending {
        Pending(kind: kind.rawValue, label: title.trimmingCharacters(in: .whitespacesAndNewlines),
                body: body(calendar: clock), addedAt: now)
    }
}

/// Links into the app's own sheets: `homeframe://quick` (or `/event`, `/task`,
/// `/todo`, `/meal`) and `homeframe://inbox` (or `/<item id>`).
enum PersonalLink: Equatable {
    case quick(QuickKind?)
    case inbox(String?)

    static func of(_ url: URL) -> PersonalLink? {
        guard url.scheme?.lowercased() == MessageLink.scheme else { return nil }
        let tail = url.path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        switch url.host?.lowercased() {
        case "quick": return .quick(QuickKind(rawValue: tail))
        case "inbox": return .inbox(InboxNames.isItemId(tail) ? tail : nil)
        default: return nil
        }
    }
}

/// What the inbox's and the queue's notifications are called.
enum InboxNames {
    static let thread = "homeframe-inbox"
    static let itemKey = "homeframe_inbox"
    private static let prefix = "homeframe-inbox-"
    static let droppedPrefix = "homeframe-outbox-"

    /// An inbox item's id, as the server makes them: short, plain.
    static func isItemId(_ id: String) -> Bool {
        !id.isEmpty && id.count <= 64 && id.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }
    }

    static func identifier(_ itemId: String) -> String { prefix + itemId }

    /// The inbox item a notification is about.
    static func itemId(userInfo: [AnyHashable: Any], identifier: String) -> String? {
        if let id = userInfo[itemKey] as? String, isItemId(id) { return id }
        guard identifier.hasPrefix(prefix) else { return nil }
        let id = String(identifier.dropFirst(prefix.count))
        return isItemId(id) ? id : nil
    }
}
