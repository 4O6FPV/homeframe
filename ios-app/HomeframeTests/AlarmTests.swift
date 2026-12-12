import XCTest
@testable import Homeframe

private func ms(_ iso: String) -> Int64 {
    let formatter = ISO8601DateFormatter()
    return Int64(formatter.date(from: iso)!.timeIntervalSince1970 * 1000)
}

private let minute: Int64 = 60_000
private let hour: Int64 = 60 * minute

/// The pure rules (tv-app/tablet AlarmsTest.kt has the same cases).
final class AlarmModelTests: XCTestCase {
    private let chicago = TimeZone(identifier: "America/Chicago")!

    func testARingOffTheWireIsClampedAndABadOneDropped() {
        let ring = AlarmRing.from([
            "id": "a1", "at": 1_800_000_000_000, "label": "Up", "snooze_minutes": 99,
            "sound": "../etc", "rise_seconds": -5, "volume": 3,
        ])
        XCTAssertEqual(ring, AlarmRing(id: "a1", at: 1_800_000_000_000, label: "Up", snoozeMinutes: 30,
                                       sound: "gentle", riseSeconds: 0, volume: 10))
        XCTAssertNil(AlarmRing.from(["id": "", "at": 5]))
        XCTAssertNil(AlarmRing.from(["id": "a1"]))
        XCTAssertNil(AlarmRing.from(["id": "a1", "at": "1800000000000"]))
        XCTAssertNil(AlarmRing.from(["id": "a1", "at": true]))
        XCTAssertEqual(AlarmRing.from(["id": "a1", "at": 7])?.key, "a1@7")
    }

    func testRingsSurviveBeingKept() {
        let rings = [AlarmRing(id: "a", at: 10, label: "Wake \"up\"", volume: 40), AlarmRing(id: "b", at: 20)]
        XCTAssertEqual(AlarmRing.parseList(AlarmRing.listText(rings)), rings)
        XCTAssertEqual(AlarmRing.parseList("not json"), [])
        XCTAssertEqual(AlarmRing.parseList(nil), [])
    }

    func testTheBlockIsSortedCappedAndWithoutRepeats() {
        let config = AlarmsConfig.from([
            "revision": 4,
            "upcoming": [["id": "b", "at": 300], ["id": "a", "at": 100], ["id": "a", "at": 100],
                         ["nope": 1], "junk"],
            "ringing": ["a", "a", 3],
        ])
        XCTAssertEqual(config.revision, 4)
        XCTAssertEqual(config.upcoming.map(\.key), ["a@100", "b@300"])
        XCTAssertEqual(config.ringing, ["a"])
        XCTAssertNil(config.rules)
        XCTAssertEqual(config.coveredMs, AlarmsConfig.defaultCoveredMs)
    }

    func testAServerThatDoesNotSayWhatRingsIsNotSayingNothingRings() {
        XCTAssertNil(AlarmsConfig.from(["upcoming": []]).ringing)
        XCTAssertEqual(AlarmsConfig.from(["upcoming": [], "ringing": []]).ringing, [])
    }

    func testRulesNeedAZoneTheDeviceKnows() {
        let rule: [String: Any] = ["id": "a", "time": "06:30", "days": [0, 1, 2, 3, 4]]
        let known = AlarmsConfig.from(["zone": "America/Chicago", "covered_ms": 172_800_000, "rules": [rule]])
        XCTAssertEqual(known.rules?.count, 1)
        XCTAssertEqual(known.zone, "America/Chicago")
        let unknown = AlarmsConfig.from(["zone": "Mars/Olympus", "rules": [rule]])
        XCTAssertNil(unknown.rules)
        XCTAssertNil(unknown.zone)
        XCTAssertNil(AlarmsConfig.from(["rules": [rule]]).rules)
    }

    func testARuleWithADayThatIsNotADayIsNoRule() {
        XCTAssertNil(AlarmRule.from(["id": "a", "time": "06:30", "days": [0, 7]]))
        XCTAssertNil(AlarmRule.from(["id": "a", "time": "06:30", "days": ["1"]]))
        XCTAssertNil(AlarmRule.from(["id": "a", "time": "24:00", "days": []]))
        XCTAssertNil(AlarmRule.from(["id": "a", "time": "6:30", "days": []]))
        let rule = AlarmRule.from(["id": "a", "time": "06:05", "days": [4, 0, 4], "enabled": false,
                                   "sounds": ["piano", "BAD!", "chimes"]])
        XCTAssertEqual(rule?.days, [0, 4])
        XCTAssertEqual(rule?.hour, 6)
        XCTAssertEqual(rule?.minute, 5)
        XCTAssertEqual(rule?.enabled, false)
        XCTAssertEqual(rule?.sounds, ["piano", "chimes"])
    }

