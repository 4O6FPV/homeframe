import AudioToolbox
import AVFoundation
import Foundation

/// A reply's sound decoded as its bytes arrive, so it can start playing
/// before the download has ended (a long answer streamed by Home Assistant's
/// speech engine starts at its first words).
///
/// Home Assistant's speech server answers no byte ranges, which `AVPlayer`
/// needs; so the bytes are parsed here (`AudioFileStream`: MP3, WAV, FLAC,
/// AAC in ADTS) and decoded to PCM in pieces. A sound this cannot parse is
/// left to the whole-file player (`VoicePlayer`), as before.
final class ReplyStreamDecoder {
    /// Each decoded piece, in `output`'s format.
    var onPcm: (AVAudioPCMBuffer) -> Void = { _ in }
    /// The PCM format of the pieces: known once the sound's header is read.
    private(set) var output: AVAudioFormat?
    private(set) var failed = false
    /// How many frames were decoded so far.
    private(set) var frames: Int64 = 0

    private var stream: AudioFileStreamID?
    private var source: AVAudioFormat?
    private var converter: AVAudioConverter?
    private var cookie: Data?

    /// What a server's content type or an address's ending says the sound is; 0 lets the parser look.
    static func hint(mime: String?, path: String) -> AudioFileTypeID {
        let type = (mime ?? "").lowercased().split(separator: ";").first.map(String.init) ?? ""
        let ending = (path as NSString).pathExtension.lowercased()
        switch (type, ending) {
        case ("audio/mpeg", _), ("audio/mp3", _), (_, "mp3"): return kAudioFileMP3Type
        case ("audio/wav", _), ("audio/x-wav", _), ("audio/wave", _), ("audio/vnd.wave", _), (_, "wav"):
            return kAudioFileWAVEType
        case ("audio/flac", _), ("audio/x-flac", _), (_, "flac"): return kAudioFileFLACType
        case ("audio/aac", _), ("audio/aacp", _), (_, "aac"): return kAudioFileAAC_ADTSType
        default: return 0
        }
    }

    init(hint: AudioFileTypeID = 0) {
        let me = Unmanaged.passUnretained(self).toOpaque()
        let status = AudioFileStreamOpen(
            me,
            { client, _, property, _ in
                Unmanaged<ReplyStreamDecoder>.fromOpaque(client).takeUnretainedValue().property(property)
            },
            { client, bytes, packets, data, descriptions in
                Unmanaged<ReplyStreamDecoder>.fromOpaque(client).takeUnretainedValue()
                    .packets(bytes: Int(bytes), count: Int(packets), data: data, descriptions: descriptions)
            },
            hint, &stream)
        if status != noErr { failed = true }
    }

    deinit {
        if let stream { AudioFileStreamClose(stream) }
    }

    /// The next bytes of the sound. False once it cannot be decoded this way.
    @discardableResult
    func feed(_ data: Data) -> Bool {
        guard !failed, let stream, !data.isEmpty else { return !failed }
        let status = data.withUnsafeBytes { raw in
            AudioFileStreamParseBytes(stream, UInt32(raw.count), raw.baseAddress, [])
        }
        if status != noErr { failed = true }
        return !failed
    }

    private func property(_ id: AudioFileStreamPropertyID) {
        guard let stream, !failed else { return }
        switch id {
        case kAudioFileStreamProperty_DataFormat:
            var format = AudioStreamBasicDescription()
            var size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
            guard AudioFileStreamGetProperty(stream, id, &size, &format) == noErr else { return }
            source = AVAudioFormat(streamDescription: &format)
        case kAudioFileStreamProperty_MagicCookieData:
            var size: UInt32 = 0
            var writable: DarwinBoolean = false
            guard AudioFileStreamGetPropertyInfo(stream, id, &size, &writable) == noErr, size > 0 else { return }
            var bytes = Data(count: Int(size))
            let status = bytes.withUnsafeMutableBytes { AudioFileStreamGetProperty(stream, id, &size, $0.baseAddress!) }
            if status == noErr { cookie = bytes }
        case kAudioFileStreamProperty_ReadyToProducePackets:
            ready()
        default:
            break
        }
    }

    private func ready() {
        guard let source, source.sampleRate > 0, source.channelCount > 0,
              let output = AVAudioFormat(standardFormatWithSampleRate: source.sampleRate,
                                         channels: min(source.channelCount, 2)),
              let converter = AVAudioConverter(from: source, to: output) else {
            failed = true
            return
        }
        if let cookie { converter.magicCookie = cookie }
        self.output = output
        self.converter = converter
    }

