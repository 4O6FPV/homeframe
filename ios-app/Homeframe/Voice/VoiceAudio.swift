import AVFoundation
import Combine
import Foundation

/// The satellite's microphone: the intercom's (`IntercomAudio`: the session
/// in play-and-record, iOS's voice processing, resampled to 16 kHz mono
/// PCM16 in 20 ms frames), opened for a run and closed after it.
@MainActor
final class VoiceMicrophoneAudio: VoiceMicrophone {
    private let sound: IntercomAudio

    /// `keepsSession`: the app's alarm ring or a call has the audio session
    /// now; closing the microphone must not take it from them.
    init(keepsSession: @escaping () -> Bool) {
        sound = IntercomAudio()
        sound.keepsSession = keepsSession
    }

    func start(onPcm: @escaping @Sendable (Data) -> Void) -> Bool {
        if sound.startLive(onFrame: onPcm) { return true }
        // The speaker alone is no use to a run.
        sound.stop()
        return false
    }

    func stop() { sound.stop() }
}

#if DEBUG
/// Debug builds only, with the launch argument `-hf.debug.fakeMicrophone YES`:
/// a 440 Hz tone in 20 ms frames in place of the microphone, for a simulator
/// on a host that has no audio input. Nothing of this is in a release build.
@MainActor
final class SyntheticMicrophone: VoiceMicrophone {
    static var wanted: Bool { UserDefaults.standard.bool(forKey: "hf.debug.fakeMicrophone") }
    private var timer: DispatchSourceTimer?

    func start(onPcm: @escaping @Sendable (Data) -> Void) -> Bool {
        stop()
        let timer = DispatchSource.makeTimerSource(queue: DispatchQueue(label: "app.homeframe.voice.fakemic"))
        var frame = 0
        timer.schedule(deadline: .now() + .milliseconds(20), repeating: .milliseconds(20))
        timer.setEventHandler {
            onPcm(VoiceTone.pcm(hz: 440, samples: 320, rate: 16_000, from: frame * 320, level: 0.3))
            frame += 1
        }
        timer.resume()
        self.timer = timer
        return true
    }

    func stop() {
        timer?.cancel()
        timer = nil
    }
}
#endif

/// The satellite's own sounds, made by arithmetic: no sound file, nothing to license.
enum VoiceTone {
    /// A sine as PCM16, starting `from` samples in (so frames join without a click).
    static func pcm(hz: Double, samples: Int, rate: Int, from: Int = 0, level: Double = 0.5) -> Data {
        var out = Data(capacity: samples * 2)
        for i in 0..<samples {
            let value = Int16(sin(2 * Double.pi * hz * Double(from + i) / Double(rate)) * level * Double(Int16.max))
            out.append(UInt8(truncatingIfNeeded: value))
            out.append(UInt8(truncatingIfNeeded: value >> 8))
        }
        return out
    }

    /// Notes one after the other, each faded at both ends.
    static func notes(_ hz: [Double], ms: Int, rate: Int = 44_100) -> Data {
        let count = rate * ms / 1000
        let fade = max(rate / 100, 1)
        var out = Data(capacity: hz.count * count * 2)
        for note in hz {
            for i in 0..<count {
                let env = min(1.0, Double(i) / Double(fade), Double(count - i) / Double(fade))
                let value = Int16(sin(2 * Double.pi * note * Double(i) / Double(rate)) * env * 0.45 * Double(Int16.max))
                out.append(UInt8(truncatingIfNeeded: value))
                out.append(UInt8(truncatingIfNeeded: value >> 8))
            }
        }
        return Wav.of(pcm: out, rate: rate)
    }

    static func wav(_ sound: VoiceSound) -> Data {
        switch sound {
        case .wake: return notes([660, 880], ms: 90)
        case .error: return notes([440, 330], ms: 140)
        }
    }
}

/// What the satellite plays: the reply and announcements from the addresses
/// Home Assistant gives (its own TTS files, over the home network), the "go
/// ahead" and error sounds, and a finished timer's ring. The session is
/// `.playback` while something plays, so it is heard with the ring/silent
/// switch on silent, at the device's own volume.
@MainActor
final class VoicePlayer: NSObject, VoiceSpeaker, AVAudioPlayerDelegate {
    /// A reply that has not finished by now is given up (a stream that stalled).
    static let playLimit: TimeInterval = 10 * 60
    /// The app's alarm ring or a call has the audio session: leave it alone.
    var keepsSession: () -> Bool = { false }

