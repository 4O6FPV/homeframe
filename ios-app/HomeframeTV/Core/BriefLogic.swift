import Foundation

/// The morning brief's words (Model.kt `BriefText`, MorningUi.kt): plain, unit-tested.
enum BriefLogic {
    static func firstName(_ brief: Brief?) -> String? {
        let name = brief?.personName.trimmingCharacters(in: .whitespaces)
            .components(separatedBy: " ").first ?? ""
        return name.isEmpty ? nil : name
    }

    /// Everyone whose brief it is, by first name: the room's people, the one
    /// person, or none (the house's).
    static func names(_ brief: Brief?) -> [String] {
        if let people = brief?.people, !people.isEmpty { return people.compactMap(firstName) }
        return firstName(brief).map { [$0] } ?? []
    }

    /// "Alex", "Alex and Sam", "Alex, Sam and Kim".
    static func joinNames(_ names: [String]) -> String {
        guard names.count > 1 else { return names.first ?? "" }
        return TVL10n.listAnd(names.dropLast().joined(separator: ", "), names[names.count - 1])
    }

    static func greeting(hour: Int) -> String {
        switch hour {
        case 4...11: return TVL10n.goodMorning
        case 12...16: return TVL10n.goodAfternoon
        default: return TVL10n.goodEvening
        }
    }

    /// "Slept 7h 20m".
    static func sleep(_ brief: Brief?) -> String? {
        guard let minutes = brief?.sleepMinutes, minutes > 0 else { return nil }
        if minutes % 60 == 0 { return TVL10n.sleptHours(minutes / 60) }
        if minutes < 60 { return TVL10n.sleptMinutes(minutes) }
        return TVL10n.sleptHoursMinutes(minutes / 60, minutes % 60)
    }

    struct Line: Equatable, Identifiable {
        var text: String
        var leave = false
        var id: String { text }
    }

    /// When to leave, still useful at `now` (until 15 minutes past).
    static func leaves(_ brief: Brief, now: Date, name: String = "") -> [Line] {
        brief.leaveBy.compactMap { leave in
            let late = now.timeIntervalSince1970 * 1000 - leave.atMs
            guard leave.atMs > 0, late <= 15 * 60_000 else { return nil }
            let who = leave.name.isEmpty ? name : leave.name
            let time = TVFormat.time(Date(timeIntervalSince1970: leave.atMs / 1000))
            let minutes = Int((-late / 60_000).rounded(.down))
            var text: String
            if minutes < 0 {
                text = who.isEmpty ? TVL10n.wasLeaving(time) : TVL10n.wasLeavingNamed(who, time)
            } else if minutes <= 45 {
                text = (who.isEmpty ? TVL10n.leavingIn(minutes) : TVL10n.leavesIn(who, minutes)) + " · \(time)"
            } else {
                text = who.isEmpty ? TVL10n.leaveBy(time) : TVL10n.leavesBy(who, time)
            }
            if !leave.event.trimmingCharacters(in: .whitespaces).isEmpty { text += " · \(leave.event)" }
            return Line(text: text, leave: true)
        }
    }

    /// The brief's own lines: when to leave, how they slept, notes for them.
    /// With several people, each one's, named, at most `perPerson` each.
    static func lines(_ brief: Brief?, now: Date, perPerson: Int = 2) -> [Line] {
        guard let brief else { return [] }
        if brief.people.isEmpty {
            return leaves(brief, now: now) + (sleep(brief).map { [Line(text: $0)] } ?? [])
                + brief.notes.prefix(2).map { Line(text: $0) }
        }
        return brief.people.flatMap { person -> [Line] in
            let name = firstName(person) ?? ""
            var own = leaves(person, now: now, name: name)
            if let slept = sleep(person) {
                own.append(Line(text: name.isEmpty ? slept : "\(name) · \(slept)"))
            }
            own += person.notes.map { Line(text: name.isEmpty ? $0 : "\(name) · \($0)") }
            return Array(own.prefix(perPerson))
        }
    }

