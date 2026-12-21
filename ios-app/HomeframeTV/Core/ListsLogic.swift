import Foundation

/// The lists page (the Android TV app's ListsScreen, #241) and a task's details
/// on it (#239): what they show, without SwiftUI in the way (unit-tested).
///
/// The lists always come from the server (`tv_lists`, `tv_list_check`,
/// `tv_list_update`, backend tv/ha_proxy.py): Homeframe's own lists live there,
/// and the server holds the TV's profile (a Guest TV is sent no lists; a list
/// the profile may not change is read only). Only the details a list keeps are
/// offered: the server reads them from the list's own state and sends them as
/// its `fields`, the screens' own rules (frontend widgets/tier2/todo-details.js).
/// The day and the time move by steps and choices, never typed.

/// What a task on a list can be given here; none: no Details button.
struct TaskFields: Equatable {
    var due = false
    var dueTime = false
    var priorities: [String] = []
    var parent = false

    var any: Bool { due || !priorities.isEmpty || parent }

    init(due: Bool = false, dueTime: Bool = false, priorities: [String] = [], parent: Bool = false) {
        self.due = due
        self.dueTime = dueTime
        self.priorities = priorities
        self.parent = parent
    }

    init(_ j: J) {
        due = j["due"].bool == true
        dueTime = due && j["due_time"].bool == true
        let kept = j["priorities"].strings
        priorities = ListsLogic.priorities.filter(kept.contains)
        parent = j["parent"].bool == true
    }
}

/// One item; a task manager's `due` ("2026-12-24", or a date and time),
/// `priority` and `parent` (another item's uid) only where its list has them,
/// and `waiting` while the change made here has not reached it yet.
struct ListItem: Equatable, Identifiable {
    var uid: String
    var summary: String
    var done: Bool
    var due = ""
    var priority = ""
    var parent = ""
    var waiting = false

    var id: String { uid }
}

struct HouseList: Equatable, Identifiable {
    var id: String
    var name: String
    var mayCheck: Bool
    var read: Bool
    var items: [ListItem]
    var fields = TaskFields()

    var open: [ListItem] { items.filter { !$0.done } }
    var done: [ListItem] { items.filter(\.done) }
}

/// A task as the editor holds it: `day` "2026-12-24" or nil (no due date),
/// `time` minutes after midnight or nil (only with a day).
struct TaskDraft: Equatable {
    var day: String?
    var time: Int?
    var priority = ""
    var parent = ""
}

/// A row of the list: an item, and whether it sits under its parent.
struct ListRow: Equatable, Identifiable {
    var item: ListItem
    var sub: Bool
    var id: String { item.uid }
}

/// When a task is due, for its line on the list.
enum TaskDue: Equatable {
    case overdue
    case today(time: Int?)
    case tomorrow(time: Int?)
    case on(day: String)
}

enum ListsLogic {
    static let priorities = ["high", "medium", "low"]
    /// How far one press of the time's − or + moves it, in minutes.
    static let timeStep = 30
    /// The time a due time starts at when one is first given: 9:00.
    static let firstTime = 9 * 60

    // MARK: the server's answers

    /// The lists in a `tv_answer` to `tv_lists`; nil when the server said no.
    static func parse(_ answer: J?) -> [HouseList]? {
        guard let answer, answer["ok"].bool == true else { return nil }
        return answer["lists"].array.compactMap { o in
            guard let id = o["id"].string else { return nil }
            let items: [ListItem] = o["items"].array.compactMap { i in
                guard let uid = i["uid"].string else { return nil }
                return ListItem(uid: uid, summary: i["summary"].str, done: i["done"].bool == true,
                                due: i["due"].str, priority: i["priority"].str, parent: i["parent"].str,
                                waiting: i["waiting"].bool == true)
            }
            let name = o["name"].string ?? String(id.split(separator: ".").last ?? "")
            return HouseList(id: id, name: name, mayCheck: o["may_check"].bool == true,
                             read: o["read"].bool != false, items: items, fields: TaskFields(o["fields"]))
        }
    }

