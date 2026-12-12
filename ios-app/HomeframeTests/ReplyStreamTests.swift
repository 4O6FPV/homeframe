import AVFoundation
import XCTest
@testable import Homeframe

/// A web server in the test: the body in pieces, a pause between them.
final class SlowServer: URLProtocol {
    struct Answer {
        var status = 200
        var mime = "audio/mpeg"
        var chunks: [Data] = []
        var pauseMs = 20
    }
    nonisolated(unsafe) static var answer = Answer()
    /// How many pieces have been handed over so far.
    nonisolated(unsafe) static var sent = 0
    private var stopped = false

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let answer = Self.answer
        Self.sent = 0
        let response = HTTPURLResponse(url: request.url!, statusCode: answer.status, httpVersion: "HTTP/1.1",
                                       headerFields: ["Content-Type": answer.mime])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        func step(_ index: Int) {
            guard !stopped else { return }
            guard index < answer.chunks.count else {
                client?.urlProtocolDidFinishLoading(self)
                return
            }
            client?.urlProtocol(self, didLoad: answer.chunks[index])
            Self.sent = index + 1
            DispatchQueue.global().asyncAfter(deadline: .now() + .milliseconds(answer.pauseMs)) { step(index + 1) }
        }
        DispatchQueue.global().async { step(0) }
    }

    override func stopLoading() { stopped = true }

    static var configuration: URLSessionConfiguration {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [SlowServer.self]
        return configuration
    }
}

/// The speaker, counted: every piece "sounds" a moment after it is given.
@MainActor
final class FakeReplySink: ReplySink {
    var opens = true
    var format: AVAudioFormat?
    var frames: Int64 = 0
    /// How many of the server's pieces had been sent when the first sound was given.
    var sentAtFirstSound: Int?
    var closed = 0

    func open(_ format: AVAudioFormat) -> Bool {
        self.format = format
        return opens
    }

    func play(_ piece: AVAudioPCMBuffer, played: @escaping @MainActor () -> Void) {
        if sentAtFirstSound == nil { sentAtFirstSound = SlowServer.sent }
        frames += Int64(piece.frameLength)
        Task { @MainActor in played() }
    }

    func close() { closed += 1 }
}

final class ReplyStreamTests: XCTestCase {
    private func pieces(_ data: Data, of size: Int) -> [Data] {
        stride(from: 0, to: data.count, by: size).map { data.subdata(in: $0..<min($0 + size, data.count)) }
    }