    func testTheBlockSurvivesBeingKept() {
        let config = AlarmsConfig.from([
            "revision": 2, "zone": "America/Chicago", "covered_ms": 172_800_000,
            "upcoming": [["id": "a", "at": 1_800_000_000_000, "label": "Up", "volume": 60]],
            "ringing": ["a"],
            "rules": [["id": "a", "time": "06:30", "days": [0, 2], "skip_at": 1_800_000_000_000,
                       "sounds": ["piano", "chimes"]]],
        ])
        XCTAssertEqual(AlarmsConfig.parse(Wire.text(config.json)), config)
    }

    func testARepeatingAlarmRingsOnItsDaysInTheHousesZone() {
        // Weekdays at 06:30 in Chicago. Friday December 11, 2026, 07:00 there: the
        // next three are Monday, Tuesday and Wednesday.
        let rule = AlarmRule(id: "a", hour: 6, minute: 30, days: [0, 1, 2, 3, 4])
        let after = ms("2026-12-11T13:00:00Z")
        XCTAssertEqual(AlarmRules.occurrences(rule, after: after, zone: chicago), [
            ms("2026-12-14T12:30:00Z"), ms("2026-12-15T12:30:00Z"), ms("2026-12-16T12:30:00Z"),
        ])
        // The same alarm, asked from a device that thinks in another zone: the same instants.
        XCTAssertEqual(AlarmRules.weekday(AlarmRules.day(of: ms("2026-12-14T12:30:00Z"), zone: chicago)), 0)
    }

    func testTheSkippedOccurrenceIsLeftOutAndAnAlarmThatIsOffNeverRings() {
        var rule = AlarmRule(id: "a", hour: 6, minute: 30, days: [0, 1, 2, 3, 4])
        rule.skipAt = ms("2026-12-14T12:30:00Z")
        let after = ms("2026-12-11T13:00:00Z")
        XCTAssertEqual(AlarmRules.occurrences(rule, after: after, zone: chicago).first,
                       ms("2026-12-15T12:30:00Z"))
        rule.enabled = false
        XCTAssertEqual(AlarmRules.occurrences(rule, after: after, zone: chicago), [])
    }

    func testAOneOffRingsOnceAtTheServersTime() {
        var rule = AlarmRule(id: "a", hour: 6, minute: 30, days: [])
        rule.onceAt = 5_000
        XCTAssertEqual(AlarmRules.occurrences(rule, after: 4_000, zone: chicago), [5_000])
        XCTAssertEqual(AlarmRules.occurrences(rule, after: 5_000, zone: chicago), [])
        rule.skipAt = 5_000
        XCTAssertEqual(AlarmRules.occurrences(rule, after: 4_000, zone: chicago), [])
    }

    func testTheHourTheClockSkipsRingsAnHourLaterAndTheHourItRepeatsRingsOnce() {
        // March 14, 2027: 02:30 does not exist in Chicago; the server rings at 03:30 CDT.
        let spring = AlarmRules.day(of: ms("2027-03-14T18:00:00Z"), zone: chicago)
        XCTAssertEqual(AlarmRules.at(day: spring, hour: 2, minute: 30, zone: chicago),
                       ms("2027-03-14T08:30:00Z"))
        // November 1, 2026: 01:30 comes twice; the first (still CDT) is the one.
        let autumn = AlarmRules.day(of: ms("2026-11-01T18:00:00Z"), zone: chicago)
        XCTAssertEqual(AlarmRules.at(day: autumn, hour: 1, minute: 30, zone: chicago),
                       ms("2026-11-01T06:30:00Z"))
        // An ordinary day on each side of the clock change.
        XCTAssertEqual(AlarmRules.at(day: autumn, hour: 6, minute: 30, zone: chicago),
                       ms("2026-11-01T12:30:00Z"))
        XCTAssertEqual(AlarmRules.at(day: autumn - 1, hour: 6, minute: 30, zone: chicago),
                       ms("2026-10-31T11:30:00Z"))
    }

