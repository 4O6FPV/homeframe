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
///
/// A second one plays what Home Assistant sends the media player
/// (`MediaSpeaker`, MediaPlayer.swift): no time limit, a pause, and the
/// media player's volume as its gain.
@MainActor
final class VoicePlayer: NSObject, VoiceSpeaker, MediaSpeaker, AVAudioPlayerDelegate {
    /// A reply that has not finished by now is given up (a stream that stalled).
    static let playLimit: TimeInterval = 10 * 60
    /// This player's limit: a reply's, or none (nil) for the media player.
    private let limitSeconds: TimeInterval?
    /// 0...1 of the device's volume: the media player's level.
    var gain: Float = 1 {
        didSet {
            sink.volume = gain * Self.silence
            playing?.volume = gain * Self.silence
        }
    }
    /// Debug builds only, `-hf.debug.silent YES`: everything plays at nothing,
    /// for a simulator on a Mac whose speakers are in a room.
    static var silence: Float {
        #if DEBUG
        return UserDefaults.standard.bool(forKey: "hf.debug.silent") ? 0 : 1
        #else
        return 1
        #endif
    }

    init(limit: TimeInterval? = VoicePlayer.playLimit) {
        limitSeconds = limit
        super.init()
        sink.volume = Self.silence
    }
    /// The app's alarm ring or a call has the audio session: leave it alone.
    var keepsSession: () -> Bool = { false }

    /// A reply that sends nothing for this long is given up.
    static let fetchLimit: TimeInterval = 60

    private let sink = EngineReplySink()
    private var stream: ReplyStream?
    private var playing: AVAudioPlayer?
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
        if let seconds = limitSeconds {
            let limit = DispatchWorkItem { [weak self] in self?.finish(false) }
            self.limit = limit
            DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: limit)
        }
        next()
    }

    /// Played while it downloads (ReplyStream.swift): a long answer starts
    /// at its first words. A sound that cannot be decoded in pieces is played
    /// from the whole file once it is here, as every reply was before.
    private func next() {
        playing = nil
        guard !queue.isEmpty else { return finish(true) }
        let url = queue.removeFirst()
        let stream = ReplyStream(sink: sink) { [weak self] end in
            guard let self, self.done != nil else { return }
            self.stream = nil
            switch end {
            case .played:
                self.next()
            case .failed:
                NSLog("HfVoice: a reply broke off")
                self.finish(false)
            case .unplayed(let data):
                guard let data, let player = try? AVAudioPlayer(data: data) else {
                    NSLog("HfVoice: a reply would not play")
                    return self.finish(false)
                }
                player.delegate = self
                player.volume = self.gain * Self.silence
                self.playing = player
                if self.paused { return }
                if !player.play() { self.finish(false) }
            }
        }
        self.stream = stream
        stream.start(url, timeout: Self.fetchLimit)
    }

    /// The media player's one address.
    func play(_ url: String, done: @escaping @MainActor (Bool) -> Void) {
        paused = false
        play([url], done: done)
    }

    private var paused = false

    /// Held where it is (true), or on again (false).
    func pause(_ on: Bool) {
        guard on != paused else { return }
        paused = on
        sink.pause(on)
        if on { playing?.pause() } else { playing?.play() }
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
        stream?.cancel()
        stream = nil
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
        paused = false
        sink.pause(false)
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
        guard playing == nil, stream == nil, tone == nil, ringer == nil, !keepsSession() else { return }
        try? AVAudioSession.sharedInstance().setActive(false, options: [.notifyOthersOnDeactivation])
    }
}
