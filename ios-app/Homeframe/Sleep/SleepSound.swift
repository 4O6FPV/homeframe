import AVFoundation
import Foundation

/// `sleep_sound` in the agent config and every report's reply (backend
/// alarms/sleep_sounds.py, as tv-app/tablet SleepSound.kt reads it): rain, a
/// fan, the sea, through the night. `until` is when it is silent; it fades
/// over the `fadeSeconds` before that.
struct SleepSoundConfig: Equatable {
    var playing = false
    var sound = ""
    /// 1...100.
    var volume = 40
    /// Epoch milliseconds; nil plays all night.
    var until: Int64?
    var fadeSeconds = 8

    static func from(_ o: [String: Any]) -> SleepSoundConfig {
        let sound = (o["sound"] as? String).flatMap { AlarmRing.isSoundId($0) ? $0 : nil }
        var out = SleepSoundConfig()
        out.playing = (Wire.bool(o["playing"]) ?? false) && sound != nil
        out.sound = sound ?? ""
        if let volume = Wire.int(o["volume"]) { out.volume = min(max(volume, 1), 100) }
        out.until = Wire.ms(o["until"])
        if let fade = Wire.int(o["fade_seconds"]) { out.fadeSeconds = min(max(fade, 0), 600) }
        return out
    }
}

/// How loud the sleep sound is now (0...1): its volume, fading out to
/// silence at `until`. Pure, for the tests (SleepSound.kt `SleepFade`).
enum SleepFade {
    static func level(_ config: SleepSoundConfig, nowMs: Int64) -> Float {
        guard config.playing else { return 0 }
        let full = Float(config.volume) / 100
        guard let until = config.until else { return full }
        let left = until - nowMs
        if left <= 0 { return 0 }
        let fadeMs = Int64(config.fadeSeconds) * 1000
        if fadeMs <= 0 || left >= fadeMs { return full }
        let t = Float(left) / Float(fadeMs)
        // Squared, as the alarm's rise: heard evenly as it goes.
        return full * t * t
    }
}

/// Where a sleep sound is played from: the app's own copy of one that comes
/// with Homeframe (`Sleep/Sounds/sleep-<id>.m4a`, AAC: the server's are Ogg
/// Vorbis, which iOS does not play), else the server's file, fetched once
/// and kept (an uploaded MP3, AAC or WAV plays; an uploaded Ogg does not).
protocol SleepSoundFinding: AnyObject {
    /// The file for `sound`; nil in `done` when there is none to be had. `done` on the main queue.
    func file(_ sound: String, done: @escaping @MainActor (URL?) -> Void)
}

final class SleepSoundFiles: SleepSoundFinding, @unchecked Sendable {
    private let server: String
    private let folder: URL
    private let bundle: Bundle
    private let session: URLSession

    init(server: String, folder: URL? = nil, bundle: Bundle = .main) {
        self.server = server
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        self.folder = folder ?? base.appendingPathComponent("sleep-sounds", isDirectory: true)
        self.bundle = bundle
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 15
        config.timeoutIntervalForResource = 120
        session = URLSession(configuration: config)
    }

    static func bundled(_ sound: String, bundle: Bundle = .main) -> URL? {
        guard AlarmRing.isSoundId(sound) else { return nil }
        return bundle.url(forResource: "sleep-\(sound)", withExtension: "m4a")
    }

    func file(_ sound: String, done: @escaping @MainActor (URL?) -> Void) {
        if let own = Self.bundled(sound, bundle: bundle) {
            return DispatchQueue.main.async { MainActor.assumeIsolated { done(own) } }
        }
        guard AlarmRing.isSoundId(sound),
              let url = URL(string: "\(server)/api/alarms/sounds/\(sound)/file") else {
            return DispatchQueue.main.async { MainActor.assumeIsolated { done(nil) } }
        }
        let target = folder.appendingPathComponent(sound)
        if FileManager.default.fileExists(atPath: target.path) {
            return DispatchQueue.main.async { MainActor.assumeIsolated { done(target) } }
        }
        // One kept at a time: an upload is a night's sound, not a library.
        try? FileManager.default.removeItem(at: folder)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        session.downloadTask(with: url) { file, response, _ in
            var kept: URL?
            if let file, (response as? HTTPURLResponse)?.statusCode == 200,
               (try? FileManager.default.moveItem(at: file, to: target)) != nil {
                kept = target
            }
            DispatchQueue.main.async { MainActor.assumeIsolated { done(kept) } }
        }.resume()
    }
}

/// The speaker the sleep sound loops on; the app's is `AVSleepOutput`, the
/// tests' records.
@MainActor
protocol SleepOutput: AnyObject {
    /// Loop this file at `volume` (0...1). False when it will not play.
    func start(_ file: URL, volume: Float) -> Bool
    func setVolume(_ volume: Float)
    func stop()
    /// Something else had the audio session (a call, a reply): take it back for the night.
    func reclaim()
}

/// Plays the served sleep sound, looped, through the night (SleepSound.kt
/// `SleepPlayer`), and lets it go when the server says stop or its timer
/// runs out. A stop fades out rather than cuts. The level is checked every
/// second (`tick`): the server's fade toward `until`, and the voice
/// assistant's duck while it listens or speaks.
@MainActor
final class SleepPlayer {
    static let tickMs: Int64 = 1_000
    /// A stop fades out over this long.
    static let fadeOutMs: Int64 = 6_000
    /// Under the voice satellite while it listens or speaks: this much of the level.
    static let ducked: Float = 0.15

    private let output: SleepOutput
    private let files: SleepSoundFinding
    private let now: () -> Int64
    /// Another of the app's sounds has the audio session (a call, an alarm, a reply).
    var othersHaveSound: () -> Bool = { false }

