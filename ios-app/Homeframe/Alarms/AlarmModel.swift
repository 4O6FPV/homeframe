import Foundation

// Alarms, the app's own fallback (tv-app/tablet Alarms.kt, the same rules).
// The board rings alarms itself; the app keeps its own copy of the next rings
// so that an alarm still sounds when the page is dead or the server is away,
// and each alarm's rule so that it keeps ringing however long the server
// stays away. Everything in this file is pure, so the decisions are
// unit-tested; `AlarmCenter` only carries them out.

/// Values off the wire, read strictly: JSON's numbers are numbers, its
/// booleans booleans, and a string is never taken for either.
enum Wire {
    static func string(_ value: Any?) -> String? { value as? String }

    static func number(_ value: Any?) -> Double? {
        guard let number = value as? NSNumber, !(value is String),
              CFGetTypeID(number) != CFBooleanGetTypeID() else { return nil }
        let double = number.doubleValue
        return double.isFinite ? double : nil
    }

    static func int(_ value: Any?) -> Int? {
        guard let double = number(value), abs(double) < 9e15 else { return nil }
        return Int(double)
    }

    static func ms(_ value: Any?) -> Int64? {
        guard let double = number(value), double > 0, double < 9e15 else { return nil }
        return Int64(double)
    }

    static func bool(_ value: Any?) -> Bool? {
        guard let number = value as? NSNumber, CFGetTypeID(number) == CFBooleanGetTypeID() else {
            return nil
        }
        return number.boolValue
    }

    static func object(_ text: String?) -> [String: Any]? {
        guard let data = text?.data(using: .utf8) else { return nil }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }

    static func array(_ text: String?) -> [Any]? {
        guard let data = text?.data(using: .utf8) else { return nil }
        return (try? JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed])) as? [Any]
    }

    static func text(_ value: Any) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: value, options: [.sortedKeys]),
              let text = String(data: data, encoding: .utf8) else { return "" }
        return text
    }
}

private func clamp(_ value: Int, _ low: Int, _ high: Int) -> Int { min(max(value, low), high) }

/// One ring the server expects on this screen: an alarm's next occurrence (or its snoozed ring).
struct AlarmRing: Equatable {
    var id: String
    /// Epoch milliseconds.
    var at: Int64
    var label = ""
    var snoozeMinutes = 9
    /// A sound's id in the server's library; the app keeps a copy of its file (`AlarmSounds`).
    var sound = "gentle"
    /// How long it takes to rise from a whisper to `volume`.
    var riseSeconds = 60
    /// Where it ends up, 10...100 percent; nil when the alarm came without one.
    var volume: Int?

    /// One occurrence of one alarm; also its notification's identity.
    var key: String { "\(id)@\(at)" }

    var json: [String: Any] {
        var out: [String: Any] = ["id": id, "at": at, "label": label, "snooze_minutes": snoozeMinutes,
                                  "sound": sound, "rise_seconds": riseSeconds]
        if let volume { out["volume"] = volume }
        return out
    }

    /// A sound id as the server writes them (alarms/model.py SOUND_PATTERN); it names a cached file.
    static func isSoundId(_ text: String) -> Bool {
        guard let first = text.unicodeScalars.first, text.unicodeScalars.count <= 48 else { return false }
        func plain(_ s: Unicode.Scalar) -> Bool { (s >= "a" && s <= "z") || (s >= "0" && s <= "9") }
        return plain(first) && text.unicodeScalars.allSatisfy { plain($0) || $0 == "_" || $0 == "-" }
    }

    /// A ring off the wire; nil when it has no usable id or time, so one bad entry never drops the rest.
    static func from(_ o: [String: Any]) -> AlarmRing? {
        guard let id = Wire.string(o["id"]), !id.trimmingCharacters(in: .whitespaces).isEmpty,
              id.count <= 64, let at = Wire.ms(o["at"]) else { return nil }
        return AlarmRing(
            id: id, at: at,
            label: String((Wire.string(o["label"]) ?? "").prefix(80)),
            snoozeMinutes: Wire.int(o["snooze_minutes"]).map { clamp($0, 1, 30) } ?? 9,
            sound: Wire.string(o["sound"]).flatMap { isSoundId($0) ? $0 : nil } ?? "gentle",
            riseSeconds: Wire.int(o["rise_seconds"]).map { clamp($0, 0, 1800) } ?? 60,
            volume: Wire.int(o["volume"]).map { clamp($0, 10, 100) })
    }

