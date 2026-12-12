import AVFoundation
import XCTest
@testable import Homeframe

/// The alarm's own sound as its notification's sound (Alarms/AlarmNoticeSound.swift).
final class AlarmNoticeSoundTests: XCTestCase {
    private var folder: URL!
    private let bundle = Bundle(for: AlarmCenter.self)

    override func setUp() {
        folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("notice-sounds-\(UUID().uuidString)", isDirectory: true)
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: folder)
    }

    private func sounds(extra: [String: URL] = [:]) -> AlarmNoticeSounds {
        let bundle = bundle
        return AlarmNoticeSounds(folder: folder) { sound in
            [extra[sound], BundledAlarmSounds.url(sound, bundle: bundle)].compactMap { $0 }
        }
    }

    /// What iOS takes for a notification's sound: linear PCM in a WAV, 30 seconds at most.
    private func check(_ name: String, file: StaticString = #filePath, line: UInt = #line) throws {
        let url = folder.appendingPathComponent(name)
        let data = try Data(contentsOf: url)
        XCTAssertEqual(String(decoding: data.prefix(4), as: UTF8.self), "RIFF", file: file, line: line)
        XCTAssertEqual(String(decoding: data[8..<12], as: UTF8.self), "WAVE", file: file, line: line)
        let audio = try AVAudioFile(forReading: url)
        let format = audio.fileFormat.streamDescription.pointee
        XCTAssertEqual(format.mFormatID, kAudioFormatLinearPCM, file: file, line: line)
        XCTAssertEqual(format.mBitsPerChannel, 16, file: file, line: line)
        let seconds = Double(audio.length) / audio.fileFormat.sampleRate
        XCTAssertLessThanOrEqual(seconds, 30, file: file, line: line)
        XCTAssertEqual(seconds, AlarmNoticeSounds.seconds, accuracy: 0.01, file: file, line: line)
    }

    func testEveryShippedSoundBecomesANotificationSound() throws {
        let sounds = sounds()
        for sound in ["birdsong", "chimes", "sunrise", "marimba", "gentle", "classic", "piano",
                      "dawn-chorus", "forest-dawn", "blackbird", "robin", "stream-birds", "ocean-gulls",
                      "wind-chimes", "singing-bowl", "church-bells", "guitar", "harp", "kalimba", "rooster",
                      "bell-clock", "digital-clock"] {
            let name = try XCTUnwrap(sounds.name(for: sound), sound)
            XCTAssertEqual(name, "hf-alarm-\(sound).wav")
            try check(name)
        }
    }

    func testItIsTheAlarmsSoundAndNotTheTone() throws {
        let name = try XCTUnwrap(sounds().name(for: "piano"))
        let made = try Data(contentsOf: folder.appendingPathComponent(name))
        XCTAssertNotEqual(made.count, AlarmTone.wav(seconds: 29).count)
        // Not silence, and two sounds are two different files.
        let audio = try AVAudioFile(forReading: folder.appendingPathComponent(name))
        let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: audio.processingFormat, frameCapacity: 44_100))
        try audio.read(into: buffer)
        let samples = UnsafeBufferPointer(start: buffer.floatChannelData![0], count: Int(buffer.frameLength))
        XCTAssertGreaterThan(samples.map { abs($0) }.max() ?? 0, 0.01)
        let other = try XCTUnwrap(sounds().name(for: "rooster"))
        XCTAssertNotEqual(made, try Data(contentsOf: folder.appendingPathComponent(other)))
    }

    func testAShortSoundRepeatsAndTheEndFades() throws {
        // One second of tone as the server's file: repeated to 29 seconds.
        let short = folder.appendingPathComponent("upload.wav")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try AlarmTone.wav(seconds: 1).write(to: short)
        let name = try XCTUnwrap(sounds(extra: ["u-1a2b": short]).name(for: "u-1a2b"))
        try check(name)
        let audio = try AVAudioFile(forReading: folder.appendingPathComponent(name))
        // The beep of second 20 is there (the sound came round again).
        audio.framePosition = 20 * 44_100
        let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: audio.processingFormat, frameCapacity: 4_410))
        try audio.read(into: buffer)
        let loud = UnsafeBufferPointer(start: buffer.floatChannelData![0], count: Int(buffer.frameLength))
        XCTAssertGreaterThan(loud.map { abs($0) }.max() ?? 0, 0.5)
        XCTAssertEqual(AlarmNoticeSounds.gain(at: 0, total: 1_000_000, rate: 44_100), 1)
        XCTAssertEqual(AlarmNoticeSounds.gain(at: 1_000_000, total: 1_000_000, rate: 44_100), 0)
        XCTAssertEqual(AlarmNoticeSounds.gain(at: 1_000_000 - 8_820, total: 1_000_000, rate: 44_100), 0.5, accuracy: 0.01)
    }

    func testTheServersFileWinsAndAnUnreadableOneFallsBack() throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        // The server's copy of a shipped sound is Ogg, which iOS does not read: the app's copy is used.
        let ogg = folder.appendingPathComponent("piano")
        try Data("OggS not really".utf8).write(to: ogg)
        let name = try XCTUnwrap(sounds(extra: ["piano": ogg]).name(for: "piano"))
        try check(name)
        // An upload nothing can read, and a name that is no sound's: no file, so the tone.
        XCTAssertNil(sounds(extra: ["u-9": ogg]).name(for: "u-9"))
        XCTAssertNil(sounds().name(for: "../Info"))
        XCTAssertNil(AlarmNoticeSounds.fileName("Alarm Sound"))
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.appendingPathComponent("making-hf-alarm-u-9.wav").path))
    }

    func testFilesNoRingUsesAreDropped() throws {
        let sounds = sounds()
        _ = sounds.name(for: "gentle")
        _ = sounds.name(for: "classic")
        try Data("x".utf8).write(to: folder.appendingPathComponent("homeframe-alarm.wav"))
        sounds.prune(keeping: ["classic"])
        let left = try FileManager.default.contentsOfDirectory(atPath: folder.path).sorted()
        XCTAssertEqual(left, ["hf-alarm-classic.wav", "homeframe-alarm.wav"])
    }

    func testARingIsSetAgainWhenItsSoundFileArrives() {
        let ring = AlarmRing(id: "a", at: 1_000, label: "Up", sound: "u-1a2b")
        // Set with the tone (no file of its own yet).
        let pending = [AlarmNotice.identifier(ring): AlarmNotice.mark(ring)]
        XCTAssertTrue(AlarmNotice.diff(pending: pending, wanted: [ring]).add.isEmpty)
        // The upload was fetched since: set again, with its own sound.
        let arrived = AlarmNotice.diff(pending: pending, wanted: [ring]) { _ in "hf-alarm-u-1a2b.wav" }
        XCTAssertEqual(arrived.add, [ring])
        let now = [AlarmNotice.identifier(ring): AlarmNotice.mark(
            userInfo: ["ring": Wire.text(ring.json), "sound_file": "hf-alarm-u-1a2b.wav"])]
        XCTAssertTrue(AlarmNotice.diff(pending: now, wanted: [ring]) { _ in "hf-alarm-u-1a2b.wav" }.add.isEmpty)
    }
}
