import AVFoundation
import UserNotifications
import XCTest
@testable import Homeframe

/// Snooze and Dismiss on an alarm's notification, and the alarm sounds the
/// app carries (Alarms/AlarmNotificationActions.swift, AlarmSound.swift).
@MainActor
final class AlarmLeftoverTests: XCTestCase {
    private let now: Int64 = 1_800_000_000_000
    private var notifier: FakeNotifier!
    private var sounder: FakeSounder!
    private var page: FakePage!
    private var server: FakeAlarmServer!
    private var made: [AlarmCenter] = []

    override func setUp() async throws {
        notifier = FakeNotifier()
        sounder = FakeSounder()
        page = FakePage()
        server = FakeAlarmServer()
        server.code = 200
    }

    override func tearDown() async throws {
        made.forEach { $0.stop() }
        made = []
    }

    private func center() -> AlarmCenter {
        let now = now
        let center = AlarmCenter(
            store: AlarmStore(defaults: scratchDefaults()), notifier: notifier, sounder: sounder,
            page: page, server: server, now: { now },
            sleep: { _ in try? await Task.sleep(nanoseconds: 3_600_000_000_000) })
        made.append(center)
        return center
    }

    private func ring(_ id: String = "wake", in ms: Int64 = -2_000) -> AlarmRing {
        AlarmRing(id: id, at: now + ms, label: "Up", snoozeMinutes: 9)
    }

    func testAResponseIsAPressOnlyForAnAlarmsOwnButtons() throws {
        let ring = ring()
        let info: [AnyHashable: Any] = ["ring": Wire.text(ring.json)]
        let id = AlarmNotice.identifier(ring)
        let snooze = try XCTUnwrap(AlarmNotice.press(identifier: id, action: AlarmNotice.snoozeAction, userInfo: info))
        XCTAssertEqual(snooze.ring, ring)
        XCTAssertTrue(snooze.snooze)
        XCTAssertEqual(AlarmNotice.press(identifier: id, action: AlarmNotice.dismissAction, userInfo: info)?.snooze, false)
        // A plain tap only opens the app; the ring is picked up there.
        XCTAssertNil(AlarmNotice.press(identifier: id, action: "com.apple.UNNotificationDefaultActionIdentifier", userInfo: info))
        // Somebody else's notification, a ring that is not this notification's, or no ring at all.
        XCTAssertNil(AlarmNotice.press(identifier: "msg.1", action: AlarmNotice.snoozeAction, userInfo: info))
        XCTAssertNil(AlarmNotice.press(identifier: "hf.alarm.other@1", action: AlarmNotice.snoozeAction, userInfo: info))
        XCTAssertNil(AlarmNotice.press(identifier: id, action: AlarmNotice.snoozeAction, userInfo: [:]))
        XCTAssertNil(AlarmNotice.press(identifier: id, action: AlarmNotice.snoozeAction, userInfo: ["ring": "{"]))
    }

    func testTheAppsOneDelegateSendsEachNotificationToWhoseItIs() {
        let ring = ring()
        let alarm = AlarmNotice.identifier(ring)
        let info: [AnyHashable: Any] = ["ring": Wire.text(ring.json)]
        let opened = "com.apple.UNNotificationDefaultActionIdentifier"
        let cleared = "com.apple.UNNotificationDismissActionIdentifier"
        // A room's alarm: its two buttons answer it; a tap only opens the app.
        XCTAssertEqual(NotificationRoute.of(identifier: alarm, action: AlarmNotice.snoozeAction, userInfo: info),
                       .alarm(ring, snooze: true))
        XCTAssertEqual(NotificationRoute.of(identifier: alarm, action: AlarmNotice.dismissAction, userInfo: info),
                       .alarm(ring, snooze: false))
        XCTAssertEqual(NotificationRoute.of(identifier: alarm, action: opened, userInfo: info), .alarmOpened)
        XCTAssertEqual(NotificationRoute.of(identifier: alarm, action: cleared, userInfo: info), .alarmOpened)
        // Someone's message: a tap and "Got it" mark it seen, clearing it does not.
        let id = "0123456789ab"
        XCTAssertTrue(MessageLink.isId(id))
        let message: [AnyHashable: Any] = [NotificationNames.messageKey: id]
        XCTAssertEqual(NotificationRoute.of(identifier: "anything", action: opened, userInfo: message), .message(id))
        XCTAssertEqual(NotificationRoute.of(identifier: "anything", action: NotificationNames.gotItAction,
                                            userInfo: message), .message(id))
        XCTAssertEqual(NotificationRoute.of(identifier: "anything", action: cleared, userInfo: message), .other)
        // An alarm's button on a message, and a message's on an alarm, answer nothing of the other's.
        XCTAssertEqual(NotificationRoute.of(identifier: "anything", action: AlarmNotice.snoozeAction,
                                            userInfo: message), .message(id))
        XCTAssertEqual(NotificationRoute.of(identifier: alarm, action: NotificationNames.gotItAction, userInfo: info),
                       .alarmOpened)
        XCTAssertEqual(NotificationRoute.of(identifier: "else", action: opened, userInfo: [:]), .other)
        // In front, a message shows as a banner; an alarm is rung by the app, not shown again.
        XCTAssertFalse(NotificationRoute.showsInFront(identifier: alarm))
        XCTAssertTrue(NotificationRoute.showsInFront(identifier: "anything"))
        // Both categories are the app's.
        XCTAssertEqual(AlarmNotificationActions.category.identifier, AlarmNotice.category)
        XCTAssertEqual(AlarmNotificationActions.category.actions.map(\.identifier),
                       [AlarmNotice.snoozeAction, AlarmNotice.dismissAction])
        XCTAssertNotEqual(AlarmNotice.category, NotificationNames.messageCategory)
    }