    static func listText(_ rings: [AlarmRing]) -> String { Wire.text(rings.map(\.json)) }

    static func parseList(_ text: String?) -> [AlarmRing] {
        (Wire.array(text) ?? []).compactMap { ($0 as? [String: Any]).flatMap(from) }
    }
}

/// One alarm as the server set it: what the app needs to work out its rings
/// by itself once the served ones have run out. `hour`:`minute` and `days`
/// (0 = Monday) are in the house's time zone, not the device's.
struct AlarmRule: Equatable {
    var id: String
    /// False for an alarm that is off, and for a one-off that has had its ring.
    var enabled = true
    var hour = 0
    var minute = 0
    /// The weekdays it repeats on, 0 = Monday to 6 = Sunday; none is a one-off, which rings at `onceAt`.
    var days: [Int] = []
    var onceAt: Int64?
    /// The occurrence "skip next" passes; nil when nothing is skipped.
    var skipAt: Int64?
    var label = ""
    var snoozeMinutes = 9
    var sound = "gentle"
    /// Several sounds taken in turn, a different one each day; `sound` when empty.
    var sounds: [String] = []
    var riseSeconds = 60
    var volume: Int?

    /// The sound of the ring at `at`, as the server picks it (alarms/model.py sound_at).
    func soundAt(_ at: Int64) -> String {
        guard !sounds.isEmpty else { return sound }
        let day = Int64((Double(at) / Double(AlarmRules.dayMs)).rounded(.down))
        let count = Int64(sounds.count)
        return sounds[Int(((day % count) + count) % count)]
    }

    func ring(at: Int64) -> AlarmRing {
        AlarmRing(id: id, at: at, label: label, snoozeMinutes: snoozeMinutes, sound: soundAt(at),
                  riseSeconds: riseSeconds, volume: volume)
    }

    var json: [String: Any] {
        var out: [String: Any] = [
            "id": id, "enabled": enabled, "time": String(format: "%02d:%02d", hour, minute),
            "days": days, "label": label, "snooze_minutes": snoozeMinutes, "sound": sound,
            "sounds": sounds, "rise_seconds": riseSeconds,
        ]
        if let onceAt { out["once_at"] = onceAt }
        if let skipAt { out["skip_at"] = skipAt }
        if let volume { out["volume"] = volume }
        return out
    }

    /// "06:30" as (6, 30); nil for anything else.
    static func time(_ text: String?) -> (Int, Int)? {
        guard let text, text.utf8.count == 5 else { return nil }
        let parts = text.split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count == 2, parts[0].count == 2, parts[1].count == 2,
              parts.allSatisfy({ $0.allSatisfy { $0.isASCII && $0.isNumber } }),
              let hour = Int(parts[0]), let minute = Int(parts[1]),
              (0...23).contains(hour), (0...59).contains(minute) else { return nil }
        return (hour, minute)
    }

    /// A rule off the wire; nil when it has no usable id or time, so one bad rule never drops the rest.
    static func from(_ o: [String: Any]) -> AlarmRule? {
        guard let id = Wire.string(o["id"]), !id.trimmingCharacters(in: .whitespaces).isEmpty,
              id.count <= 64, let (hour, minute) = time(Wire.string(o["time"])) else { return nil }
        let days = (o["days"] as? [Any] ?? []).map { Wire.number($0).flatMap { Int(exactly: $0) } }
        // A day that is not a day makes the pattern unknown: better no rule than a wrong one.
        if days.contains(where: { $0 == nil || !(0...6).contains($0!) }) { return nil }
        return AlarmRule(
            id: id, enabled: Wire.bool(o["enabled"]) ?? true, hour: hour, minute: minute,
            days: Array(Set(days.compactMap { $0 })).sorted(),
            onceAt: Wire.ms(o["once_at"]), skipAt: Wire.ms(o["skip_at"]),
            label: String((Wire.string(o["label"]) ?? "").prefix(80)),
            snoozeMinutes: Wire.int(o["snooze_minutes"]).map { clamp($0, 1, 30) } ?? 9,
            sound: Wire.string(o["sound"]).flatMap { AlarmRing.isSoundId($0) ? $0 : nil } ?? "gentle",
            sounds: Array((o["sounds"] as? [Any] ?? []).compactMap { $0 as? String }
                .filter(AlarmRing.isSoundId).prefix(20)),
            riseSeconds: Wire.int(o["rise_seconds"]).map { clamp($0, 0, 1800) } ?? 60,
            volume: Wire.int(o["volume"]).map { clamp($0, 10, 100) })
    }
}

