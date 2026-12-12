import XCTest
@testable import Homeframe

/// The pure rules (tv-app/tablet IntercomTest.kt has the same cases).
final class IntercomModelTests: XCTestCase {
    private func call(_ state: String, role: String = "callee", mode: String = "live",
                      audio: String = "native", id: String = "c1") -> IntercomCall {
        IntercomCall(id: id, state: state, role: role, mode: mode, audio: audio)
    }

    func testACallOffTheWire() {
        let call = IntercomCall.from([
            "id": "c1", "role": "caller", "mode": "walkie", "state": "ended", "reason": "replied",
            "reply": "  on my way ", "audio": "native", "peer": ["name": "Kitchen"], "urgent": false,
        ])
        XCTAssertEqual(call, IntercomCall(id: "c1", state: "ended", role: "caller", mode: "walkie",
                                          audio: "native", reason: "replied", reply: "on my way"))
        XCTAssertNil(IntercomCall.from(["state": "live"]))
        XCTAssertNil(IntercomCall.from(["id": "c1"]))
        XCTAssertNil(IntercomCall.from(["id": "c1", "state": "ended", "reply": "  "])?.reply)
    }

    func testTheDirectiveCarriesTheCall() {
        let live = Directive.parse(#"{"type":"intercom","call":{"id":"c1","state":"live","role":"callee","mode":"live"}}"#)
        XCTAssertEqual(live, .intercom(IntercomCall(id: "c1", state: "live", role: "callee", mode: "live")))
        // "Look again" for a wall's page, and a call with no id: not the app's business.
        XCTAssertEqual(Directive.parse(#"{"type":"intercom","refresh":true}"#), .ignored(type: "intercom"))
        XCTAssertEqual(Directive.parse(#"{"type":"intercom","call":{"state":"live"}}"#),
                       .ignored(type: "intercom"))
        XCTAssertEqual(Directive.parse(#"{"type":"alarms"}"#), .alarmsChanged)
    }

    func testWhatADirectiveMeansForTheSound() {
        typealias P = IntercomPlan
        XCTAssertEqual(P.step(call("live"), liveId: nil, recordingId: nil), .startLive)
        XCTAssertNil(P.step(call("live"), liveId: "c1", recordingId: nil))
        XCTAssertEqual(P.step(call("live", id: "c2"), liveId: "c1", recordingId: nil), .startLive)
        // Ringing, and waiting for a reply: nothing to do with the sound.
        XCTAssertNil(P.step(call("ringing"), liveId: nil, recordingId: nil))
        XCTAssertNil(P.step(call("waiting", role: "caller", mode: "walkie"), liveId: nil, recordingId: nil))
        // A message: only the caller records, and sends what it recorded.
        XCTAssertEqual(P.step(call("recording", role: "caller", mode: "walkie"), liveId: nil, recordingId: nil),
                       .startRecording)
        XCTAssertNil(P.step(call("recording", role: "caller", mode: "walkie"), liveId: nil, recordingId: "c1"))
        XCTAssertNil(P.step(call("recording", role: "callee", mode: "walkie"), liveId: nil, recordingId: nil))
        XCTAssertEqual(P.step(call("sending", role: "caller", mode: "walkie"), liveId: nil, recordingId: "c1"),
                       .sendRecording)
        XCTAssertNil(P.step(call("sending", role: "caller", mode: "walkie"), liveId: nil, recordingId: nil))
        // A message is never a live call, and a doorbell never opens a microphone.
        XCTAssertNil(P.step(call("live", mode: "walkie"), liveId: nil, recordingId: nil))
        XCTAssertNil(P.step(call("ringing", mode: "doorbell"), liveId: nil, recordingId: nil))
        XCTAssertEqual(P.step(call("ended"), liveId: "c1", recordingId: nil), .stop)
        XCTAssertEqual(P.step(call("ended"), liveId: nil, recordingId: nil), .stop)
    }

    func testWhereThePageDoesTheSoundTheAppOpensNoMicrophone() {
        XCTAssertNil(IntercomPlan.step(call("live", audio: "browser"), liveId: nil, recordingId: nil))
        XCTAssertNil(IntercomPlan.step(call("recording", role: "caller", mode: "walkie", audio: "browser"),
                                       liveId: nil, recordingId: nil))
        XCTAssertEqual(IntercomPlan.step(call("ended", audio: "browser"), liveId: nil, recordingId: nil), .stop)
    }

    func testAReplyIsSpokenToTheCallerOnce() {
        var ended = call("ended", role: "caller", mode: "walkie")
        ended.reply = "on my way"
        XCTAssertEqual(IntercomPlan.replyToSpeak(ended, spokenFor: nil), "on my way")
        XCTAssertNil(IntercomPlan.replyToSpeak(ended, spokenFor: "c1"))
        ended.role = "callee"
        XCTAssertNil(IntercomPlan.replyToSpeak(ended, spokenFor: nil))
    }

    func testTheCallsAddresses() {
        XCTAssertEqual(IntercomWire.socket(server: "http://192.0.2.10:8080/", call: "c 1/x")?.absoluteString,
                       "ws://192.0.2.10:8080/api/intercom/ws?call=c%201%2Fx")
        XCTAssertEqual(IntercomWire.socket(server: "https://home.example", call: "c1")?.absoluteString,
                       "wss://home.example/api/intercom/ws?call=c1")
        XCTAssertEqual(IntercomWire.clip(server: "http://192.0.2.10:8080/", call: "c1")?.absoluteString,
                       "http://192.0.2.10:8080/api/intercom/calls/c1/clip")
        XCTAssertEqual(IntercomWire.frameBytes, 640)
    }

    func testTheMicrophoneIsCutIntoTwentyMillisecondFrames() {
        var framer = PcmFramer()
        XCTAssertEqual(framer.push(Data(repeating: 1, count: 600)), [])
        let frames = framer.push(Data(repeating: 2, count: 700))
        XCTAssertEqual(frames.count, 2)
        XCTAssertEqual(frames[0], Data(repeating: 1, count: 600) + Data(repeating: 2, count: 40))
        XCTAssertEqual(frames[1], Data(repeating: 2, count: 640))
        XCTAssertEqual(framer.push(Data(repeating: 3, count: 620)).count, 1)
    }

    func testAMessageIsAMonoWav() {
        let wav = Wav.of(pcm: Data(repeating: 7, count: 320), rate: 16_000)
        XCTAssertEqual(wav.count, 364)
        XCTAssertEqual(String(decoding: wav.prefix(4), as: UTF8.self), "RIFF")
        XCTAssertEqual(Array(wav[4..<8]), [100, 1, 0, 0])   // 36 + 320
        XCTAssertEqual(Array(wav[22..<24]), [1, 0])         // mono
        XCTAssertEqual(Array(wav[24..<28]), [0x80, 0x3E, 0, 0])   // 16000 Hz
        XCTAssertEqual(Array(wav[34..<36]), [16, 0])        // bits a sample
        XCTAssertEqual(Array(wav[40..<44]), [0x40, 1, 0, 0])
    }

    func testTheReportSaysTheAppCanHoldACall() {
        var report = DeviceReport(screenState: "on", brightness: 100, appVersion: "0.2.0", touched: false,
                                  appForeground: true)
        XCTAssertNil(report.json["intercom"])
        report.intercom = true
        XCTAssertEqual(report.json["intercom"] as? Bool, true)
        report.intercom = false
        XCTAssertEqual(report.json["intercom"] as? Bool, false)
    }
}

@MainActor
final class FakeIntercomSound: IntercomSound {
    var log: [String] = []
    var onFrame: (@Sendable (Data) -> Void)?
    var played: [Data] = []
    var recorded = Data()
    var spoken: [String] = []

    func startLive(onFrame: @escaping @Sendable (Data) -> Void) -> Bool {
        log.append("live")
        self.onFrame = onFrame
        return true
    }
    func play(_ pcm: Data) { played.append(pcm) }
    func startRecording() { log.append("record") }
    func stopRecording() -> Data {
        log.append("recorded")
        return recorded
    }
    func stop() { log.append("stop") }
    func speak(_ text: String) { spoken.append(text) }
}

final class FakeIntercomSocket: IntercomSocket, @unchecked Sendable {
    let url: URL
    let token: String
    let deliver: @MainActor (Data) -> Void
    var sent: [Data] = []
    var closed = false

    init(url: URL, token: String, deliver: @escaping @MainActor (Data) -> Void) {
        self.url = url
        self.token = token
        self.deliver = deliver
    }
    func send(_ frame: Data) { sent.append(frame) }
    func close() { closed = true }
}

/// Keeps every request whole (the clip is not JSON).
final class RequestKeeper: Transport, @unchecked Sendable {
    private let lock = NSLock()
    private var kept: [URLRequest] = []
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
        return (Data("{}".utf8), HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil,
                                                 headerFields: nil)!)
    }
}

@MainActor
final class IntercomEngineTests: XCTestCase {
    private var sound: FakeIntercomSound!
    private var transport: RequestKeeper!
    private var sockets: [FakeIntercomSocket] = []

    override func setUp() async throws {
        sound = FakeIntercomSound()
        transport = RequestKeeper()
        sockets = []
    }

    private func engine() -> IntercomEngine {
        IntercomEngine(server: "http://192.0.2.10:8080", token: "key-1", sound: sound, transport: transport,
                       connect: { [unowned self] url, token, deliver in
                           let socket = FakeIntercomSocket(url: url, token: token, deliver: deliver)
                           self.sockets.append(socket)
                           return socket
                       })
    }

    private func call(_ state: String, role: String = "callee", mode: String = "live",
                      id: String = "c1") -> IntercomCall {
        IntercomCall(id: id, state: state, role: role, mode: mode)
    }

    func testALiveCallOpensTheSocketWithTheKeyAndCarriesTheSoundBothWays() throws {
        let engine = engine()
        engine.follow(call("ringing"))
        XCTAssertFalse(engine.busy)
        XCTAssertTrue(sockets.isEmpty)

        engine.follow(call("live"))
        XCTAssertTrue(engine.busy)
        let socket = try XCTUnwrap(sockets.first)
        XCTAssertEqual(socket.url.absoluteString, "ws://192.0.2.10:8080/api/intercom/ws?call=c1")
        XCTAssertEqual(socket.token, "key-1")
        XCTAssertEqual(sound.log, ["live"])
        // The same view again (the server sends it on every change) opens nothing new.
        engine.follow(call("live"))
        XCTAssertEqual(sockets.count, 1)

        let frame = Data(repeating: 9, count: 640)
        sound.onFrame?(frame)
        XCTAssertEqual(socket.sent, [frame])
        socket.deliver(Data(repeating: 4, count: 640))
        XCTAssertEqual(sound.played, [Data(repeating: 4, count: 640)])

        engine.follow(call("ended"))
        XCTAssertFalse(engine.busy)
        XCTAssertTrue(socket.closed)
        XCTAssertEqual(sound.log, ["live", "stop"])
        // What still arrives from a call that is over is not played.
        socket.deliver(Data(repeating: 5, count: 640))
        XCTAssertEqual(sound.played.count, 1)
    }

    func testAMessageIsRecordedThenSentAsAWavWithTheKey() async throws {
        let engine = engine()
        engine.follow(call("recording", role: "caller", mode: "walkie"))
        XCTAssertTrue(engine.busy)
        XCTAssertEqual(sound.log, ["record"])
        sound.recorded = Data(repeating: 3, count: 6_400)
        engine.follow(call("sending", role: "caller", mode: "walkie"))
        XCTAssertFalse(engine.busy)
        await eventually("the clip was sent") { !self.transport.requests.isEmpty }
        let request = try XCTUnwrap(transport.requests.first)
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.url?.absoluteString, "http://192.0.2.10:8080/api/intercom/calls/c1/clip")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Content-Type"), "audio/wav")
        XCTAssertEqual(request.value(forHTTPHeaderField: "X-Panel-Token"), "key-1")
        XCTAssertEqual(request.httpBody, Wav.of(pcm: sound.recorded, rate: 16_000))
        XCTAssertTrue(sockets.isEmpty)
    }

    func testTheOtherRoomsReplyIsSpokenOnce() {
        let engine = engine()
        var ended = call("ended", role: "caller", mode: "walkie")
        ended.reply = "on my way"
        engine.follow(ended)
        engine.follow(ended)
        XCTAssertEqual(sound.spoken, ["on my way"])
    }

    func testTheRoomsScreenGoingAwayEndsTheSound() {
        let engine = engine()
        engine.follow(call("live"))
        engine.stopAll()
        XCTAssertFalse(engine.busy)
        XCTAssertEqual(sockets.first?.closed, true)
        XCTAssertEqual(sound.log, ["live", "stop"])
        engine.stopAll()
        XCTAssertEqual(sound.log, ["live", "stop"])
    }
}

/// A room's screen with its alarms and its intercom wired in (RoomModel + RoomFeatures).
@MainActor
final class RoomFeaturesTests: XCTestCase {
    private let pairing = Pairing(serverURL: "http://192.0.2.10:8080", panelId: "den", token: "key-1",
                                  discoverySecret: "")

    private var rooms: [RoomModel] = []

    override func tearDown() async throws {
        rooms.forEach { $0.stop() }
        rooms = []
    }

    private struct Rig {
        let room: RoomModel
        let notifier: FakeNotifier
        let sound: FakeIntercomSound
        let alarms: AlarmCenter
    }

    private func rig(_ server: FakeServer, use: Use = .room, microphone: Bool = true) -> Rig {
        let page = PageBridge()
        let notifier = FakeNotifier()
        let alarms = AlarmCenter(
            store: AlarmStore(defaults: scratchDefaults()), notifier: notifier, sounder: FakeSounder(),
            page: page, server: AlarmClient(base: pairing.serverURL, token: "key-1", transport: server))
        let sound = FakeIntercomSound()
        let intercom = IntercomEngine(
            server: pairing.serverURL, token: "key-1", sound: sound, transport: server,
            connect: { url, token, deliver in FakeIntercomSocket(url: url, token: token, deliver: deliver) })
        let features = RoomFeatures(page: page, alarms: alarms, intercom: intercom,
                                    canIntercom: { microphone })
        let room = RoomModel(pairing: pairing, use: use, glass: FakeGlass(), transport: server,
                             appVersion: "0.2.0", runsSocket: false, features: features)
        rooms.append(room)
        return Rig(room: room, notifier: notifier, sound: sound, alarms: alarms)
    }

    func testTheReportSaysWhetherTheScreenCanBeCalled() async throws {
        let server = FakeServer()
        await rig(server).room.reportOnce()
        XCTAssertEqual(server.calls(to: "/api/agent/report").last?.body["intercom"] as? Bool, true)
        await rig(server, microphone: false).room.reportOnce()
        XCTAssertEqual(server.calls(to: "/api/agent/report").last?.body["intercom"] as? Bool, false)
    }

    func testSomeonesOwnAppHasNoneOfIt() async {
        let server = FakeServer()
        let rig = rig(server, use: .personal)
        XCTAssertNil(rig.room.features)
        rig.room.handle(.intercom(IntercomCall(id: "c1", state: "live", role: "callee", mode: "live")))
        XCTAssertEqual(rig.sound.log, [])
    }

    func testTheAlarmsInAReportsReplyAreSetHere() async {
        let server = FakeServer()
        let at = Int64(Date().timeIntervalSince1970 * 1000) + 3_600_000
        server.reportReply["alarms"] = [
            "revision": 3, "ringing": [],
            "upcoming": [["id": "a1", "at": at, "label": "Up", "snooze_minutes": 9, "sound": "gentle",
                          "rise_seconds": 60, "volume": 70]],
        ]
        let rig = rig(server)
        rig.alarms.start()
        await rig.room.reportOnce()
        XCTAssertEqual(rig.notifier.rings, [AlarmRing(id: "a1", at: at, label: "Up", volume: 70)])
    }

    func testTheHousesAlarmsChangingAsksForAReportAtOnce() async {
        let server = FakeServer()
        let rig = rig(server)
        rig.room.handle(.alarmsChanged)
        await eventually("a report went") { !server.calls(to: "/api/agent/report").isEmpty }
    }

    func testACallsDirectiveReachesTheSoundAndNotTheGlass() {
        let server = FakeServer()
        let rig = rig(server)
        rig.room.handle(.intercom(IntercomCall(id: "c1", state: "live", role: "callee", mode: "live")))
        XCTAssertEqual(rig.sound.log, ["live"])
        XCTAssertFalse(rig.room.blackout)
        rig.room.handle(.intercom(IntercomCall(id: "c1", state: "ended", role: "callee", mode: "live")))
        XCTAssertEqual(rig.sound.log, ["live", "stop"])
    }

    func testAPressGoesToTheAgentsAlarmRouteWithWhenItWasPressed() async throws {
        let server = FakeServer()
        let client = AlarmClient(base: pairing.serverURL, token: "key-1", transport: server)
        let code = await client.alarmAction(id: "a 1", kind: "snooze", at: 1_800_000_000_123)
        XCTAssertEqual(code, 404)   // the fake has no such route: an answer, and a settled one
        let call = try XCTUnwrap(server.calls.last)
        XCTAssertEqual(call.method, "POST")
        XCTAssertEqual(call.path, "/api/agent/alarms/a 1/snooze")
        XCTAssertEqual(call.token, "key-1")
        XCTAssertEqual(call.body["at"] as? Int64, 1_800_000_000_123)
        server.down = ["/api/agent/alarms/a1/dismiss"]
        let none = await client.alarmAction(id: "a1", kind: "dismiss", at: 5)
        XCTAssertNil(none)
        let config = await client.alarmConfig()
        XCTAssertEqual(config?["kiosk_path"] as? String, "/panel")
    }
}