    func testTheRulesRingOnlyPastWhatTheServersListCovers() {
        let now = ms("2026-12-11T13:00:00Z")
        var config = AlarmsConfig()
        config.zone = "America/Chicago"
        config.rules = [AlarmRule(id: "a", hour: 6, minute: 30, days: [0, 1, 2, 3, 4, 5, 6])]
        config.upcoming = [AlarmRing(id: "a", at: ms("2026-12-12T12:30:00Z")),
                           AlarmRing(id: "a", at: ms("2026-12-13T12:30:00Z"))]
        // Heard just now: the list reaches 48 hours; the rules start after it.
        let fresh = AlarmRules.rings(config, syncedAt: now, now: now)
        XCTAssertEqual(fresh.first?.at, ms("2026-12-14T12:30:00Z"))
        XCTAssertEqual(AlarmRules.expected(config, syncedAt: now, now: now).map(\.at), [
            ms("2026-12-12T12:30:00Z"), ms("2026-12-13T12:30:00Z"), ms("2026-12-14T12:30:00Z"),
            ms("2026-12-15T12:30:00Z"), ms("2026-12-16T12:30:00Z"),
        ])
        // The server has been away for five days: the rules ring from now on.
        let later = now + 5 * 24 * hour
        XCTAssertEqual(AlarmRules.rings(config, syncedAt: now, now: later).first?.at,
                       ms("2026-12-17T12:30:00Z"))
        // An older server (no rules): only its list.
        XCTAssertEqual(AlarmRules.rings(AlarmsConfig(upcoming: config.upcoming), syncedAt: now, now: now), [])
    }

    func testARuleTakesItsSoundsInTurn() {
        var rule = AlarmRule(id: "a", sound: "gentle")
        XCTAssertEqual(rule.soundAt(5 * AlarmRules.dayMs), "gentle")
        rule.sounds = ["piano", "chimes", "marimba"]
        XCTAssertEqual(rule.soundAt(5 * AlarmRules.dayMs + 7), "marimba")
        XCTAssertEqual(rule.soundAt(6 * AlarmRules.dayMs), "piano")
    }

    func testWhatIsSetIsTheServersRingsAndOurUnconfirmedSnoozes() {
        let now: Int64 = 1_000 * minute
        let served = [AlarmRing(id: "a", at: now + hour), AlarmRing(id: "old", at: now - 6 * minute),
                      AlarmRing(id: "late", at: now - 4 * minute), AlarmRing(id: "rung", at: now + minute)]
        let snooze = AlarmRing(id: "z", at: now + 9 * minute)
        let wanted = AlarmPlan.wanted(server: served, snoozes: [snooze], fired: ["rung@\(now + minute)"],
                                      now: now)
        XCTAssertEqual(wanted.map(\.id), ["late", "z", "a"])
    }

    func testTheServersCopyOfASnoozeReplacesOurs() {
        let now: Int64 = 1_000 * minute
        let ours = AlarmRing(id: "a", at: now + 9 * minute)
        let theirs = AlarmRing(id: "a", at: now + 9 * minute + 800)
        XCTAssertTrue(AlarmPlan.confirms(theirs, ours))
        XCTAssertEqual(AlarmPlan.wanted(server: [theirs], snoozes: [ours], fired: [], now: now), [theirs])
        // The ring that was snoozed is never its own snooze, even a minute apart.
        var short = AlarmRing(id: "a", at: now + minute)
        short.snoozeMinutes = 1
        XCTAssertFalse(AlarmPlan.confirms(AlarmRing(id: "a", at: now), short))
        XCTAssertFalse(AlarmPlan.confirms(AlarmRing(id: "b", at: now + minute), short))
    }

    func testARingTheServerNowRingsItselfIsStillDueHere() {
        let now: Int64 = 1_000 * minute
        let ring = AlarmRing(id: "a", at: now + 500)
        XCTAssertEqual(AlarmPlan.stillDue(scheduled: [ring], ringing: ["a"], fired: [], now: now), [ring])
        XCTAssertEqual(AlarmPlan.stillDue(scheduled: [ring], ringing: nil, fired: [], now: now), [])
        XCTAssertEqual(AlarmPlan.stillDue(scheduled: [ring], ringing: ["a"], fired: [ring.key], now: now), [])
    }

    func testFiredKeysAreForgottenWhenOldOrAhead() {
        let now: Int64 = 10 * 24 * hour
        let kept = "a@\(now - hour)"
        let fired: Set<String> = [kept, "a@\(now - 4 * 24 * hour)", "a@\(now + hour)", "junk"]
        XCTAssertEqual(AlarmPlan.pruneFired(fired, now: now), [kept])
        XCTAssertEqual(AlarmPlan.at(ofKey: "id@with@marks@77"), 77)
    }

    func testASnoozeRingsAgainInItsOwnMinutes() {
        var ring = AlarmRing(id: "a", at: 1_000)
        ring.snoozeMinutes = 5
        XCTAssertEqual(AlarmPlan.snoozed(ring, now: 60_000).at, 60_000 + 5 * minute)
    }

