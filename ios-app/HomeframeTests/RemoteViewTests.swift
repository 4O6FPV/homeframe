import XCTest
@testable import Homeframe

@MainActor
private final class FakeGlassPicture: GlassCapturing {
    /// The size of the JPEG at each quality asked for; nil for no picture.
    var sizes: [Double: Int] = [0.7: 40_000, 0.5: 30_000, 0.3: 20_000]
    var asked: [Double] = []
    /// What the notice said at the moment the picture was taken.
    var noticeWhenTaken: [Bool] = []
    var notice: () -> Bool = { false }

    func jpeg(quality: Double) -> Data? {
        asked.append(quality)
        noticeWhenTaken.append(notice())
        guard let size = sizes[quality] else { return nil }
        return Data([0xFF, 0xD8]) + Data(count: size - 2)
    }
}

@MainActor
private final class TappedPage: PageAsking {
    var scripts: [String] = []
    var answer: Any? = true
    func evaluate(_ script: String) async -> Any? {
        scripts.append(script)
        return answer
    }
}

/// Keeps every request whole: the picture is the body itself, not JSON.
private final class UploadServer: Transport, @unchecked Sendable {
    private let lock = NSLock()
    private var kept: [URLRequest] = []
    var status = 200
    var requests: [URLRequest] {
        lock.lock()
        defer { lock.unlock() }
        return kept
    }

    private func keep(_ request: URLRequest) {
        lock.lock()
        kept.append(request)
        lock.unlock()
    }

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        keep(request)
        return (Data("{\"ok\":true}".utf8),
                HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!)
    }
}

/// The admin's remote view of a room's screen (RemoteView/).
@MainActor
final class RemoteViewTests: XCTestCase {
    private var glass: FakeGlassPicture!
    private var page: TappedPage!
    private var server: UploadServer!
    private var inFront = true
    private var covered = false
    private var woke = 0
    private var passed: Set<Int64> = []

    override func setUp() async throws {
        glass = FakeGlassPicture()
        page = TappedPage()
        server = UploadServer()
        inFront = true
        covered = false
        woke = 0
        passed = [RemoteViewPolicy.noticeMs]
    }

    private func remote() -> RemoteView {
        let client = RemoteViewClient(base: "http://192.0.2.10:8080", token: "key-1", transport: server)
        let remote = RemoteView(
            glass: glass, page: page, upload: { await client.upload($0) },
            inFront: { [unowned self] in self.inFront },
            sleep: { [unowned self] ms in
                while !self.passed.contains(ms), !Task.isCancelled {
                    try? await Task.sleep(nanoseconds: 2_000_000)
                }
            })
        remote.onWake = { [unowned self] in self.woke += 1 }
        remote.covered = { [unowned self] in self.covered }
        glass.notice = { [weak remote] in remote?.watched == true }
        return remote
    }

