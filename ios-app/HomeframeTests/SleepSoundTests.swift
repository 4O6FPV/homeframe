import XCTest
@testable import Homeframe

@MainActor
final class FakeSleepOutput: SleepOutput {
    var log: [String] = []
    var volume: Float = 0
    var plays = true
    var reclaims = 0

    func start(_ file: URL, volume: Float) -> Bool {
        log.append("start \(file.lastPathComponent)")
        self.volume = volume
        return plays
    }
    func setVolume(_ volume: Float) { self.volume = volume }
    func stop() { log.append("stop") }
    func reclaim() { reclaims += 1 }
}

final class FakeSleepFiles: SleepSoundFinding, @unchecked Sendable {
    /// The sounds there is a file for.
    var have: Set<String> = ["rain-light", "fan"]
    var asked: [String] = []
    /// Held answers, for a fetch that is slow.
    var holding = false
    var held: [() -> Void] = []

    func file(_ sound: String, done: @escaping @MainActor (URL?) -> Void) {
        asked.append(sound)
        let url = have.contains(sound) ? URL(fileURLWithPath: "/tmp/sleep-\(sound).m4a") : nil
        let answer = { MainActor.assumeIsolated { done(url) } }
        if holding { held.append(answer) } else { answer() }
    }
}

/// Sleep sounds on a room's screen (Sleep/SleepSound.swift), as the tablet
/// plays them (tv-app/tablet SleepSound.kt, SleepSoundTest.kt).
@MainActor
final class SleepSoundTests: XCTestCase {
    private let t0: Int64 = 1_800_000_000_000
    private var nowMs: Int64 = 0
    private var output: FakeSleepOutput!
    private var files: FakeSleepFiles!

    override func setUp() async throws {
        nowMs = t0
        output = FakeSleepOutput()
        files = FakeSleepFiles()
    }

    private func player() -> SleepPlayer {
        SleepPlayer(output: output, files: files, now: { [unowned self] in self.nowMs })
    }

    private func block(_ json: String) -> SleepSoundConfig {
        SleepSoundConfig.from(Wire.object(json) ?? [:])
    }