/// The `alarms` block of the agent config and of every report's reply
/// (backend alarms/agent_view.py): the rings due on this screen in the next
/// 48 h, the alarms ringing on it right now, and each alarm's rule.
/// `ringing` is nil when the server does not say, which is not the same as
/// "nothing rings". `rules` is nil from a server that does not send them.
struct AlarmsConfig: Equatable {
    var revision = 0
    var upcoming: [AlarmRing] = []
    var ringing: [String]?
    var rules: [AlarmRule]?
    /// The house's time zone, an IANA name; the rules' times are in it.
    var zone: String?
    /// How far past a reply `upcoming` reaches: within it the served rings are the whole truth.
    var coveredMs: Int64 = AlarmsConfig.defaultCoveredMs

    /// A cap keeps a bad reply from scheduling hundreds.
    static let maxRings = 50
    static let maxRules = 50
    static let defaultCoveredMs: Int64 = 48 * 60 * 60_000

    var json: [String: Any] {
        var out: [String: Any] = ["revision": revision, "upcoming": upcoming.map(\.json)]
        if let ringing { out["ringing"] = ringing }
        if let rules {
            out["rules"] = rules.map(\.json)
            if let zone { out["zone"] = zone }
            out["covered_ms"] = coveredMs
        }
        return out
    }

    static func from(_ o: [String: Any]) -> AlarmsConfig {
        // Rules whose zone this device cannot look up are no use: without them it
        // keeps to the served rings, which is what an older server gives it anyway.
        let zone = Wire.string(o["zone"]).flatMap { AlarmRules.zone($0) == nil ? nil : $0 }
        var rules: [AlarmRule]?
        if zone != nil, let list = o["rules"] as? [Any] {
            var seen = Set<String>()
            rules = Array(list.compactMap { ($0 as? [String: Any]).flatMap(AlarmRule.from) }
                .filter { seen.insert($0.id).inserted }.prefix(maxRules))
        }
        var keys = Set<String>()
        let upcoming = (o["upcoming"] as? [Any] ?? [])
            .compactMap { ($0 as? [String: Any]).flatMap(AlarmRing.from) }
            .filter { keys.insert($0.key).inserted }
            .sorted { $0.at < $1.at }
        var ids = Set<String>()
        let ringing = (o["ringing"] as? [Any])?.compactMap { $0 as? String }
            .filter { ids.insert($0).inserted }
        let covered = Wire.number(o["covered_ms"]).map { Int64(min(max($0, 3_600_000), 604_800_000)) }
        return AlarmsConfig(
            revision: Wire.int(o["revision"]) ?? 0,
            upcoming: Array(upcoming.prefix(maxRings)),
            ringing: ringing, rules: rules,
            zone: rules == nil ? nil : zone,
            coveredMs: rules == nil ? defaultCoveredMs : (covered ?? defaultCoveredMs))
    }

    static func parse(_ text: String?) -> AlarmsConfig? { Wire.object(text).map(from) }
}

/// The rings an offline screen works out from the alarms' rules, so it keeps
/// ringing after the served 48 hours have run out. Up to `coveredMs` after
/// the last reply the served rings are the whole truth; past that line the
/// rules ring. The times match the server's (alarms/schedule.py): a
/// wall-clock time on a date in the house's zone, the time the clock skips in
/// spring taken an hour later, and the first of the two when the clock goes
/// back, so the app's key for an occurrence is the server's.
enum AlarmRules {
    static let dayMs: Int64 = 24 * 60 * 60_000
    /// How many rings ahead are worked out for each repeating alarm.
    static let perAlarm = 3
    /// A skipped occurrence can put the next one two weeks off; the walk gives up well past that.
    static let walkDays: Int64 = 28
    /// The rules start this much before the line: the two clocks differ a little.
    static let edgeMs: Int64 = 5 * 60_000

    static func zone(_ name: String?) -> TimeZone? { name.flatMap { TimeZone(identifier: $0) } }

    private static func offsetMs(_ zone: TimeZone, at ms: Int64) -> Int64 {
        Int64(zone.secondsFromGMT(for: Date(timeIntervalSince1970: Double(ms) / 1000))) * 1000
    }

