import AVFoundation
import Foundation

/// The audio session, as the speaker's output needs it: the app's other sounds
/// may hold it (then it is left alone), and nobody else.
protocol SpeakerSession: AnyObject {
    /// `.playback` and active, unless another of the app's sounds has it.
    func claim()
    /// Inactive again, unless another of the app's sounds still plays.
    func release()
    /// When the hardware plays what is rendered now, beyond the render's host time (seconds).
    var outputLatency: Double { get }
}

/// Plays a Sendspin stream in sync (tv-app/tablet speaker/SyncAudio.kt, on
/// iOS): an `AVAudioEngine` source node pulls blocks from a `PcmTimeline`,
/// each asked for at the server time it will be heard: the render's host time
/// (`mach_absolute_time`, the clock the session's microseconds are in) plus
/// the hardware's output latency, turned into the server's clock by the
/// session's `ClockMap`.
///
/// Its loudness: the server's player volume as the spec's curve
/// (`(v/100)^1.5`), under the device's own volume, times `focus` (ducked or
/// silenced while something else in the app speaks: `SpeakerFocus`). Changes
/// ramp over a block, so nothing clicks.
final class SyncAudio: PlayerSink {
    private let clock: () -> ClockMap?
    private let outputDelayMs: () -> Int
    private let focus: () -> Float
    private let session: SpeakerSession
    private let silent: Bool
    private let lock = NSLock()
    private var timeline: PcmTimeline?
    private var engine: AVAudioEngine?
    private var observers: [NSObjectProtocol] = []
    private var gain: Float = 1
    private var playingNow = false
    private var generation = 0

    /// Audio is coming out (not only a stream open).
    var playing: Bool { lock.lock(); defer { lock.unlock() }; return playingNow }
    /// A stream is open: the engine runs (the app keeps the audio session for it).
    var streaming: Bool { lock.lock(); defer { lock.unlock() }; return timeline != nil }

    init(clock: @escaping () -> ClockMap?, outputDelayMs: @escaping () -> Int,
         focus: @escaping () -> Float, session: SpeakerSession, silent: Bool = false) {
        self.clock = clock
        self.outputDelayMs = outputDelayMs
        self.focus = focus
        self.session = session
        self.silent = silent
    }

    func start(_ format: PcmFormat) {
        end()
        var told = 0
        let t = PcmTimeline(format: format, event: { text in
            told += 1
            if told <= 20 { NSLog("HfSpeaker: %@", text) }
        })
        lock.lock()
        timeline = t
        generation += 1
        let mine = generation
        lock.unlock()
        NSLog("HfSpeaker: stream started (%d Hz, %d ch)", format.sampleRate, format.channels)
        DispatchQueue.main.async { [weak self] in self?.startEngine(t, format, generation: mine) }
    }

    func clear(_ fromServerUs: Int64?) {
        lock.lock(); let t = timeline; lock.unlock()
        t?.clear(fromServerUs)
    }

    func end() {
        lock.lock()
        let had = timeline != nil
        timeline = nil
        playingNow = false
        generation += 1
        lock.unlock()
        guard had else { return }
        NSLog("HfSpeaker: stream ended")
        DispatchQueue.main.async { [weak self] in self?.stopEngine() }
    }

    func chunk(_ serverUs: Int64, _ data: Data) {
        lock.lock(); let t = timeline; lock.unlock()
        t?.add(serverUs, data)
    }

    func volume(_ volume: Int, muted: Bool) {
        let g: Float = muted ? 0 : Float(pow(Double(min(max(volume, 0), 100)) / 100.0, 1.5))
        lock.lock(); gain = g; lock.unlock()
    }

    // MARK: the engine (main thread)