    /// Which list to open for `wanted` as said ("shopping"): by its id, then its name; else the first.
    static func pick(_ lists: [HouseList], wanted: String?) -> Int {
        var w = (wanted ?? "").trimmingCharacters(in: .whitespaces).lowercased()
        if w.hasSuffix(" list") { w = String(w.dropLast(5)) }
        if w.isEmpty || lists.isEmpty { return 0 }
        if let i = lists.firstIndex(where: {
            let id = $0.id.lowercased().replacingOccurrences(of: "todo.", with: "")
            return id == w || id.hasSuffix("_\(w)") || id.hasPrefix("\(w)_")
        }) { return i }
        return lists.firstIndex { $0.name.lowercased().replacingOccurrences(of: " list", with: "").contains(w) } ?? 0
    }

    /// `lists` with one item ticked off (or back on), as the page shows it before the server answers.
    static func ticked(_ lists: [HouseList], list: String, uid: String, done: Bool) -> [HouseList] {
        lists.map { l in
            guard l.id == list else { return l }
            var l = l
            l.items = l.items.map { var i = $0; if i.uid == uid { i.done = done }; return i }
            return l
        }
    }

    // MARK: a task's details

    /// A due date or time as the server sends it: its day and minutes after midnight in `calendar`'s zone.
    static func dueOf(_ due: String, calendar: Calendar) -> (day: String, time: Int?)? {
        if due.count < 10 { return nil }
        if due.count == 10 { return dayDate(due, calendar: calendar) == nil ? nil : (due, nil) }
        var date: Date?
        let withZone = ISO8601DateFormatter()
        date = withZone.date(from: due)
        if date == nil {
            let local = DateFormatter()
            local.calendar = calendar
            local.timeZone = calendar.timeZone
            local.locale = Locale(identifier: "en_US_POSIX")
            for format in ["yyyy-MM-dd'T'HH:mm:ss", "yyyy-MM-dd'T'HH:mm"] where date == nil {
                local.dateFormat = format
                date = local.date(from: due)
            }
        }
        guard let date else { return nil }
        let parts = calendar.dateComponents([.year, .month, .day, .hour, .minute], from: date)
        return (isoDay(parts), (parts.hour ?? 0) * 60 + (parts.minute ?? 0))
    }

    static func draft(of item: ListItem, calendar: Calendar) -> TaskDraft {
        let due = dueOf(item.due, calendar: calendar)
        return TaskDraft(day: due?.day, time: due?.time,
                         priority: priorities.contains(item.priority) ? item.priority : "", parent: item.parent)
    }

    /// The day moved by `days`; from `today` when there was none.
    static func shiftDay(_ day: String?, by days: Int, today: String, calendar: Calendar) -> String {
        let from = day.flatMap { dayDate($0, calendar: calendar) } ?? dayDate(today, calendar: calendar) ?? Date()
        let moved = calendar.date(byAdding: .day, value: days, to: from) ?? from
        return isoDay(calendar.dateComponents([.year, .month, .day], from: moved))
    }

    /// The time moved by `minutes`, kept within the day; the first press gives 9:00.
    static func shiftTime(_ time: Int?, by minutes: Int) -> Int {
        guard let time else { return firstTime }
        return min(max(time + minutes, 0), 24 * 60 - timeStep)
    }