    /// `hour`:`minute` on day `day` (days since 1970-01-01, on the house's
    /// calendar) in `zone`, epoch ms. A time in the spring gap moves later by
    /// the gap; in the autumn overlap the earlier of the two is taken.
    static func at(day: Int64, hour: Int, minute: Int, zone: TimeZone) -> Int64 {
        let wall = day * dayMs + Int64(hour) * 3_600_000 + Int64(minute) * 60_000
        let before = offsetMs(zone, at: wall - dayMs)
        let after = offsetMs(zone, at: wall + dayMs)
        let fits = [before, after].map { wall - $0 }.filter { offsetMs(zone, at: $0) == wall - $0 }
        return fits.min() ?? wall - before
    }

    /// The house's calendar day `ms` falls on, as days since 1970-01-01.
    static func day(of ms: Int64, zone: TimeZone) -> Int64 {
        Int64((Double(ms + offsetMs(zone, at: ms)) / Double(dayMs)).rounded(.down))
    }

    /// 0 = Monday. 1970-01-01 was a Thursday.
    static func weekday(_ day: Int64) -> Int { Int((((day + 3) % 7) + 7) % 7) }

    /// The next `count` times `rule` rings strictly after `after`, the skipped one left out.
    static func occurrences(_ rule: AlarmRule, after: Int64, zone: TimeZone,
                            count: Int = perAlarm) -> [Int64] {
        guard rule.enabled, count > 0 else { return [] }
        if rule.days.isEmpty {
            guard let once = rule.onceAt, once > after, once != rule.skipAt else { return [] }
            return [once]
        }
        // From the day before: near midnight the house's date and the instant's can differ.
        let start = day(of: after, zone: zone) - 1
        var out: [Int64] = []
        for offset in 0...walkDays {
            let day = start + offset
            guard rule.days.contains(weekday(day)) else { continue }
            let ring = at(day: day, hour: rule.hour, minute: rule.minute, zone: zone)
            if ring <= after || ring == rule.skipAt { continue }
            out.append(ring)
            if out.count == count { break }
        }
        return out
    }

    /// The rings worked out from `cfg`'s rules: those past what the server's
    /// list covered when it was last heard (`syncedAt`, on this device's clock).
    static func rings(_ cfg: AlarmsConfig?, syncedAt: Int64, now: Int64) -> [AlarmRing] {
        guard let cfg, let rules = cfg.rules, let zone = zone(cfg.zone) else { return [] }
        // A reply "heard" in the future is a clock that was set back since: count it as now.
        let line = min(syncedAt, now) + cfg.coveredMs - edgeMs
        let after = max(line, now - AlarmPlan.lateMs)
        let all = rules.flatMap { rule in
            occurrences(rule, after: after, zone: zone).map { rule.ring(at: $0) }
        }
        return Array(all.sorted { $0.at < $1.at }.prefix(AlarmsConfig.maxRings))
    }

    /// Everything the app should ring as far as the server's word goes: its list, then the rules.
    static func expected(_ cfg: AlarmsConfig?, syncedAt: Int64, now: Int64) -> [AlarmRing] {
        var keys = Set<String>()
        return ((cfg?.upcoming ?? []) + rings(cfg, syncedAt: syncedAt, now: now))
            .filter { keys.insert($0.key).inserted }
    }
}

/// Which rings to set, and which to take out.
enum AlarmPlan {
    /// A ring this far in the past is still rung: an app that opens (or gets
    /// its config) a minute after the alarm.
    static let lateMs: Int64 = 5 * 60_000
    /// A local snooze and the server's snoozed ring this close together are the same ring.
    static let sameRingMs: Int64 = 2 * 60_000
    /// Fired keys are remembered this long: longer than any ring the server still lists.
    static let firedMemoryMs: Int64 = 3 * 24 * 60 * 60_000
    /// How far ahead a ring may be and still count as gone off (timer and clock jitter).
    static let firedAheadMs: Int64 = 60_000

    /// What should be set: the server's rings, plus our own snoozes the server
    /// has not confirmed yet, minus anything that already fired and anything too old.
    static func wanted(server: [AlarmRing], snoozes: [AlarmRing], fired: Set<String>,
                       now: Int64) -> [AlarmRing] {
        let own = snoozes.filter { s in !server.contains { confirms($0, s) } }
        var keys = Set<String>()
        return (server + own)
            .filter { !fired.contains($0.key) && $0.at >= now - lateMs }
            .filter { keys.insert($0.key).inserted }
            .sorted { $0.at < $1.at }
    }