    func testWhoRingsADueAlarm() {
        typealias P = AlarmPolicy
        XCTAssertEqual(P.who(pageRings: true, waitedMs: 0, recentlyUp: false, probe: nil), .page)
        // The server is away: the app at once, since the page only rings what the server rings.
        XCTAssertEqual(P.who(pageRings: false, waitedMs: 0, recentlyUp: false, probe: nil), .native)
        XCTAssertEqual(P.who(pageRings: false, waitedMs: 500, recentlyUp: true, probe: false), .native)
        // The server is there: the page gets its grace.
        XCTAssertEqual(P.who(pageRings: false, waitedMs: 500, recentlyUp: true, probe: nil), .wait)
        XCTAssertEqual(P.who(pageRings: false, waitedMs: 2_500, recentlyUp: true, probe: nil), .native)
        XCTAssertEqual(P.who(pageRings: false, waitedMs: 7_000, recentlyUp: true, probe: true), .wait)
        XCTAssertEqual(P.who(pageRings: false, waitedMs: 8_000, recentlyUp: true, probe: true), .native)
    }

    func testTheServerWasRecentlyThere() {
        XCTAssertFalse(AlarmPolicy.recentlyUp(lastOk: 0, lastFail: 0, now: 1_000))
        XCTAssertTrue(AlarmPolicy.recentlyUp(lastOk: 900, lastFail: 100, now: 1_000))
        XCTAssertFalse(AlarmPolicy.recentlyUp(lastOk: 900, lastFail: 950, now: 1_000))
        XCTAssertFalse(AlarmPolicy.recentlyUp(lastOk: 900, lastFail: 0, now: 900 + 3 * minute))
    }

    func testThePagesAnswerDecides() {
        XCTAssertFalse(AlarmPolicy.nativeShouldRing(id: "a", answer: ["a", "b"]))
        XCTAssertTrue(AlarmPolicy.nativeShouldRing(id: "a", answer: ["b"]))
        XCTAssertTrue(AlarmPolicy.nativeShouldRing(id: "a", answer: nil))
        XCTAssertTrue(AlarmPolicy.nativeShouldRing(id: "a", answer: "a"))
        XCTAssertNil(AlarmPolicy.pageRinging(["a": 1]))
    }

    func testOnlyAServerThatNamesItsRingingSetEndsARing() {
        XCTAssertTrue(AlarmPolicy.serverEnded(id: "a", config: ["alarms": ["upcoming": [], "ringing": ["b"]]]))
        XCTAssertFalse(AlarmPolicy.serverEnded(id: "a", config: ["alarms": ["upcoming": [], "ringing": ["a"]]]))
        XCTAssertFalse(AlarmPolicy.serverEnded(id: "a", config: ["alarms": ["upcoming": []]]))
        XCTAssertFalse(AlarmPolicy.serverEnded(id: "a", config: ["kiosk_path": "/panel"]))
        XCTAssertFalse(AlarmPolicy.serverEnded(id: "a", config: nil))
    }

    func testASecondRingWaitsItsTurn() {
        let a = AlarmRing(id: "a", at: 1_000), b = AlarmRing(id: "b", at: 2_000)
        XCTAssertEqual(AlarmPolicy.arrive(current: nil, waiting: [], incoming: a).0, a)
        let (current, waiting) = AlarmPolicy.arrive(current: a, waiting: [], incoming: b)
        XCTAssertEqual(current, a)
        XCTAssertEqual(waiting, [b])
        XCTAssertEqual(AlarmPolicy.arrive(current: a, waiting: [b], incoming: b).1, [b])
        XCTAssertEqual(AlarmPolicy.arrive(current: a, waiting: [], incoming: a).1, [])
        let (next, rest) = AlarmPolicy.next(waiting: [b], now: 2_000 + minute)
        XCTAssertEqual(next, b)
        XCTAssertEqual(rest, [])
        XCTAssertNil(AlarmPolicy.next(waiting: [b], now: 2_000 + 31 * minute).0)
    }

    func testThePagesOfflineSnoozesTakeTheServedRingsWords() {
        let served = [AlarmRing(id: "a", at: 1_000, label: "Up", sound: "piano")]
        let rings = AlarmPolicy.pageSnoozes([["id": "a", "at": 9_000], ["id": "x", "at": 8_000],
                                             ["id": "bad"], 4], served: served)
        XCTAssertEqual(rings, [AlarmRing(id: "a", at: 9_000, label: "Up", sound: "piano"),
                               AlarmRing(id: "x", at: 8_000)])
        XCTAssertNil(AlarmPolicy.pageSnoozes(nil, served: served))
        XCTAssertEqual(AlarmPolicy.pageSnoozes([Any](), served: served), [])
    }

    func testThePageIsToldWhatWasAnsweredHere() {
        XCTAssertEqual(
            AlarmPolicy.answeredScript(["b", "a\"x"]),
            "window.__homeframeAlarmAnswered=[\"a\\\"x\",\"b\"];"
                + "window.dispatchEvent(new CustomEvent('homeframe-alarm-answered'))")
        XCTAssertTrue(AlarmPolicy.answeredScript([]).hasPrefix("window.__homeframeAlarmAnswered=[];"))
    }

