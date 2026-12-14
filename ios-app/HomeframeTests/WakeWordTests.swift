import XCTest
@testable import Homeframe

/// The wake word detector on recorded sound (Fixtures/wake-*.wav: speech
/// made with Piper's public-domain LJ Speech voice, 16 kHz mono), and the
/// model runner against TensorFlow Lite's own numbers (Fixtures/wake-gold-*.json:
/// TensorFlow Lite's reference kernels on the same inputs, and the
/// microfrontend's features of wake-okay-nabu.wav). Nothing is played.
final class WakeWordTests: XCTestCase {
    private func fixture(_ name: String, _ ext: String) throws -> Data {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: name, withExtension: ext), name)
        return try Data(contentsOf: url)
    }

    /// The PCM16 after a plain 44-byte WAV header.
    private func clip(_ name: String) throws -> Data {
        let wav = try fixture(name, "wav")
        XCTAssertEqual(String(decoding: wav[8..<12], as: UTF8.self), "WAVE")
        return wav.subdata(in: 44..<wav.count)
    }

    private func gold(_ name: String) throws -> [String: Any] {
        try XCTUnwrap(try JSONSerialization.jsonObject(with: fixture(name, "json")) as? [String: Any])
    }

    private func detector(_ ids: [String], sensitivity: String? = nil) throws -> MicroWakeWordDetector {
        let detector = try XCTUnwrap(MicroWakeWordDetector.bundled(), "the models are in the app")
        detector.listen(for: ids, sensitivity: sensitivity)
        XCTAssertEqual(detector.active, ids)
        return detector
    }

    /// The sound in 20 ms chunks, as the microphone hands it over; every phrase heard.
    private func feed(_ pcm: Data, to detector: WakeWordDetecting) -> [String] {
        var heard: [String] = []
        var at = 0
        while at < pcm.count {
            let end = min(at + 640, pcm.count)
            if let phrase = detector.heard(in: pcm.subdata(in: at..<end)) { heard.append(phrase) }
            at = end
        }
        return heard
    }

    // MARK: on recorded sound

    func testTheWakeWordWakesIt() throws {
        let both = try detector(["okay_nabu", "hey_jarvis"])
        XCTAssertEqual(feed(try clip("wake-okay-nabu"), to: both), ["Okay Nabu"], "once, not twice")
        XCTAssertEqual(feed(try clip("wake-hey-jarvis"), to: both), ["Hey Jarvis"])
        // Only the words it listens for.
        let other = try detector(["hey_mycroft", "alexa"])
        XCTAssertEqual(feed(try clip("wake-okay-nabu"), to: other), [])
    }

    func testSpeechWithoutItAndSilenceDoNotWakeIt() throws {
        for words in [["okay_nabu", "hey_jarvis"], ["hey_mycroft", "alexa"]] {
            // Even at the most sensitive.
            let detector = try detector(words, sensitivity: "most")
            XCTAssertEqual(feed(try clip("wake-speech"), to: detector), [], "\(words)")
            XCTAssertEqual(feed(Data(count: 16_000 * 2 * 3), to: detector), [], "\(words)")
        }
    }

    func testTheAdminsSensitivityDecides() throws {
        // A slow "ok, nabu": the model is 0.87 sure at best (its cutoff 0.85).
        let pcm = try clip("wake-ok-nabu-slow")
        XCTAssertEqual(feed(pcm, to: try detector(["okay_nabu"])), ["Okay Nabu"])
        XCTAssertEqual(feed(pcm, to: try detector(["okay_nabu"], sensitivity: "more")), ["Okay Nabu"])
        XCTAssertEqual(feed(pcm, to: try detector(["okay_nabu"], sensitivity: "less")), [], "less wakes only above 0.925")
    }

    func testListeningAgainKeepsAWordsStateAndTakesANewSensitivity() throws {
        let detector = try detector(["okay_nabu"], sensitivity: "less")
        let pcm = try clip("wake-ok-nabu-slow")
        // Half the clip, then the admin changes the sensitivity; the word is not started again.
        let half = (pcm.count / 4) * 2
        XCTAssertEqual(feed(pcm.subdata(in: 0..<half), to: detector), [])
        detector.listen(for: ["okay_nabu", "okay_nabu", "nope"], sensitivity: "more")
        XCTAssertEqual(detector.active, ["okay_nabu"], "no repeats, nothing without a model")
        XCTAssertEqual(feed(pcm.subdata(in: half..<pcm.count), to: detector), ["Okay Nabu"])
    }

    // MARK: the same numbers as TensorFlow Lite

    func testTheFrontEndGivesTheReferenceFeatures() throws {
        let expected = try XCTUnwrap(try gold("wake-gold-okay-nabu")["features"] as? [[Int]])
        let pcm = try clip("wake-okay-nabu")
        let samples: [Int16] = pcm.withUnsafeBytes { Array($0.bindMemory(to: Int16.self)) }
        let features = MicroFeatures()
        var frames: [[Int]] = []
        var at = 0
        while at < samples.count {
            let end = min(at + 320, samples.count)
            frames += features.frames(Array(samples[at..<end])).map { $0.map(Int.init) }
            at = end
        }
        XCTAssertEqual(frames.count, expected.count)
        XCTAssertEqual(frames, expected)
    }

    func testTheModelRunnerMatchesTensorFlowLite() throws {
        for (id, file) in [("okay_nabu", "wake-gold-okay-nabu"), ("hey_jarvis", "wake-gold-hey-jarvis")] {
            let gold = try gold(file)
            let inputs = try XCTUnwrap(gold["inputs"] as? [[Int]])
            let logits = try XCTUnwrap(gold["logits"] as? [Int])
            let outputs = try XCTUnwrap(gold["outputs"] as? [Int])
            let url = try XCTUnwrap(Bundle(for: MicroWakeWordDetector.self).url(forResource: id, withExtension: "tflite"))
            let model = try LiteModel(Data(contentsOf: url))
            XCTAssertEqual(model.inputCount, 120)
            var gotLogits: [Int] = []
            var gotOutputs: [Int] = []
            for input in inputs {
                gotOutputs.append(try model.invoke(input.map { Int8($0) }))
                gotLogits.append(Int(model.logit))
            }
            XCTAssertEqual(gotLogits, logits, "\(id): every step, streaming state included, to the bit")
            XCTAssertEqual(gotOutputs, outputs, id)
            XCTAssertGreaterThan(outputs.max() ?? 0, 240, "\(id): the clip is its wake word")
            // From the start again: the same numbers again.
            model.reset()
            XCTAssertEqual(try model.invoke(inputs[0].map { Int8($0) }), outputs[0])
        }
    }

    func testABrokenModelIsRefusedNotRun() {
        XCTAssertThrowsError(try LiteModel(Data([1, 2, 3])))
        XCTAssertThrowsError(try LiteModel(Data(count: 64)))
    }

    // MARK: models and settings

    func testTheAppHasTheTabletsFourWakeWords() throws {
        let detector = try XCTUnwrap(MicroWakeWordDetector.bundled())
        XCTAssertEqual(detector.words.map(\.id), ["alexa", "hey_jarvis", "hey_mycroft", "okay_nabu"])
        XCTAssertEqual(detector.words.first { $0.id == "okay_nabu" }?.phrase, "Okay Nabu")
        XCTAssertTrue(detector.words.first { $0.id == "okay_nabu" }?.languages.contains("de") == true)
        // Their notices travel with them.
        let app = Bundle(for: MicroWakeWordDetector.self)
        XCTAssertNotNil(app.url(forResource: "WAKE-WORD-NOTICE", withExtension: "md"))
        XCTAssertNotNil(app.url(forResource: "WAKE-WORD-APACHE-2.0", withExtension: "txt"))
    }

    func testAManifestIsReadAsTheTabletReadsIt() {
        let json = #"{"type":"micro","wake_word":"Okay Nabu","model":"okay_nabu.tflite","trained_languages":["en"],"micro":{"probability_cutoff":0.85,"sliding_window_size":5}}"#
        XCTAssertEqual(WakeWordManifest.parse(id: "okay_nabu", Data(json.utf8)),
                       WakeWordManifest(id: "okay_nabu", phrase: "Okay Nabu", model: "okay_nabu.tflite",
                                        cutoff: 0.85, window: 5, languages: ["en"]))
        let other = #"{"type":"openwakeword","wake_word":"x","model":"x","micro":{"probability_cutoff":1,"sliding_window_size":1}}"#
        XCTAssertNil(WakeWordManifest.parse(id: "x", Data(other.utf8)))
    }

    func testSensitivityIsThePiAgentsMath() {
        XCTAssertEqual(WakeSensitivity.threshold(cutoff: 0.85, level: nil), 0.85)
        XCTAssertEqual(WakeSensitivity.threshold(cutoff: 0.85, level: "less"), 0.925, accuracy: 1e-6)
        XCTAssertEqual(WakeSensitivity.threshold(cutoff: 0.85, level: "more"), 0.70, accuracy: 1e-6)
        XCTAssertEqual(WakeSensitivity.threshold(cutoff: 0.85, level: "most"), 0.40, accuracy: 1e-6)
        XCTAssertEqual(WakeSensitivity.threshold(cutoff: 0.97, level: "more"), 0.94, accuracy: 1e-6)
        // Kept between 0.05 and 0.995, as the agent keeps it.
        XCTAssertEqual(WakeSensitivity.threshold(cutoff: 0.5, level: "most"), 0.05, accuracy: 1e-6)
        XCTAssertEqual(WakeSensitivity.threshold(cutoff: 0.999, level: "less"), 0.995, accuracy: 1e-6)
        XCTAssertEqual(WakeSensitivity.threshold(cutoff: 0.85, level: "loud"), 0.85)
    }

    func testTheServedSensitivityIsRead() {
        XCTAssertEqual(VoiceConfig.from(["enabled": true, "sensitivity": "more"]).sensitivity, "more")
        XCTAssertEqual(VoiceConfig.from(["enabled": true, "wake_sensitivity": "less"]).sensitivity, "less")
        XCTAssertNil(VoiceConfig.from(["enabled": true, "sensitivity": "loud"]).sensitivity)
        XCTAssertNil(VoiceConfig.from(["enabled": true, "sensitivity": NSNull()]).sensitivity)
        XCTAssertNil(VoiceConfig.from(["enabled": true]).sensitivity)
    }
}