    /// Whether a served ring is the server's copy of our snooze `s`: the same
    /// alarm, about the same time, and after the press. The ring that was
    /// snoozed is never its own snooze (#86 on the Android app).
    static func confirms(_ served: AlarmRing, _ s: AlarmRing) -> Bool {
        served.id == s.id && abs(served.at - s.at) <= sameRingMs
            && served.at > s.at - Int64(s.snoozeMinutes) * 60_000
    }

    /// Rings set here that the server's list dropped because it now rings
    /// them itself (ringing rings leave `upcoming`): still due here.
    static func stillDue(scheduled: [AlarmRing], ringing: [String]?, fired: Set<String>,
                         now: Int64) -> [AlarmRing] {
        scheduled.filter {
            (ringing ?? []).contains($0.id) && !fired.contains($0.key)
                && $0.at >= now - lateMs && $0.at <= now + sameRingMs
        }
    }

    /// Old keys go, and so do keys of rings well ahead: those were marked
    /// under a clock that has since been set back, and kept, the alarm would
    /// stay silent.
    static func pruneFired(_ fired: Set<String>, now: Int64) -> Set<String> {
        fired.filter { key in
            guard let rang = at(ofKey: key) else { return false }
            return rang > now - firedMemoryMs && rang <= now + firedAheadMs
        }
    }

    /// Our snoozes, once rung or long past, are done with.
    static func pruneSnoozes(_ snoozes: [AlarmRing], fired: Set<String>, now: Int64) -> [AlarmRing] {
        snoozes.filter { !fired.contains($0.key) && $0.at >= now - lateMs }
    }

    static func snoozed(_ ring: AlarmRing, now: Int64) -> AlarmRing {
        var again = ring
        again.at = now + Int64(ring.snoozeMinutes) * 60_000
        return again
    }

    static func at(ofKey key: String) -> Int64? {
        guard let mark = key.lastIndex(of: "@") else { return nil }
        return Int64(key[key.index(after: mark)...])
    }
}

/// The page and the app's own ring: only one of them sounds, and the page wins.
enum AlarmPolicy {
    /// With the server answering, the page gets this long past the alarm time
    /// to start ringing before the app rings itself.
    static let pageGraceMs: Int64 = 8_000
    /// How often the page is asked during that grace.
    static let pageAskEveryMs: Int64 = 1_000
    /// At the alarm time the app asks the server whether it is there; no
    /// answer in this long is a server that is not going to ring the page either.
    static let probeMs: Int64 = 2_500
    /// A heartbeat answered this recently says the server is there; older says nothing.
    static let reachFreshMs: Int64 = 2 * 60_000
    /// How long to wait for the page to answer; a hung page never does.
    static let askTimeoutMs: Int64 = 3_000
    /// While the app rings, how often to look whether the page has started (network back).
    static let pollMs: Int64 = 3_000
    /// While the app rings, how often to ask the server whether the alarm still rings here.
    static let serverPollMs: Int64 = 10_000
    /// The server auto-dismisses after 30 minutes; the app gives up at the same point.
    static let ringLimitMs: Int64 = 30 * 60_000
    /// A ring delivered this late (the app was not running) is not worth waking anyone for.
    static let staleMs: Int64 = 10 * 60_000

    /// What the page says is ringing, from the script's answer: the ids, or
    /// nil when there was no page, no answer or no array.
    static func pageRinging(_ answer: Any?) -> Set<String>? {
        guard let list = answer as? [Any] else { return nil }
        return Set(list.compactMap { $0 as? String })
    }

    /// Ring natively unless the page says it is ringing this alarm. Silence from the page is not ringing.
    static func nativeShouldRing(id: String, answer: Any?) -> Bool {
        !(pageRinging(answer) ?? []).contains(id)
    }

    /// The server's config reply says this alarm no longer rings here:
    /// dismissed or snoozed on another screen or the page. Only a reply that
    /// names its ringing set counts; no reply (offline) keeps the ring going.
    static func serverEnded(id: String, config: [String: Any]?) -> Bool {
        guard let block = config?["alarms"] as? [String: Any],
              let ringing = AlarmsConfig.from(block).ringing else { return false }
        return !ringing.contains(id)
    }