    func testTheQueueKeepsOnePressAnAlarmAndForgetsOldOnes() {
        var queue = AlarmQueue.add([], AlarmAction(id: "a", kind: "snooze", atMs: 1_000))
        queue = AlarmQueue.add(queue, AlarmAction(id: "a", kind: "snooze", atMs: 2_000))
        XCTAssertEqual(queue, [AlarmAction(id: "a", kind: "snooze", atMs: 2_000)])
        queue = AlarmQueue.add(queue, AlarmAction(id: "b", kind: "snooze", atMs: 2_500))
        queue = AlarmQueue.add(queue, AlarmAction(id: "a", kind: "dismiss", atMs: 3_000))
        XCTAssertEqual(queue.map(\.kind), ["snooze", "dismiss"])
        XCTAssertEqual(AlarmQueue.parse(AlarmQueue.text(queue)), queue)
        XCTAssertEqual(AlarmQueue.prune(queue, now: 3_000 + 7 * hour), [])
        XCTAssertEqual(AlarmQueue.prune(queue, now: 2_700).map(\.id), ["b"])
        XCTAssertEqual(AlarmQueue.parse("[{\"id\":\"a\",\"kind\":\"explode\",\"at\":5}]"), [])
    }

    func testWhichAnswersSettleAPress() {
        for code in [200, 204, 404, 409, 422] { XCTAssertTrue(AlarmQueue.settled(code), "\(code)") }
        for code in [401, 403, 408, 429, 500, 502] { XCTAssertFalse(AlarmQueue.settled(code), "\(code)") }
        XCTAssertFalse(AlarmQueue.settled(nil))
    }

    func testTheRingRisesFromAWhisper() {
        XCTAssertEqual(AlarmVolume.at(elapsedMs: 0), 0.05)
        XCTAssertEqual(AlarmVolume.at(elapsedMs: 60_000), 1)
        XCTAssertEqual(AlarmVolume.at(elapsedMs: 30_000), 0.05 + 0.95 * 0.25, accuracy: 0.0001)
        XCTAssertEqual(AlarmVolume.at(elapsedMs: 5, rampMs: 0, peak: 0.4), 0.4)
        XCTAssertEqual(AlarmVolume.peak(percent: 40), 0.4)
        XCTAssertEqual(AlarmVolume.peak(percent: nil), 1)
    }

    func testTheFallbackToneIsTwoBeepsASecondInAWav() {
        let samples = AlarmTone.samples(rate: 8_000)
        XCTAssertEqual(samples.count, 8_000)
        XCTAssertEqual(samples[0], 0)
        XCTAssertGreaterThan(samples[100...1_000].map { abs(Int($0)) }.max() ?? 0, 20_000)
        XCTAssertEqual(samples[1_300...1_900].map { abs(Int($0)) }.max(), 0)
        XCTAssertGreaterThan(samples[2_100...3_000].map { abs(Int($0)) }.max() ?? 0, 20_000)
        XCTAssertEqual(samples[4_000...].map { abs(Int($0)) }.max(), 0)
        let wav = AlarmTone.wav(seconds: 2, rate: 8_000)
        XCTAssertEqual(wav.count, 44 + 2 * 8_000 * 2)
        XCTAssertEqual(String(decoding: wav.prefix(4), as: UTF8.self), "RIFF")
        XCTAssertEqual(String(decoding: wav[8..<16], as: UTF8.self), "WAVEfmt ")
        // The sample rate, little-endian, at byte 24.
        XCTAssertEqual(Array(wav[24..<28]), [0x40, 0x1F, 0, 0])
    }

    func testANotificationIsOneRingsAndOnlyOursAreTouched() {
        let a = AlarmRing(id: "a", at: 1_000, label: "  "), b = AlarmRing(id: "b", at: 2_000, label: "Up")
        XCTAssertEqual(AlarmNotice.identifier(a), "hf.alarm.a@1000")
        XCTAssertEqual(AlarmNotice.title(a), "Alarm")
        XCTAssertEqual(AlarmNotice.title(b), "Up")
        let pending = ["hf.alarm.a@1000": Wire.text(a.json), "hf.alarm.gone@5": "x",
                       "hf.message.7": "somebody else's"]
        var relabeled = a
        relabeled.label = "Now with words"
        let (remove, add) = AlarmNotice.diff(pending: pending, wanted: [relabeled, b])
        XCTAssertEqual(remove, ["hf.alarm.gone@5"])
        XCTAssertEqual(add, [relabeled, b])
        XCTAssertTrue(AlarmNotice.diff(pending: pending, wanted: [a]).add.isEmpty)
        var utc = Calendar(identifier: .gregorian)
        utc.timeZone = TimeZone(identifier: "UTC")!
        let when = AlarmNotice.when(AlarmRing(id: "a", at: ms("2026-12-14T12:30:05Z")), calendar: utc)
        XCTAssertEqual([when.year, when.month, when.day, when.hour, when.minute, when.second],
                       [2026, 12, 14, 12, 30, 5])
    }

