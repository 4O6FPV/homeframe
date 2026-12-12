import AVFoundation
import Foundation

/// The app's own copies of the alarm sounds its next rings use, fetched from
/// `/api/alarms/sounds/<id>/file` (no sign-in: a sound is not a secret)
/// whenever the served rings change, so a ring has its sound when the server
/// cannot be reached at the moment it goes off (SoundCache.kt on Android).
final class AlarmSounds: @unchecked Sendable {
    /// Enough for a week of a sound a day, and then some.
    static let keep = 12
    private let server: String
    private let folder: URL
    private let session: URLSession
    private let lock = NSLock()
    private var fetching: Set<String> = []

    init(server: String, folder: URL? = nil) {
        self.server = server
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        self.folder = folder ?? base.appendingPathComponent("alarm-sounds", isDirectory: true)
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 15
        config.timeoutIntervalForResource = 60
        session = URLSession(configuration: config)
    }

    /// The sounds worth keeping for these rings, in order, without repeats.
    static func wanted(_ rings: [AlarmRing]) -> [String] {
        var seen = Set<String>()
        return Array(rings.map(\.sound).filter { AlarmRing.isSoundId($0) && seen.insert($0).inserted }
            .prefix(keep))
    }

    /// The kept file for `sound`, or nil when there is none yet.
    func file(_ sound: String) -> URL? {
        guard AlarmRing.isSoundId(sound) else { return nil }
        let url = folder.appendingPathComponent(sound)
        let size = (try? FileManager.default.attributesOfItem(atPath: url.path)[.size] as? NSNumber)?.intValue
        return (size ?? 0) > 0 ? url : nil
    }

    /// Fetch what `rings` need and drop what nothing needs; in the background.
    func keep(_ rings: [AlarmRing]) {
        let wanted = Self.wanted(rings)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        for name in (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []
        where !wanted.contains(name) {
            try? FileManager.default.removeItem(at: folder.appendingPathComponent(name))
        }
        for sound in wanted where file(sound) == nil { fetch(sound) }
    }

    private func fetch(_ sound: String) {
        guard let url = URL(string: "\(server)/api/alarms/sounds/\(sound)/file") else { return }
        lock.lock()
        let fresh = fetching.insert(sound).inserted
        lock.unlock()
        guard fresh else { return }
        let target = folder.appendingPathComponent(sound)
        session.downloadTask(with: url) { [weak self] file, response, _ in
            defer {
                self?.lock.lock()
                self?.fetching.remove(sound)
                self?.lock.unlock()
            }
            guard let file, (response as? HTTPURLResponse)?.statusCode == 200 else { return }
            try? FileManager.default.removeItem(at: target)
            try? FileManager.default.moveItem(at: file, to: target)
        }.resume()
    }
}

/// The alarm sounds that come with Homeframe, in the app itself as AAC
/// (`Alarms/Sounds/alarm-<id>.m4a`, made by ios-app/tools/make-alarm-sounds.sh
/// from the server's Ogg files, which iOS's player does not read; all CC0,
/// ALARM-SOUNDS-LICENSE.md beside them).
enum BundledAlarmSounds {
    static func name(_ sound: String) -> String? {
        AlarmRing.isSoundId(sound) ? "alarm-\(sound)" : nil
    }

    static func url(_ sound: String, bundle: Bundle = .main) -> URL? {
        name(sound).flatMap { bundle.url(forResource: $0, withExtension: "m4a") }
    }
}

/// The ring itself: the alarm's own sound, from the app's copy of the
/// server's file when iOS can play it (an uploaded MP3, WAV or AAC), else
/// from the app's own copy of a sound that comes with Homeframe, else two
/// beeps a second. It rises from a whisper over the alarm's rise time.
///
/// The session is `.playback`, so the ring sounds with the ring/silent switch
/// set to silent. How loud it gets is the device's own volume: an app cannot
/// raise that.
@MainActor
final class AlarmSounder: AlarmSounding {
    private let sounds: AlarmSounds
    private var player: AVAudioPlayer?
    private var ramp: Timer?

    init(sounds: AlarmSounds) { self.sounds = sounds }

    func keep(_ rings: [AlarmRing]) {
        let sounds = sounds
        DispatchQueue.global(qos: .utility).async { sounds.keep(rings) }
    }

    func start(_ ring: AlarmRing) {
        stop()
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playback, mode: .default, options: [])
        try? session.setActive(true)
        let own = sounds.file(ring.sound).flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? AVAudioPlayer(data: $0) }
        let bundled = own == nil
            ? BundledAlarmSounds.url(ring.sound).flatMap { try? AVAudioPlayer(contentsOf: $0) } : nil
        NSLog("HfAlarm: ringing with %@", own != nil ? "the server's sound file"
              : bundled != nil ? "the app's own copy of the sound" : "the app's tone")
        guard let player = own ?? bundled ?? (try? AVAudioPlayer(data: AlarmTone.wav())) else { return }
        let began = Date()
        let rampMs = Int64(ring.riseSeconds) * 1000
        let peak = AlarmVolume.peak(percent: ring.volume)
        player.numberOfLoops = -1
        player.volume = AlarmVolume.at(elapsedMs: 0, rampMs: rampMs, peak: peak)
        player.prepareToPlay()
        player.play()
        self.player = player
        ramp = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak player] _ in
            let elapsed = Int64(Date().timeIntervalSince(began) * 1000)
            player?.volume = AlarmVolume.at(elapsedMs: elapsed, rampMs: rampMs, peak: peak)
        }
    }

    func stop() {
        ramp?.invalidate()
        ramp = nil
        guard let player else { return }
        player.stop()
        self.player = nil
        try? AVAudioSession.sharedInstance().setActive(false, options: [.notifyOthersOnDeactivation])
    }
}