    /// What to send for the change (`tv_list_update`): only what changed and
    /// only what the list keeps; Home Assistant's `due_date` or `due_datetime`
    /// (null clears), Homeframe's `priority` and `parent` ("" clears). Nil when
    /// nothing changed.
    static func patch(_ draft: TaskDraft, from first: TaskDraft, fields: TaskFields) -> [String: Any]? {
        var out: [String: Any] = [:]
        let dueChanged = draft.day != first.day || (draft.day != nil && draft.time != first.time)
        if fields.due && dueChanged {
            if let day = draft.day {
                if let time = draft.time, fields.dueTime {
                    out["due_datetime"] = "\(day)T\(clock(time)):00"
                } else {
                    out["due_date"] = day
                }
            } else {
                out["due_date"] = NSNull()
            }
        }
        if !fields.priorities.isEmpty && draft.priority != first.priority { out["priority"] = draft.priority }
        if fields.parent && draft.parent != first.parent { out["parent"] = draft.parent }
        return out.isEmpty ? nil : out
    }

    /// The tasks this one could sit under: open ones, not itself, not its own sub-tasks.
    static func parentChoices(_ item: ListItem, in items: [ListItem]) -> [ListItem] {
        items.filter { $0.uid != item.uid && !$0.done && $0.parent != item.uid }
    }

    /// The open tasks in order, each sub-task (one level deep) under its
    /// parent, with whether it is one: the screens' nesting (todo.js).
    static func nested(_ items: [ListItem]) -> [ListRow] {
        let shown = Set(items.map(\.uid))
        var under: [String: [ListItem]] = [:]
        for item in items where shown.contains(item.parent) && item.parent != item.uid {
            under[item.parent, default: []].append(item)
        }
        var placed = Set<String>()
        var out: [ListRow] = []
        func place(_ item: ListItem, _ sub: Bool) {
            if !placed.insert(item.uid).inserted { return }
            out.append(ListRow(item: item, sub: sub))
            for child in under[item.uid] ?? [] { place(child, true) }
        }
        for item in items where !shown.contains(item.parent) || item.parent == item.uid { place(item, false) }
        for item in items { place(item, true) }  // a loop of parents: still shown
        return out
    }

    /// When a task is due; nil when it has no due date or is done.
    static func due(_ item: ListItem, now: Date, calendar: Calendar) -> TaskDue? {
        if item.done { return nil }
        guard let when = dueOf(item.due, calendar: calendar) else { return nil }
        let day = when.day, time = when.time
        let today = isoDay(calendar.dateComponents([.year, .month, .day], from: now))
        let nowParts = calendar.dateComponents([.hour, .minute], from: now)
        let minute = (nowParts.hour ?? 0) * 60 + (nowParts.minute ?? 0)
        let late: Bool
        if let time { late = day < today || (day == today && time < minute) } else { late = day < today }
        if late { return .overdue }
        if day == today { return .today(time: time) }
        if day == shiftDay(today, by: 1, today: today, calendar: calendar) { return .tomorrow(time: time) }
        return .on(day: day)
    }

    /// `lists` with one task's details as saved, shown before the lists are read again.
    static func applied(_ lists: [HouseList], list: String, uid: String, draft: TaskDraft,
                        fields: TaskFields) -> [HouseList] {
        lists.map { l in
            guard l.id == list else { return l }
            var l = l
            l.items = l.items.map { item in
                guard item.uid == uid else { return item }
                var item = item
                if let day = draft.day {
                    item.due = draft.time.map { fields.dueTime ? "\(day)T\(clock($0)):00" : day } ?? day
                } else {
                    item.due = ""
                }
                item.priority = draft.priority
                item.parent = draft.parent
                return item
            }
            return l
        }
    }

    // MARK: days and times

    /// "09:30" from minutes after midnight.
    static func clock(_ minutes: Int) -> String { String(format: "%02d:%02d", minutes / 60, minutes % 60) }

    static func today(_ now: Date, calendar: Calendar) -> String {
        isoDay(calendar.dateComponents([.year, .month, .day], from: now))
    }

    static func dayDate(_ day: String, calendar: Calendar) -> Date? {
        let parts = day.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    private static func isoDay(_ parts: DateComponents) -> String {
        String(format: "%04d-%02d-%02d", parts.year ?? 0, parts.month ?? 0, parts.day ?? 0)
    }
}