    func testWhichSoundsAreKept() {
        let rings = [AlarmRing(id: "a", at: 1, sound: "piano"), AlarmRing(id: "b", at: 2, sound: "piano"),
                     AlarmRing(id: "c", at: 3, sound: "chimes")]
        XCTAssertEqual(AlarmSounds.wanted(rings), ["piano", "chimes"])
        XCTAssertTrue(AlarmRing.isSoundId("u-3f_a"))
        XCTAssertFalse(AlarmRing.isSoundId("-x"))
        XCTAssertFalse(AlarmRing.isSoundId("a/b"))
        XCTAssertFalse(AlarmRing.isSoundId(""))
    }
}

// MARK: - the engine, with nothing real behind it

@MainActor
final class FakeNotifier: AlarmNotifying {
    var rings: [AlarmRing] = []
    var removed: [String] = []
    var cleared = 0
    func replace(with rings: [AlarmRing]) { self.rings = rings }
    func remove(key: String) { removed.append(key) }
    var tidied = 0
    func removeDelivered() { tidied += 1 }
    func removeAll() { cleared += 1; rings = [] }
}

@MainActor
final class FakeSounder: AlarmSounding {
    var started: [AlarmRing] = []
    var stopped = 0
    var kept: [AlarmRing] = []
    func start(_ ring: AlarmRing) { started.append(ring) }
    func stop() { stopped += 1 }
    func keep(_ rings: [AlarmRing]) { kept = rings }
}

@MainActor
final class FakePage: PageAsking {
    /// What the page says it rings; nil for a page that is not there.
    var ringing: [String]?
    var snoozes: [[String: Any]]?
    var scripts: [String] = []

    func evaluate(_ script: String) async -> Any? {
        scripts.append(script)
        if script == AlarmPolicy.askScript { return ringing }
        if script == AlarmPolicy.snoozesScript { return snoozes }
        return nil
    }
}

final class FakeAlarmServer: AlarmServing, @unchecked Sendable {
    struct Press: Equatable {
        var id: String
        var kind: String
        var at: Int64
    }

    var config: [String: Any]?
    /// The status a press gets; nil for a server that is not there.
    var code: Int?
    var presses: [Press] = []

    func alarmConfig() async -> [String: Any]? { config }

    func alarmAction(id: String, kind: String, at: Int64) async -> Int? {
        presses.append(Press(id: id, kind: kind, at: at))
        return code
    }
}

@MainActor
final class AlarmCenterTests: XCTestCase {
    private final class Clock {
        var now: Int64 = 1_800_000_000_000
        /// Time passes as fast as it is waited for.
        var runs = false
    }

    private var clock: Clock!
    private var notifier: FakeNotifier!
    private var sounder: FakeSounder!
    private var page: FakePage!
    private var server: FakeAlarmServer!
    private var woke = 0
    private var made: [AlarmCenter] = []

    override func tearDown() async throws {
        made.forEach { $0.stop() }
        made = []
    }

    override func setUp() async throws {
        clock = Clock()
        notifier = FakeNotifier()
        sounder = FakeSounder()
        page = FakePage()
        server = FakeAlarmServer()
        woke = 0
    }

    /// A wait ends when the clock has passed it: at once while the clock
    /// runs, and otherwise when the test moves the clock (or cancels).
    private func center(_ defaults: UserDefaults? = nil) -> AlarmCenter {
        let clock = clock!
        let center = AlarmCenter(
            store: AlarmStore(defaults: defaults ?? scratchDefaults()), notifier: notifier,
            sounder: sounder, page: page, server: server, now: { clock.now },
            sleep: { ms in
                let target = clock.now + ms
                while clock.now < target, !Task.isCancelled {
                    if clock.runs { clock.now = max(clock.now, target) }
                    try? await Task.sleep(nanoseconds: 2_000_000)
                }
                await Task.yield()
            })
        center.onWake = { [weak self] in self?.woke += 1 }
        made.append(center)
        return center
    }

    private func block(_ rings: [AlarmRing], ringing: [String] = []) -> [String: Any] {
        ["alarms": ["revision": 1, "upcoming": rings.map(\.json), "ringing": ringing]]
    }