    func testTheDirectivesAreThePiAgents() {
        XCTAssertEqual(Directive.parse(#"{"type":"screenshot"}"#), .screenshot)
        XCTAssertEqual(Directive.parse(#"{"type":"remote_tap","x":120.5,"y":40}"#), .remoteTap(x: 120.5, y: 40))
        // A tap with no place is no tap.
        XCTAssertEqual(Directive.parse(#"{"type":"remote_tap","x":"12","y":40}"#), .ignored(type: "remote_tap"))
        XCTAssertEqual(Directive.parse(#"{"type":"remote_tap","x":12}"#), .ignored(type: "remote_tap"))
        XCTAssertEqual(Directive.parse(#"{"type":"remote_tap","x":true,"y":1}"#), .ignored(type: "remote_tap"))
        // Neither is the screen's own business (its power, its brightness, its page).
        let screen = ScreenController(serverURL: { "http://192.0.2.10:8080" })
        XCTAssertEqual(screen.handle(.screenshot), [])
        XCTAssertEqual(screen.handle(.remoteTap(x: 1, y: 1)), [])
    }

    func testALookSendsTheJpegWithTheDevicesKeyAndSaysSoOnTheGlassFirst() async throws {
        let remote = remote()
        XCTAssertFalse(remote.watched)
        await remote.look()
        // The notice was up before the picture was taken: it is in the picture.
        XCTAssertEqual(glass.noticeWhenTaken, [true])
        let request = try XCTUnwrap(server.requests.first)
        XCTAssertEqual(request.url?.absoluteString, "http://192.0.2.10:8080/api/agent/screenshot")
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Content-Type"), "image/jpeg")
        XCTAssertEqual(request.value(forHTTPHeaderField: "X-Panel-Token"), "key-1")
        XCTAssertEqual(request.httpBody?.prefix(2), Data([0xFF, 0xD8]))
        XCTAssertEqual(request.httpBody?.count, 40_000)
        XCTAssertNil(request.url?.query, "the key is never in an address")
        // It stays up after the look, then goes.
        XCTAssertTrue(remote.watched)
        passed.insert(RemoteViewPolicy.shownMs)
        await eventually("the notice goes") { !remote.watched }
    }

    func testNothingIsTakenOrSentWhileTheAppIsNotInFront() async {
        let remote = remote()
        inFront = false
        await remote.look()
        await remote.tap(x: 10, y: 10)
        XCTAssertTrue(glass.asked.isEmpty)
        XCTAssertTrue(server.requests.isEmpty)
        XCTAssertTrue(page.scripts.isEmpty)
        XCTAssertFalse(remote.watched)
        XCTAssertEqual(woke, 0)
    }

    func testAPictureTheServerWouldRefuseIsTakenSmaller() async {
        let remote = remote()
        glass.sizes = [0.7: RemoteViewPolicy.maxBytes + 1, 0.5: RemoteViewPolicy.maxBytes, 0.3: 1000]
        await remote.look()
        XCTAssertEqual(glass.asked, [0.7, 0.5])
        XCTAssertEqual(server.requests.first?.httpBody?.count, RemoteViewPolicy.maxBytes)
        // None fits, or there is no picture: nothing is sent.
        glass.asked = []
        glass.sizes = [0.7: RemoteViewPolicy.maxBytes + 1, 0.5: RemoteViewPolicy.maxBytes + 1,
                       0.3: RemoteViewPolicy.maxBytes + 1]
        await remote.look()
        glass.sizes = [:]
        await remote.look()
        XCTAssertEqual(server.requests.count, 1)
    }

    func testATapPressesThePageWhereTheAdminClicked() async throws {
        let remote = remote()
        await remote.tap(x: 120.5, y: 40)
        let script = try XCTUnwrap(page.scripts.first)
        XCTAssertTrue(script.contains("document.elementFromPoint(x,y)"))
        XCTAssertTrue(script.hasSuffix("(120.50,40.00)"))
        // A finger's order: down, up, click.
        let down = try XCTUnwrap(script.range(of: "'pointerdown'"))
        let up = try XCTUnwrap(script.range(of: "'pointerup'"))
        let click = try XCTUnwrap(script.range(of: "'click'"))
        XCTAssertTrue(down.lowerBound < up.lowerBound && up.lowerBound < click.lowerBound)
        // The glass wakes as for a finger, and the room is told someone is there.
        XCTAssertEqual(woke, 1)
        XCTAssertTrue(remote.watched)
    }

    func testATapOnACoveredScreenOnlyWakesIt() async {
        let remote = remote()
        covered = true
        await remote.tap(x: 300, y: 300)
        XCTAssertEqual(woke, 1)
        XCTAssertTrue(page.scripts.isEmpty, "nothing is pressed blind under black, an alarm or the waiting face")
        XCTAssertTrue(remote.watched)
    }

    func testATapThatIsNoPlaceIsDropped() async {
        let remote = remote()
        for (x, y) in [(-1.0, 5.0), (5.0, -1.0), (Double.nan, 1.0), (1.0, Double.infinity), (1e9, 1.0)] {
            XCTAssertFalse(RemoteViewPolicy.mayTap(x: x, y: y))
            await remote.tap(x: x, y: y)
        }
        XCTAssertTrue(page.scripts.isEmpty)
        XCTAssertEqual(woke, 0)
        XCTAssertTrue(RemoteViewPolicy.mayTap(x: 0, y: 0))
        XCTAssertTrue(RemoteViewPolicy.mayTap(x: 1366, y: 1024))
    }

    func testStoppingTakesTheNoticeDown() async {
        let remote = remote()
        await remote.tap(x: 1, y: 1)
        XCTAssertTrue(remote.watched)
        remote.stop()
        XCTAssertFalse(remote.watched)
    }
}

/// A room's screen with the voice satellite and the remote view wired in
/// (RoomModel + RoomFeatures).
@MainActor
final class RoomVoiceAndRemoteTests: XCTestCase {
    private let pairing = Pairing(serverURL: "http://192.0.2.10:8080", panelId: "den", token: "key-1",
                                  discoverySecret: "")
    private var rooms: [RoomModel] = []

    override func tearDown() async throws {
        rooms.forEach { $0.stop() }
        rooms = []
    }

    private struct Rig {
        let room: RoomModel
        let link: FakeEspLink
        let microphone: FakeMicrophone
        let speaker: FakeSpeaker
        let voice: VoiceSatellite
        let remote: RemoteView
        let glass: FakeGlassPicture
        let tapped: TappedPage
        let sounder: FakeSounder
        let alarms: AlarmCenter
        let uploads: UploadServer
    }

    private func rig(_ server: FakeServer, use: Use = .room) -> Rig {
        let page = PageBridge()
        let sounder = FakeSounder()
        let alarms = AlarmCenter(
            store: AlarmStore(defaults: scratchDefaults()), notifier: FakeNotifier(), sounder: sounder,
            page: page, server: AlarmClient(base: pairing.serverURL, token: "key-1", transport: server))
        let intercom = IntercomEngine(
            server: pairing.serverURL, token: "key-1", sound: FakeIntercomSound(), transport: server,
            connect: { url, token, deliver in FakeIntercomSocket(url: url, token: token, deliver: deliver) })
        let link = FakeEspLink()
        let microphone = FakeMicrophone()
        let speaker = FakeSpeaker()
        let voice = VoiceSatellite(
            link: link, microphone: microphone, speaker: speaker, page: page, defaults: scratchDefaults(),
            device: VoiceSatellite.Device(panelId: "den", appVersion: "0.3.0", model: "Apple iPad"),
            permitted: { true })
        let glass = FakeGlassPicture()
        let tapped = TappedPage()
        let uploads = UploadServer()
        let client = RemoteViewClient(base: pairing.serverURL, token: "key-1", transport: uploads)
        // The notice's moment before the picture passes at once; its ten seconds after do not.
        let remote = RemoteView(glass: glass, page: tapped, upload: { await client.upload($0) },
                                sleep: { ms in
                                    if ms != RemoteViewPolicy.noticeMs {
                                        try? await Task.sleep(nanoseconds: 60_000_000_000)
                                    }
                                })
        let features = RoomFeatures(page: page, alarms: alarms, intercom: intercom, canIntercom: { true },
                                    voice: voice, remote: remote)
        let room = RoomModel(pairing: pairing, use: use, glass: FakeGlass(), transport: server,
                             appVersion: "0.3.0", runsSocket: false, features: features)
        rooms.append(room)
        return Rig(room: room, link: link, microphone: microphone, speaker: speaker, voice: voice,
                   remote: remote, glass: glass, tapped: tapped, sounder: sounder, alarms: alarms,
                   uploads: uploads)
    }

    private func connect(_ rig: Rig) {
        rig.link.onClient(true)
        rig.link.onMessage(.subscribeVoiceAssistant(subscribe: true))
        rig.link.sent = []
    }

    func testTheServedVoiceTurnsTheSatelliteOnAndTheReportSaysSo() async {
        let server = FakeServer()
        let rig = rig(server)
        await rig.room.refreshConfig()
        XCTAssertFalse(rig.voice.offered, "a server that serves no voice: off")
        await rig.room.reportOnce()
        XCTAssertNil(server.calls(to: "/api/agent/report").last?.body["voice"])

        server.config["voice"] = ["enabled": true, "wake_word": "okay_nabu", "second_wake_word": NSNull(),
                                  "name": NSNull(), "device_name": "homeframe-den"]
        await rig.room.refreshConfig()
        XCTAssertTrue(rig.voice.offered)
        XCTAssertEqual(rig.link.started.last?.name, "homeframe-den")
        await rig.room.reportOnce()
        let said = server.calls(to: "/api/agent/report").last?.body["voice"] as? [String: Any]
        XCTAssertEqual(said?["state"] as? String, "idle")
        XCTAssertEqual(said?["connected"] as? Bool, false)
        // A report's reply never mentions voice, and that is not "off".
        XCTAssertTrue(rig.voice.offered)

        // Behind another app the socket closes; back in front it listens again.
        rig.room.backgrounded()
        XCTAssertFalse(rig.link.listening)
        rig.room.foregrounded()
        XCTAssertTrue(rig.link.listening)

        server.config["voice"] = ["enabled": false, "held_by": "kid", "held_why": "profile_off"]
        await rig.room.refreshConfig()
        XCTAssertFalse(rig.voice.offered)
        XCTAssertFalse(rig.link.listening)
    }

    func testSomeonesOwnAppIsNoSatelliteAndCannotBeLookedAt() async {
        let server = FakeServer()
        server.config["voice"] = ["enabled": true, "device_name": "homeframe-den"]
        let rig = rig(server, use: .personal)
        XCTAssertNil(rig.room.features)
        await rig.room.refreshConfig()
        rig.room.handle(.screenshot)
        rig.room.handle(.remoteTap(x: 10, y: 10))
        try? await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertFalse(rig.voice.offered)
        XCTAssertTrue(rig.link.started.isEmpty)
        XCTAssertTrue(rig.glass.asked.isEmpty)
        XCTAssertTrue(rig.uploads.requests.isEmpty)
        XCTAssertTrue(rig.tapped.scripts.isEmpty)
        XCTAssertFalse(rig.remote.watched)
    }

    func testTheDirectivesReachTheRemoteView() async {
        let rig = rig(FakeServer())
        rig.room.start()
        rig.room.handle(.screenshot)
        await eventually("the picture is sent") { rig.uploads.requests.count == 1 }
        XCTAssertTrue(rig.remote.watched)
        rig.room.handle(.remoteTap(x: 200, y: 100))
        await eventually("the page is pressed") { rig.tapped.scripts.count == 1 }
        // "Off" is black over the board: a tap wakes it and presses nothing.
        rig.room.handle(.screenPower(on: false))
        XCTAssertTrue(rig.room.blackout)
        rig.room.handle(.remoteTap(x: 200, y: 100))
        await eventually("the tap woke the screen") { !rig.room.blackout }
        XCTAssertEqual(rig.tapped.scripts.count, 1)
        // The admin's taps never count toward the hidden exit: only fingers do.
        var asked = 0
        rig.room.onSettingsAsked = { asked += 1 }
        for _ in 0..<6 { rig.room.handle(.remoteTap(x: 10, y: 10)) }
        await eventually("six taps pressed") { rig.tapped.scripts.count == 7 }
        XCTAssertEqual(asked, 0)
    }

    func testAnAlarmRingingHereEndsARunAndHoldsTheMicrophone() async {
        // The room's features alone, with a server never heard from: the app rings at once.
        let rig = rig(FakeServer())
        rig.room.features?.start(wake: {})
        rig.voice.follow(VoiceConfig(enabled: true, deviceName: "homeframe-den"))
        connect(rig)
        rig.voice.talk()
        rig.speaker.finishChime()
        XCTAssertTrue(rig.microphone.isOpen)

        // The page cannot ring it (no page here): the app does, and the run gives way first.
        let ring = AlarmRing(id: "wake", at: Int64(Date().timeIntervalSince1970 * 1000))
        await rig.alarms.due(ring)
        await eventually("the app rings") { rig.alarms.current == ring }
        XCTAssertEqual(rig.voice.state, .idle)
        XCTAssertFalse(rig.microphone.isOpen)
        XCTAssertEqual(rig.link.said.last, .voiceRequest(start: false, phrase: ""))
        // While it rings no run starts, and a remote tap presses nothing under it.
        rig.voice.talk()
        XCTAssertEqual(rig.voice.hint, .busy)
        XCTAssertEqual(rig.voice.state, .idle)
        rig.room.handle(.remoteTap(x: 50, y: 50))
        try? await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertTrue(rig.tapped.scripts.isEmpty)
        rig.alarms.dismiss()
        rig.voice.talk()
        XCTAssertEqual(rig.voice.state, .listening)
    }

    func testACallTakesTheMicrophoneFromARun() async {
        let rig = rig(FakeServer())
        rig.room.features?.start(wake: {})
        rig.voice.follow(VoiceConfig(enabled: true, deviceName: "homeframe-den"))
        connect(rig)
        rig.voice.talk()
        rig.speaker.finishChime()
        XCTAssertTrue(rig.microphone.isOpen)
        rig.room.handle(.intercom(IntercomCall(id: "c1", state: "live", role: "callee", mode: "live")))
        XCTAssertEqual(rig.voice.state, .idle)
        XCTAssertFalse(rig.microphone.isOpen)
        rig.voice.talk()
        XCTAssertEqual(rig.voice.hint, .busy)
    }
}
