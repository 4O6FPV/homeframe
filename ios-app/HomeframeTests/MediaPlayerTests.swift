import XCTest
@testable import Homeframe

@MainActor
final class FakeMediaSpeaker: MediaSpeaker {
    var log: [String] = []
    var gain: Float = 1
    private var done: (@MainActor (Bool) -> Void)?

    func play(_ url: String, done: @escaping @MainActor (Bool) -> Void) {
        log.append("play \(url)")
        self.done = done
    }
    func pause(_ on: Bool) { log.append(on ? "pause" : "resume") }
    func stop() {
        log.append("stop")
        done = nil
    }

    func finish(_ played: Bool = true) {
        let done = self.done
        self.done = nil
        done?(played)
    }
}

/// The media player's messages on the wire (Voice/EspWire.swift), as Home
/// Assistant's ESPHome client writes and reads them.
final class EspMediaWireTests: XCTestCase {
    func testTheMediaPlayersMessagesSurviveTheWire() throws {
        let messages: [EspMessage] = [
            .listEntitiesMediaPlayer(key: 0, objectId: "media_player", name: "Media Player", supportsPause: true),
            .listEntitiesMediaPlayer(key: 7, objectId: "other", name: "Other", supportsPause: false),
            .mediaPlayerState(key: 0, state: EspMediaState.playing, volume: 0.35, muted: true),
            .mediaPlayerState(key: 3, state: EspMediaState.idle, volume: 1, muted: false),
            .mediaPlayerCommand(EspMediaCommandRequest(key: 0, command: EspMediaCommand.play)),
            .mediaPlayerCommand(EspMediaCommandRequest(key: 0, volume: 0)),
            .mediaPlayerCommand(EspMediaCommandRequest(key: 0, url: "http://ha.example/a.mp3", announcement: true)),
        ]
        var stream = Data()
        messages.forEach { stream.append($0.frame) }
        var framer = EspFramer()
        XCTAssertEqual(try framer.push(stream), messages)
    }

    func testTheKeyIsAFixed32AndACommandSaysWhatItHas() {
        // ListEntitiesMediaPlayerResponse with key 7: field 2 as four bytes, little end first.
        let entity = [UInt8](EspMessage.listEntitiesMediaPlayer(key: 7, objectId: "", name: "", supportsPause: false).payload)
        XCTAssertEqual(entity, [0x15, 7, 0, 0, 0])
        // PLAY is command 0: `has_command` says it is there all the same.
        let play = [UInt8](EspMessage.mediaPlayerCommand(EspMediaCommandRequest(key: 0, command: 0)).payload)
        XCTAssertEqual(play, [0x10, 0x01])
        // Home Assistant's own bytes for "volume 0.5" on key 0 (has_volume, volume).
        let fromHA = Data([0x20, 0x01, 0x2D, 0x00, 0x00, 0x00, 0x3F])
        XCTAssertEqual(EspMessage.decode(type: 65, payload: fromHA),
                       .mediaPlayerCommand(EspMediaCommandRequest(key: 0, volume: 0.5)))
    }
}

/// The screen as Home Assistant's media player (Voice/MediaPlayer.swift).
@MainActor
final class VoiceMediaPlayerTests: XCTestCase {
    private var speaker: FakeMediaSpeaker!
    private var sent: [EspMessage] = []
    private var blocked = false

    override func setUp() async throws {
        speaker = FakeMediaSpeaker()
        sent = []
        blocked = false
    }

    private func player(_ defaults: UserDefaults? = nil) -> VoiceMediaPlayer {
        let media = VoiceMediaPlayer(speaker: speaker, defaults: defaults ?? scratchDefaults())
        media.send = { [unowned self] in self.sent.append($0) }
        media.blocked = { [unowned self] in self.blocked }
        return media
    }

    private func command(_ media: VoiceMediaPlayer, _ command: UInt32) {
        media.handle(EspMediaCommandRequest(key: 0, command: command))
    }

    private var lastState: (state: UInt32, volume: Float, muted: Bool)? {
        for message in sent.reversed() {
            if case .mediaPlayerState(_, let state, let volume, let muted) = message { return (state, volume, muted) }
        }
        return nil
    }

    func testItIsTheTabletsEntity() {
        let media = player()
        XCTAssertEqual(media.entity, .listEntitiesMediaPlayer(
            key: 0, objectId: "media_player", name: "Media Player", supportsPause: true))
        // Nothing is said before Home Assistant subscribes; then the state at once.
        command(media, EspMediaCommand.volumeDown)
        XCTAssertTrue(sent.isEmpty)
        media.subscribe(true)
        XCTAssertEqual(sent, [.mediaPlayerState(key: 0, state: EspMediaState.idle, volume: 0.9, muted: false)])
    }

    func testAnAddressPlaysPausesResumesAndEnds() throws {
        let media = player()
        media.subscribe(true)
        media.handle(EspMediaCommandRequest(key: 0, url: "http://ha.example/song.mp3"))
        XCTAssertEqual(speaker.log, ["stop", "play http://ha.example/song.mp3"])
        XCTAssertEqual(lastState?.state, EspMediaState.playing)
        XCTAssertTrue(media.sounding)
        command(media, EspMediaCommand.pause)
        XCTAssertEqual(lastState?.state, EspMediaState.paused)
        command(media, EspMediaCommand.toggle)
        XCTAssertEqual(lastState?.state, EspMediaState.playing)
        XCTAssertEqual(Array(speaker.log.suffix(2)), ["pause", "resume"])
        speaker.finish()
        XCTAssertEqual(lastState?.state, EspMediaState.idle)
        // Play with nothing paused does nothing; a command for another key is not ours.
        command(media, EspMediaCommand.play)
        media.handle(EspMediaCommandRequest(key: 9, url: "http://ha.example/x.mp3"))
        XCTAssertEqual(lastState?.state, EspMediaState.idle)
    }