    func testTheServedRingsWaitAsNotificationsAndTheirSoundsAreKept() {
        let center = center()
        center.start()
        let ring = AlarmRing(id: "a", at: clock.now + hour, label: "Up", sound: "piano")
        center.heard(block([ring, AlarmRing(id: "old", at: clock.now - hour)]))
        XCTAssertEqual(notifier.rings, [ring])
        XCTAssertEqual(center.next, ring)
        XCTAssertEqual(Set(sounder.kept.map(\.sound)), ["piano", "gentle"])
        // The alarm was deleted on the server: its notification goes too.
        center.heard(block([]))
        XCTAssertEqual(notifier.rings, [])
        XCTAssertNil(center.next)
    }

    func testWithTheServerAwayTheAppRingsAtOnceAndDismissReachesTheServerLater() async {
        let center = center()
        center.start()
        let ring = AlarmRing(id: "a", at: clock.now)
        await center.due(ring)
        XCTAssertEqual(center.current, ring)
        XCTAssertEqual(sounder.started, [ring])
        XCTAssertEqual(woke, 1)
        // The same ring delivered again is not rung twice.
        await center.due(ring)
        XCTAssertEqual(sounder.started.count, 1)

        clock.now += 5_000
        center.dismiss()
        XCTAssertNil(center.current)
        XCTAssertEqual(sounder.stopped, 1)
        await eventually("the press was tried") { self.server.presses.count == 1 }
        XCTAssertEqual(server.presses, [.init(id: "a", kind: "dismiss", at: clock.now)])
        // Told at once, so the board does not ring it on reconnect before the press lands.
        await eventually("the page was told") {
            self.page.scripts.contains { $0.contains("__homeframeAlarmAnswered=[\"a\"]") }
        }

        // The server is back: the next reply sends the press again, and it is settled.
        server.code = 200
        center.heard(["ok": true])
        await eventually("the press landed") { self.server.presses.count == 2 }
        await eventually("the page was told it landed") {
            self.page.scripts.last { $0.contains("Answered") }?.contains("Answered=[];") == true
        }
        server.presses = []
        center.heard(["ok": true])
        try? await Task.sleep(nanoseconds: 30_000_000)
        XCTAssertEqual(server.presses, [])
    }

    func testThePageRingsItWhenItCanAndTheGlassStillWakes() async {
        let center = center()
        center.start()
        center.heard(["ok": true])
        server.config = [:]
        page.ringing = ["a"]
        await center.due(AlarmRing(id: "a", at: clock.now))
        XCTAssertNil(center.current)
        XCTAssertEqual(sounder.started, [])
        XCTAssertEqual(woke, 1)
    }

    func testAPageThatStaysSilentGetsItsGraceThenTheAppRings() async {
        let center = center()
        center.start()
        center.heard(["ok": true])
        server.config = [:]
        page.ringing = []
        clock.runs = true
        let began = clock.now
        let ring = AlarmRing(id: "a", at: began)
        await center.due(ring)
        clock.runs = false
        XCTAssertEqual(center.current, ring)
        XCTAssertGreaterThanOrEqual(clock.now - began, AlarmPolicy.pageGraceMs)
        center.dismiss()
    }

    func testARingTooLateToMatterIsNotRung() async {
        let center = center()
        center.start()
        await center.due(AlarmRing(id: "a", at: clock.now - 11 * minute))
        XCTAssertNil(center.current)
        XCTAssertEqual(sounder.started, [])
    }

    func testSnoozeRingsAgainHereWhateverTheServerHears() async {
        let center = center()
        center.start()
        var ring = AlarmRing(id: "a", at: clock.now, label: "Up")
        ring.snoozeMinutes = 5
        await center.due(ring)
        center.snooze()
        XCTAssertNil(center.current)
        var again = ring
        again.at = clock.now + 5 * minute
        XCTAssertEqual(notifier.rings, [again])
        XCTAssertEqual(center.next, again)
        await eventually("the press was tried") { self.server.presses.first?.kind == "snooze" }

        // The snooze comes due with the server still away: it rings.
        clock.now = again.at
        await center.due(again)
        XCTAssertEqual(center.current, again)
        center.dismiss()
        // A dismiss supersedes the snooze still waiting for the server.
        await eventually("only the dismiss waits") { self.server.presses.last?.kind == "dismiss" }
    }

    func testTheTimerTakesTheNotificationBackAndRingsOnTheMinute() async {
        let center = center()
        let ring = AlarmRing(id: "a", at: clock.now + 10_000)
        center.start()
        center.served(AlarmsConfig(upcoming: [ring], ringing: []))
        XCTAssertEqual(notifier.rings, [ring])
        clock.runs = true
        await eventually("the app rang it") { center.current == ring }
        clock.runs = false
        XCTAssertEqual(notifier.removed, [ring.key])
        XCTAssertGreaterThanOrEqual(clock.now, ring.at)
        XCTAssertEqual(notifier.rings, [])
        center.dismiss()
    }