    /// The TV's own events and the brief's (everyone's, with several people),
    /// once each (same title, same start), today's only, soonest first.
    static func today(own: [CalEvent], brief: Brief?, hide: [String], now: Date,
                      calendar: Calendar = .current) -> [CalEvent] {
        var seen = Set(own.map(\.id))
        var all = own
        let extra = (brief?.events ?? []) + (brief?.people ?? []).flatMap(\.events)
        for event in extra where !event.title.trimmingCharacters(in: .whitespaces).isEmpty {
            let name = event.calendar.hasPrefix("calendar.") ? String(event.calendar.dropFirst(9)) : event.calendar
            let mapped = CalEvent(title: event.title, start: Date(timeIntervalSince1970: event.startMs / 1000),
                                  allDay: event.allDay, calendar: name)
            if seen.insert(mapped.id).inserted { all.append(mapped) }
        }
        let words = hide.map { $0.lowercased() }.filter { !$0.isEmpty }
        return all.filter { event in
            calendar.isDate(event.start, inSameDayAs: now)
                && !words.contains { event.title.lowercased().contains($0) }
        }.sorted { $0.start < $1.start }
    }

    /// The app's own closing notes, when the TV has none set (the Android TV
    /// app's Morning.NOTES, in part).
    static var builtInNotes: [String] {
        [TVL10n.noteWonderfulDay, TVL10n.noteTakeItEasy, TVL10n.noteYouGotThis]
    }

    /// A screen's notes: the TV's own (the pets named in the ones about them,
    /// which are left out with no names set), else the built-in ones.
    static func notes(configured: [String], pets: String) -> [String] {
        let own: [String] = configured.compactMap { note in
            if note.trimmingCharacters(in: .whitespaces).isEmpty { return nil }
            guard note.contains("{pets}") else { return note }
            return pets.trimmingCharacters(in: .whitespaces).isEmpty
                ? nil : note.replacingOccurrences(of: "{pets}", with: pets)
        }
        return own.isEmpty ? builtInNotes : own
    }
}

/// Times and days as this TV's language writes them.
enum TVFormat {
    private static func formatter(_ template: String, locale: Locale, timeZone: TimeZone) -> DateFormatter {
        let format = DateFormatter()
        format.locale = locale
        format.timeZone = timeZone
        format.setLocalizedDateFormatFromTemplate(template)
        return format
    }

    /// "3:30 PM" (or "15:30" where the language writes it so).
    static func time(_ date: Date, locale: Locale = .current, timeZone: TimeZone = .current) -> String {
        formatter("jmm", locale: locale, timeZone: timeZone).string(from: date)
    }

    /// The big clock: the time without AM or PM.
    static func clock(_ date: Date, locale: Locale = .current, timeZone: TimeZone = .current) -> String {
        let format = formatter("jmm", locale: locale, timeZone: timeZone)
        format.amSymbol = ""
        format.pmSymbol = ""
        return format.string(from: date).trimmingCharacters(in: .whitespaces)
    }

    /// "3 PM".
    static func hour(_ date: Date, locale: Locale = .current, timeZone: TimeZone = .current) -> String {
        formatter("j", locale: locale, timeZone: timeZone).string(from: date)
    }

    /// "Tuesday, December 1".
    static func dayDate(_ date: Date, locale: Locale = .current, timeZone: TimeZone = .current) -> String {
        formatter("EEEEMMMMd", locale: locale, timeZone: timeZone).string(from: date)
    }

    static func weekday(_ date: Date, locale: Locale = .current, timeZone: TimeZone = .current) -> String {
        formatter("EEEE", locale: locale, timeZone: timeZone).string(from: date)
    }

    /// "Today", "Tomorrow", else the weekday.
    static func day(_ date: Date, now: Date, calendar: Calendar = .current) -> String {
        if calendar.isDate(date, inSameDayAs: now) { return TVL10n.today }
        if let tomorrow = calendar.date(byAdding: .day, value: 1, to: now),
           calendar.isDate(date, inSameDayAs: tomorrow) { return TVL10n.tomorrow }
        return weekday(date, locale: calendar.locale ?? .current, timeZone: calendar.timeZone)
    }

    /// An event's "when" line: "Now", "Today · All day", "Tomorrow · 7:00 PM".
    static func when(_ event: CalEvent, now: Date, calendar: Calendar = .current) -> String {
        if !event.allDay && event.start <= now { return TVL10n.now }
        let day = day(event.start, now: now, calendar: calendar)
        let rest = event.allDay ? TVL10n.allDay
            : time(event.start, locale: calendar.locale ?? .current, timeZone: calendar.timeZone)
        return "\(day) · \(rest)"
    }
}