    /// A ring arriving while `current` rings waits its turn; the same alarm
    /// again is not queued twice. Returns what rings now and what waits.
    static func arrive(current: AlarmRing?, waiting: [AlarmRing],
                       incoming: AlarmRing) -> (AlarmRing, [AlarmRing]) {
        guard let current else { return (incoming, waiting) }
        if incoming.id == current.id || waiting.contains(where: { $0.id == incoming.id }) {
            return (current, waiting)
        }
        return (current, waiting + [incoming])
    }

    /// After a ring ends, the next one waiting, skipping any that waited past the ring limit.
    static func next(waiting: [AlarmRing], now: Int64) -> (AlarmRing?, [AlarmRing]) {
        let live = waiting.filter { now - $0.at < ringLimitMs }
        return (live.first, Array(live.dropFirst()))
    }

    enum Who: Equatable { case page, native, wait }

    /// Who rings an alarm that is due, asked every `pageAskEveryMs` from the
    /// alarm time: the page once it says it rings it; the app at once when
    /// the server is away; else the app once the page has had `pageGraceMs`.
    /// `probe` is nil while the probe has not answered.
    static func who(pageRings: Bool, waitedMs: Int64, recentlyUp: Bool, probe: Bool?) -> Who {
        if pageRings { return .page }
        if !recentlyUp || probe == false { return .native }
        if probe == nil && waitedMs >= probeMs { return .native }
        if waitedMs >= pageGraceMs { return .native }
        return .wait
    }

    /// Whether the server answered recently, from the last answer and the last failure.
    static func recentlyUp(lastOk: Int64, lastFail: Int64, now: Int64) -> Bool {
        lastOk > 0 && lastOk >= lastFail && now - lastOk <= reachFreshMs
    }

    /// Alarms the server says ring here that it did not say last time: the glass wakes for them.
    static func newlyRinging(before: Set<String>, ringing: [String]?) -> Set<String> {
        Set(ringing ?? []).subtracting(before)
    }

    static func tooLate(at: Int64, now: Int64) -> Bool { now - at > staleMs }

    /// The page's offline snoozes (`[{id, at}]`) as rings the app sets itself,
    /// each with the label and sound of the served ring of the same alarm.
    /// Nil when the page did not say: keep what we had.
    static func pageSnoozes(_ answer: Any?, served: [AlarmRing]) -> [AlarmRing]? {
        guard let list = answer as? [Any] else { return nil }
        let rings: [AlarmRing] = list.compactMap { entry in
            guard let o = entry as? [String: Any], let id = Wire.string(o["id"]),
                  !id.trimmingCharacters(in: .whitespaces).isEmpty, id.count <= 64,
                  let at = Wire.ms(o["at"]) else { return nil }
            var ring = served.first { $0.id == id } ?? AlarmRing(id: id, at: at)
            ring.at = at
            return ring
        }
        return Array(rings.prefix(AlarmsConfig.maxRings))
    }

    /// The script that reads the page's ringing set; an array of strings, or null.
    static let askScript =
        "(function(){var r=window.__homeframeAlarmRinging;return Array.isArray(r)?r.map(String):null})()"

    /// The script that reads the page's offline snoozes; an array, or null.
    static let snoozesScript =
        "(function(){var s=window.__homeframeAlarmSnoozed;return Array.isArray(s)?s:null})()"

    /// Tells the page which alarms the app answered with a press still on its
    /// way, so the board does not ring them on reconnect (frontend runtime/alarm-ring.js).
    static func answeredScript(_ ids: Set<String>) -> String {
        "window.__homeframeAlarmAnswered=\(Wire.text(ids.sorted()));"
            + "window.dispatchEvent(new CustomEvent('homeframe-alarm-answered'))"
    }
}

/// The app's ring's loudness: from a whisper to full, so nobody is blasted awake.
enum AlarmVolume {
    static let start: Float = 0.05

    /// The player's volume (0...1) `elapsedMs` into the ring. Squared, because
    /// loudness is heard roughly logarithmically.
    static func at(elapsedMs: Int64, rampMs: Int64 = 60_000, peak: Float = 1) -> Float {
        let top = min(max(peak, start), 1)
        if rampMs <= 0 || elapsedMs >= rampMs { return top }
        if elapsedMs <= 0 { return start }
        let t = Float(elapsedMs) / Float(rampMs)
        return start + (top - start) * t * t
    }