    /// A reply larger than this is not speech.
    static let maxBytes = 32 * 1024 * 1024
    static let fetchLimit: TimeInterval = 60
    /// Nothing kept: no cache, no cookies.
    private static let session = URLSession(configuration: .ephemeral)

    private var playing: AVAudioPlayer?
    private var fetch: Task<Void, Never>?
    private var queue: [URL] = []
    private var done: (@MainActor (Bool) -> Void)?
    private var limit: DispatchWorkItem?
    private var tone: AVAudioPlayer?
    private var toneDone: (@MainActor () -> Void)?
    private var toneSound = VoiceSound.wake
    private var ringer: AVAudioPlayer?

    func play(_ urls: [String], done: @escaping @MainActor (Bool) -> Void) {
        stop()
        // Only what a player may fetch: a web address, nothing local.
        queue = urls.compactMap { URL(string: $0) }.filter { ["http", "https"].contains($0.scheme?.lowercased() ?? "") }
        guard queue.count == urls.count, !queue.isEmpty else {
            queue = []
            Task { @MainActor in done(false) }
            return
        }
        self.done = done
        activate()
        let limit = DispatchWorkItem { [weak self] in self?.finish(false) }
        self.limit = limit
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.playLimit, execute: limit)
        next()
    }

    /// Fetched whole, then played: Home Assistant's speech is a short file,
    /// and its server answers no byte ranges, which a streaming player needs.
    private func next() {
        playing = nil
        guard !queue.isEmpty else { return finish(true) }
        let url = queue.removeFirst()
        fetch = Task { [weak self] in
            let data = await Self.fetched(url)
            guard !Task.isCancelled, let self, self.done != nil else { return }
            self.fetch = nil
            guard let data, let player = try? AVAudioPlayer(data: data) else {
                NSLog("HfVoice: a reply would not play")
                return self.finish(false)
            }
            player.delegate = self
            self.playing = player
            if !player.play() { self.finish(false) }
        }
    }

    /// The sound at a web address, or nil: not there, not in time, too large.
    private static func fetched(_ url: URL) async -> Data? {
        var request = URLRequest(url: url)
        request.timeoutInterval = fetchLimit
        guard let (data, response) = try? await session.data(for: request),
              (response as? HTTPURLResponse)?.statusCode == 200,
              !data.isEmpty, data.count <= maxBytes else { return nil }
        return data
    }

    private func finish(_ played: Bool) {
        guard let done else { return }
        self.done = nil
        endPlayer()
        release()
        done(played)
    }

    private func endPlayer() {
        limit?.cancel()
        limit = nil
        fetch?.cancel()
        fetch = nil
        queue = []
        playing?.stop()
        playing = nil
    }

    func chime(_ sound: VoiceSound, done: @escaping @MainActor () -> Void) {
        tone?.stop()
        toneDone = nil
        activate()
        guard let tone = try? AVAudioPlayer(data: VoiceTone.wav(sound)) else {
            Task { @MainActor in done() }
            return
        }
        tone.delegate = self
        self.tone = tone
        toneSound = sound
        toneDone = done
        if !tone.play() {
            self.tone = nil
            toneDone = nil
            Task { @MainActor in done() }
        }
    }

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor in
            if player === self.playing {
                self.playing = nil
                return flag ? self.next() : self.finish(false)
            }
            guard player === self.tone, let done = self.toneDone else { return }
            self.tone = nil
            self.toneDone = nil
            done()
            // After "go ahead" the microphone opens and the session is its own.
            if self.toneSound == .error { self.release() }
        }
    }

    func ring(_ on: Bool) {
        ringer?.stop()
        ringer = nil
        guard on else { return release() }
        activate()
        guard let ringer = try? AVAudioPlayer(data: AlarmTone.wav()) else { return }
        ringer.numberOfLoops = -1
        ringer.play()
        self.ringer = ringer
    }

    func stop() {
        done = nil
        endPlayer()
        tone?.stop()
        tone = nil
        toneDone = nil
        release()
    }

    private func activate() {
        guard !keepsSession() else { return }
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playback, mode: .default, options: [])
        try? session.setActive(true)
    }

    /// Gives the session back once nothing of the satellite's plays.
    private func release() {
        guard playing == nil, fetch == nil, tone == nil, ringer == nil, !keepsSession() else { return }
        try? AVAudioSession.sharedInstance().setActive(false, options: [.notifyOthersOnDeactivation])
    }
}