    private func mp3() throws -> Data {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: "reply-tone", withExtension: "mp3"))
        return try Data(contentsOf: url)
    }

    func testWhatASoundIsFromItsContentTypeOrItsEnding() {
        XCTAssertEqual(ReplyStreamDecoder.hint(mime: "audio/mpeg", path: "/api/tts_proxy/x"), kAudioFileMP3Type)
        XCTAssertEqual(ReplyStreamDecoder.hint(mime: "audio/x-wav; charset=binary", path: "/x"), kAudioFileWAVEType)
        XCTAssertEqual(ReplyStreamDecoder.hint(mime: "application/octet-stream", path: "/a/b.flac"), kAudioFileFLACType)
        XCTAssertEqual(ReplyStreamDecoder.hint(mime: nil, path: "/a/b.MP3"), kAudioFileMP3Type)
        XCTAssertEqual(ReplyStreamDecoder.hint(mime: "text/html", path: "/"), 0)
    }

    func testAnMp3IsDecodedPieceByPieceAsItArrives() throws {
        let data = try mp3()
        let decoder = ReplyStreamDecoder(hint: kAudioFileMP3Type)
        var firstSoundAt: Int?
        var fed = 0
        decoder.onPcm = { _ in if firstSoundAt == nil { firstSoundAt = fed } }
        for piece in pieces(data, of: 512) {
            fed += piece.count
            XCTAssertTrue(decoder.feed(piece))
        }
        XCTAssertFalse(decoder.failed)
        XCTAssertEqual(decoder.output?.sampleRate, 22_050)
        XCTAssertEqual(decoder.output?.channelCount, 1)
        // Two seconds of sound, give or take the codec's padding.
        XCTAssertEqual(Double(decoder.frames) / 22_050, 2.0, accuracy: 0.15)
        // Sound came out long before the last byte went in.
        XCTAssertLessThan(try XCTUnwrap(firstSoundAt), data.count / 4)
    }

    func testAWavIsDecodedAsItArrivesAndWhatIsNotASoundFails() {
        // A second of the alarm's beeps: 44.1 kHz mono PCM16.
        let wav = AlarmTone.wav(seconds: 1)
        let decoder = ReplyStreamDecoder(hint: kAudioFileWAVEType)
        var loudest: Float = 0
        var soundsBeforeTheEnd = 0
        var feeding = true
        decoder.onPcm = { piece in
            if feeding { soundsBeforeTheEnd += 1 }
            let samples = UnsafeBufferPointer(start: piece.floatChannelData![0], count: Int(piece.frameLength))
            loudest = max(loudest, samples.map { abs($0) }.max() ?? 0)
        }
        let all = pieces(wav, of: 4_096)
        for piece in all.dropLast() { decoder.feed(piece) }
        feeding = false
        decoder.feed(all.last!)
        XCTAssertEqual(decoder.frames, 44_100)
        XCTAssertGreaterThan(soundsBeforeTheEnd, 5)
        XCTAssertEqual(loudest, 0.8, accuracy: 0.05)

        let junk = ReplyStreamDecoder()
        junk.feed(Data("<html><body>Sign in</body></html>".utf8) + Data(count: 8_192))
        XCTAssertEqual(junk.frames, 0)
    }

    @MainActor
    private func run(_ answer: SlowServer.Answer, sink: FakeReplySink) async -> (ReplyStream.End, ReplyStream) {
        SlowServer.answer = answer
        var stream: ReplyStream!
        let end = await withCheckedContinuation { (done: CheckedContinuation<ReplyStream.End, Never>) in
            stream = ReplyStream(sink: sink) { done.resume(returning: $0) }
            stream.start(URL(string: "http://192.0.2.10:8123/api/tts_proxy/reply.mp3")!, timeout: 10,
                         configuration: SlowServer.configuration)
        }
        return (end, stream)
    }

    @MainActor
    func testAReplyStartsPlayingWhileItStillDownloads() async throws {
        let data = try mp3()
        let chunks = pieces(data, of: 512)
        let sink = FakeReplySink()
        let (end, stream) = await run(.init(chunks: chunks, pauseMs: 20), sink: sink)
        XCTAssertEqual(end, .played)
        XCTAssertTrue(stream.beganBeforeTheEnd)
        // The first sound was given when only a few of the pieces had come.
        XCTAssertLessThan(try XCTUnwrap(sink.sentAtFirstSound), chunks.count / 2)
        XCTAssertEqual(Double(sink.frames) / 22_050, 2.0, accuracy: 0.15)
        XCTAssertEqual(sink.format?.sampleRate, 22_050)
        XCTAssertEqual(sink.closed, 1)
    }

    @MainActor
    func testWhatCannotBeStreamedGoesToTheWholeFilePlayerAndAMissingOneFails() async throws {
        // Not decodable in pieces: nothing is heard, and the whole file is handed back.
        let body = Data("ID3 not a sound this parser knows".utf8) + Data(count: 4_000)
        let sink = FakeReplySink()
        let (end, _) = await run(.init(mime: "application/octet-stream", chunks: pieces(body, of: 1_000)), sink: sink)
        XCTAssertEqual(end, .unplayed(body))
        XCTAssertEqual(sink.frames, 0)

        // A device that will not open its speaker for the stream: the whole file, too.
        let mute = FakeReplySink()
        mute.opens = false
        let data = try mp3()
        let (unopened, _) = await run(.init(chunks: pieces(data, of: 2_048), pauseMs: 1), sink: mute)
        XCTAssertEqual(unopened, .unplayed(data))

        let (missing, _) = await run(.init(status: 404, chunks: [Data("no".utf8)]), sink: FakeReplySink())
        XCTAssertEqual(missing, .unplayed(nil))
    }

    @MainActor
    func testTheDevicesSpeakerPlaysPiecesToTheEnd() async throws {
        let sink = EngineReplySink()
        let format = try XCTUnwrap(AVAudioFormat(standardFormatWithSampleRate: 22_050, channels: 1))
        try XCTSkipUnless(sink.open(format), "this machine has no sound output")
        defer { sink.close() }
        let piece = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 2_205))
        piece.frameLength = 2_205
        let played = expectation(description: "both pieces sounded")
        played.expectedFulfillmentCount = 2
        sink.play(piece) { played.fulfill() }
        sink.play(piece) { played.fulfill() }
        await fulfillment(of: [played], timeout: 10)
    }
}
