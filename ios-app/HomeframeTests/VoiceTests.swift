import XCTest
@testable import Homeframe

/// The ESPHome native API on the wire (Voice/EspWire.swift).
final class EspWireTests: XCTestCase {
    private func bytes(_ data: Data) -> [UInt8] { [UInt8](data) }

    func testFramesAreTheProtocolsBytes() {
        // A zero, the payload's length, the message id, the payload.
        XCTAssertEqual(bytes(EspMessage.pingRequest.frame), [0x00, 0x00, 0x07])
        XCTAssertEqual(bytes(EspMessage.voiceAudio(Data([1, 2, 3]), end: false).frame),
                       [0x00, 0x05, 0x6A, 0x0A, 0x03, 1, 2, 3])
        // A run asked for: start, and unity gain in the audio settings (a float 1.0 in field 3 of field 4).
        XCTAssertEqual(bytes(EspMessage.voiceRequest(start: true, phrase: "").payload),
                       [0x08, 0x01, 0x22, 0x05, 0x1D, 0x00, 0x00, 0x80, 0x3F])
        // Given up: nothing but the type; a default is never written.
        XCTAssertEqual(bytes(EspMessage.voiceRequest(start: false, phrase: "").frame), [0x00, 0x00, 0x5A])
        XCTAssertEqual(bytes(EspMessage.helloResponse(major: 1, minor: 10, server: "hf", name: "a").frame),
                       [0x00, 0x0B, 0x02, 0x08, 0x01, 0x10, 0x0A, 0x1A, 0x02, 0x68, 0x66, 0x22, 0x01, 0x61])
    }

    func testVarintsOfEverySize() {
        for value: UInt64 in [0, 1, 127, 128, 300, 16_383, 16_384, 1 << 32, UInt64.max] {
            let written = ProtoWriter.varint(value)
            var at = 0
            XCTAssertEqual(ProtoReader.varint(written, &at), value)
            XCTAssertEqual(at, written.count)
        }
        var at = 0
        XCTAssertNil(ProtoReader.varint([0x80, 0x80], &at), "runs off the end")
        at = 0
        XCTAssertNil(ProtoReader.varint([UInt8](repeating: 0xFF, count: 11), &at), "longer than 64 bits")
    }

    func testEveryMessageSurvivesTheWire() throws {
        let info = EspDeviceInfo(
            name: "homeframe-den", macAddress: "02:AA:BB:CC:DD:EE", esphomeVersion: "2025.9.0",
            model: "Apple iPad", projectName: "homeframe.ios", projectVersion: "0.3.0",
            manufacturer: "Homeframe", friendlyName: "Homeframe den", voiceAssistantFlags: 61)
        let messages: [EspMessage] = [
            .helloRequest(client: "Home Assistant 2026.12", major: 1, minor: 13),
            .helloResponse(major: 1, minor: 10, server: "Homeframe 0.3.0", name: "homeframe-den"),
            .authRequest, .authResponse(invalid: false), .disconnectRequest, .disconnectResponse,
            .pingRequest, .pingResponse, .deviceInfoRequest, .deviceInfoResponse(info),
            .listEntitiesRequest, .listEntitiesDone, .subscribeStates,
            .subscribeVoiceAssistant(subscribe: true),
            .voiceRequest(start: true, phrase: "okay nabu"), .voiceRequest(start: false, phrase: ""),
            .voiceResponse(port: 0, error: true),
            .voiceEvent(type: EspVoiceEvent.sttEnd, data: ["text": "turn on the lamp — ¿sí?"]),
            .voiceEvent(type: EspVoiceEvent.error, data: ["code": "stt-no-text-recognized", "message": ""]),
            .voiceAudio(Data((0..<640).map { UInt8($0 % 251) }), end: false),
            .timerEvent(type: EspTimerEvent.started, id: "t1", name: "eggs", total: 600, left: 599, active: true),
            .announceRequest(media: "http://ha.example/a.mp3", text: "Dinner", preannounce: "", startConversation: true),
            .announceFinished(success: true), .configurationRequest,
            .configurationResponse(
                available: [EspWakeWord(id: "okay_nabu", phrase: "Okay Nabu", languages: ["en", "de"])],
                active: ["okay_nabu"], max: 2),
            .setConfiguration(active: ["hey_jarvis", "okay_nabu"]),
            .listEntitiesSwitch(key: 1, objectId: "mute_microphone", name: "Mute Microphone",
                                icon: "mdi:microphone-off", category: 1),
            .switchState(key: 2, state: true), .switchState(key: 1, state: false),
            .switchCommand(key: 1, state: true),
        ]
        var framer = EspFramer()
        var stream = Data()
        messages.forEach { stream.append($0.frame) }
        XCTAssertEqual(try framer.push(stream), messages)
    }

    func testTheStreamIsCutWhereverTheNetworkCutIt() throws {
        let messages: [EspMessage] = [
            .voiceEvent(type: EspVoiceEvent.runStart, data: ["url": "http://ha.example/tts.mp3"]),
            .pingRequest,
            .voiceAudio(Data(repeating: 7, count: 300), end: false),
        ]
        var stream = Data()
        messages.forEach { stream.append($0.frame) }
        var framer = EspFramer()
        var got: [EspMessage] = []
        // A byte at a time: a length of 300 takes two bytes, and so does a split anywhere.
        for byte in stream { got += try framer.push(Data([byte])) }
        XCTAssertEqual(got, messages)
    }

    func testWhatIsNotTheProtocolIsRefused() {
        var encrypted = EspFramer()
        XCTAssertThrowsError(try encrypted.push(Data([0x01, 0x00, 0x20]))) {
            XCTAssertEqual($0 as? EspFramer.Failure, .encrypted)
        }
        var web = EspFramer()
        XCTAssertThrowsError(try web.push(Data("GET / HTTP/1.1\r\n".utf8))) {
            XCTAssertEqual($0 as? EspFramer.Failure, .broken)
        }
        // A payload longer than any message a satellite is sent.
        var long = EspFramer()
        XCTAssertThrowsError(try long.push(Data([0x00] + ProtoWriter.varint(10_000_000) + [0x07])))
    }