    func testAResponseTheDelegateHandsOverAnswersTheAlarm() async {
        let center = center()
        center.start()
        let ring = ring()
        center.served(AlarmsConfig.from(["revision": 1, "upcoming": [ring.json], "ringing": []]))
        AlarmNotificationActions.attach(center)
        await PersonalRuntime.respond(identifier: AlarmNotice.identifier(ring), action: AlarmNotice.dismissAction,
                                      ring: Wire.text(ring.json), message: nil)
        XCTAssertEqual(server.presses, [FakeAlarmServer.Press(id: "wake", kind: "dismiss", at: now)])
        // A tap on it presses nothing.
        await PersonalRuntime.respond(identifier: AlarmNotice.identifier(ring),
                                      action: "com.apple.UNNotificationDefaultActionIdentifier",
                                      ring: Wire.text(ring.json), message: nil)
        XCTAssertEqual(server.presses.count, 1)
    }

    func testDismissOnTheNotificationTellsTheServerAndTheRingDoesNotRingAgain() async {
        let center = center()
        center.start()
        let ring = ring()
        center.served(AlarmsConfig.from(["revision": 1, "upcoming": [ring.json], "ringing": []]))
        await center.answered(ring, snooze: false)
        XCTAssertEqual(server.presses, [FakeAlarmServer.Press(id: "wake", kind: "dismiss", at: now)])
        XCTAssertTrue(notifier.removed.contains(ring.key))
        // Opening the app afterward: it is not rung here.
        await center.due(ring)
        XCTAssertNil(center.current)
        XCTAssertTrue(sounder.started.isEmpty)
        XCTAssertFalse(notifier.rings.contains { $0.id == "wake" })
    }

    func testSnoozeOnTheNotificationWaitsAsANotificationOfItsOwn() async {
        let center = center()
        center.start()
        let ring = ring()
        center.served(AlarmsConfig.from(["revision": 1, "upcoming": [ring.json], "ringing": []]))
        await center.answered(ring, snooze: true)
        XCTAssertEqual(server.presses, [FakeAlarmServer.Press(id: "wake", kind: "snooze", at: now)])
        XCTAssertEqual(notifier.rings.filter { $0.id == "wake" }.map(\.at), [now + 9 * 60_000])
    }

    func testAPressWithTheServerAwayIsKeptForLater() async {
        server.code = nil
        let center = center()
        center.start()
        let ring = ring()
        await center.answered(ring, snooze: false)
        XCTAssertEqual(server.presses.count, 1)
        server.code = 200
        await center.drain()
        XCTAssertEqual(server.presses.count, 2)
        await center.drain()
        XCTAssertEqual(server.presses.count, 2, "settled: not sent a third time")
    }

    func testAPressOnTheNotificationOfARingTheAppIsRingingAnswersThatRing() async {
        let center = center()
        center.start()
        let ring = ring(in: -500)
        await center.due(ring)
        XCTAssertEqual(center.current, ring)
        await center.answered(ring, snooze: false)
        XCTAssertNil(center.current)
        XCTAssertEqual(sounder.stopped, 1)
        XCTAssertEqual(server.presses.map(\.kind), ["dismiss"])
    }

    func testTheSoundsThatComeWithHomeframeAreInTheApp() throws {
        let bundle = Bundle(for: AlarmCenter.self)
        // Made for Homeframe, and recorded: every alarm sound the server ships.
        let shipped = ["birdsong", "chimes", "sunrise", "marimba", "gentle", "classic", "piano",
                       "dawn-chorus", "forest-dawn", "blackbird", "robin", "stream-birds", "ocean-gulls",
                       "wind-chimes", "singing-bowl", "church-bells", "guitar", "harp", "kalimba", "rooster",
                       "bell-clock", "digital-clock"]
        for sound in shipped {
            let url = try XCTUnwrap(BundledAlarmSounds.url(sound, bundle: bundle), sound)
            let player = try AVAudioPlayer(contentsOf: url)
            XCTAssertGreaterThan(player.duration, 15, sound)
        }
        // An uploaded sound, or a name that is no sound's, has no copy here.
        XCTAssertNil(BundledAlarmSounds.url("u-3f2a", bundle: bundle))
        XCTAssertNil(BundledAlarmSounds.url("../Info", bundle: bundle))
        XCTAssertNil(BundledAlarmSounds.name("Alarm Sound"))
        // The license travels with them.
        XCTAssertNotNil(bundle.url(forResource: "ALARM-SOUNDS-LICENSE", withExtension: "md"))
    }
}