    private func startEngine(_ t: PcmTimeline, _ f: PcmFormat, generation mine: Int) {
        lock.lock(); let current = generation == mine; lock.unlock()
        guard current else { return }
        stopEngine()
        guard let fmt = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Double(f.sampleRate),
                                      channels: AVAudioChannelCount(f.channels), interleaved: false) else { return }
        let ch = f.channels
        let maxFrames = 8192
        let scratch = UnsafeMutablePointer<Int16>.allocate(capacity: maxFrames * ch)
        var applied: Float = 0
        var latency = session.outputLatency
        let source = AVAudioSourceNode(format: fmt) { [weak self] _, stamp, frameCount, list -> OSStatus in
            let buffers = UnsafeMutableAudioBufferListPointer(list)
            let frames = min(Int(frameCount), maxFrames)
            guard let self else {
                for b in buffers { memset(b.mData, 0, Int(b.mDataByteSize)) }
                return noErr
            }
            var want: Double?
            if stamp.pointee.mFlags.contains(.hostTimeValid), let map = self.clock() {
                let presentUs = MonoClock.nanos(hostTime: stamp.pointee.mHostTime) / 1000 + Int64(latency * 1_000_000)
                want = t.position(map.serverTime(presentUs) + Int64(self.outputDelayMs()) * 1000)
            }
            let any = t.render(scratch, frames: frames, want: want)
            self.lock.lock()
            self.playingNow = any
            let target = self.gain * self.focus() * (self.silent ? 0 : 1)
            self.lock.unlock()
            for (c, b) in buffers.enumerated() {
                guard let out = b.mData?.assumingMemoryBound(to: Float.self) else { continue }
                let k = min(c, ch - 1)
                for i in 0..<frames {
                    let g = applied + (target - applied) * Float(i) / Float(max(frames, 1))
                    out[i] = Float(scratch[i * ch + k]) / 32768 * g
                }
                for i in frames..<Int(frameCount) { out[i] = 0 }
            }
            applied = target
            return noErr
        }
        let e = AVAudioEngine()
        e.attach(source)
        e.connect(source, to: e.mainMixerNode, format: fmt)
        session.claim()
        latency = session.outputLatency
        do {
            try e.start()
        } catch {
            NSLog("HfSpeaker: no audio output (%@)", String(describing: type(of: error)))
            scratch.deallocate()
            return
        }
        engine = e
        let center = NotificationCenter.default
        // A call or a route change rebuilds the engine's graph: start it again.
        observers.append(center.addObserver(forName: .AVAudioEngineConfigurationChange, object: e, queue: .main) {
            [weak self, weak e] _ in
            guard let self, let e, self.engine === e else { return }
            self.session.claim()
            latency = self.session.outputLatency
            try? e.start()
        })
        observers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) {
            [weak self, weak e] note in
            let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
            guard raw.flatMap(AVAudioSession.InterruptionType.init(rawValue:)) == .ended,
                  let self, let e, self.engine === e else { return }
            self.session.claim()
            try? e.start()
            NSLog("HfSpeaker: back after an interruption")
        })
        observers.append(center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) {
            [weak self] _ in
            guard let self else { return }
            latency = self.session.outputLatency
        })
        scratchToFree = scratch
        // How it keeps time, for the logs (no content, only counts).
        let rate = Double(f.sampleRate)
        let stats = Timer(timeInterval: 10, repeats: true) { [weak self] _ in
            NSLog("HfSpeaker: sync: audio=%@ error=%.2f ms received=%lld s buffered=%lld ms corrections=%lld snaps=%lld underruns=%lld",
                  self?.playing == true ? "yes" : "no", t.lastError * 1000 / rate, t.received / Int64(rate),
                  t.bufferedFrames() * 1000 / Int64(rate), t.corrections, t.snaps, t.underruns)
        }
        RunLoop.main.add(stats, forMode: .common)
        statsTimer = stats
    }

    private var statsTimer: Timer?

    private var scratchToFree: UnsafeMutablePointer<Int16>?

    private func stopEngine() {
        statsTimer?.invalidate()
        statsTimer = nil
        for o in observers { NotificationCenter.default.removeObserver(o) }
        observers = []
        guard let e = engine else { return }
        e.stop()
        engine = nil
        scratchToFree?.deallocate()
        scratchToFree = nil
        session.release()
    }
}

/// The app's one audio session, shared: the music leaves it to the alarm, a
/// call, the voice satellite and the sleep sound while one of them has it.
final class AppSpeakerSession: SpeakerSession {
    /// Another of the app's sounds has the session (read on the main thread).
    var othersHaveSound: () -> Bool = { false }

    func claim() {
        guard !othersHaveSound() else { return }
        let session = AVAudioSession.sharedInstance()
        if session.category != .playback || session.mode != .default {
            try? session.setCategory(.playback, mode: .default, options: [])
        }
        try? session.setActive(true)
    }

    func release() {
        guard !othersHaveSound() else { return }
        try? AVAudioSession.sharedInstance().setActive(false, options: [.notifyOthersOnDeactivation])
    }

    var outputLatency: Double { AVAudioSession.sharedInstance().outputLatency }
}
