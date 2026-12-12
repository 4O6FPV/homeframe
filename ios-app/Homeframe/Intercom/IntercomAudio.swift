import AVFoundation
import Foundation

/// The microphone permission, which iOS asks the person for once.
enum IntercomPermission {
    /// The app may use the microphone: what the report says as `intercom`.
    static var granted: Bool { AVAudioSession.sharedInstance().recordPermission == .granted }

    /// Asks when nobody has answered yet; `done` with the answer, on the main thread.
    static func ask(_ done: @escaping @MainActor (Bool) -> Void) {
        let session = AVAudioSession.sharedInstance()
        if session.recordPermission == .undetermined && !AlarmNotifications.quiet {
            session.requestRecordPermission { ok in Task { @MainActor in done(ok) } }
        } else {
            let ok = granted
            Task { @MainActor in done(ok) }
        }
    }
}

/// A call's sound on an iPhone or iPad: the microphone with iOS's voice
/// processing (echo cancellation, so the speaker is not heard back), resampled
/// to the wire's 16 kHz mono PCM16, and the other end out of the speaker.
/// The session is `.playAndRecord` in voice-chat mode for the call and given
/// back when it ends.
@MainActor
final class IntercomAudio: IntercomSound {
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let wire = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: Double(IntercomWire.rate),
                                     channels: 1, interleaved: true)!
    private let speech = AVAudioFormat(standardFormatWithSampleRate: Double(IntercomWire.rate), channels: 1)!
    private var attached = false
    private var tapped = false
    private var open = false
    private let message = Message()
    private let voice = AVSpeechSynthesizer()
    /// Something else has the audio session now (the app's alarm ring, while
    /// the voice satellite closes its microphone): `stop` leaves it active.
    var keepsSession: () -> Bool = { false }

    /// What the microphone heard for a message, filled off the main thread.
    private final class Message: @unchecked Sendable {
        private let lock = NSLock()
        private var pcm = Data()

        func append(_ more: Data) {
            lock.lock()
            if pcm.count < IntercomWire.maxMessageBytes { pcm.append(more) }
            lock.unlock()
        }

        func take() -> Data {
            lock.lock()
            defer { lock.unlock() }
            let out = pcm
            pcm = Data()
            return out
        }
    }

    /// The tap's own framer: only the audio thread touches it.
    private final class Cutter: @unchecked Sendable {
        var framer = PcmFramer()
    }

    @discardableResult
    func startLive(onFrame: @escaping @Sendable (Data) -> Void) -> Bool {
        let cutter = Cutter()
        return start { pcm in cutter.framer.push(pcm).forEach(onFrame) }
    }

    func startRecording() {
        _ = message.take()
        let message = message
        start { pcm in message.append(pcm) }
    }

    func stopRecording() -> Data {
        stop()
        return message.take()
    }

    func play(_ pcm: Data) {
        let frames = pcm.count / 2
        guard open, engine.isRunning, frames > 0,
              let buffer = AVAudioPCMBuffer(pcmFormat: speech, frameCapacity: AVAudioFrameCount(frames)),
              let out = buffer.floatChannelData?[0] else { return }
        buffer.frameLength = AVAudioFrameCount(frames)
        pcm.withUnsafeBytes { raw in
            for i in 0..<frames {
                let sample = Int16(bitPattern: UInt16(raw[2 * i]) | UInt16(raw[2 * i + 1]) << 8)
                out[i] = Float(sample) / 32_768
            }
        }
        player.scheduleBuffer(buffer, completionHandler: nil)
    }

    func stop() {
        guard open else { return }
        open = false
        if tapped {
            engine.inputNode.removeTap(onBus: 0)
            tapped = false
        }
        player.stop()
        engine.stop()
        if keepsSession() { return }
        try? AVAudioSession.sharedInstance().setActive(false, options: [.notifyOthersOnDeactivation])
    }

    func speak(_ text: String) {
        voice.speak(AVSpeechUtterance(string: text))
    }

    /// The session, the speaker and, when the app may use it, the microphone.
    /// True when the microphone is open.
    @discardableResult
    private func start(onPcm: @escaping @Sendable (Data) -> Void) -> Bool {
        stop()
        let session = AVAudioSession.sharedInstance()
        do {
            try session.setCategory(.playAndRecord, mode: .voiceChat,
                                    options: [.defaultToSpeaker, .allowBluetooth])
            try session.setActive(true)
        } catch {
            NSLog("HfIntercom: the audio session would not start (%@)", String(describing: type(of: error)))
            return false
        }
        var microphone = false
        if IntercomPermission.granted {
            let input = engine.inputNode
            try? input.setVoiceProcessingEnabled(true)
            let format = input.outputFormat(forBus: 0)
            if format.sampleRate > 0, format.channelCount > 0,
               let converter = AVAudioConverter(from: format, to: wire) {
                let wire = wire
                input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
                    if let pcm = IntercomAudio.resample(buffer, with: converter, to: wire) { onPcm(pcm) }
                }
                tapped = true
                microphone = true
            } else {
                NSLog("HfIntercom: this device gives no microphone input (%.0f Hz, %d channels)",
                      format.sampleRate, Int(format.channelCount))
            }
        } else {
            NSLog("HfIntercom: the microphone is not allowed for Homeframe")
        }
        if !attached {
            engine.attach(player)
            attached = true
        }
        engine.connect(player, to: engine.mainMixerNode, format: speech)
        engine.prepare()
        do {
            try engine.start()
        } catch {
            NSLog("HfIntercom: the audio engine would not start (%@)", (error as NSError).localizedDescription)
            open = true
            stop()
            return false
        }
        open = true
        player.play()
        return microphone
    }

    /// One buffer off the microphone as the wire's PCM16.
    nonisolated static func resample(_ buffer: AVAudioPCMBuffer, with converter: AVAudioConverter,
                                     to wire: AVAudioFormat) -> Data? {
        let ratio = wire.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 64
        guard let out = AVAudioPCMBuffer(pcmFormat: wire, frameCapacity: capacity) else { return nil }
        var fed = false
        var error: NSError?
        let status = converter.convert(to: out, error: &error) { _, state in
            if fed {
                state.pointee = .noDataNow
                return nil
            }
            fed = true
            state.pointee = .haveData
            return buffer
        }
        guard status != .error, out.frameLength > 0, let samples = out.int16ChannelData else { return nil }
        return Data(bytes: samples[0], count: Int(out.frameLength) * 2)
    }
}