    func testBehindAnotherAppNoTimerRunsAndTheNotificationStays() async {
        let center = center()
        let ring = AlarmRing(id: "a", at: clock.now + 10_000)
        center.start()
        center.backgrounded()
        center.served(AlarmsConfig(upcoming: [ring], ringing: []))
        clock.runs = true
        try? await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertNil(center.current)
        XCTAssertEqual(notifier.rings, [ring])
        XCTAssertEqual(notifier.removed, [])
        // Opened a minute after the alarm (from its notification): it rings now.
        clock.runs = false
        clock.now = ring.at + minute
        center.foregrounded()
        XCTAssertEqual(notifier.tidied, 1)
        await eventually("the app rang it on opening") { center.current == ring }
        center.dismiss()
    }

    func testAnsweredOnAnotherScreenStopsTheRingHere() async {
        let center = center()
        center.start()
        let ring = AlarmRing(id: "a", at: clock.now)
        await center.due(ring)
        XCTAssertEqual(center.current, ring)
        // The server answers again and no longer names it as ringing here.
        server.config = block([], ringing: [])
        clock.runs = true
        await eventually("the ring stopped") { center.current == nil }
        clock.runs = false
        XCTAssertEqual(sounder.stopped, 1)
        XCTAssertEqual(server.presses, [])
    }

    func testThePageTakingOverStopsTheAppsRing() async {
        let center = center()
        center.start()
        let ring = AlarmRing(id: "a", at: clock.now)
        await center.due(ring)
        page.ringing = ["a"]
        clock.runs = true
        await eventually("the ring stopped") { center.current == nil }
        clock.runs = false
        XCTAssertEqual(server.presses, [])
    }

    func testASecondAlarmWaitsAndRingsWhenTheFirstIsAnswered() async {
        let center = center()
        center.start()
        let a = AlarmRing(id: "a", at: clock.now), b = AlarmRing(id: "b", at: clock.now + 1_000)
        await center.due(a)
        clock.now += 1_000
        await center.due(b)
        XCTAssertEqual(center.current, a)
        center.dismiss()
        XCTAssertEqual(center.current, b)
        XCTAssertEqual(sounder.started, [a, b])
        center.dismiss()
        XCTAssertNil(center.current)
    }

    func testAnAlarmTheServerNewlyRingsWakesTheGlassOnce() {
        let center = center()
        center.start()
        center.heard(block([], ringing: ["a"]))
        center.heard(block([], ringing: ["a"]))
        XCTAssertEqual(woke, 1)
        center.heard(block([], ringing: []))
        center.heard(block([], ringing: ["a"]))
        XCTAssertEqual(woke, 2)
    }

    func testASnoozePressedOnTheBoardOfflineRingsHereToo() async {
        let center = center()
        center.start()
        let served = AlarmRing(id: "a", at: clock.now + hour, label: "Up")
        center.served(AlarmsConfig(upcoming: [served], ringing: []))
        page.snoozes = [["id": "a", "at": clock.now + 9 * minute]]
        await center.readPageSnoozes()
        XCTAssertEqual(notifier.rings.map(\.at), [clock.now + 9 * minute, clock.now + hour])
        XCTAssertEqual(notifier.rings.first?.label, "Up")
        // The page dropped it (sent, or dismissed after all): it goes here too.
        page.snoozes = []
        await center.readPageSnoozes()
        XCTAssertEqual(notifier.rings, [served])
    }

    func testNotARoomsScreenAnyMoreForgetsEverything() async {
        let center = center()
        center.start()
        center.served(AlarmsConfig(upcoming: [AlarmRing(id: "a", at: clock.now + hour)], ringing: []))
        await center.due(AlarmRing(id: "b", at: clock.now))
        center.forget()
        XCTAssertNil(center.current)
        XCTAssertNil(center.next)
        XCTAssertEqual(notifier.cleared, 1)
        XCTAssertEqual(notifier.rings, [])
        center.start()
        XCTAssertEqual(notifier.rings, [])
    }

    func testWhatWasServedIsSetAgainAfterARestart() {
        let defaults = scratchDefaults()
        func make() -> AlarmCenter { center(defaults) }
        let ring = AlarmRing(id: "a", at: clock.now + hour)
        let first = make()
        first.start()
        first.served(AlarmsConfig(upcoming: [ring], ringing: []))
        first.stop()
        notifier.rings = []
        let second = make()
        second.start()
        XCTAssertEqual(notifier.rings, [ring])
        second.stop()
    }
}
