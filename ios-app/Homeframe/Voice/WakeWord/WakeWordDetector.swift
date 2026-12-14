import Foundation

/// A wake word model's manifest (micro-wake-word-models' JSON, as
/// tv-app/tablet WakeWords.kt `WakeWordModel` reads it): the parts the
/// detector needs.
struct WakeWordManifest: Equatable {
    var id: String
    /// What Home Assistant shows and the run is started with ("Okay Nabu").
    var phrase: String
    /// The model file beside the manifest.
    var model: String
    /// The model's own `probability_cutoff`.
    var cutoff: Float
    /// `sliding_window_size`: this many steps are averaged.
    var window: Int
    var languages: [String]

    /// Nil when it is not a microWakeWord model this detector can run.
    static func parse(id: String, _ data: Data) -> WakeWordManifest? {
        guard let o = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              o["type"] as? String == "micro",
              let phrase = o["wake_word"] as? String, let model = o["model"] as? String,
              let micro = o["micro"] as? [String: Any],
              let cutoff = (micro["probability_cutoff"] as? NSNumber)?.floatValue,
              let window = (micro["sliding_window_size"] as? NSNumber)?.intValue,
              cutoff > 0, cutoff <= 1, (1...100).contains(window) else { return nil }
        return WakeWordManifest(id: id, phrase: phrase, model: model, cutoff: cutoff, window: window,
                                languages: (o["trained_languages"] as? [String]) ?? [])
    }
}

/// The admin's wake word sensitivity, worked out as the Pi's agent does
/// (agent hadash_agent/voice.py `SENSITIVITY` and `threshold`): a factor on
/// the model's own margin, 1 - cutoff. "more" doubles it: okay_nabu wakes
/// from 0.70 where its model says 0.85. None (nil) is the model's own cutoff.
enum WakeSensitivity {
    static let factors: [String: Double] = ["less": 0.5, "more": 2.0, "most": 4.0]

    /// The probability a wake word must pass at this sensitivity.
    static func threshold(cutoff: Float, level: String?) -> Float {
        guard let level, let factor = factors[level] else { return cutoff }
        let raw = min(0.995, max(0.05, 1.0 - (1.0 - Double(cutoff)) * factor))
        return Float((raw * 1000).rounded() / 1000)
    }
}

/// The microWakeWord audio front end (TensorFlow Lite Micro's microfrontend,
/// in C beside this file), set up as the Android app's MicroFrontend.cpp and
/// ESPHome set it: 30 ms windows every 10 ms, 40 channels, noise reduction,
/// PCAN gain control and a log scale.
final class MicroFeatures {
    /// Samples in one step: 10 ms at 16 kHz.
    static let step = 160
    /// The raw (uint16) feature times this is the float the models were trained on.
    static let scale: Float = 0.0390625

    private var state = FrontendState()
    private var pending: [Int16] = []

    init() {
        var config = FrontendConfig()
        FrontendFillConfigWithDefaults(&config)
        config.window.size_ms = 30
        config.window.step_size_ms = 10
        config.filterbank.num_channels = 40
        config.filterbank.lower_band_limit = 125
        config.filterbank.upper_band_limit = 7500
        config.noise_reduction.smoothing_bits = 10
        config.noise_reduction.even_smoothing = 0.025
        config.noise_reduction.odd_smoothing = 0.06
        config.noise_reduction.min_signal_remaining = 0.05
        config.pcan_gain_control.enable_pcan = 1
        config.pcan_gain_control.strength = 0.95
        config.pcan_gain_control.offset = 80
        config.pcan_gain_control.gain_bits = 21
        config.log_scale.enable_log = 1
        config.log_scale.scale_shift = 6
        _ = FrontendPopulateState(&config, &state, 16_000)
    }

    deinit { FrontendFreeStateContents(&state) }

    /// The feature frames (40 raw values each) these samples complete.
    func frames(_ samples: [Int16]) -> [[UInt16]] {
        pending.append(contentsOf: samples)
        var out: [[UInt16]] = []
        var used = 0
        while pending.count - used >= Self.step {
            var read = 0
            let frame: [UInt16]? = pending.withUnsafeBufferPointer { all in
                let result = FrontendProcessSamples(&state, all.baseAddress! + used, Self.step, &read)
                guard result.size > 0, let values = result.values else { return nil }
                return Array(UnsafeBufferPointer(start: values, count: result.size))
            }
            // The window takes what it needs; never stall on a front end that took nothing.
            used += max(read, 1)
            if let frame { out.append(frame) }
        }
        pending.removeFirst(used)
        return out
    }
}

/// One wake word: its model, the steps it has heard and the threshold now.
private final class ListeningWord {
    let manifest: WakeWordManifest
    let model: LiteModel
    var threshold: Float
    private var input: [Int8] = []
    private var probabilities: [Float] = []