    private func packets(bytes: Int, count: Int, data: UnsafeRawPointer,
                         descriptions: UnsafeMutablePointer<AudioStreamPacketDescription>?) {
        guard !failed, let source, let output, let converter, bytes > 0, count > 0 else { return }
        let description = source.streamDescription.pointee
        if description.mFormatID == kAudioFormatLinearPCM {
            pcm(bytes: bytes, data: data, source: source, output: output, converter: converter)
            return
        }
        // Compressed: the packets as they are, with where each starts.
        var maximum = Int(description.mBytesPerPacket)
        if let descriptions {
            maximum = (0..<count).map { Int(descriptions[$0].mDataByteSize) }.max() ?? 0
        }
        guard maximum > 0 else {
            failed = true
            return
        }
        let packed = AVAudioCompressedBuffer(format: source, packetCapacity: AVAudioPacketCount(count),
                                             maximumPacketSize: max(maximum, bytes / count + 1))
        guard Int(packed.byteCapacity) >= bytes else {
            failed = true
            return
        }
        packed.data.copyMemory(from: data, byteCount: bytes)
        packed.byteLength = UInt32(bytes)
        packed.packetCount = AVAudioPacketCount(count)
        if let into = packed.packetDescriptions {
            for i in 0..<count {
                into[i] = descriptions?[i] ?? AudioStreamPacketDescription(
                    mStartOffset: Int64(i * maximum), mVariableFramesInPacket: 0, mDataByteSize: UInt32(maximum))
            }
        }
        let perPacket = description.mFramesPerPacket > 0 ? Int(description.mFramesPerPacket) : 4_608
        var given = false
        // Until the decoder has no more to give for these packets.
        while !failed {
            guard let piece = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: AVAudioFrameCount(count * perPacket)) else {
                failed = true
                return
            }
            var error: NSError?
            let status = converter.convert(to: piece, error: &error) { _, state in
                if given {
                    state.pointee = .noDataNow
                    return nil
                }
                given = true
                state.pointee = .haveData
                return packed
            }
            if status == .error || error != nil {
                failed = true
                return
            }
            if piece.frameLength > 0 { emit(piece) }
            if status != .haveData || piece.frameLength == 0 { return }
        }
    }

    private func pcm(bytes: Int, data: UnsafeRawPointer, source: AVAudioFormat, output: AVAudioFormat,
                     converter: AVAudioConverter) {
        let frame = Int(source.streamDescription.pointee.mBytesPerFrame)
        guard frame > 0, bytes >= frame else { return }
        let count = bytes / frame
        guard let raw = AVAudioPCMBuffer(pcmFormat: source, frameCapacity: AVAudioFrameCount(count)),
              let target = raw.mutableAudioBufferList.pointee.mBuffers.mData,
              let piece = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: AVAudioFrameCount(count)) else {
            failed = true
            return
        }
        target.copyMemory(from: data, byteCount: count * frame)
        raw.frameLength = AVAudioFrameCount(count)
        do {
            try converter.convert(to: piece, from: raw)
        } catch {
            failed = true
            return
        }
        if piece.frameLength > 0 { emit(piece) }
    }

    private func emit(_ piece: AVAudioPCMBuffer) {
        frames += Int64(piece.frameLength)
        onPcm(piece)
    }
}

/// Where a reply's decoded sound goes: the app's is the device's speaker
/// (`EngineReplySink`), the tests' counts what it was given.
@MainActor
protocol ReplySink: AnyObject {
    /// Open for sound in this format. False when the device will not play it.
    func open(_ format: AVAudioFormat) -> Bool
    /// Play this piece after what was given before; `played` once it has sounded.
    func play(_ piece: AVAudioPCMBuffer, played: @escaping @MainActor () -> Void)
    func close()
}

/// The speaker, through an audio engine: pieces are queued on one player and
/// sound one after the other, starting with the first.
@MainActor
final class EngineReplySink: ReplySink {
    private var engine: AVAudioEngine?
    private var node: AVAudioPlayerNode?
    private var held = false
    /// 0...1: the player's volume (the media player's level).
    var volume: Float = 1 {
        didSet { node?.volume = volume }
    }

    /// Held where it is (true), or on again (false); pieces wait meanwhile.
    func pause(_ on: Bool) {
        held = on
        if on { node?.pause() } else { node?.play() }
    }

    func open(_ format: AVAudioFormat) -> Bool {
        close()
        let engine = AVAudioEngine()
        let node = AVAudioPlayerNode()
        engine.attach(node)
        engine.connect(node, to: engine.mainMixerNode, format: format)
        engine.prepare()
        do {
            try engine.start()
        } catch {
            return false
        }
        node.volume = volume
        if !held { node.play() }
        self.engine = engine
        self.node = node
        return true
    }