    func testTheServedBlockIsReadAndNonsenseIsSilence() {
        let served = block(#"{"playing":true,"sound":"rain-light","url":"/api/alarms/sounds/rain-light/file","volume":35,"until":1800000060000,"fade_seconds":120}"#)
        XCTAssertEqual(served, SleepSoundConfig(playing: true, sound: "rain-light", volume: 35, until: t0 + 60_000, fadeSeconds: 120))
        XCTAssertFalse(block(#"{"playing":true,"sound":"../etc"}"#).playing)
        XCTAssertFalse(block(#"{"playing":1,"sound":"fan"}"#).playing, "1 is not true")
        // All night, the default level and fade; a volume of 1 is a volume.
        XCTAssertEqual(block(#"{"playing":true,"sound":"fan","until":null}"#),
                       SleepSoundConfig(playing: true, sound: "fan", volume: 40, until: nil, fadeSeconds: 8))
        XCTAssertEqual(block(#"{"playing":true,"sound":"fan","volume":1,"fade_seconds":9999}"#).volume, 1)
        XCTAssertEqual(block(#"{"playing":true,"sound":"fan","volume":500,"fade_seconds":9999}"#).fadeSeconds, 600)
        // A speaker plays it instead: nothing here.
        XCTAssertFalse(block(#"{"playing":false,"fade_seconds":8,"speaker":"media_player.bedroom"}"#).playing)
    }

    func testItPlaysAtItsVolumeAndFadesToSilenceAtItsEnd() {
        let config = SleepSoundConfig(playing: true, sound: "fan", volume: 50, until: t0 + 120_000, fadeSeconds: 120)
        var allNight = config
        allNight.until = nil
        XCTAssertEqual(SleepFade.level(allNight, nowMs: t0), 0.5, accuracy: 0.0001)
        XCTAssertEqual(SleepFade.level(config, nowMs: t0), 0.5, accuracy: 0.0001)
        let mid = SleepFade.level(config, nowMs: t0 + 60_000)
        XCTAssertEqual(mid, 0.125, accuracy: 0.0001, "squared: half the fade left is a quarter of the level")
        XCTAssertEqual(SleepFade.level(config, nowMs: t0 + 120_000), 0)
        var off = config
        off.playing = false
        XCTAssertEqual(SleepFade.level(off, nowMs: t0), 0)
    }

    func testTheServersWordStartsItAndATimerEndsIt() {
        let sleep = player()
        sleep.follow(SleepSoundConfig(playing: true, sound: "rain-light", volume: 40, until: t0 + 60_000, fadeSeconds: 10))
        XCTAssertEqual(output.log, ["start sleep-rain-light.m4a"])
        XCTAssertTrue(sleep.playing)
        XCTAssertEqual(output.volume, 0.4, accuracy: 0.001)
        // The same block again (every report's reply) changes nothing.
        sleep.follow(SleepSoundConfig(playing: true, sound: "rain-light", volume: 40, until: t0 + 60_000, fadeSeconds: 10))
        XCTAssertEqual(output.log.count, 1)
        // Into its fade, then over: silent, and let go.
        nowMs = t0 + 55_000
        sleep.step()
        XCTAssertEqual(output.volume, 0.1, accuracy: 0.001)
        nowMs = t0 + 60_000
        sleep.step()
        nowMs += SleepPlayer.fadeOutMs
        sleep.step()
        XCTAssertEqual(output.log.last, "stop")
        XCTAssertFalse(sleep.playing)
    }

    func testAStopFadesOutRatherThanCuts() {
        let sleep = player()
        sleep.follow(SleepSoundConfig(playing: true, sound: "fan", volume: 80))
        sleep.follow(SleepSoundConfig(playing: false))
        XCTAssertTrue(sleep.playing, "still fading")
        XCTAssertEqual(output.volume, 0.8, accuracy: 0.001)
        nowMs += SleepPlayer.fadeOutMs / 2
        sleep.step()
        XCTAssertEqual(output.volume, 0.2, accuracy: 0.001)
        // Asked again while fading: back up, the same sound going on.
        sleep.follow(SleepSoundConfig(playing: true, sound: "fan", volume: 80))
        XCTAssertEqual(output.volume, 0.8, accuracy: 0.001)
        XCTAssertEqual(output.log, ["start sleep-fan.m4a"])
        sleep.follow(SleepSoundConfig(playing: false))
        nowMs += SleepPlayer.fadeOutMs
        sleep.step()
        XCTAssertEqual(output.log, ["start sleep-fan.m4a", "stop"])
    }

    func testAnotherSoundIsANewStartAndAVolumeIsNot() {
        let sleep = player()
        sleep.follow(SleepSoundConfig(playing: true, sound: "fan", volume: 30))
        sleep.follow(SleepSoundConfig(playing: true, sound: "fan", volume: 60))
        XCTAssertEqual(output.log, ["start sleep-fan.m4a"])
        XCTAssertEqual(output.volume, 0.6, accuracy: 0.001)
        sleep.follow(SleepSoundConfig(playing: true, sound: "rain-light", volume: 60))
        XCTAssertEqual(output.log, ["start sleep-fan.m4a", "stop", "start sleep-rain-light.m4a"])
    }

    func testTheVoiceAssistantDucksIt() {
        let sleep = player()
        sleep.follow(SleepSoundConfig(playing: true, sound: "fan", volume: 60))
        sleep.duck(true)
        XCTAssertEqual(output.volume, 0.6 * SleepPlayer.ducked, accuracy: 0.001)
        sleep.duck(false)
        XCTAssertEqual(output.volume, 0.6, accuracy: 0.001)
    }

    func testASoundWithNoPlayableFileIsSilenceNotARetryLoop() {
        let sleep = player()
        sleep.follow(SleepSoundConfig(playing: true, sound: "u-my-ogg", volume: 60))
        XCTAssertEqual(files.asked, ["u-my-ogg"])
        XCTAssertFalse(sleep.playing)
        XCTAssertTrue(output.log.isEmpty)
        // One that would not play is let go too.
        output.plays = false
        sleep.follow(SleepSoundConfig(playing: true, sound: "fan", volume: 60))
        XCTAssertFalse(sleep.playing)
    }

    func testAStopWhileTheFileIsFetchedStartsNothing() {
        files.holding = true
        let sleep = player()
        sleep.follow(SleepSoundConfig(playing: true, sound: "fan", volume: 60))
        sleep.follow(SleepSoundConfig(playing: false))
        files.held.forEach { $0() }
        XCTAssertTrue(output.log.isEmpty)
        XCTAssertFalse(sleep.playing)
    }

    func testTheSessionIsTakenBackOnlyWhenNothingElseHasIt() {
        let sleep = player()
        var others = true
        sleep.othersHaveSound = { others }
        sleep.follow(SleepSoundConfig(playing: true, sound: "fan", volume: 60))
        sleep.step()
        XCTAssertEqual(output.reclaims, 0, "a call has the session")
        others = false
        sleep.step()
        XCTAssertEqual(output.reclaims, 1)
    }

    func testEveryShippedSleepSoundHasItsOwnCopyInTheApp() {
        // The server's eleven (backend alarms/sounds/recorded/sounds.json, kind sleep).
        let shipped = ["rain-light", "rain-heavy", "rain-tent", "rain-tin-roof", "thunderstorm", "ocean-surf",
                       "river", "fan", "air-conditioner", "fireplace", "crickets"]
        let bundle = Bundle(for: SleepPlayer.self)
        for sound in shipped {
            XCTAssertNotNil(SleepSoundFiles.bundled(sound, bundle: bundle), sound)
        }
        XCTAssertNil(SleepSoundFiles.bundled("../alarm-classic", bundle: bundle))
    }

    func testABundledSoundIsFoundWithoutTheServer() async {
        let files = SleepSoundFiles(server: "http://127.0.0.1:9", bundle: Bundle(for: SleepPlayer.self))
        let url: URL? = await withCheckedContinuation { done in files.file("fan") { done.resume(returning: $0) } }
        XCTAssertEqual(url?.lastPathComponent, "sleep-fan.m4a")
    }
}
