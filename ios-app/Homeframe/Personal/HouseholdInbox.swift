import Foundation

/// The household inbox on the phone: the pure parts (the Android app's
/// InboxLogic.kt). The server is backend api/inbox_phone.py and
/// inbox/decide.py: it decides what this person may approve and says so per
/// proposal (`may`), so the phone never offers a Kid a calendar event.

/// What the server gave to link this person's Signal or Telegram: the code, the number to
/// send it to, and a link that opens it.
struct ChatLink: Equatable {
    var code: String
    var number: String
    var link: URL?

    static func parse(_ object: [String: Any], site: String = "https://signal.me/") -> ChatLink? {
        guard let code = object["code"] as? String, !code.isEmpty else { return nil }
        let link = (object["link"] as? String).flatMap { $0.hasPrefix(site) ? URL(string: $0) : nil }
        return ChatLink(code: code, number: object["bot"] as? String ?? "", link: link)
    }
}

/// An item with proposals waiting, from the app's check with its server
/// (`inbox` of `GET /api/agent/personal`): "3 things from the school flyer".
struct InboxWaiting: Equatable {
    var id: String
    var count: Int
    var headline: String

    static func parseAll(_ value: Any?) -> [InboxWaiting] {
        ((value as? [Any]) ?? []).compactMap { row in
            guard let object = row as? [String: Any], let id = object["id"] as? String, !id.isEmpty else { return nil }
            return InboxWaiting(id: id, count: (object["count"] as? NSNumber)?.intValue ?? 0,
                                headline: object["headline"] as? String ?? "")
        }
    }
}

/// When to notify: an item that is new, or that was read again and proposes more.
enum InboxNotifyPolicy {
    /// `known` is what was notified, as "id=count" entries.
    static func fresh(_ waiting: [InboxWaiting], known: [String]) -> [InboxWaiting] {
        let told = counts(known)
        return waiting.filter { $0.count > 0 && $0.count > (told[$0.id] ?? 0) }
    }

    /// What to remember: the items still waiting, at the most they were notified for.
    static func remembered(_ waiting: [InboxWaiting], known: [String]) -> [String] {
        let told = counts(known)
        return waiting.map { "\($0.id)=\(max($0.count, told[$0.id] ?? 0))" }
    }

    private static func counts(_ known: [String]) -> [String: Int] {
        var out: [String: Int] = [:]
        for entry in known {
            guard let cut = entry.lastIndex(of: "="), let count = Int(entry[entry.index(after: cut)...]) else { continue }
            out[String(entry[..<cut])] = count
        }
        return out
    }
}

/// One proposal, as the phone shows it.
struct InboxProposal: Equatable, Identifiable {
    var id: String
    var kind = "event"
    var status = "proposed"
    var title = ""
    var confidence = 0.6
    var source = ""
    var who: [String] = []
    var allDay = false
    var start = ""
    var end = ""
    var location = ""
    var `repeat` = ""
    var due = ""
    var date = ""
    var slot = ""
    var warnings: [String] = []
    var error = ""
    /// Whether this person may approve it (a Kid: not an event).
    var may = false
    /// Where it goes: an event's calendar, a list item's list (entity ids).
    var calendar = ""
    var list = ""

    var waiting: Bool { status == "proposed" }

    static func from(_ o: [String: Any]) -> InboxProposal {
        func text(_ key: String) -> String { o[key] as? String ?? "" }
        return InboxProposal(
            id: text("id"), kind: o["kind"] as? String ?? "event", status: o["status"] as? String ?? "proposed",
            title: text("title"), confidence: (o["confidence"] as? NSNumber)?.doubleValue ?? 0.6,
            source: text("source"),
            who: ((o["who"] as? [Any]) ?? []).compactMap { ($0 as? [String: Any])?["name"] as? String },
            allDay: o["all_day"] as? Bool ?? false, start: text("start"), end: text("end"),
            location: text("location"), repeat: text("repeat"), due: text("due"), date: text("date"),
            slot: text("slot"), warnings: ((o["warnings"] as? [Any]) ?? []).compactMap { $0 as? String },
            error: text("error"), may: o["may"] as? Bool ?? false, calendar: text("calendar"), list: text("list"))
    }
}

/// One item in the inbox, with its proposals.
struct InboxEntry: Equatable, Identifiable {
    var id: String
    var title = ""
    var note = ""
    var byName = ""
    var reading = "none"
    var proposals: [InboxProposal] = []

    static func parseAll(_ answer: [String: Any]?) -> [InboxEntry] {
        ((answer?["items"] as? [Any]) ?? []).compactMap { row in
            guard let o = row as? [String: Any], let id = o["id"] as? String, !id.isEmpty else { return nil }
            return from(o, id: id)
        }
    }

    /// One item, as a decision's answer gives it back.
    static func from(_ o: [String: Any], id: String) -> InboxEntry {
        InboxEntry(
            id: id, title: o["title"] as? String ?? "", note: o["note"] as? String ?? "",
            byName: o["by_name"] as? String ?? "", reading: o["reading"] as? String ?? "none",
            proposals: ((o["proposals"] as? [Any]) ?? []).compactMap { ($0 as? [String: Any]).map(InboxProposal.from) })
    }
}

/// What the fuller edit changes beyond the title, the day and the time; nil: left as it was.
struct InboxMore: Equatable {
    var location: String?
    var calendar: String?
    var list: String?
    var slot: String?
    var once = false
}

/// The proposals in words, and the edits the phone sends.
enum InboxWords {
    private static let utc = TimeZone(identifier: "UTC")!
    private static let us = Locale(identifier: "en_US_POSIX")