    func testAnAnnouncementSaysSoAndStopStops() {
        let media = player()
        media.subscribe(true)
        media.handle(EspMediaCommandRequest(key: 0, url: "http://ha.example/tts.mp3", announcement: true))
        XCTAssertEqual(lastState?.state, EspMediaState.announcing)
        command(media, EspMediaCommand.stop)
        XCTAssertEqual(lastState?.state, EspMediaState.idle)
        XCTAssertEqual(speaker.log.last, "stop")
        // A stopped one finishing late changes nothing.
        speaker.finish()
        XCTAssertEqual(lastState?.state, EspMediaState.idle)
    }

    func testVolumeAndMuteAreTheAppsOwnAndKept() {
        let defaults = scratchDefaults()
        let media = player(defaults)
        var gains: [Float] = []
        media.onGain = { gains.append($0) }
        media.subscribe(true)
        XCTAssertEqual(media.volume, 1, "a fresh install is at full, under the device's volume")
        media.handle(EspMediaCommandRequest(key: 0, volume: 0.42))
        XCTAssertEqual(speaker.gain, 0.42, accuracy: 0.001)
        XCTAssertEqual(lastState?.volume ?? 0, 0.42, accuracy: 0.001)
        command(media, EspMediaCommand.volumeUp)
        XCTAssertEqual(media.volume, 0.52, accuracy: 0.001)
        command(media, EspMediaCommand.mute)
        XCTAssertEqual(speaker.gain, 0)
        XCTAssertEqual(lastState?.muted, true)
        XCTAssertEqual(gains.last, 0, "the replies are muted too")
        // Kept across a restart.
        let again = player(defaults)
        XCTAssertTrue(again.muted)
        XCTAssertEqual(again.volume, 0.52, accuracy: 0.001)
        command(media, EspMediaCommand.unmute)
        XCTAssertEqual(speaker.gain, 0.52, accuracy: 0.001)
        // Never past either end.
        media.handle(EspMediaCommandRequest(key: 0, volume: 3))
        XCTAssertEqual(media.volume, 1)
        for _ in 0..<15 { command(media, EspMediaCommand.volumeDown) }
        XCTAssertEqual(media.volume, 0)
    }

    func testAVoiceRunDucksItAndACallOrAnAlarmWins() {
        let media = player()
        media.handle(EspMediaCommandRequest(key: 0, volume: 0.5))
        media.handle(EspMediaCommandRequest(key: 0, url: "http://ha.example/radio"))
        media.duck(true)
        XCTAssertEqual(speaker.gain, 0.1, accuracy: 0.001)
        media.duck(false)
        XCTAssertEqual(speaker.gain, 0.5, accuracy: 0.001)
        // A call or an alarm has the sound: nothing new starts, and it is told.
        media.stop()
        blocked = true
        media.subscribe(true)
        speaker.log = []
        media.handle(EspMediaCommandRequest(key: 0, url: "http://ha.example/later.mp3"))
        XCTAssertFalse(speaker.log.contains { $0.hasPrefix("play") })
        XCTAssertEqual(lastState?.state, EspMediaState.idle)
    }
}

/// The satellite offers the media player to Home Assistant (Voice/VoiceSatellite.swift).
@MainActor
final class SatelliteMediaTests: XCTestCase {
    func testTheSatelliteListsAndRoutesTheMediaPlayer() throws {
        let link = FakeEspLink()
        let speaker = FakeMediaSpeaker()
        let media = VoiceMediaPlayer(speaker: speaker, defaults: scratchDefaults())
        let voice = VoiceSatellite(
            link: link, microphone: FakeMicrophone(), speaker: FakeSpeaker(), media: media, page: FakePage(),
            defaults: scratchDefaults(),
            device: VoiceSatellite.Device(panelId: "den", appVersion: "0.3.0", model: "Apple iPad"),
            permitted: { true })
        defer { voice.shutdown() }
        voice.follow(VoiceConfig(enabled: true, deviceName: "homeframe-den"))
        link.onClient(true)
        link.onMessage(.listEntitiesRequest)
        // The media player first, then the tablet's two switches (#267).
        XCTAssertEqual(link.sent, [media.entity] + VoiceSwitch.allCases.map(\.entity) + [.listEntitiesDone])
        link.sent = []
        link.onMessage(.subscribeStates)
        XCTAssertEqual(link.sent.first, .mediaPlayerState(key: 0, state: EspMediaState.idle, volume: 1, muted: false))
        link.onMessage(.mediaPlayerCommand(EspMediaCommandRequest(key: 0, url: "http://ha.example/a.mp3")))
        XCTAssertEqual(speaker.log.last, "play http://ha.example/a.mp3")
        XCTAssertEqual(link.sent.last, .mediaPlayerState(key: 0, state: EspMediaState.playing, volume: 1, muted: false))
        // Home Assistant gone: it plays on, and says nothing until asked again.
        link.onClient(false)
        let count = link.sent.count
        speaker.finish()
        XCTAssertEqual(link.sent.count, count)
        // The satellite put aside (the app left the front): what plays stops.
        link.onClient(true)
        link.onMessage(.mediaPlayerCommand(EspMediaCommandRequest(key: 0, url: "http://ha.example/b.mp3")))
        voice.backgrounded()
        XCTAssertEqual(speaker.log.last, "stop")
        XCTAssertEqual(media.state, EspMediaState.idle)
    }
}