    private var wanted = SleepSoundConfig()
    private var ducking = false
    /// The sound on the speaker now, or being fetched for it.
    private(set) var current: String?
    private(set) var started = false
    private(set) var level: Float = 0
    private var stoppingFrom: Float?
    private var stoppingAt: Int64 = 0
    private var ticker: Task<Void, Never>?
    private var fetchId = 0

    init(output: SleepOutput, files: SleepSoundFinding,
         now: @escaping () -> Int64 = { Int64(Date().timeIntervalSince1970 * 1000) }) {
        self.output = output
        self.files = files
        self.now = now
    }

    /// The sound is on the speaker (fading out counts).
    var playing: Bool { started }

    /// The served block, after every config read or report reply.
    func follow(_ config: SleepSoundConfig) {
        guard config != wanted else { return }
        wanted = config
        step()
    }

    /// The voice satellite is listening or speaking (true) or done (false).
    func duck(_ on: Bool) {
        guard on != ducking else { return }
        ducking = on
        step()
    }

    /// The room's screen is going away (unpaired, a personal app now).
    func stopNow() {
        wanted = SleepSoundConfig()
        release()
    }

    private func gain(_ value: Float) -> Float { ducking ? value * Self.ducked : value }

    /// Once a second while something plays; the tests call it with their own clock.
    func step() {
        let at = now()
        let target = SleepFade.level(wanted, nowMs: at)
        if target > 0, wanted.sound != current {
            release()
            begin(wanted.sound)
            return
        }
        guard started else { return }
        if target > 0 {
            stoppingFrom = nil
            level = target
            output.setVolume(gain(target))
            if !othersHaveSound() { output.reclaim() }
            return
        }
        // Wanted silent: fade out what is playing, then let it go.
        let from: Float
        if let fading = stoppingFrom {
            from = fading
        } else {
            from = level
            stoppingFrom = level
            stoppingAt = at
        }
        let left = 1 - Float(at - stoppingAt) / Float(Self.fadeOutMs)
        if left <= 0 || from <= 0 { return release() }
        level = from * left * left
        output.setVolume(gain(level))
    }

    private func begin(_ sound: String) {
        current = sound
        fetchId += 1
        let id = fetchId
        files.file(sound) { [weak self] file in
            guard let self, self.fetchId == id, self.current == sound, !self.started else { return }
            guard let file else {
                NSLog("HfSleep: no file iOS can play for %@", sound)
                self.current = nil
                return
            }
            let target = SleepFade.level(self.wanted, nowMs: self.now())
            guard target > 0, self.wanted.sound == sound else {
                self.current = nil
                return
            }
            guard self.output.start(file, volume: self.gain(target)) else {
                NSLog("HfSleep: %@ would not play", sound)
                self.current = nil
                return
            }
            self.started = true
            self.level = target
            NSLog("HfSleep: sleep sound %@ playing at %d%%", sound, Int((target * 100).rounded()))
            self.startTicking()
        }
    }

    private func startTicking() {
        ticker?.cancel()
        ticker = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: UInt64(Self.tickMs) * 1_000_000)
                guard !Task.isCancelled, let self else { return }
                self.step()
            }
        }
    }

    private func release() {
        ticker?.cancel()
        ticker = nil
        fetchId += 1
        if started {
            output.stop()
            NSLog("HfSleep: sleep sound %@ stopped", current ?? "")
        }
        started = false
        current = nil
        stoppingFrom = nil
        level = 0
    }
}

/// The sleep sound on the device's speaker: `AVAudioPlayer`, looped, the
/// session `.playback` so it is heard with the ring/silent switch on silent
/// and goes on while the screen is locked or the app is put aside (the app
/// declares background audio for this). A phone call interrupts it; it goes
/// on after.
@MainActor
final class AVSleepOutput: NSObject, SleepOutput {
    private var player: AVAudioPlayer?
    private var observer: NSObjectProtocol?
    /// Another of the app's sounds has the audio session: leave it alone.
    var othersHaveSound: () -> Bool = { false }

    override init() {
        super.init()
        observer = NotificationCenter.default.addObserver(
            forName: AVAudioSession.interruptionNotification, object: nil, queue: .main
        ) { [weak self] note in
            let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
            guard raw.flatMap(AVAudioSession.InterruptionType.init(rawValue:)) == .ended else { return }
            MainActor.assumeIsolated {
                guard let self, let player = self.player, !self.othersHaveSound() else { return }
                try? AVAudioSession.sharedInstance().setActive(true)
                player.play()
                NSLog("HfSleep: back after an interruption")
            }
        }
    }

    func start(_ file: URL, volume: Float) -> Bool {
        stop()
        guard let player = try? AVAudioPlayer(contentsOf: file) else { return false }
        player.numberOfLoops = -1
        player.volume = volume * VoicePlayer.silence
        if !othersHaveSound() {
            let session = AVAudioSession.sharedInstance()
            try? session.setCategory(.playback, mode: .default, options: [])
            try? session.setActive(true)
        }
        guard player.play() else { return false }
        self.player = player
        return true
    }

    func setVolume(_ volume: Float) {
        player?.volume = volume * VoicePlayer.silence
    }

    func stop() {
        guard let player else { return }
        player.stop()
        self.player = nil
        if !othersHaveSound() {
            try? AVAudioSession.sharedInstance().setActive(false, options: [.notifyOthersOnDeactivation])
        }
    }

    func reclaim() {
        guard !othersHaveSound() else { return }
        let session = AVAudioSession.sharedInstance()
        guard session.category != .playback || session.mode != .default else { return }
        try? session.setCategory(.playback, mode: .default, options: [])
        try? session.setActive(true)
    }
}
