import XCTest
@testable import Homeframe

private func range(_ from: Int) -> Data { Data((0..<32).map { UInt8(from + $0) }) }
private func hex(_ s: String) -> Data {
    var out = Data()
    var i = s.startIndex
    while i < s.endIndex {
        let j = s.index(i, offsetBy: 2)
        out.append(UInt8(s[i..<j], radix: 16)!)
        i = j
    }
    return out
}

/// The Noise handshake against the Python `noiseprotocol` library that Music
/// Assistant's Sendspin server (aiosendspin) uses: the vectors the Android
/// app's NoiseTest.kt holds, so both apps and the server agree on the wire.
final class SpeakerNoiseTests: XCTestCase {
    private let serverStatic = range(1)
    private let clientStatic = range(33)
    private let serverEphemeral = range(65)
    private let clientEphemeral = range(97)
    private let prologue = Data(#"{"type":"client/init"}{"type":"server/init"}"#.utf8)
    private let payload1 = Data(#"{"psk_id":"x","psk_category":"sn"}"#.utf8)

    // Made with noiseprotocol 0.3.1 (Noise_KKpsk2_25519_AESGCM_SHA256), the Sentinel PSK.
    private let m1 = hex("64b101b1d0be5a8704bd078f9895001fc03e8e9f9522f188dd128d9846d484666e34496dc391082b306f45e9ed4830cff2bb2abb80fb177448dbca31e3a5dfb0aa4cc119bd1361c7afe8dfeb8df6e4caf0ad")
    private let m2 = hex("244fe3b963e899dd295baffce248d3530f3a9a7479ba063002680ebfe7adad492cd5386bed349e22247662178612c373c7f4")
    private let h = hex("dcd2a930bf1179a0ac4fc42842e58c636ce4ad422c2b7a4035b69cedd1214ec3")
    private let t1 = hex("c918b667987f0750d5070dc8a88c1ff1e993bff9f48ea763a43941da37e571b522bd")
    private let t2 = hex("f47153267f504a2a300eb7c9424e5e263380b438589f38b86b324a22bd4668")

    func testPublicKeysAreX25519s() {
        XCTAssertEqual(hex("07a37cbc142093c8b755dc1b10e86cb426374ad16aa853ed0bdfc0b2b86d1c7c"), Noise.publicKey(serverStatic))
        XCTAssertEqual(hex("5869aff450549732cbaaed5e5df9b30a6da31cb0e5742bad5ad4a1a768f1a67b"), Noise.publicKey(clientStatic))
    }

    func testTheSentinelPskAndItsIdAreTheSpecsConstants() {
        XCTAssertEqual(hex("1b5e24dbc1aed95fc2a5a338a90c05df44bd10f5ec1f4cd66cbf86272767b9d3"), SendspinSession.sentinelPsk)
        XCTAssertEqual("GFsV9tLaSQm9HcFWpKsgYQOr7wFTvNUtkmFwuVz3zoo", SendspinSession.pskId(SendspinSession.sentinelPsk))
    }

    func testTheResponderAnswersTheServersMessage1AsTheReferenceDoes() throws {
        let client = KKpsk2Handshake(initiator: false, localStatic: clientStatic,
                                     remoteStatic: Noise.publicKey(serverStatic), prologue: prologue,
                                     localEphemeral: clientEphemeral)
        XCTAssertEqual(payload1, try client.readMessage1(m1))
        let (message2, transport) = try client.writeMessage2(Data("{}".utf8), psk: SendspinSession.sentinelPsk)
        XCTAssertEqual(m2, message2)
        XCTAssertEqual(h, transport.handshakeHash)
        XCTAssertEqual(Data("\u{0}hello from server".utf8), try transport.receive.decrypt(ad: Data(), t1))
        XCTAssertEqual(t2, try transport.send.encrypt(ad: Data(), Data("\u{0}hi from client".utf8)))
    }

    func testTheInitiatorWritesTheReferencesMessage1AndReadsItsMessage2() throws {
        let server = KKpsk2Handshake(initiator: true, localStatic: serverStatic,
                                     remoteStatic: Noise.publicKey(clientStatic), prologue: prologue,
                                     localEphemeral: serverEphemeral)
        XCTAssertEqual(m1, try server.writeMessage1(payload1))
        let (p2, transport) = try server.readMessage2(m2, psk: SendspinSession.sentinelPsk)
        XCTAssertEqual(Data("{}".utf8), p2)
        XCTAssertEqual(t1, try transport.send.encrypt(ad: Data(), Data("\u{0}hello from server".utf8)))
    }

    func testAWrongPskFailsMessage2AndATamperedMessageFailsAtOnce() throws {
        let server = KKpsk2Handshake(initiator: true, localStatic: serverStatic,
                                     remoteStatic: Noise.publicKey(clientStatic), prologue: prologue,
                                     localEphemeral: serverEphemeral)
        _ = try server.writeMessage1(payload1)
        XCTAssertThrowsError(try server.readMessage2(m2, psk: Data(count: 32)))
        let client = KKpsk2Handshake(initiator: false, localStatic: clientStatic,
                                     remoteStatic: Noise.publicKey(serverStatic), prologue: prologue,
                                     localEphemeral: clientEphemeral)
        var bad = m1
        bad[bad.count - 1] = bad[bad.count - 1] &+ 1
        XCTAssertThrowsError(try client.readMessage1(bad))
    }

    func testTransportNoncesCountUpSoAReplayedMessageFails() throws {
        let client = KKpsk2Handshake(initiator: false, localStatic: clientStatic,
                                     remoteStatic: Noise.publicKey(serverStatic), prologue: prologue,
                                     localEphemeral: clientEphemeral)
        _ = try client.readMessage1(m1)
        let (_, transport) = try client.writeMessage2(Data("{}".utf8), psk: SendspinSession.sentinelPsk)
        _ = try transport.receive.decrypt(ad: Data(), t1)
        XCTAssertThrowsError(try transport.receive.decrypt(ad: Data(), t1))
    }

    func testBase64UrlHasNoPaddingAndRefusesTheStandardAlphabet() {
        XCTAssertEqual("-_8", B64u.encode(Data([0xFB, 0xFF])))
        XCTAssertEqual(Data([0xFB, 0xFF]), B64u.decode("-_8"))
        XCTAssertNil(B64u.decode("+/8="))
    }
}

private final class MemorySendspinStore: SendspinStore {
    let privateKey = range(33)
    let pairingPsk = range(7)
    var saved: [(String, Data)] = []
    func records() -> [(String, Data)] { saved }
    func saveRecord(_ serverId: String, _ psk: Data) { saved.removeAll { $0.0 == serverId }; saved.append((serverId, psk)) }
    func removeRecord(_ serverId: String) { saved.removeAll { $0.0 == serverId } }
    var lastPlaybackServer = ""
    var outputDelayMs = 0
    var volume = 50
    var muted = false
}

private final class RecordingSink: PlayerSink {
    var events: [String] = []
    var chunks: [(Int64, Data)] = []
    func start(_ format: PcmFormat) { events.append("start \(format.sampleRate)") }
    func clear(_ fromServerUs: Int64?) { events.append("clear \(fromServerUs.map(String.init) ?? "nil")") }
    func end() { events.append("end") }
    func chunk(_ serverUs: Int64, _ data: Data) { chunks.append((serverUs, data)) }
    func volume(_ volume: Int, muted: Bool) { events.append("volume \(volume) \(muted)") }
}

/// The server's side, driven by hand, built from the spec and the Noise initiator above.
private final class SpecServer: SendspinWire {
    let psk: Data
    let category: String
    let staticKey = range(1)
    lazy var id = B64u.encode(Noise.publicKey(staticKey))
    var transport: NoiseTransport?
    var texts: [String] = []
    var received: [[String: Any]] = []
    var closed: String?

    init(psk: Data = SendspinSession.sentinelPsk, category: String = "sn") {
        self.psk = psk
        self.category = category
    }

    func sendText(_ text: String) { texts.append(text) }
    func sendBinary(_ data: Data) {
        let plain = try! transport!.receive.decrypt(ad: Data(), data)
        XCTAssertEqual(0, plain.first)
        received.append(SendspinSession.parse(Data(plain.dropFirst()))!)
    }
    func close(_ why: String) { closed = why }

    func text(_ type: String, _ payload: [String: Any]) -> String {
        SendspinSession.json(["type": type, "payload": payload])
    }

    func connect(_ s: SendspinSession) throws {
        s.start()
        let initMsg = SendspinSession.parse(Data(texts.last!.utf8))!
        XCTAssertEqual("client/init", initMsg["type"] as? String)
        let payload = initMsg["payload"] as! [String: Any]
        XCTAssertEqual(Noise.suite, payload["suite"] as? String)
        XCTAssertEqual(1, payload["version"] as? Int)
        let clientKey = B64u.decode(payload["client_id"] as! String)!
        let serverInit = text("server/init", ["server_id": id, "version": 1])
        let hs = KKpsk2Handshake(initiator: true, localStatic: staticKey, remoteStatic: clientKey,
                                 prologue: Data(texts.last!.utf8) + Data(serverInit.utf8))
        let m1 = try hs.writeMessage1(Data(SendspinSession.json([
            "psk_id": SendspinSession.pskId(psk), "psk_category": category]).utf8))
        s.onText(serverInit)
        s.onText(text("noise/handshake", ["data": B64u.encode(m1)]))
        let answer = SendspinSession.parse(Data(texts.last!.utf8))!
        XCTAssertEqual("noise/handshake", answer["type"] as? String)
        let data = B64u.decode((answer["payload"] as! [String: Any])["data"] as! String)!
        let (p2, t) = try hs.readMessage2(data, psk: psk)
        XCTAssertEqual("{}", String(data: p2, encoding: .utf8))
        transport = t
    }

    func send(_ s: SendspinSession, _ type: String, _ payload: [String: Any], at: Int64 = 0) {
        let body = Data(SendspinSession.json(["type": type, "payload": payload]).utf8)
        s.onBinary(try! transport!.send.encrypt(ad: Data(), Data([0]) + body), arrivalUs: at)
    }

    func sendRaw(_ s: SendspinSession, _ plain: Data, at: Int64 = 0) {
        s.onBinary(try! transport!.send.encrypt(ad: Data(), plain), arrivalUs: at)
    }

    func last(_ type: String) -> [String: Any]? {
        received.last { $0["type"] as? String == type }?["payload"] as? [String: Any]
    }

    func count(_ type: String) -> Int { received.filter { $0["type"] as? String == type }.count }
}

/// A whole Sendspin session against a server made of the spec, as the Android
/// app's SendspinSessionTest.kt runs it.
final class SendspinSessionTests: XCTestCase {
    private var clock: Int64 = 1_000_000
    private let store = MemorySendspinStore()
    private let sink = RecordingSink()

    private func session(_ server: SpecServer) -> SendspinSession {
        SendspinSession(store: store, wire: server, player: sink, name: "Living room",
                        deviceInfo: ["manufacturer": "Homeframe"], now: { [unowned self] in self.clock })
    }

    private func activate(_ srv: SpecServer, _ s: SendspinSession, acts: [String] = ["playback"],
                          roles: [String]? = ["player@v1"]) {
        var p: [String: Any] = ["activities": acts]
        if let roles { p["active_roles"] = roles }
        srv.send(s, "server/activate", p)
    }

    /// Answers client/time messages until the burst ends: the server's clock is ours + 5 s.
    private func syncBurst(_ srv: SpecServer, _ s: SendspinSession) {
        s.tick()
        for _ in 0..<SendspinSession.burst {
            let t1 = (srv.last("client/time")!["client_transmitted"] as! NSNumber).int64Value
            clock += 2_000
            srv.send(s, "server/time", ["client_transmitted": t1, "server_received": t1 + 5_001_000,
                                        "server_transmitted": t1 + 5_001_000], at: clock)
        }
    }

    private func ready() throws -> (SpecServer, SendspinSession) {
        let srv = SpecServer()
        let s = session(srv)
        try srv.connect(s)
        srv.send(s, "server/hello", ["name": "Music Assistant"])
        activate(srv, s)
        syncBurst(srv, s)
        return (srv, s)
    }

    private func audio(_ ts: Int64, _ body: [UInt8]) -> Data {
        var d = Data([4])
        for i in (0..<8).reversed() { d.append(UInt8(truncatingIfNeeded: ts >> (8 * Int64(i)))) }
        d.append(contentsOf: [0, 3, 0xD0, 0x90]) // 250000, as the spec's other field
        d.append(contentsOf: body)
        return d
    }

    private let pcmStart: [String: Any] = ["player": ["codec": "pcm", "sample_rate": 48000, "channels": 2, "bit_depth": 16]]

    func testHelloOffersOnePcmPlayerThePairingPskMethodAndGuestAccess() throws {
        let srv = SpecServer()
        let s = session(srv)
        try srv.connect(s)
        XCTAssertEqual(.connecting, s.state)
        srv.send(s, "server/hello", ["name": "Music Assistant"])
        let hello = srv.last("client/hello")!
        XCTAssertEqual("Living room", hello["name"] as? String)
        XCTAssertEqual(["player@v1"], hello["supported_roles"] as? [String])
        let support = hello["player@v1_support"] as! [String: Any]
        let format = (support["supported_formats"] as! [[String: Any]]).first!
        XCTAssertEqual("pcm", format["codec"] as? String)
        XCTAssertEqual(48000, format["sample_rate"] as? Int)
        XCTAssertEqual(true, (hello["unpaired_access"] as! [String: Any])["enabled"] as? Bool)
        XCTAssertNotNil((hello["supported_pair_methods"] as! [String: Any])["pairing_psk"])
        XCTAssertEqual("Homeframe", (hello["device_info"] as! [String: String])["manufacturer"])
        XCTAssertEqual("Music Assistant", s.serverName)
    }

    func testTheFirstStateWaitsForTheClockThenSaysThePlayersLevels() throws {
        let srv = SpecServer()
        let s = session(srv)
        try srv.connect(s)
        srv.send(s, "server/hello", ["name": "MA"])
        activate(srv, s)
        XCTAssertNil(srv.last("client/state"))
        syncBurst(srv, s)
        XCTAssertEqual(SendspinSession.burst, srv.count("client/time"))
        let state = srv.last("client/state")!
        XCTAssertEqual(true, state["available"] as? Bool)
        let player = state["player"] as! [String: Any]
        XCTAssertEqual(50, player["volume"] as? Int)
        XCTAssertEqual(0, player["output_delay_ms"] as? Int)
        // The burst's best exchange: server clock ahead by 5 s, the reply 1 ms each way.
        XCTAssertEqual(5_000_000, s.clock.offset, accuracy: 1)
        XCTAssertNotNil(s.clockMap)
        XCTAssertEqual(srv.id, store.lastPlaybackServer)
        XCTAssertEqual(.connected, s.state)
    }

    func testAStreamPlaysItsChunksClearsTakesCommandsAndEnds() throws {
        let (srv, s) = try ready()
        srv.send(s, "stream/start", pcmStart)
        XCTAssertEqual(.playing, s.state)
        srv.sendRaw(s, audio(123_456_789, [1, 2, 3, 4]))
        XCTAssertEqual(123_456_789, sink.chunks.first?.0)
        XCTAssertEqual(Data([1, 2, 3, 4]), sink.chunks.first?.1)
        srv.send(s, "stream/clear", ["server_transmitted": 2, "from_timestamp": 99])
        srv.send(s, "server/command", ["player": ["command": "volume", "volume": 30]])
        XCTAssertEqual(30, store.volume)
        XCTAssertEqual(30, (srv.last("client/state")!["player"] as! [String: Any])["volume"] as? Int)
        srv.send(s, "server/command", ["player": ["command": "mute", "mute": true]])
        XCTAssertTrue(store.muted)
        srv.send(s, "stream/end", ["roles": ["player"]])
        XCTAssertEqual(["volume 50 false", "start 48000", "clear 99", "volume 30 false", "volume 30 true", "end"], sink.events)
        XCTAssertEqual(.connected, s.state)
        XCTAssertNil(srv.closed)
    }

    func testAFragmentedMessageIsPutBackTogether() throws {
        let (srv, s) = try ready()
        srv.send(s, "stream/start", pcmStart)
        let body = [UInt8](audio(42, [0, 1, 2, 3, 4, 5, 6, 7]).dropFirst())
        srv.sendRaw(s, Data([1, 2, 4] + body[0..<10]))
        srv.sendRaw(s, Data([1, 1] + body[10...]))
        XCTAssertEqual(42, sink.chunks.first?.0)
        XCTAssertEqual(8, sink.chunks.first?.1.count)
        // A fragment out of sequence is a protocol error.
        srv.sendRaw(s, Data([1, 1, 9]))
        XCTAssertNotNil(srv.closed)
    }

    func testAFormatItNeverOfferedClosesTheConnection() throws {
        let (srv, s) = try ready()
        srv.send(s, "stream/start", ["player": ["codec": "opus", "sample_rate": 48000, "channels": 2, "bit_depth": 16]])
        XCTAssertNotNil(srv.closed)
        XCTAssertFalse(sink.events.contains("start 48000"))
    }

    func testOnAPairedSessionOnlyPlaybackIsAllowed() throws {
        let longTerm = Data(repeating: 9, count: 32)
        let srv = SpecServer(psk: longTerm, category: "lt")
        store.saved = [(srv.id, longTerm)]
        let s = session(srv)
        try srv.connect(s)
        srv.send(s, "server/hello", ["name": "MA"])
        activate(srv, s, acts: ["pairing"], roles: [])
        XCTAssertEqual("unauthorized", srv.last("client/goodbye")?["reason"] as? String)
        XCTAssertNotNil(srv.closed)
    }

    func testAnUnknownLongTermPskFallsBackToTheSentinel() {
        let srv = SpecServer(psk: Data(repeating: 5, count: 32), category: "lt")
        let s = session(srv)
        // The client answers under the Sentinel, so message 2 does not verify under the
        // PSK the server named (the credential-mismatch signal).
        XCTAssertThrowsError(try srv.connect(s))
        XCTAssertNil(srv.closed)
    }

    func testThePairingPskFlowKeepsARecordAndReHandshakesToIt() throws {
        let srv = SpecServer(psk: store.pairingPsk, category: "pr")
        let s = session(srv)
        try srv.connect(s)
        srv.send(s, "server/hello", ["name": "MA"])
        srv.send(s, "server/activate", ["activities": ["pairing"], "active_roles": [String](),
                                         "pairing": ["method": "pairing_psk"]])
        XCTAssertEqual(1, srv.last("client/pair-init")?["pairing_index"] as? Int)
        let ltPsk = B64u.decode(srv.last("client/pair-finalize")!["long_term_psk"] as! String)!
        XCTAssertTrue(store.saved.isEmpty)
        srv.send(s, "server/pair-finalize", [:])
        XCTAssertEqual(ltPsk, store.saved.first { $0.0 == srv.id }?.1)
        // The re-handshake, inside the old keys, with the old handshake hash as its prologue.
        let hs = KKpsk2Handshake(initiator: true, localStatic: srv.staticKey,
                                 remoteStatic: Noise.publicKey(store.privateKey),
                                 prologue: srv.transport!.handshakeHash)
        let m1 = try hs.writeMessage1(Data(SendspinSession.json([
            "psk_id": SendspinSession.pskId(ltPsk), "psk_category": "lt"]).utf8))
        srv.send(s, "noise/handshake", ["data": B64u.encode(m1)])
        let m2 = B64u.decode(srv.last("noise/handshake")!["data"] as! String)!
        srv.transport = try hs.readMessage2(m2, psk: ltPsk).1
        activate(srv, s)
        syncBurst(srv, s)
        XCTAssertNotNil(srv.last("client/state"))
        XCTAssertNil(srv.closed)
    }

    func testAPairingMethodItDoesNotOfferIsRefusedTheConnectionKept() throws {
        let (srv, s) = try ready()
        srv.send(s, "server/activate", ["activities": ["playback", "pairing"],
                                         "pairing": ["method": "static_pairing_code"]])
        XCTAssertEqual("method_not_supported", srv.last("pair/abort")?["reason"] as? String)
        XCTAssertNil(srv.closed)
    }

    func testCleartextAfterTheHandshakeIsASilentFailure() throws {
        let (srv, s) = try ready()
        s.onText(srv.text("server/hello", [:]))
        XCTAssertNotNil(srv.closed)
        XCTAssertEqual(0, srv.count("client/goodbye"))
    }

    func testALateReplyEndsTheBurstWithoutFeedingTheClock() throws {
        let srv = SpecServer()
        let s = session(srv)
        try srv.connect(s)
        srv.send(s, "server/hello", ["name": "MA"])
        activate(srv, s)
        s.tick()
        clock += SendspinSession.timeReplyTimeoutUs + 1
        s.tick()
        XCTAssertEqual(0, s.clock.count)
        XCTAssertNil(srv.last("client/state"))
    }

    func testTheInitIsSentWithoutEscapedSlashes() {
        let srv = SpecServer()
        session(srv).start()
        XCTAssertTrue(srv.texts.last!.contains("client/init"))
    }
}

/// The player's timeline, the clock filter, the focus rules and the config
/// (the Android app's PlaybackTest.kt).
final class SpeakerPlaybackTests: XCTestCase {
    private let rate = 48_000

    /// `frames` stereo frames whose left sample counts up from `first` (right is its negative).
    private func pcm(_ first: Int, _ frames: Int) -> Data {
        var d = Data(capacity: frames * 4)
        for i in 0..<frames {
            for v in [Int16(first + i), Int16(-(first + i))] {
                let u = UInt16(bitPattern: v)
                d.append(UInt8(u & 0xFF)); d.append(UInt8(u >> 8))
            }
        }
        return d
    }

    private func us(_ frames: Int64) -> Int64 { frames * 1_000_000 / Int64(rate) }

    private func render(_ t: PcmTimeline, _ frames: Int, _ want: Double?) -> ([Int16], Bool) {
        var out = [Int16](repeating: 7, count: frames * 2)
        let any = out.withUnsafeMutableBufferPointer { t.render($0.baseAddress!, frames: frames, want: want) }
        return (out, any)
    }

    func testAudioStartsExactlyWhereTheServersClockSaysSilenceBeforeIt() {
        let t = PcmTimeline()
        let start: Int64 = 10_000_000
        t.add(start, pcm(1, 960))
        // Ten milliseconds before the chunk: all silence, nothing consumed.
        let (silence, any) = render(t, 480, t.position(start - us(480)))
        XCTAssertFalse(any)
        XCTAssertTrue(silence.allSatisfy { $0 == 0 })
        // A block starting 100 frames before it: 100 frames of silence, then 1, 2, 3...
        let (out, played) = render(t, 480, t.position(start - us(100)))
        XCTAssertTrue(played)
        XCTAssertEqual(0, out[99 * 2])
        XCTAssertEqual(1, out[100 * 2])
        XCTAssertEqual(-1, out[100 * 2 + 1])
        XCTAssertEqual(380, out[479 * 2])
        // The next block carries straight on.
        XCTAssertEqual(381, render(t, 480, t.position(start + us(380))).0[0])
        XCTAssertEqual(0, t.corrections)
    }

    func testLateAudioIsDroppedToJoinInSync() {
        let t = PcmTimeline()
        t.add(5_000_000, pcm(1, 960))
        XCTAssertEqual(201, render(t, 480, t.position(5_000_000 + us(200))).0[0])
    }

    func testContiguousChunksJoinEvenWhenTheirMicrosecondsRound() {
        let t = PcmTimeline()
        let start: Int64 = 1_000_000
        t.add(start, pcm(1, 441)) // 441 frames = 9187.5 us
        t.add(start + 9_188, pcm(442, 441))
        let out = render(t, 882, t.position(start)).0
        for i in 0..<882 { XCTAssertEqual(Int16(i + 1), out[i * 2]) }
    }

    func testASmallErrorIsCorrectedOneFrameAtATimeALargeOneAtOnce() {
        let t = PcmTimeline()
        t.add(0, pcm(1, 20_000))
        t.add(us(20_000), pcm(20_001, 10_000))
        _ = render(t, 480, 0) // starts at frame 0: 1..480
        // The output is 2 ms behind the server's clock now: one frame dropped.
        XCTAssertEqual(482, render(t, 480, 480 + 96).0[0])
        XCTAssertEqual(1, t.corrections)
        // Ahead by 2 ms: the cursor's frame plays twice.
        let ahead = render(t, 480, 961 - 96).0
        XCTAssertEqual(ahead[0], ahead[2])
        XCTAssertEqual(2, t.corrections)
        // 100 ms off: a jump straight to where the clock is.
        XCTAssertEqual(10_001, render(t, 480, 10_000).0[0])
        XCTAssertEqual(1, t.snaps)
    }

    func testWithinTheDeadBandNothingIsCorrected() {
        let t = PcmTimeline()
        t.add(0, pcm(1, 4_800))
        _ = render(t, 480, 0)
        XCTAssertEqual(481, render(t, 480, 480 + 10).0[0]) // 0.2 ms
        XCTAssertEqual(0, t.corrections)
    }

    func testAClearFromATimestampKeepsWhatPlaysBeforeIt() {
        let t = PcmTimeline()
        t.add(0, pcm(1, 4_800))
        t.clear(us(1_000))
        XCTAssertEqual(1_000, t.bufferedFrames())
        t.add(us(1_000), pcm(-500, 480))
        let out = render(t, 1_200, 0).0
        XCTAssertEqual(1_000, out[999 * 2])
        XCTAssertEqual(-500, out[1_000 * 2])
        t.clear(nil)
        XCTAssertEqual(0, t.bufferedFrames())
        XCTAssertNil(t.position(0))
    }

    func testAnUnderrunIsSilenceAndPlaybackPicksUpInSync() {
        let t = PcmTimeline()
        t.add(0, pcm(1, 480))
        let (out, any) = render(t, 960, 0)
        XCTAssertTrue(any)
        XCTAssertEqual(0, out[500 * 2])
        XCTAssertEqual(1, t.underruns)
        t.add(us(2_000), pcm(7, 480))
        XCTAssertEqual(107, render(t, 480, 2_000 + 100).0[0])
    }

    func testTheClockFilterFindsTheOffsetAndFollowsDrift() {
        let filter = TimeFilter()
        var local: Int64 = 1_000_000
        let offset: Int64 = 3_000_000
        for i in 0..<200 {
            let drift = Int64(i) * 20 // the server's clock gains 20 us per second here
            filter.add(local, local + offset + drift + 500, local + offset + drift + 600, local + 1_100)
            local += 1_000_000
        }
        let map = ClockMap.of(filter)
        XCTAssertEqual(Double(offset + 200 * 20 + 50), Double(map.serverTime(local) - local), accuracy: 100)
        XCTAssertEqual(Double(local), Double(map.clientTime(map.serverTime(local))), accuracy: 2)
    }

    func testAMeasurementWithNoErrorBoundOrOutOfOrderIsIgnored() {
        let filter = TimeFilter()
        filter.update(measurement: 100, maxError: 0, timeAdded: 10)
        XCTAssertEqual(0, filter.count)
        filter.update(measurement: 100, maxError: 5, timeAdded: 10)
        filter.update(measurement: 200, maxError: 5, timeAdded: 9)
        XCTAssertEqual(1, filter.count)
        XCTAssertEqual(100, filter.offset)
    }

    func testTheMusicGivesWayToTheAppsOtherSounds() {
        XCTAssertEqual(1, SpeakerFocus.level([]))
        XCTAssertEqual(SpeakerFocus.ducked, SpeakerFocus.level([.voice]))
        XCTAssertEqual(0, SpeakerFocus.level([.media, .intercom]))
        XCTAssertEqual(0, SpeakerFocus.level([.alarm]))
        var now: UInt64 = 1_000
        let focus = SpeakerFocus(nowNs: { now })
        XCTAssertEqual(1, focus.level())
        focus.duck(forMs: 3_000)
        XCTAssertEqual(SpeakerFocus.ducked, focus.level())
        focus.set([.intercom])
        XCTAssertEqual(0, focus.level())
        focus.set([])
        now += 3_000_000_001
        XCTAssertEqual(1, focus.level())
    }

    func testTheServersSpeakerDuckIsReadWithinBounds() {
        XCTAssertEqual(.speakerDuck(seconds: 3), Directive.parse(#"{"type":"speaker_duck","seconds":3}"#))
        XCTAssertEqual(.speakerDuck(seconds: 30), Directive.parse(#"{"type":"speaker_duck","seconds":600}"#))
        XCTAssertEqual(.speakerDuck(seconds: 3), Directive.parse(#"{"type":"speaker_duck"}"#))
    }

    func testTheServedSpeakerIsReadAndBadValuesAreDropped() {
        let good = SpeakerConfig.from(["enabled": true, "server_url": "ws://192.0.2.7:8927/sendspin",
                                       "player_name": "Living room"])
        XCTAssertEqual(SpeakerConfig(enabled: true, serverUrl: "ws://192.0.2.7:8927/sendspin", playerName: "Living room"), good)
        let bad = SpeakerConfig.from(["enabled": true, "server_url": "http://x", "player_name": " "])
        XCTAssertEqual(SpeakerConfig(enabled: true, serverUrl: nil, playerName: nil), bad)
        XCTAssertEqual(SpeakerConfig(), SpeakerConfig.from(["enabled": 1]))
    }

    func testTheTrialSwitchSpeaksOnlyWhileTheServerSaysNothing() {
        XCTAssertNil(SpeakerConfig.effective(served: nil, trial: ""))
        XCTAssertEqual(SpeakerConfig(enabled: true), SpeakerConfig.effective(served: nil, trial: "on"))
        XCTAssertEqual(SpeakerConfig(enabled: true, serverUrl: "ws://192.0.2.7:8927/sendspin"),
                       SpeakerConfig.effective(served: nil, trial: "ws://192.0.2.7:8927/sendspin"))
        XCTAssertNil(SpeakerConfig.effective(served: nil, trial: "http://nope"))
        XCTAssertEqual(SpeakerConfig(enabled: false), SpeakerConfig.effective(served: SpeakerConfig(enabled: false), trial: "on"))
    }

    func testPairingRecordsKeepFiveNewestLast() {
        var text = ""
        for i in 1...6 { text = PairingRecords.put(text, "server\(i)", Data(repeating: UInt8(i), count: 32), max: 5) }
        XCTAssertEqual(["server2", "server3", "server4", "server5", "server6"], PairingRecords.parse(text).map(\.0))
        text = PairingRecords.put(text, "server3", Data(repeating: 9, count: 32), max: 5)
        XCTAssertEqual("server3", PairingRecords.parse(text).last?.0)
        XCTAssertEqual(Data(repeating: 9, count: 32), PairingRecords.parse(text).last?.1)
        XCTAssertFalse(PairingRecords.parse(PairingRecords.remove(text, "server4")).contains { $0.0 == "server4" })
    }

    func testTheStoreKeepsItsIdentityAndLevels() {
        let defaults = UserDefaults(suiteName: "speaker-store-test")!
        defaults.removePersistentDomain(forName: "speaker-store-test")
        let secrets = MemorySecrets()
        let store = AppSendspinStore(secrets: secrets, defaults: defaults)
        let key = store.privateKey
        XCTAssertEqual(32, key.count)
        XCTAssertEqual(key, AppSendspinStore(secrets: secrets, defaults: defaults).privateKey)
        XCTAssertEqual(50, store.volume)
        store.volume = 20
        store.muted = true
        XCTAssertEqual(20, AppSendspinStore(secrets: secrets, defaults: defaults).volume)
        XCTAssertTrue(AppSendspinStore(secrets: secrets, defaults: defaults).muted)
        store.saveRecord("a", Data(repeating: 1, count: 32))
        XCTAssertEqual(["a"], AppSendspinStore(secrets: secrets, defaults: defaults).records().map(\.0))
    }

    func testTheReportSaysTheStateAndNeverTooMuch() {
        XCTAssertEqual(["state": "connecting"] as NSDictionary, SpeakerReport(state: "connecting").json as NSDictionary)
        let long = SpeakerReport(state: "connected", server: String(repeating: "m", count: 100), error: nil).json
        XCTAssertEqual(64, (long["server"] as? String)?.count)
        var device = DeviceReport(screenState: "on", brightness: 50, appVersion: "1", touched: false,
                                  appForeground: true)
        XCTAssertNil(device.json["speaker"])
        device.speaker = SpeakerReport(state: "playing", server: "Music Assistant")
        XCTAssertEqual("playing", (device.json["speaker"] as? [String: Any])?["state"] as? String)
    }
}