    /// 10...100 percent as the player's top; full when the alarm came without one.
    static func peak(percent: Int?) -> Float { percent.map { Float(min(max($0, 10), 100)) / 100 } ?? 1 }
}

/// The fallback sound when the app has no copy of the alarm's: two short beeps a second, PCM16.
enum AlarmTone {
    static let hz = 880.0

    static func samples(rate: Int = 44_100) -> [Int16] {
        var out = [Int16](repeating: 0, count: rate)
        let beep = Int(Double(rate) * 0.15)
        let fade = max(rate / 200, 1)
        for start in [0, Int(Double(rate) * 0.25)] {
            for i in 0..<beep {
                // A few milliseconds of fade at both ends, so the beeps do not click.
                let env = min(1.0, Double(i) / Double(fade), Double(beep - i) / Double(fade))
                out[start + i] = Int16(sin(2 * Double.pi * hz * Double(i) / Double(rate)) * env * 0.8
                    * Double(Int16.max))
            }
        }
        return out
    }

    /// The tone as a WAV, `seconds` long.
    static func wav(seconds: Int = 1, rate: Int = 44_100) -> Data {
        let one = samples(rate: rate)
        var pcm = Data(capacity: one.count * 2 * seconds)
        for _ in 0..<max(seconds, 1) {
            one.withUnsafeBufferPointer { pcm.append(Data(buffer: $0)) }
        }
        return Wav.of(pcm: pcm, rate: rate)
    }
}

/// A mono PCM16 WAV around `pcm` (little-endian, as every iPhone and iPad is).
enum Wav {
    static func of(pcm: Data, rate: Int) -> Data {
        var out = Data(capacity: 44 + pcm.count)
        func u32(_ v: Int) { withUnsafeBytes(of: UInt32(v).littleEndian) { out.append(contentsOf: $0) } }
        func u16(_ v: Int) { withUnsafeBytes(of: UInt16(v).littleEndian) { out.append(contentsOf: $0) } }
        out.append(contentsOf: Array("RIFF".utf8)); u32(36 + pcm.count)
        out.append(contentsOf: Array("WAVE".utf8))
        out.append(contentsOf: Array("fmt ".utf8)); u32(16); u16(1); u16(1)
        u32(rate); u32(rate * 2); u16(2); u16(16)
        out.append(contentsOf: Array("data".utf8)); u32(pcm.count)
        out.append(pcm)
        return out
    }
}

/// A Snooze or Dismiss pressed on the app's ring, waiting to reach the server.
struct AlarmAction: Equatable {
    var id: String
    var kind: String
    var atMs: Int64

    var json: [String: Any] { ["id": id, "kind": kind, "at": atMs] }
}

/// The offline queue: presses are kept until the server has taken them, and
/// sent again after the next report that reached it.
enum AlarmQueue {
    static let snooze = "snooze"
    static let dismiss = "dismiss"
    /// A press much older than the server's 30-minute ring means nothing.
    static let maxAgeMs: Int64 = 6 * 60 * 60_000

    /// A dismiss supersedes anything queued for the same alarm; a second snooze replaces the first.
    static func add(_ queue: [AlarmAction], _ a: AlarmAction) -> [AlarmAction] {
        queue.filter { !($0.id == a.id && (a.kind == dismiss || $0.kind == a.kind)) } + [a]
    }

    static func prune(_ queue: [AlarmAction], now: Int64) -> [AlarmAction] {
        queue.filter { (0...maxAgeMs).contains(now - $0.atMs) }
    }

    /// Whether a reply ends the matter. A success does; so does a 404 or 409
    /// (the alarm is gone, or no longer ringing). No answer, a rejected key
    /// or a busy server is worth another try.
    static func settled(_ code: Int?) -> Bool {
        guard let code else { return false }
        return (200...299).contains(code)
            || ((400...499).contains(code) && ![401, 403, 408, 429].contains(code))
    }

    static func text(_ queue: [AlarmAction]) -> String { Wire.text(queue.map(\.json)) }

    static func parse(_ text: String?) -> [AlarmAction] {
        (Wire.array(text) ?? []).compactMap { entry in
            guard let o = entry as? [String: Any], let id = Wire.string(o["id"]),
                  let kind = Wire.string(o["kind"]), kind == snooze || kind == dismiss,
                  let at = Wire.ms(o["at"]) else { return nil }
            return AlarmAction(id: id, kind: kind, atMs: at)
        }
    }
}