    func testAnUnknownMessageAndUnknownFieldsArePassedOver() throws {
        var framer = EspFramer()
        // A message this app has no name for, then a ping with a field from a newer protocol.
        let unknown = Data([0x00, 0x02, 0xC8, 0x01, 0x08, 0x01])
        let newer = Data([0x00, 0x02, 0x07, 0x78, 0x01])
        XCTAssertEqual(try framer.push(unknown + newer), [.other(type: 200), .pingRequest])
        // A payload that is not protobuf drops that one message, not the connection.
        XCTAssertEqual(try framer.push(Data([0x00, 0x01, 0x5C, 0xFF]) + EspMessage.pingRequest.frame),
                       [.pingRequest])
    }
}

/// The served `voice`, the page's events, timers and the report (Voice/VoiceConfig.swift).
final class VoiceConfigTests: XCTestCase {
    func testTheServedBlockIsReadAsTheAndroidAppReadsIt() {
        let off = VoiceConfig.from([:])
        XCTAssertFalse(off.enabled)
        XCTAssertEqual(off.wakeWords, ["okay_nabu", "hey_jarvis"])
        XCTAssertNil(off.deviceName)

        let served = VoiceConfig.from([
            "enabled": true, "wake_word": "hey_mycroft", "second_wake_word": NSNull(),
            "name": NSNull(), "device_name": "homeframe-den", "scoped": "kid",
        ])
        XCTAssertTrue(served.enabled)
        XCTAssertEqual(served.wakeWords, ["hey_mycroft"])
        XCTAssertEqual(served.deviceName, "homeframe-den")
        XCTAssertEqual(served.scoped, "kid")

        // A Kid or Guest screen held off: the server says off and why.
        let held = VoiceConfig.from(["enabled": false, "held_by": "guest", "held_why": "routing"])
        XCTAssertFalse(held.enabled)
        XCTAssertEqual(held.heldWhy, "routing")

        // Nothing the server cannot have meant is taken.
        let odd = VoiceConfig.from(["enabled": 1, "wake_word": "Hey You!", "device_name": "-bad-",
                                    "scoped": "admin", "held_why": "because"])
        XCTAssertFalse(odd.enabled, "1 is not true")
        XCTAssertEqual(odd.wakeWord, "okay_nabu")
        XCTAssertNil(odd.deviceName)
        XCTAssertNil(odd.scoped)
        XCTAssertNil(odd.heldWhy)
        XCTAssertEqual(VoiceConfig.from(["wake_word": "alexa", "second_wake_word": "alexa"]).wakeWords, ["alexa"])
    }

    func testTheDefaultNameIsTheServers() {
        XCTAssertEqual(VoiceConfig.defaultName(panelId: "guest_room"), "homeframe-guest-room")
        XCTAssertEqual(VoiceConfig.defaultName(panelId: "Den"), "homeframe-den")
        XCTAssertEqual(VoiceConfig.defaultName(panelId: "__"), "homeframe-tablet")
        XCTAssertEqual(VoiceConfig.defaultName(panelId: String(repeating: "a", count: 60)).count, 31)
        XCTAssertTrue(VoiceConfig.isName(VoiceConfig.defaultName(panelId: "kitchen_2")))
        XCTAssertEqual(VoiceConfig.friendlyName(deviceName: "homeframe-den"), "Homeframe den")
    }

    func testTheMadeUpAddressIsLocalAndUnicast() {
        let mac = VoiceConfig.newMac(random: { 0xFF })
        XCTAssertEqual(mac, "FE:FF:FF:FF:FF:FF")
        XCTAssertEqual(VoiceConfig.newMac(random: { 0x00 }), "02:00:00:00:00:00")
        XCTAssertEqual(VoicePolicy.txt(mac: mac, friendlyName: "Homeframe den")["mac"], "feffffffffff")
        XCTAssertNil(VoicePolicy.txt(mac: mac, friendlyName: "x")["api_encryption"])
    }