    func play(_ piece: AVAudioPCMBuffer, played: @escaping @MainActor () -> Void) {
        guard let node else { return }
        node.scheduleBuffer(piece, completionCallbackType: .dataPlayedBack) { _ in
            Task { @MainActor in played() }
        }
    }

    func close() {
        node?.stop()
        engine?.stop()
        node = nil
        engine = nil
    }
}

/// One reply, from its address to the sink, playing as it arrives.
///
/// `done` is called once: `.played` when it sounded to its end, `.failed`
/// when it broke off after it had begun, and `.unplayed(data)` when nothing
/// was heard because this cannot decode it: the whole file, for the
/// whole-file player to try (nil when there is none to try).
@MainActor
final class ReplyStream: NSObject {
    enum End: Equatable {
        case played
        case failed
        case unplayed(Data?)
    }

    /// A reply larger than this is not speech.
    static let maxBytes = 32 * 1024 * 1024

    private let sink: ReplySink
    private let done: @MainActor (End) -> Void
    private var decoder: ReplyStreamDecoder?
    private var task: URLSessionDataTask?
    private var session: URLSession?
    private var whole = Data()
    private var waiting: [AVAudioPCMBuffer] = []
    private var opened = false
    private var streaming = true
    private var queued = 0
    private var sounded = 0
    private var arrived = false
    private var over = false
    /// When the first piece went to the sink, and whether the download had ended by then.
    private(set) var beganBeforeTheEnd = false

    init(sink: ReplySink, done: @escaping @MainActor (End) -> Void) {
        self.sink = sink
        self.done = done
    }

    /// Start fetching and playing. `configuration`: the tests give their own.
    func start(_ url: URL, timeout: TimeInterval, configuration: URLSessionConfiguration = .ephemeral) {
        // Its answers come on the main queue, where the sink lives.
        let session = URLSession(configuration: configuration, delegate: Relay(self), delegateQueue: .main)
        self.session = session
        var request = URLRequest(url: url)
        request.timeoutInterval = timeout
        let task = session.dataTask(with: request)
        self.task = task
        task.resume()
    }

    /// Stop it; `done` is not called.
    func cancel() {
        over = true
        task?.cancel()
        session?.invalidateAndCancel()
        session = nil
        if opened { sink.close() }
        waiting = []
    }

    private func end(_ how: End) {
        guard !over else { return }
        cancel()
        done(how)
    }

    fileprivate func answered(_ response: URLResponse) -> Bool {
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
            end(.unplayed(nil))
            return false
        }
        let decoder = ReplyStreamDecoder(
            hint: ReplyStreamDecoder.hint(mime: response.mimeType, path: response.url?.path ?? ""))
        decoder.onPcm = { [weak self] piece in self?.waiting.append(piece) }
        self.decoder = decoder
        return true
    }

    fileprivate func received(_ data: Data) {
        guard !over else { return }
        whole.append(data)
        guard whole.count <= Self.maxBytes else { return end(sounded > 0 || queued > 0 ? .failed : .unplayed(nil)) }
        guard streaming, let decoder else { return }
        if !decoder.feed(data) {
            // Not a sound this can decode in pieces. Heard nothing yet: the
            // whole file gets its try at the end. Heard some: it broke off.
            streaming = false
            waiting = []
            if queued > 0 { end(.failed) }
            return
        }
        drain()
    }

    private func drain() {
        guard streaming, !waiting.isEmpty, let format = decoder?.output else { return }
        if !opened {
            guard sink.open(format) else {
                streaming = false
                waiting = []
                return
            }
            opened = true
            beganBeforeTheEnd = !arrived
        }
        for piece in waiting {
            queued += 1
            sink.play(piece) { [weak self] in self?.pieceSounded() }
        }
        waiting = []
    }

    private func pieceSounded() {
        sounded += 1
        if arrived, sounded >= queued { end(.played) }
    }

    fileprivate func completed(_ error: Error?) {
        guard !over else { return }
        arrived = true
        if error != nil { return end(queued > 0 ? .failed : .unplayed(nil)) }
        drain()
        if queued == 0 { return end(.unplayed(whole.isEmpty ? nil : whole)) }
        if sounded >= queued { end(.played) }
    }

    /// URLSession keeps its delegate alive; this one does not keep the stream.
    private final class Relay: NSObject, URLSessionDataDelegate {
        weak var stream: ReplyStream?
        init(_ stream: ReplyStream) { self.stream = stream }

        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                        completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
            let stream = stream
            MainActor.assumeIsolated {
                completionHandler(stream?.answered(response) == true ? .allow : .cancel)
            }
        }

        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
            let stream = stream
            MainActor.assumeIsolated { stream?.received(data) }
        }

        func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
            let stream = stream
            MainActor.assumeIsolated { stream?.completed(error) }
        }
    }
}