    private static func formatter(_ pattern: String) -> DateFormatter {
        let format = DateFormatter()
        format.locale = us
        format.timeZone = utc
        format.dateFormat = pattern
        return format
    }

    /// A day ("2026-03-12") as a date at its own midnight, on a calendar with no zone of its own.
    static func day(_ text: String) -> Date? { formatter("yyyy-MM-dd").date(from: String(text.prefix(10))) }

    /// The wall clock of a time with an offset ("2026-03-12T18:30:00-07:00"): what the clock there shows.
    static func wall(_ text: String) -> Date? {
        text.count >= 16 ? formatter("yyyy-MM-dd'T'HH:mm").date(from: String(text.prefix(16))) : nil
    }

    static func dayText(_ date: Date) -> String { formatter("yyyy-MM-dd").string(from: date) }

    /// The moment itself, for how long an event lasts.
    private static func moment(_ text: String) -> Date? {
        let iso = ISO8601DateFormatter()
        iso.formatOptions = [.withInternetDateTime]
        if let date = iso.date(from: text) { return date }
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return iso.date(from: text)
    }

    /// "Thu, Mar 12 · 6:30 PM", "Mon, Mar 9 (all day)", "Due Fri, Mar 6", "Thu, Mar 12 · dinner".
    static func whenText(_ p: InboxProposal) -> String {
        let dayWords = formatter("EEE, MMM d")
        switch p.kind {
        case "todo":
            return day(p.due).map { InboxL10n.due(dayWords.string(from: $0)) } ?? ""
        case "meal":
            return day(p.date).map { dayWords.string(from: $0) + " · " + p.slot } ?? ""
        default:
            if p.allDay { return day(p.start).map { InboxL10n.allDay(dayWords.string(from: $0)) } ?? "" }
            return wall(p.start).map { dayWords.string(from: $0) + " · " + formatter("h:mm a").string(from: $0) } ?? ""
        }
    }

    enum Sureness: Equatable { case sure, likely, check }

    /// How sure the reader was.
    static func sureness(_ confidence: Double) -> Sureness {
        confidence >= 0.85 ? .sure : confidence >= 0.6 ? .likely : .check
    }

    /// The day an edit starts from: the proposal's own.
    static func dayOf(_ p: InboxProposal) -> Date? {
        day(p.kind == "event" ? p.start : p.kind == "meal" ? p.date : p.due)
    }

    /// The time of day an edit starts from ("18:30"); nil for what has none.
    static func timeOf(_ p: InboxProposal) -> String? {
        guard p.kind == "event", !p.allDay, let at = wall(p.start) else { return nil }
        return formatter("HH:mm").string(from: at)
    }

    /// An edit from the phone: a new title, and for an event a new day and
    /// start time (wall clock; the server puts it in the house's zone),
    /// keeping its length. `date` is "yyyy-MM-dd", `time` "HH:mm".
    static func edits(_ p: InboxProposal, title: String, date: String?, time: String?) -> [String: Any] {
        var out: [String: Any] = ["title": title.trimmingCharacters(in: .whitespacesAndNewlines)]
        guard let date, let dayStart = day(date) else { return out }
        switch p.kind {
        case "event":
            if p.allDay {
                var days = 1
                if let from = day(p.start), let to = day(p.end) {
                    days = max(1, Int((to.timeIntervalSince(from) / 86_400).rounded()))
                }
                out["start"] = date
                out["end"] = dayText(dayStart.addingTimeInterval(Double(days) * 86_400))
            } else {
                var minutes = 60
                if let from = moment(p.start), let to = moment(p.end) {
                    minutes = max(1, Int((to.timeIntervalSince(from) / 60).rounded()))
                }
                let startsAt = time ?? timeOf(p) ?? "09:00"
                let wallFormat = formatter("yyyy-MM-dd'T'HH:mm")
                guard let start = wallFormat.date(from: "\(date)T\(startsAt)") else { return out }
                out["start"] = wallFormat.string(from: start)
                out["end"] = wallFormat.string(from: start.addingTimeInterval(Double(minutes) * 60))
            }
        case "meal": out["date"] = date
        case "todo": out["due"] = date
        default: break
        }
        return out
    }

    /// The fuller edit: `edits`, and what else the person changed. An event's
    /// place and calendar, a list item's list, a meal's slot; `once` turns an
    /// event that repeats into a single one. Only what differs from the
    /// proposal is sent, so the server's history says what was edited.
    static func fullEdits(_ p: InboxProposal, title: String, date: String?, time: String?,
                          more: InboxMore) -> [String: Any] {
        var out = edits(p, title: title, date: date, time: time)
        switch p.kind {
        case "event":
            if let place = more.location?.trimmingCharacters(in: .whitespacesAndNewlines), place != p.location {
                out["location"] = String(place.prefix(255))
            }
            if let calendar = more.calendar, !calendar.isEmpty, calendar != p.calendar { out["calendar"] = calendar }
            if more.once, !p.repeat.isEmpty { out["rrule"] = "" }
        case "todo":
            if let list = more.list, !list.isEmpty, list != p.list { out["list"] = list }
        case "meal":
            if let slot = more.slot, !slot.isEmpty, slot != p.slot { out["slot"] = slot }
        default: break
        }
        return out
    }

    /// What a picker's row says: the chosen one's name, else the id made readable.
    static func nameOf(_ id: String, choices: [QuickChoice]) -> String {
        if let found = choices.first(where: { $0.id == id }) { return found.name }
        let tail = id.split(separator: ".", maxSplits: 1).last.map(String.init) ?? id
        let words = tail.replacingOccurrences(of: "_", with: " ")
        return words.prefix(1).uppercased() + words.dropFirst()
    }
}