    func testThePageIsToldInThePagesOwnEvents() {
        XCTAssertEqual(
            VoiceEvents.script(state: .listening, text: nil),
            #"window.__hfVoice={"state":"listening"};window.dispatchEvent(new CustomEvent('homeframe-voice',{detail:{"state":"listening"}}))"#)
        let quoted = VoiceEvents.script(state: .thinking, text: "say \"hi\"</script>\u{2028}", scope: "kid")
        XCTAssertTrue(quoted.contains(#""scope":"kid""#))
        XCTAssertTrue(quoted.contains(#"say \"hi\""#))
        XCTAssertFalse(quoted.contains("</script>"))
        XCTAssertFalse(quoted.contains("\u{2028}"))
        XCTAssertFalse(VoiceEvents.script(state: .idle, text: "  ", scope: "admin").contains("scope"))
        let long = VoiceEvents.script(state: .replying, text: String(repeating: "z", count: 900))
        XCTAssertEqual(long.filter { $0 == "z" }.count, 1000, "500 letters, said twice")
    }

    func testTimersAreSortedAndCounted() {
        let now: Int64 = 1_000_000
        let eggs = VoiceTimer.from(type: EspTimerEvent.started, id: "a", name: "eggs", total: 600, left: 90,
                                   active: true, nowMs: now)
        let tea = VoiceTimer.from(type: EspTimerEvent.updated, id: "b", name: "tea", total: 300, left: 30,
                                  active: true, nowMs: now)
        let paused = VoiceTimer.from(type: EspTimerEvent.updated, id: "c", name: "", total: 60, left: 10,
                                     active: false, nowMs: now)
        let done = VoiceTimer.from(type: EspTimerEvent.finished, id: "d", name: "rice", total: 1200, left: 0,
                                   active: true, nowMs: now)
        XCTAssertEqual(VoiceTimer.sorted([paused, eggs, done, tea]).map(\.id), ["d", "b", "a", "c"])
        XCTAssertEqual(eggs.secondsLeft(nowMs: now + 30_500), 60)
        XCTAssertEqual(eggs.secondsLeft(nowMs: now + 500_000), 0)
        XCTAssertEqual(paused.secondsLeft(nowMs: now + 500_000), 10)
        let script = VoiceEvents.timersScript([done, tea], nowMs: now)
        XCTAssertTrue(script.hasPrefix("window.dispatchEvent(new CustomEvent('homeframe-voice-timers',"))
        XCTAssertTrue(script.contains(#""state":"ringing""#))
        XCTAssertTrue(script.contains(#""seconds_left":30"#))
        XCTAssertTrue(script.contains(#""total_seconds":300"#))
    }

    func testTheReportIsTheAndroidAppsShape() {
        let report = VoiceReport(state: "idle", connected: true, error: String(repeating: "x", count: 300))
        XCTAssertEqual(report.json["state"] as? String, "idle")
        XCTAssertEqual(report.json["connected"] as? Bool, true)
        XCTAssertEqual(report.json["muted"] as? Bool, false)
        XCTAssertEqual((report.json["error"] as? String)?.count, 120)
        XCTAssertNil(VoiceReport(state: "idle", connected: false).json["error"])
        XCTAssertEqual(VoiceLevel.peak(Data([0x00, 0x80, 0x10, 0x00])), 32_768)
        XCTAssertEqual(VoiceLevel.peak(Data(count: 640)), 0)
    }

    func testTheSoundsAreWavFilesAndTheMadeUpMicrophoneIsATone() {
        let wake = VoiceTone.wav(.wake)
        XCTAssertEqual(String(decoding: wake.prefix(4), as: UTF8.self), "RIFF")
        XCTAssertGreaterThan(wake.count, 44 + 2 * 44_100 / 10)
        let frame = VoiceTone.pcm(hz: 440, samples: 320, rate: 16_000, level: 0.3)
        XCTAssertEqual(frame.count, 640)
        XCTAssertTrue((8_000...10_000).contains(VoiceLevel.peak(frame)))
    }
}

// MARK: the satellite, with Home Assistant, the microphone and the speaker played by the test

@MainActor
final class FakeEspLink: EspLink {
    var onMessage: (EspMessage) -> Void = { _ in }
    var onClient: (Bool) -> Void = { _ in }
    var onFailed: (String) -> Void = { _ in }
    var started: [(name: String, port: UInt16, txt: [String: String])] = []
    var stops = 0
    var drops = 0
    var sent: [EspMessage] = []
    var listening: Bool { started.count > stops }

    func start(name: String, port: UInt16, txt: [String: String]) { started.append((name, port, txt)) }
    func send(_ message: EspMessage) { sent.append(message) }
    func dropClient() { drops += 1 }
    func stop() { stops += 1 }

    /// What was sent, without the audio.
    var said: [EspMessage] {
        sent.filter { if case .voiceAudio = $0 { return false } else { return true } }
    }
    var audio: [Data] {
        sent.compactMap { if case .voiceAudio(let pcm, _) = $0 { return pcm } else { return nil } }
    }
}

@MainActor
final class FakeMicrophone: VoiceMicrophone {
    var opens = true
    var starts = 0
    var stops = 0
    var onPcm: (@Sendable (Data) -> Void)?
    var isOpen: Bool { starts > stops }

    func start(onPcm: @escaping @Sendable (Data) -> Void) -> Bool {
        guard opens else { return false }
        starts += 1
        self.onPcm = onPcm
        return true
    }

    func stop() { stops += 1 }
}

@MainActor
final class FakeSpeaker: VoiceSpeaker {
    var log: [String] = []
    private var playDone: (@MainActor (Bool) -> Void)?
    private var chimeDone: (@MainActor () -> Void)?

    func play(_ urls: [String], done: @escaping @MainActor (Bool) -> Void) {
        log.append("play " + urls.joined(separator: " "))
        playDone = done
    }
    func chime(_ sound: VoiceSound, done: @escaping @MainActor () -> Void) {
        log.append("chime \(sound)")
        chimeDone = done
    }
    func ring(_ on: Bool) { log.append(on ? "ring" : "ring off") }
    func stop() {
        log.append("stop")
        playDone = nil
        chimeDone = nil
    }

    /// The sound has played to its end.
    func finishChime() {
        let done = chimeDone
        chimeDone = nil
        done?()
    }
    func finishPlay(_ played: Bool = true) {
        let done = playDone
        playDone = nil
        done?(played)
    }
}

/// Called only on the satellite's wake word queue; read in the tests after `drain()`.
final class FakeDetector: WakeWordDetecting {
    var words = [EspWakeWord(id: "okay_nabu", phrase: "Okay Nabu", languages: ["en"])]
    var active: [String] = []
    var sensitivity: String?
    /// How many calls came, and how many of them on the main thread.
    var calls = 0
    var onMain = 0
    /// A chunk that starts with this byte holds the wake word.
    var marker: UInt8 = 0xAA
    func listen(for ids: [String], sensitivity: String?) {
        note()
        active = ids
        self.sensitivity = sensitivity
    }
    func heard(in pcm: Data) -> String? {
        note()
        return pcm.first == marker ? "Okay Nabu" : nil
    }
    private func note() {
        calls += 1
        if Thread.isMainThread { onMain += 1 }
    }
    /// Everything handed to the detector so far has been run.
    func drain() { VoiceSatellite.wakeQueue.sync {} }
}

@MainActor
final class VoiceSatelliteTests: XCTestCase {
    private var link: FakeEspLink!
    private var microphone: FakeMicrophone!
    private var speaker: FakeSpeaker!
    private var page: FakePage!
    private var permitted = true
    private var asked = 0
    private var allowsWhenAsked = false
    private var blocked = false
    private var woke = 0
    private var nowMs: Int64 = 1_800_000_000_000
    /// The waits that are over; a wait not named here lasts until cancelled.
    private var passed: Set<Int64> = []
    private var made: [VoiceSatellite] = []

    override func setUp() async throws {
        link = FakeEspLink()
        microphone = FakeMicrophone()
        speaker = FakeSpeaker()
        page = FakePage()
        permitted = true
        asked = 0
        allowsWhenAsked = false
        blocked = false
        woke = 0
        passed = []
    }

    override func tearDown() async throws {
        made.forEach { $0.shutdown() }
        made = []
    }

    private func satellite(detector: WakeWordDetecting? = nil, panel: String = "den",
                           defaults: UserDefaults? = nil) -> VoiceSatellite {
        let voice = VoiceSatellite(
            link: link, microphone: microphone, speaker: speaker, detector: detector, page: page,
            defaults: defaults ?? scratchDefaults(),
            device: VoiceSatellite.Device(panelId: panel, appVersion: "0.3.0", model: "Apple iPad"),
            permitted: { [unowned self] in self.permitted },
            askPermission: { [unowned self] done in
                self.asked += 1
                if self.allowsWhenAsked { self.permitted = true }
                done(self.allowsWhenAsked)
            },
            now: { [unowned self] in self.nowMs },
            sleep: { [unowned self] ms in
                while !self.passed.contains(ms), !Task.isCancelled {
                    try? await Task.sleep(nanoseconds: 2_000_000)
                }
            })
        voice.onWake = { [unowned self] in self.woke += 1 }
        voice.blocked = { [unowned self] in self.blocked }
        made.append(voice)
        return voice
    }

    private let on = VoiceConfig(enabled: true, deviceName: "homeframe-den")

    /// A satellite that is on, with Home Assistant connected and subscribed.
    private func connected(detector: WakeWordDetecting? = nil, defaults: UserDefaults? = nil) -> VoiceSatellite {
        let voice = satellite(detector: detector, defaults: defaults)
        voice.follow(on)
        link.onClient(true)
        link.onMessage(.helloRequest(client: "Home Assistant", major: 1, minor: 13))
        link.onMessage(.subscribeVoiceAssistant(subscribe: true))
        link.sent = []
        return voice
    }

    private func event(_ type: Int, _ data: [String: String] = [:]) {
        link.onMessage(.voiceEvent(type: type, data: data))
    }

    /// A chunk off the microphone, as the audio thread hands it over.
    private func chunk(_ byte: UInt8) -> Data { Data(repeating: byte, count: 640) }

    private func speak(_ chunks: [UInt8], into voice: VoiceSatellite) async {
        let before = link.audio.count
        var expected = 0
        for byte in chunks {
            microphone.onPcm?(chunk(byte))
            expected += 1
        }
        // Let the main actor take them in.
        for _ in 0..<50 where link.audio.count < before + expected { try? await Task.sleep(nanoseconds: 2_000_000) }
    }

    private func pageSaid(_ part: String) -> Bool { page.scripts.contains { $0.contains(part) } }

    // MARK: on and off

    func testItIsOffUntilTheServerTurnsItOn() {
        let voice = satellite()
        voice.follow(VoiceConfig())
        XCTAssertFalse(voice.offered)
        XCTAssertTrue(link.started.isEmpty)
        XCTAssertNil(voice.report)
        voice.talk()
        XCTAssertTrue(link.sent.isEmpty)
        XCTAssertEqual(microphone.starts, 0)
    }

    func testTurnedOnItListensForHomeAssistantUnderItsName() throws {
        let voice = satellite()
        voice.follow(on)
        XCTAssertTrue(voice.offered)
        let start = try XCTUnwrap(link.started.first)
        XCTAssertEqual(start.name, "homeframe-den")
        XCTAssertEqual(start.port, 6053)
        XCTAssertEqual(start.txt["friendly_name"], "Homeframe den")
        XCTAssertEqual(start.txt["version"], "2025.9.0")
        XCTAssertEqual(start.txt["mac"]?.count, 12)
        // The same again changes nothing; a new name is a new device.
        voice.follow(on)
        XCTAssertEqual(link.started.count, 1)
        voice.follow(VoiceConfig(enabled: true, deviceName: "bedside"))
        XCTAssertEqual(link.stops, 1)
        XCTAssertEqual(link.started.last?.name, "bedside")
        // Its made-up address is kept: Home Assistant knows the device by it.
        XCTAssertEqual(link.started.last?.txt["mac"], start.txt["mac"])
        // A server that served no name: the server's own rule for one.
        let other = satellite(panel: "guest_room")
        other.follow(VoiceConfig(enabled: true))
        XCTAssertEqual(link.started.last?.name, "homeframe-guest-room")
        // Turned off: the socket closes, the button goes.
        voice.follow(VoiceConfig(enabled: false, heldWhy: "profile_off"))
        XCTAssertFalse(voice.offered)
        XCTAssertEqual(link.stops, 2)
    }

    func testItAnswersHomeAssistantsQuestions() throws {
        let voice = satellite()
        voice.follow(on)
        link.onClient(true)
        link.onMessage(.helloRequest(client: "Home Assistant", major: 1, minor: 13))
        link.onMessage(.authRequest)
        link.onMessage(.deviceInfoRequest)
        link.onMessage(.listEntitiesRequest)
        link.onMessage(.subscribeStates)
        link.onMessage(.configurationRequest)
        link.onMessage(.pingRequest)
        link.onMessage(.other(type: 34))
        XCTAssertEqual(link.sent.count, 10)
        XCTAssertEqual(link.sent[0], .helloResponse(major: 1, minor: 10, server: "Homeframe 0.3.0", name: "homeframe-den"))
        XCTAssertEqual(link.sent[1], .authResponse(invalid: false))
        guard case .deviceInfoResponse(let info) = link.sent[2] else { return XCTFail("no device info") }
        XCTAssertEqual(info.name, "homeframe-den")
        XCTAssertEqual(info.friendlyName, "Homeframe den")
        XCTAssertEqual(info.manufacturer, "Homeframe")
        XCTAssertEqual(info.model, "Apple iPad")
        XCTAssertEqual(info.macAddress, voice.mac)
        // Voice assistant, audio over the API, timers, announcements, follow-up questions.
        XCTAssertEqual(info.voiceAssistantFlags, 1 | 4 | 8 | 16 | 32)
        // The tablet's two switches (#267), then the list is done; their states when subscribed.
        XCTAssertEqual(link.sent[3], .listEntitiesSwitch(key: 1, objectId: "mute_microphone", name: "Mute Microphone",
                                                         icon: "mdi:microphone-off", category: 1))
        XCTAssertEqual(link.sent[4], .listEntitiesSwitch(key: 2, objectId: "enable_wake_sound", name: "Enable Wake Sound",
                                                         icon: "mdi:bullhorn", category: 1))
        XCTAssertEqual(link.sent[5], .listEntitiesDone)
        XCTAssertEqual(Array(link.sent[6...7]), [.switchState(key: 1, state: false), .switchState(key: 2, state: true)])
        // Without a detector: Home Assistant is offered no wake word to choose.
        XCTAssertEqual(link.sent[8], .configurationResponse(available: [], active: [], max: 0))
        XCTAssertEqual(link.sent[9], .pingResponse)
        XCTAssertFalse(voice.connected, "not until it subscribes to the voice assistant")
        link.onMessage(.subscribeVoiceAssistant(subscribe: true))
        XCTAssertTrue(voice.connected)
        link.onMessage(.disconnectRequest)
        XCTAssertEqual(link.sent.last, .disconnectResponse)
        XCTAssertEqual(link.drops, 1)
        link.onClient(false)
        XCTAssertFalse(voice.connected)
    }

    func testOnlyInFront() {
        let voice = connected()
        voice.backgrounded()
        XCTAssertFalse(link.listening)
        XCTAssertFalse(voice.connected)
        XCTAssertEqual(voice.report?.error, "the app is not in front")
        voice.foregrounded()
        XCTAssertTrue(link.listening)
        // Turned on while behind another app: it waits for the front.
        let later = satellite()
        later.backgrounded()
        let before = link.started.count
        later.follow(on)
        XCTAssertEqual(link.started.count, before)
        later.foregrounded()
        XCTAssertEqual(link.started.count, before + 1)
    }

    // MARK: a run

    func testATapWithHomeAssistantNotConnectedSaysSo() {
        let voice = satellite()
        voice.follow(on)
        voice.talk()
        XCTAssertEqual(voice.hint, .notConnected)
        XCTAssertTrue(link.sent.isEmpty)
        XCTAssertEqual(microphone.starts, 0)
        XCTAssertEqual(voice.state, .idle)
    }

    func testARunFromTheTapToTheSpokenReply() async {
        let voice = connected()
        voice.talk()
        // Asked for at once, with no wake word; "go ahead" plays; the microphone is still closed.
        XCTAssertEqual(link.said, [.voiceRequest(start: true, phrase: "")])
        XCTAssertEqual(speaker.log, ["chime wake"])
        XCTAssertEqual(voice.state, .listening)
        XCTAssertEqual(woke, 1)
        XCTAssertFalse(microphone.isOpen)
        await eventually("the page hears listening") { self.pageSaid(#""state":"listening""#) }
        XCTAssertTrue(pageSaid("homeframe-sensed"))

        speaker.finishChime()
        XCTAssertTrue(microphone.isOpen)
        // Spoken before Home Assistant started the run: kept, not sent.
        microphone.onPcm?(chunk(1))
        microphone.onPcm?(chunk(2))
        try? await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertTrue(link.audio.isEmpty)
        // The run starts: what was kept goes first, in order, then the rest.
        event(EspVoiceEvent.runStart)
        await speak([3, 4], into: voice)
        XCTAssertEqual(link.audio, [chunk(1), chunk(2), chunk(3), chunk(4)])

        // Home Assistant hears the end of the sentence: the microphone closes.
        event(EspVoiceEvent.sttVadEnd)
        XCTAssertEqual(voice.state, .thinking)
        XCTAssertFalse(microphone.isOpen)
        event(EspVoiceEvent.sttEnd, ["text": "turn on the lamp"])
        await eventually("the page shows what was heard") { self.pageSaid("turn on the lamp") }
        event(EspVoiceEvent.intentEnd)
        event(EspVoiceEvent.ttsStart, ["text": "The lamp is on"])
        XCTAssertEqual(voice.state, .replying)
        await eventually("the page shows the reply") { self.pageSaid("The lamp is on") }
        event(EspVoiceEvent.ttsEnd, ["url": "http://ha.example/api/tts_proxy/abc.mp3"])
        XCTAssertEqual(speaker.log.last, "play http://ha.example/api/tts_proxy/abc.mp3")
        // The run has ended for Home Assistant; here it ends when the reply has played.
        event(EspVoiceEvent.runEnd)
        XCTAssertEqual(voice.state, .replying)
        speaker.finishPlay()
        XCTAssertEqual(voice.state, .idle)
        XCTAssertEqual(link.said.last, .announceFinished(success: true))
        XCTAssertEqual(link.audio.count, 4, "nothing was sent after the sentence ended")
        await eventually("the page is told it is over") { self.pageSaid(#""state":"idle""#) }
        XCTAssertEqual(microphone.starts, 1)
        XCTAssertEqual(microphone.stops, 1)
    }

    func testARunWithNothingToSayEndsWithTheRun() {
        let voice = connected()
        voice.talk()
        speaker.finishChime()
        event(EspVoiceEvent.runStart)
        event(EspVoiceEvent.sttEnd, ["text": "never mind"])
        event(EspVoiceEvent.runEnd)
        XCTAssertEqual(voice.state, .idle)
        XCTAssertEqual(link.said, [.voiceRequest(start: true, phrase: ""), .voiceRequest(start: false, phrase: "")])
        XCTAssertFalse(microphone.isOpen)
    }

    func testAStreamedReplyStartsBeforeTheRunEnds() {
        let voice = connected()
        voice.talk()
        speaker.finishChime()
        event(EspVoiceEvent.runStart, ["url": "http://ha.example/stream.flac"])
        event(EspVoiceEvent.intentProgress, ["tts_start_streaming": "1"])
        XCTAssertEqual(speaker.log.last, "play http://ha.example/stream.flac")
        // The address at the end is the same reply: not played twice.
        event(EspVoiceEvent.ttsEnd, ["url": "http://ha.example/whole.mp3"])
        XCTAssertEqual(speaker.log.filter { $0.hasPrefix("play") }.count, 1)
        XCTAssertNotEqual(voice.state, .idle)
    }

    func testNoWordsHeardIsSaidOnThePageAndHeldAMoment() async {
        let voice = connected()
        voice.talk()
        speaker.finishChime()
        event(EspVoiceEvent.runStart)
        event(EspVoiceEvent.error, ["code": "stt-no-text-recognized", "message": "No text recognized"])
        XCTAssertEqual(voice.state, .error)
        XCTAssertEqual(speaker.log.last, "chime error")
        XCTAssertFalse(microphone.isOpen)
        await eventually("the page says so") { self.pageSaid("Sorry, I didn’t catch that") }
        speaker.finishChime()
        XCTAssertEqual(voice.state, .idle)
        // Idle straight away would wipe the words before anybody read them.
        try? await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertFalse(pageSaid(#""state":"idle""#))
        passed.insert(VoicePolicy.errorHoldMs)
        await eventually("then idle") { self.pageSaid(#""state":"idle""#) }
    }

    func testASecondTapIsNeverMind() async {
        let voice = connected()
        voice.talk()
        speaker.finishChime()
        event(EspVoiceEvent.runStart)
        await speak([1], into: voice)
        voice.talk()
        XCTAssertEqual(voice.state, .idle)
        XCTAssertFalse(microphone.isOpen)
        XCTAssertEqual(link.said.last, .voiceRequest(start: false, phrase: ""))
        // What Home Assistant still says of the run that was given up changes nothing.
        event(EspVoiceEvent.ttsEnd, ["url": "http://ha.example/late.mp3"])
        XCTAssertFalse(speaker.log.contains { $0.hasPrefix("play") })
        // During a reply, the tap stops the reply.
        voice.talk()
        speaker.finishChime()
        event(EspVoiceEvent.runStart)
        event(EspVoiceEvent.ttsStart, ["text": "A long answer"])
        event(EspVoiceEvent.ttsEnd, ["url": "http://ha.example/long.mp3"])
        voice.talk()
        XCTAssertEqual(speaker.log.last, "stop")
        XCTAssertEqual(link.said.last, .announceFinished(success: false))
        XCTAssertEqual(voice.state, .idle)
    }

    func testAFollowUpQuestionListensAgainWithoutTheSound() {
        let voice = connected()
        voice.talk()
        speaker.finishChime()
        event(EspVoiceEvent.runStart)
        event(EspVoiceEvent.intentEnd, ["continue_conversation": "1"])
        event(EspVoiceEvent.ttsStart, ["text": "Which lamp?"])
        event(EspVoiceEvent.ttsEnd, ["url": "http://ha.example/q.mp3"])
        event(EspVoiceEvent.runEnd)
        speaker.finishPlay()
        XCTAssertEqual(voice.state, .listening)
        XCTAssertTrue(microphone.isOpen, "at once: no second \"go ahead\"")
        XCTAssertEqual(speaker.log.filter { $0 == "chime wake" }.count, 1)
        XCTAssertEqual(Array(link.said.suffix(2)),
                       [.announceFinished(success: true), .voiceRequest(start: true, phrase: "")])
        XCTAssertEqual(woke, 1)
    }

    func testTheMicrophoneNeverStaysOpenPastItsLimit() async {
        let voice = connected()
        voice.talk()
        speaker.finishChime()
        XCTAssertTrue(microphone.isOpen)
        // Home Assistant never starts the run, or never hears the sentence end.
        passed.insert(VoicePolicy.listenLimitMs)
        await eventually("the run is given up") { voice.state == .idle }
        XCTAssertFalse(microphone.isOpen)
        XCTAssertEqual(link.said.last, .voiceRequest(start: false, phrase: ""))
    }

    func testAudioKeptBeforeTheRunStartsIsBounded() async {
        let voice = connected()
        voice.talk()
        speaker.finishChime()
        for i in 0..<(VoicePolicy.maxBuffered + 20) { voice.heard(chunk(UInt8(i % 250))) }
        event(EspVoiceEvent.runStart)
        XCTAssertEqual(link.audio.count, VoicePolicy.maxBuffered)
        XCTAssertEqual(link.audio.first, chunk(20), "the oldest went first")
    }

    func testWithoutTheMicrophonePermissionItAsksAndSaysSo() {
        permitted = false
        let voice = connected()
        voice.talk()
        XCTAssertEqual(asked, 1)
        XCTAssertEqual(voice.hint, .noMicrophone)
        XCTAssertTrue(link.sent.isEmpty)
        XCTAssertEqual(voice.report?.error, "no microphone permission")
        // Allowed when asked: the run starts.
        allowsWhenAsked = true
        voice.talk()
        XCTAssertEqual(link.said, [.voiceRequest(start: true, phrase: "")])
    }

    func testAMicrophoneThatWillNotOpenEndsTheRunAsAnError() async {
        microphone.opens = false
        let voice = connected()
        voice.talk()
        speaker.finishChime()
        XCTAssertEqual(voice.state, .error)
        XCTAssertEqual(speaker.log.last, "chime error")
        await eventually("the page says why") { self.pageSaid("The microphone is not available") }
        speaker.finishChime()
        XCTAssertEqual(voice.state, .idle)
        XCTAssertEqual(link.said.last, .voiceRequest(start: false, phrase: ""))
    }

    // MARK: the switches (#267)

    func testMuteMicrophoneIsKeptSaidBackAndKeepsTheMicrophoneClosed() async {
        let defaults = scratchDefaults()
        let voice = connected(defaults: defaults)
        XCTAssertFalse(voice.micMuted)
        // Muted from Home Assistant during a run: the run is given up, the microphone closes.
        voice.talk()
        speaker.finishChime()
        XCTAssertTrue(microphone.isOpen)
        link.sent = []
        link.onMessage(.switchCommand(key: 1, state: true))
        XCTAssertTrue(voice.micMuted)
        XCTAssertEqual(voice.state, .idle)
        XCTAssertFalse(microphone.isOpen)
        XCTAssertEqual(link.said, [.voiceRequest(start: false, phrase: ""), .switchState(key: 1, state: true)])
        XCTAssertEqual(voice.report?.muted, true)
        // A tap says why and asks Home Assistant for nothing.
        link.sent = []
        voice.talk()
        XCTAssertEqual(voice.hint, .muted)
        XCTAssertTrue(link.sent.isEmpty)
        XCTAssertFalse(microphone.isOpen)
        // An announcement still plays, but its question opens no microphone.
        link.onMessage(.announceRequest(media: "http://ha.example/a.mp3", text: "", preannounce: "",
                                        startConversation: true))
        speaker.finishPlay()
        XCTAssertEqual(voice.state, .idle)
        XCTAssertFalse(microphone.isOpen)
        XCTAssertFalse(link.said.contains(.voiceRequest(start: true, phrase: "")))
        // Kept on the device: the next start, and Home Assistant's next look, say it is on.
        voice.shutdown()
        link.sent = []
        let again = connected(defaults: defaults)
        XCTAssertTrue(again.micMuted)
        link.onMessage(.subscribeStates)
        XCTAssertEqual(link.said, [.switchState(key: 1, state: true), .switchState(key: 2, state: true)])
        // Unmuted: a tap starts a run again.
        link.onMessage(.switchCommand(key: 1, state: false))
        again.talk()
        XCTAssertEqual(link.said.last, .voiceRequest(start: true, phrase: ""))
    }

    func testAMutedMicrophoneDoesNotListenForTheFollowUpQuestion() {
        let voice = connected()
        voice.talk()
        speaker.finishChime()
        event(EspVoiceEvent.runStart)
        event(EspVoiceEvent.intentEnd, ["continue_conversation": "1"])
        event(EspVoiceEvent.ttsStart, ["text": "Which lamp?"])
        event(EspVoiceEvent.ttsEnd, ["url": "http://ha.example/q.mp3"])
        // Muted while the question plays: the reply goes on, nothing listens after it.
        voice.setSwitch(.muteMicrophone, true)
        XCTAssertEqual(voice.state, .replying)
        event(EspVoiceEvent.runEnd)
        link.sent = []
        speaker.finishPlay()
        XCTAssertEqual(voice.state, .idle)
        XCTAssertFalse(microphone.isOpen)
        XCTAssertEqual(link.said, [.announceFinished(success: true)])
    }

    func testWithoutTheWakeSoundARunListensAtOnce() {
        let voice = connected()
        link.onMessage(.switchCommand(key: 2, state: false))
        XCTAssertFalse(voice.wakeSound)
        XCTAssertEqual(link.said, [.switchState(key: 2, state: false)])
        voice.talk()
        XCTAssertFalse(speaker.log.contains("chime wake"))
        XCTAssertTrue(microphone.isOpen)
        XCTAssertEqual(voice.state, .listening)
        // A switch this app does not have is passed over.
        link.onMessage(.switchCommand(key: 9, state: true))
        XCTAssertFalse(voice.micMuted)
    }

    func testACallOrAnAlarmHasTheSound() {
        let voice = connected()
        blocked = true
        voice.talk()
        XCTAssertEqual(voice.hint, .busy)
        XCTAssertTrue(link.sent.isEmpty)
        // An announcement cannot play either, and Home Assistant is told.
        link.onMessage(.announceRequest(media: "http://ha.example/a.mp3", text: "", preannounce: "",
                                        startConversation: false))
        XCTAssertEqual(link.said, [.announceFinished(success: false)])
        XCTAssertFalse(speaker.log.contains { $0.hasPrefix("play") })
    }

    func testHomeAssistantGoingAwayEndsTheRun() async {
        let voice = connected()
        voice.talk()
        speaker.finishChime()
        event(EspVoiceEvent.runStart)
        await speak([1], into: voice)
        let sent = link.sent.count
        link.onClient(false)
        XCTAssertEqual(voice.state, .idle)
        XCTAssertFalse(voice.connected)
        XCTAssertFalse(microphone.isOpen)
        XCTAssertEqual(link.sent.count, sent, "nothing is said to a client that is gone")
        voice.talk()
        XCTAssertEqual(voice.hint, .notConnected)
    }

    // MARK: announcements and timers

    func testAnAnnouncementPlaysItsChimeThenItsWords() {
        let voice = connected()
        link.onMessage(.announceRequest(media: "http://ha.example/dinner.mp3", text: "Dinner is ready",
                                        preannounce: "http://ha.example/chime.mp3", startConversation: false))
        XCTAssertEqual(voice.state, .replying)
        XCTAssertEqual(speaker.log.last, "play http://ha.example/chime.mp3 http://ha.example/dinner.mp3")
        XCTAssertFalse(microphone.isOpen)
        speaker.finishPlay()
        XCTAssertEqual(voice.state, .idle)
        XCTAssertEqual(link.said, [.announceFinished(success: true)])
    }

    func testAnAnnouncementThatAsksListensForTheAnswer() {
        let voice = connected()
        link.onMessage(.announceRequest(media: "http://ha.example/ask.mp3", text: "Lock the door?",
                                        preannounce: "", startConversation: true))
        speaker.finishPlay()
        XCTAssertEqual(voice.state, .listening)
        XCTAssertTrue(microphone.isOpen)
        XCTAssertEqual(link.said, [.announceFinished(success: true), .voiceRequest(start: true, phrase: "")])
    }

    func testTimersReachThePageAndAFinishedOneRingsUntilTheTap() async {
        let voice = connected()
        link.onMessage(.timerEvent(type: EspTimerEvent.started, id: "t1", name: "eggs", total: 600, left: 600,
                                   active: true))
        await eventually("the page has the timer") {
            self.pageSaid("homeframe-voice-timers") && self.pageSaid(#""name":"eggs""#)
        }
        XCTAssertEqual(voice.timers.map(\.state), ["running"])
        link.onMessage(.timerEvent(type: EspTimerEvent.finished, id: "t1", name: "eggs", total: 600, left: 0,
                                   active: true))
        XCTAssertTrue(voice.ringing)
        XCTAssertEqual(speaker.log.last, "ring")
        XCTAssertEqual(woke, 1)
        XCTAssertEqual(voice.timers.map(\.state), ["ringing"])
        // The button stops the ringing; it does not start a run.
        voice.talk()
        XCTAssertFalse(voice.ringing)
        XCTAssertEqual(speaker.log.last, "ring off")
        XCTAssertTrue(link.sent.isEmpty)
        XCTAssertTrue(voice.timers.isEmpty)
        // One nobody stops gives up after the Voice PE's fifteen minutes.
        link.onMessage(.timerEvent(type: EspTimerEvent.finished, id: "t2", name: "", total: 60, left: 0,
                                   active: true))
        passed.insert(VoicePolicy.maxRingMs)
        await eventually("it stops by itself") { !voice.ringing }
        // A cancelled one is gone.
        link.onMessage(.timerEvent(type: EspTimerEvent.started, id: "t3", name: "", total: 60, left: 60, active: true))
        link.onMessage(.timerEvent(type: EspTimerEvent.cancelled, id: "t3", name: "", total: 60, left: 0, active: false))
        XCTAssertTrue(voice.timers.isEmpty)
    }

    // MARK: the page and the report

    func testAPageThatLoadsMidRunIsToldWhereItStands() async {
        let voice = connected()
        voice.tellPageAgain()
        try? await Task.sleep(nanoseconds: 20_000_000)
        XCTAssertTrue(page.scripts.isEmpty, "nothing to say at rest")
        voice.talk()
        await eventually("listening") { self.pageSaid(#""state":"listening""#) }
        page.scripts = []
        voice.tellPageAgain()
        await eventually("said again") { self.pageSaid(#""state":"listening""#) }
    }

    func testALimitedVoiceWearsItsTagOnThePage() async {
        let voice = satellite()
        voice.follow(VoiceConfig(enabled: true, deviceName: "homeframe-den", scoped: "kid"))
        link.onClient(true)
        link.onMessage(.subscribeVoiceAssistant(subscribe: true))
        voice.talk()
        await eventually("the tag") { self.pageSaid(#""scope":"kid""#) }
    }

    func testTheReportSaysWhatTheAndroidAppsSays() {
        let voice = satellite()
        XCTAssertNil(voice.report)
        voice.follow(on)
        XCTAssertEqual(voice.report, VoiceReport(state: "idle", connected: false))
        link.onFailed("port 6053 is in use")
        XCTAssertEqual(voice.report?.error, "port 6053 is in use")
        let live = connected()
        live.talk()
        XCTAssertEqual(live.report?.connected, true)
    }

    // MARK: the wake-word seam

    func testWithADetectorTheMicrophoneListensAtRestAndAWakeWordStartsARun() async {
        let detector = FakeDetector()
        let voice = connected(detector: detector)
        detector.drain()
        XCTAssertEqual(detector.active, ["okay_nabu"], "the server's words it has a model for")
        XCTAssertTrue(microphone.isOpen, "open at rest, for the wake word")
        link.onMessage(.configurationRequest)
        XCTAssertEqual(link.said.last, .configurationResponse(
            available: detector.words, active: ["okay_nabu"], max: 2))
        // Ordinary sound is nothing; nothing leaves the device.
        microphone.onPcm?(chunk(1))
        try? await Task.sleep(nanoseconds: 30_000_000)
        detector.drain()
        XCTAssertEqual(link.said.count, 1)
        XCTAssertTrue(link.audio.isEmpty)
        // The wake word: a run, with its phrase, exactly as a tap starts one.
        microphone.onPcm?(chunk(0xAA))
        await eventually("the run starts") { voice.state == .listening }
        XCTAssertEqual(link.said.last, .voiceRequest(start: true, phrase: "Okay Nabu"))
        XCTAssertEqual(speaker.log, ["chime wake"])
        // While "go ahead" plays nothing is sent, and the wake word is not heard twice.
        microphone.onPcm?(chunk(0xAA))
        try? await Task.sleep(nanoseconds: 30_000_000)
        XCTAssertTrue(link.audio.isEmpty)
        XCTAssertEqual(link.said.filter { $0 == .voiceRequest(start: true, phrase: "Okay Nabu") }.count, 1)
        speaker.finishChime()
        event(EspVoiceEvent.runStart)
        await speak([5], into: voice)
        XCTAssertEqual(link.audio, [chunk(5)])
        event(EspVoiceEvent.runEnd)
        XCTAssertTrue(microphone.isOpen, "and listening for the wake word again")
        // Behind another app it closes: no microphone for an app nobody sees.
        voice.backgrounded()
        XCTAssertFalse(microphone.isOpen)
    }

    func testTheDetectorHearsTheAdminsSensitivity() {
        let detector = FakeDetector()
        let voice = connected(detector: detector)
        detector.drain()
        XCTAssertNil(detector.sensitivity, "standard: each model's own cutoff")
        // The admin changes it: the next config read applies it at once.
        var served = on
        served.sensitivity = "more"
        voice.follow(served)
        detector.drain()
        XCTAssertEqual(detector.sensitivity, "more")
        // Home Assistant's own choice of word keeps the admin's sensitivity.
        link.onMessage(.setConfiguration(active: ["okay_nabu"]))
        detector.drain()
        XCTAssertEqual(detector.sensitivity, "more")
        served.sensitivity = nil
        voice.follow(served)
        detector.drain()
        XCTAssertNil(detector.sensitivity, "back to standard")
    }

    func testTheDetectorNeverRunsOnTheMainThread() async {
        let detector = FakeDetector()
        let voice = connected(detector: detector)
        for i in 1...20 { microphone.onPcm?(chunk(UInt8(i))) }
        microphone.onPcm?(chunk(0xAA))
        await eventually("the wake word starts a run") { voice.state == .listening }
        detector.drain()
        XCTAssertGreaterThan(detector.calls, 20)
        XCTAssertEqual(detector.onMain, 0, "every listen and every chunk on the wake word's queue")
    }

    func testAWakeWordHeardAfterTheSatelliteWentAwayStartsNothing() async {
        let detector = FakeDetector()
        let voice = connected(detector: detector)
        // The phrase is found on the queue while the app goes behind another one.
        VoiceSatellite.wakeQueue.suspend()
        microphone.onPcm?(chunk(0xAA))
        try? await Task.sleep(nanoseconds: 20_000_000)
        voice.backgrounded()
        VoiceSatellite.wakeQueue.resume()
        detector.drain()
        try? await Task.sleep(nanoseconds: 30_000_000)
        XCTAssertEqual(voice.state, .idle)
        XCTAssertFalse(link.said.contains(.voiceRequest(start: true, phrase: "Okay Nabu")))
    }

    func testTheWakeWordWaitsWhileTheAppPlaysSomethingElse() async {
        let detector = FakeDetector()
        let voice = connected(detector: detector)
        XCTAssertTrue(microphone.isOpen)
        var sounding = true
        voice.othersSounding = { sounding }
        voice.refreshMicrophone()
        XCTAssertFalse(microphone.isOpen, "closed while the music or the sleep sound plays")
        // A tap still starts a run.
        voice.talk()
        XCTAssertEqual(voice.state, .listening)
        speaker.finishChime()
        XCTAssertTrue(microphone.isOpen)
        voice.cancel()
        sounding = false
        voice.refreshMicrophone()
        XCTAssertTrue(microphone.isOpen, "and listening again when it stops")
    }

    func testTheMicrophoneIsAskedForOnceForTheWakeWord() {
        permitted = false
        let detector = FakeDetector()
        _ = connected(detector: detector)
        XCTAssertEqual(asked, 1)
        XCTAssertFalse(microphone.isOpen, "not allowed: nothing listens")
        link.onMessage(.subscribeVoiceAssistant(subscribe: true))
        XCTAssertEqual(asked, 1, "once")
        permitted = false
        allowsWhenAsked = true
        _ = connected()
        XCTAssertEqual(asked, 1, "no detector, no question until a tap")
    }

    func testWithoutADetectorTheMicrophoneIsClosedAtRest() {
        _ = connected()
        XCTAssertEqual(microphone.starts, 0)
    }
}