    init(manifest: WakeWordManifest, model: LiteModel, threshold: Float) {
        self.manifest = manifest
        self.model = model
        self.threshold = threshold
        input.reserveCapacity(model.inputCount)
    }

    /// One feature frame in; true when the word was heard.
    func hear(_ frame: [UInt16]) -> Bool {
        let scale = model.inputScale
        let zero = Float(model.inputZeroPoint)
        for raw in frame {
            let q = (Float(raw) * MicroFeatures.scale / scale + zero).rounded()
            input.append(Int8(min(max(q, -128), 127)))
        }
        guard input.count >= model.inputCount else { return false }
        let step = Array(input.prefix(model.inputCount))
        input.removeAll(keepingCapacity: true)
        guard let raw = try? model.invoke(step) else { return false }
        probabilities.append(model.probability(raw))
        if probabilities.count > manifest.window { probabilities.removeFirst(probabilities.count - manifest.window) }
        guard probabilities.count == manifest.window else { return false }
        return probabilities.reduce(0, +) / Float(manifest.window) > threshold
    }

    /// From the start again: after a detection, so the same word is not heard twice.
    func reset() {
        model.reset()
        input.removeAll(keepingCapacity: true)
        probabilities.removeAll()
    }
}

/// The wake word detector the Android app runs (tv-app/tablet WakeWords.kt:
/// microWakeWord, its front end and the same models), on the phone or
/// tablet itself: nothing of what it hears leaves the device. The models are
/// in the app (Voice/WakeWord/Models: okay_nabu, hey_jarvis, hey_mycroft,
/// alexa), run by `LiteModel`. Up to two at once, as on Android. Not
/// thread-safe by itself: the satellite calls it only on its one serial
/// queue (`VoiceSatellite.wakeQueue`), never on the main thread.
final class MicroWakeWordDetector: WakeWordDetecting, @unchecked Sendable {
    let words: [EspWakeWord]
    private let manifests: [WakeWordManifest]
    private let load: (WakeWordManifest) -> Data?
    private let features = MicroFeatures()
    private var listening: [ListeningWord] = []
    private var level: String?

    init(manifests: [WakeWordManifest], load: @escaping (WakeWordManifest) -> Data?) {
        self.manifests = manifests
        self.load = load
        words = manifests.map { EspWakeWord(id: $0.id, phrase: $0.phrase, languages: $0.languages) }
    }

    /// The models in the app's bundle; nil when there are none.
    static func bundled(_ bundle: Bundle = .main) -> MicroWakeWordDetector? {
        let found = (bundle.urls(forResourcesWithExtension: "json", subdirectory: nil) ?? [])
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
            .compactMap { url -> WakeWordManifest? in
                let id = url.deletingPathExtension().lastPathComponent
                guard VoiceConfig.isWordId(id), let data = try? Data(contentsOf: url) else { return nil }
                guard let manifest = WakeWordManifest.parse(id: id, data),
                      bundle.url(forResource: manifest.model, withExtension: nil) != nil else { return nil }
                return manifest
            }
        guard !found.isEmpty else { return nil }
        return MicroWakeWordDetector(manifests: found) { manifest in
            bundle.url(forResource: manifest.model, withExtension: nil).flatMap { try? Data(contentsOf: $0) }
        }
    }

    /// The ids it listens for now, in order.
    var active: [String] { listening.map(\.manifest.id) }

    func listen(for ids: [String], sensitivity: String?) {
        level = sensitivity
        var next: [ListeningWord] = []
        for id in ids.prefix(2) where !next.contains(where: { $0.manifest.id == id }) {
            if let kept = listening.first(where: { $0.manifest.id == id }) {
                next.append(kept)
                continue
            }
            guard let manifest = manifests.first(where: { $0.id == id }), let data = load(manifest) else { continue }
            do {
                next.append(ListeningWord(manifest: manifest, model: try LiteModel(data), threshold: manifest.cutoff))
            } catch {
                NSLog("HfVoice: wake word %@ would not load (%@)", id, String(describing: error))
            }
        }
        for word in next { word.threshold = WakeSensitivity.threshold(cutoff: word.manifest.cutoff, level: level) }
        if next.map(\.manifest.id) != active {
            NSLog("HfVoice: listening for %@", next.map(\.manifest.id).joined(separator: ", "))
        }
        listening = next
    }

    func heard(in pcm: Data) -> String? {
        guard !listening.isEmpty else { return nil }
        let count = pcm.count / 2
        var samples = [Int16](repeating: 0, count: count)
        _ = samples.withUnsafeMutableBytes { pcm.copyBytes(to: $0, count: count * 2) }
        // The wire is little-endian, as every iPhone and iPad is.
        var found: String?
        for frame in features.frames(samples) where found == nil {
            for word in listening where word.hear(frame) {
                found = word.manifest.phrase
                break
            }
        }
        if found != nil { listening.forEach { $0.reset() } }
        return found
    }
}
