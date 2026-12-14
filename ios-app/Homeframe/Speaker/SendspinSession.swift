import Foundation
import Security

/// The PCM the app plays: what it lists in `client/hello` and takes in `stream/start`.
struct PcmFormat: Equatable {
    var sampleRate = 48_000
    var channels = 2
    var bitDepth = 16
    var bytesPerFrame: Int { channels * bitDepth / 8 }
}

/// The player's end of a session: the audio output (`SyncAudio`) in the app.
protocol PlayerSink: AnyObject {
    func start(_ format: PcmFormat)
    /// Drop what is buffered; with `fromServerUs`, only what plays at or after it.
    func clear(_ fromServerUs: Int64?)
    func end()
    /// One audio chunk: `serverUs` is when its first frame plays (server clock).
    func chunk(_ serverUs: Int64, _ data: Data)
    /// The server's volume and mute for this player (0...100).
    func volume(_ volume: Int, muted: Bool)
}

/// The socket under a session.
protocol SendspinWire: AnyObject {
    func sendText(_ text: String)
    func sendBinary(_ data: Data)
    func close(_ why: String)
}

/// What the client keeps (Sendspin, "Identities", "Pairing records"): its
/// Curve25519 identity, its pairing PSK, its pairing records (server id to
/// long-term PSK, at most `maxRecords`), and its player settings.
protocol SendspinStore: AnyObject {
    var privateKey: Data { get }
    var pairingPsk: Data { get }
    func records() -> [(String, Data)]
    func saveRecord(_ serverId: String, _ psk: Data)
    func removeRecord(_ serverId: String)
    var lastPlaybackServer: String { get set }
    var outputDelayMs: Int { get set }
    var volume: Int { get set }
    var muted: Bool { get set }
}

enum SendspinLimits {
    static let maxRecords = 5
}

/// How the session stands, for the report and the logs.
enum SpeakerState: String {
    case connecting, connected, playing
}

/// One Sendspin connection, from `client/init` to `client/goodbye`, as a
/// client with the `player@v1` role (github.com/Sendspin/spec, 1.0), as
/// tv-app/tablet speaker/SendspinSession.kt: the cleartext init, the Noise
/// `KKpsk2` handshake (the server initiates), then encrypted JSON and audio.
/// Unpaired access is on, so Music Assistant plays to the device as soon as
/// it connects (its "guest" approval); the pairing-PSK method is offered as
/// the spec requires, and a pairing it runs is kept.
///
/// Not thread-safe: the transport calls it from one queue (`SendspinClient`).
/// Times are the client's monotonic microseconds (`now`).
final class SendspinSession {
    static let format = PcmFormat()
    /// About eight seconds of the PCM above.
    static let bufferCapacity = 1_500_000
    static let requiredLeadTimeMs = 300
    static let minBufferMs = 250
    static let burst = 8
    static let timeReplyTimeoutUs: Int64 = 1_000_000
    static let sentinelPsk = Noise.sha256(Data("sendspin-sentinel-psk-v1".utf8))
    static func pskId(_ psk: Data) -> String { B64u.encode(Noise.sha256(Data("sendspin-psk-id-v1".utf8), psk)) }

    private enum Phase { case initSent, awaitNoise1, awaitHello, awaitActivate, active, closed }
    private enum Category: String, CaseIterable { case longTerm = "lt", pairing = "pr", sentinel = "sn" }

    private let store: SendspinStore
    private let wire: SendspinWire
    private let player: PlayerSink
    private let name: String
    private let deviceInfo: [String: String]
    private let now: () -> Int64
    private let random: () -> Data
    private let ephemeral: () -> Data
    private let log: (String) -> Void

    private var phase = Phase.initSent
    private let publicKey: Data
    let clientId: String
    private var clientInit = Data()
    private var serverInit = Data()
    private(set) var serverId: String?
    private(set) var serverName: String?
    private var serverStatic = Data()
    private var transport: NoiseTransport?
    private var matched = Category.sentinel

    private var activatedOnce = false
    private var activities: Set<String> = []
    private var activeRoles: Set<String> = []
    private var pairingIndex = 0
    private var pendingLongTermPsk: Data?
    private var stateSent = false
    private var streaming = false
    private(set) var playbackState = "stopped"
    private(set) var groupName: String?

    // Fragmented binary messages being put back together.
    private var fragmentType = -1
    private var fragment = Data()

    // Clock synchronization (spec "Clock synchronization").
    let clock = TimeFilter()
    private let clockLock = NSLock()
    private var clockMapValue: ClockMap?
    /// The clock's mapping, for the audio thread.
    var clockMap: ClockMap? {
        clockLock.lock(); defer { clockLock.unlock() }
        return clockMapValue
    }
    private var burstSent = 0
    private var burstT1: Int64 = -1
    private var burstBest: (measurement: Int64, maxError: Int64, at: Int64)?
    private var nextBurstAt: Int64 = 0

    init(store: SendspinStore, wire: SendspinWire, player: PlayerSink, name: String,
         deviceInfo: [String: String] = [:], now: @escaping () -> Int64,
         random: @escaping () -> Data = { SendspinSession.randomBytes(32) },
         ephemeral: @escaping () -> Data = { Noise.newPrivateKey() },
         log: @escaping (String) -> Void = { _ in }) {
        self.store = store
        self.wire = wire
        self.player = player
        self.name = name
        self.deviceInfo = deviceInfo
        self.now = now
        self.random = random
        self.ephemeral = ephemeral
        self.log = log
        publicKey = Noise.publicKey(store.privateKey)
        clientId = B64u.encode(publicKey)
    }

    static func randomBytes(_ n: Int) -> Data {
        var bytes = [UInt8](repeating: 0, count: n)
        _ = SecRandomCopyBytes(kSecRandomDefault, n, &bytes)
        return Data(bytes)
    }

    var state: SpeakerState {
        if phase != .active { return .connecting }
        return streaming ? .playing : .connected
    }

    var playerActive: Bool { phase == .active && activeRoles.contains("player@v1") && activities.contains("playback") }

    // MARK: the cleartext start

    func start() {
        let text = Self.json(["type": "client/init",
                              "payload": ["client_id": clientId, "version": 1, "suite": Noise.suite]])
        clientInit = Data(text.utf8)
        wire.sendText(text)
    }

    /// A text message: only the cleartext handshake is text.
    func onText(_ text: String) {
        guard let msg = Self.parse(Data(text.utf8)) else { return fail("not JSON") }
        let type = Self.str(msg["type"])
        guard let payload = msg["payload"] as? [String: Any] else { return fail("no payload") }
        if phase == .initSent && type == "server/error" {
            return fail("server error: \(Self.str(payload["reason"]) ?? "")")
        } else if phase == .initSent && type == "server/init" {
            guard let id = Self.str(payload["server_id"]) else { return fail("server/init without server_id") }
            let version = Self.int(payload["version"])
            guard version == 1 else { return fail("server speaks core version \(version.map(String.init) ?? "?")") }
            guard let key = B64u.decode(id), key.count == 32, id.count == 43 else { return fail("bad server_id") }
            serverInit = Data(text.utf8)
            serverId = id
            serverStatic = key
            phase = .awaitNoise1
        } else if phase == .awaitNoise1 && type == "noise/handshake" {
            guard let data = Self.str(payload["data"]).flatMap(B64u.decode) else { return fail("bad handshake") }
            guard let answer = handshake(data, prologue: clientInit + serverInit, initial: true) else { return }
            wire.sendText(Self.json(["type": "noise/handshake", "payload": ["data": B64u.encode(answer.0)]]))
            transport = answer.1
            phase = .awaitHello
        } else {
            // Cleartext once encrypted is a silent failure (spec "Failure handling").
            fail("unexpected text \(type ?? "?") in \(phase)")
        }
    }

    /// Reads Noise message 1 and answers it: the PSK the server names, else
    /// (on the first handshake only) the Sentinel. Nil when the handshake failed (closed).
    private func handshake(_ message1: Data, prologue: Data, initial: Bool) -> (Data, NoiseTransport)? {
        let hs = KKpsk2Handshake(initiator: false, localStatic: store.privateKey, remoteStatic: serverStatic,
                                 prologue: prologue, localEphemeral: ephemeral())
        let inner: Data
        do { inner = try hs.readMessage1(message1) } catch {
            fail("message 1: \((error as? NoiseError)?.message ?? "?")"); return nil
        }
        guard let p = Self.parse(inner), let pskId = Self.str(p["psk_id"]),
              let category = Self.str(p["psk_category"]).flatMap(Category.init(rawValue:)) else {
            fail("message 1 payload"); return nil
        }
        var found: Data?
        switch category {
        case .sentinel:
            found = Self.pskId(Self.sentinelPsk) == pskId ? Self.sentinelPsk : nil
        case .pairing:
            found = Self.pskId(store.pairingPsk) == pskId ? store.pairingPsk : nil
        case .longTerm:
            if let (server, psk) = store.records().first(where: { Self.pskId($0.1) == pskId }) {
                // A record is bound to the server it was made with.
                if server != serverId { fail("pairing record for another server"); return nil }
                found = psk
            }
        }
        let psk: Data
        let used: Category
        if let found {
            psk = found; used = category
        } else if initial {
            psk = Self.sentinelPsk; used = .sentinel // the Sentinel fallback
        } else {
            fail("re-handshake to an unknown PSK"); return nil
        }
        do {
            let out = try hs.writeMessage2(Data("{}".utf8), psk: psk)
            matched = used
            log("handshake done (\(used.rawValue))")
            return out
        } catch {
            fail("message 2: \((error as? NoiseError)?.message ?? "?")"); return nil
        }
    }

    // MARK: encrypted messages

    /// A binary message: a Noise transport message (or, before the handshake, a failure).
    func onBinary(_ bytes: Data, arrivalUs: Int64) {
        guard let t = transport else { return fail("binary before the handshake") }
        let plain: Data
        do { plain = try t.receive.decrypt(ad: Data(), bytes) } catch {
            return fail("decrypt: \((error as? NoiseError)?.message ?? "?")")
        }
        let b = [UInt8](plain)
        guard let type = b.first else { return fail("empty message") }
        if type == 1 { return onFragment(b, arrivalUs: arrivalUs) }
        if fragmentType >= 0 { return fail("message inside a fragmented one") }
        dispatch(Int(type), Data(b[1...]), arrivalUs: arrivalUs)
    }

    private func onFragment(_ plain: [UInt8], arrivalUs: Int64) {
        guard plain.count >= 2 else { return fail("fragment without flags") }
        let flags = Int(plain[1])
        if flags & 0xFC != 0 { return fail("fragment flags") }
        let first = flags & 2 != 0
        let last = flags & 1 != 0
        let dataAt: Int
        if first {
            if fragmentType >= 0 { return fail("fragment restarted") }
            guard plain.count >= 3 else { return fail("fragment without type") }
            fragmentType = Int(plain[2])
            if fragmentType == 1 { return fail("fragment of a fragment") }
            fragment = Data()
            dataAt = 3
        } else {
            if fragmentType < 0 { return fail("fragment out of sequence") }
            dataAt = 2
        }
        fragment.append(contentsOf: plain[dataAt...])
        if fragment.count > 4 * 1024 * 1024 { return fail("fragmented message too large") }
        if last {
            let type = fragmentType
            let whole = fragment
            fragmentType = -1
            fragment = Data()
            dispatch(type, whole, arrivalUs: arrivalUs)
        }
    }

    private func dispatch(_ type: Int, _ data: Data, arrivalUs: Int64) {
        switch type {
        case 0:
            guard let msg = Self.parse(data), let kind = Self.str(msg["type"]),
                  let payload = msg["payload"] as? [String: Any] else { return fail("bad JSON message") }
            onJson(kind, payload, arrivalUs: arrivalUs)
        case 4:
            let d = [UInt8](data)
            guard d.count >= 12 else { return fail("short audio chunk") }
            // Audio only while playing (unavailable or not playing: discarded).
            guard playerActive, streaming else { return }
            var ts: Int64 = 0
            for i in 0..<8 { ts = (ts << 8) | Int64(d[i]) }
            player.chunk(ts, Data(d[12...]))
        default:
            break // other roles' binary types: not ours, ignored
        }
    }

    private func onJson(_ type: String, _ p: [String: Any], arrivalUs: Int64) {
        switch phase {
        case .awaitHello:
            guard type == "server/hello" else { return fail("\(type) before server/hello") }
            serverName = Self.str(p["name"]).map { String($0.prefix(64)) }
            sendJson("client/hello", hello())
            phase = .awaitActivate
        case .awaitActivate:
            if type == "server/activate" {
                phase = .active
                activate(p, first: !activatedOnce)
                activatedOnce = true
            } else if !activatedOnce {
                return fail("\(type) before server/activate")
            }
            // else: a re-handshake's leftovers under the old keys, before its activation
        case .active:
            active(type, p, arrivalUs: arrivalUs)
        default:
            return
        }
    }

    private func active(_ type: String, _ p: [String: Any], arrivalUs: Int64) {
        switch type {
        case "server/activate": activate(p, first: false)
        case "server/time": timeReply(p, arrivalUs: arrivalUs)
        case "server/command": command(p)
        case "stream/start":
            if let player = p["player"] as? [String: Any] { streamStart(player) }
        case "stream/clear":
            if roles(p, "player"), streaming { player.clear(Self.int64(p["from_timestamp"])) }
        case "stream/end":
            if roles(p, "player"), streaming {
                streaming = false
                player.end()
            }
        case "group/update":
            playbackState = Self.str(p["playback_state"]) ?? playbackState
            groupName = Self.str(p["group_name"]).map { String($0.prefix(64)) }
        case "server/unpair":
            if matched == .longTerm {
                if let serverId { store.removeRecord(serverId) }
                goodbye("unpaired")
            }
        case "server/pair-finalize":
            if let psk = pendingLongTermPsk {
                if let serverId { store.saveRecord(serverId, psk) }
                pendingLongTermPsk = nil
                log("paired")
            }
        case "pair/abort": pendingLongTermPsk = nil
        case "noise/handshake": rehandshake(p)
        default: break // server/state and anything newer: ignored, as the spec asks
        }
    }

    /// Which roles a `stream/clear` or `stream/end` names: all when it names none.
    private func roles(_ p: [String: Any], _ role: String) -> Bool {
        guard let list = p["roles"] as? [Any] else { return true }
        return list.contains { ($0 as? String) == role }
    }

    private func hello() -> [String: Any] {
        var out: [String: Any] = [
            "name": String((name.isEmpty ? "Homeframe" : name).prefix(64)),
            "supported_roles": ["player@v1"],
            "player@v1_support": [
                "supported_formats": [[
                    "codec": "pcm", "channels": Self.format.channels,
                    "sample_rate": Self.format.sampleRate, "bit_depth": Self.format.bitDepth,
                ]],
                "buffer_capacity": Self.bufferCapacity,
            ] as [String: Any],
            "supported_pair_methods": ["pairing_psk": ["locations": ["operator"]]],
            "unpaired_access": ["enabled": true],
        ]
        if !deviceInfo.isEmpty { out["device_info"] = deviceInfo.mapValues { String($0.prefix(64)) } }
        return out
    }

    private func allowed(_ acts: Set<String>) -> Bool {
        switch matched {
        case .longTerm: return acts.isEmpty || acts == ["playback"]
        // Unpaired access is on: any of [], [pairing], [playback], [playback, pairing].
        default: return acts.allSatisfy { $0 == "playback" || $0 == "pairing" }
        }
    }

    private func activate(_ p: [String: Any], first: Bool) {
        guard let actsList = p["activities"] as? [Any] else { return fail("server/activate without activities") }
        let acts = Set(actsList.compactMap { $0 as? String })
        let sentRoles = (p["active_roles"] as? [Any]).map { Set($0.compactMap { $0 as? String }) }
        if !allowed(acts) { return goodbye("unauthorized") }
        let capable = allowed(acts.union(["playback"]))
        let roles: Set<String>
        if let sentRoles {
            roles = sentRoles
        } else if first || !capable {
            roles = []
        } else {
            roles = activeRoles
        }
        if !roles.isEmpty && !capable { return goodbye("unauthorized") }
        if roles.contains(where: { $0 != "player@v1" }) { return fail("a role this client did not offer: \(roles.sorted())") }
        let hadPlayer = activeRoles.contains("player@v1")
        let hadPlayback = activities.contains("playback")
        activities = acts
        activeRoles = roles
        if (hadPlayer && !roles.contains("player@v1")) || (hadPlayback && !acts.contains("playback")) {
            if streaming { streaming = false; player.end() }
        }
        if acts.contains("playback"), let serverId, store.lastPlaybackServer != serverId {
            store.lastPlaybackServer = serverId
        }
        if first { nextBurstAt = now() }
        if roles.contains("player@v1") && (!hadPlayer || first) { stateSent = false }
        if !roles.isEmpty { maybeSendState() }
        if acts.contains("pairing") { pairing(p) }
    }

    private func pairing(_ p: [String: Any]) {
        pairingIndex += 1
        let method = Self.str((p["pairing"] as? [String: Any])?["method"])
        guard method == "pairing_psk", matched == .pairing else {
            sendJson("pair/abort", ["reason": "method_not_supported"])
            return
        }
        let ltPsk = random()
        pendingLongTermPsk = ltPsk
        sendJson("client/pair-init", ["pairing_index": pairingIndex])
        sendJson("client/pair-finalize", ["long_term_psk": B64u.encode(ltPsk)])
    }

    /// An in-band re-handshake: message 1 encrypted under the old keys, ours answered under them too.
    private func rehandshake(_ p: [String: Any]) {
        guard let t = transport else { return }
        guard let data = Self.str(p["data"]).flatMap(B64u.decode) else { return fail("bad handshake") }
        guard let answer = handshake(data, prologue: t.handshakeHash, initial: false) else { return }
        sendJson("noise/handshake", ["data": B64u.encode(answer.0)])
        transport = answer.1
        pairingIndex = 0
        // The first message under the new keys is a server/activate.
        phase = .awaitActivate
    }

    private func command(_ p: [String: Any]) {
        guard let c = p["player"] as? [String: Any], activeRoles.contains("player@v1") else { return }
        switch Self.str(c["command"]) {
        case "volume":
            guard let v = Self.int(c["volume"]), (0...100).contains(v) else { return fail("volume out of range") }
            store.volume = v
        case "mute":
            guard let m = Self.bool(c["mute"]) else { return }
            store.muted = m
        case "set_output_delay":
            guard canSetDelay else { return }
            guard let d = Self.int(c["output_delay_ms"]), (0...5000).contains(d) else { return fail("delay out of range") }
            store.outputDelayMs = d
        default:
            return
        }
        player.volume(store.volume, muted: store.muted)
        sendState()
    }

    /// A client holding a pairing record lists `set_output_delay` only on a paired session.
    private var canSetDelay: Bool { matched == .longTerm || store.records().isEmpty }

    private func streamStart(_ o: [String: Any]) {
        guard playerActive else { return }
        let f = PcmFormat(sampleRate: Self.int(o["sample_rate"]) ?? 0, channels: Self.int(o["channels"]) ?? 0,
                          bitDepth: Self.int(o["bit_depth"]) ?? 0)
        guard Self.str(o["codec"]) == "pcm", f == Self.format else {
            return fail("a format this client did not offer: \(Self.str(o["codec"]) ?? "?") \(f)")
        }
        // An in-place update of the same format changes nothing.
        if !streaming {
            streaming = true
            player.volume(store.volume, muted: store.muted)
            player.start(f)
        }
    }

    private func maybeSendState() {
        if stateSent || phase != .active || activeRoles.isEmpty { return }
        // A player sends its first state only once the clock is synchronized.
        if activeRoles.contains("player@v1") && clock.count < 1 { return }
        sendState()
    }

    private func sendState() {
        stateSent = true
        var payload: [String: Any] = ["available": true]
        if activeRoles.contains("player@v1") {
            var commands = ["volume", "mute"]
            if canSetDelay { commands.append("set_output_delay") }
            payload["player"] = [
                "volume": store.volume, "muted": store.muted,
                "output_delay_ms": min(max(store.outputDelayMs, 0), 5000),
                "required_lead_time_ms": Self.requiredLeadTimeMs, "min_buffer_ms": Self.minBufferMs,
                "supported_commands": commands,
            ] as [String: Any]
        }
        sendJson("client/state", payload)
    }

    /// The device's own controls moved the player's volume: the server hears it.
    func localVolume(_ volume: Int, muted: Bool) {
        store.volume = min(max(volume, 0), 100)
        store.muted = muted
        player.volume(store.volume, muted: store.muted)
        if stateSent && activeRoles.contains("player@v1") { sendState() }
    }

    // MARK: clock synchronization

    /// Called often (every 100 ms): starts bursts, ends one whose reply is late.
    func tick() {
        guard phase == .active else { return }
        let t = now()
        if burstT1 >= 0 {
            if t - burstT1 > Self.timeReplyTimeoutUs { endBurst(valid: false) }
            return
        }
        if t >= nextBurstAt {
            burstSent = 0
            burstBest = nil
            sendTime()
        }
    }

    private func sendTime() {
        burstT1 = now()
        burstSent += 1
        sendJson("client/time", ["client_transmitted": burstT1])
    }

    private func timeReply(_ p: [String: Any], arrivalUs: Int64) {
        guard let t1 = Self.int64(p["client_transmitted"]), let t2 = Self.int64(p["server_received"]),
              let t3 = Self.int64(p["server_transmitted"]) else { return }
        if t1 != burstT1 { return } // a late reply to a burst that ended
        let measurement = ((t2 - t1) + (t3 - arrivalUs)) / 2
        let maxError = ((arrivalUs - t1) - (t3 - t2)) / 2
        if maxError > 0 && (burstBest == nil || maxError < burstBest!.maxError) {
            burstBest = (measurement, maxError, arrivalUs)
        }
        burstT1 = -1
        if burstSent < Self.burst { sendTime() } else { endBurst(valid: true) }
    }

    private func endBurst(valid: Bool) {
        burstT1 = -1
        if valid, let best = burstBest {
            clock.update(measurement: best.measurement, maxError: best.maxError, timeAdded: best.at)
            let map = ClockMap.of(clock)
            clockLock.lock(); clockMapValue = map; clockLock.unlock()
            maybeSendState()
        }
        // Quick bursts until the filter settles, then every five seconds (at most ten apart).
        nextBurstAt = now() + (clock.count < 5 ? 1_000_000 : 5_000_000)
    }

    // MARK: endings

    func goodbye(_ reason: String) {
        if phase == .closed { return }
        if transport != nil && phase != .awaitNoise1 { sendJson("client/goodbye", ["reason": reason]) }
        close("goodbye: \(reason)")
    }

    /// The connection is gone (closed by either side).
    func closed() {
        if phase == .closed { return }
        phase = .closed
        if streaming { streaming = false; player.end() }
    }

    private func fail(_ why: String) {
        log("closing: \(why)")
        close(why)
    }

    private func close(_ why: String) {
        closed()
        wire.close(why)
    }

    private func sendJson(_ type: String, _ payload: [String: Any]) {
        guard let t = transport else { return }
        let body = Data(Self.json(["type": type, "payload": payload]).utf8)
        guard let sealed = try? t.send.encrypt(ad: Data(), Data([0]) + body) else { return fail("encrypt") }
        wire.sendBinary(sealed)
    }

    // MARK: JSON

    static func json(_ object: [String: Any]) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: object, options: [.withoutEscapingSlashes]),
              let text = String(data: data, encoding: .utf8) else { return "{}" }
        return text
    }

    static func parse(_ data: Data) -> [String: Any]? {
        (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }

    static func str(_ v: Any?) -> String? { v as? String }

    /// A JSON integer (not a string, a boolean or a fraction).
    static func int64(_ v: Any?) -> Int64? {
        guard let n = v as? NSNumber, !(v is String), CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
        let d = n.doubleValue
        guard d.isFinite, d.rounded() == d, abs(d) < 9.2e18 else { return nil }
        return n.int64Value
    }

    static func int(_ v: Any?) -> Int? {
        guard let n = int64(v), n >= Int64(Int32.min), n <= Int64(Int32.max) else { return nil }
        return Int(n)
    }

    static func bool(_ v: Any?) -> Bool? {
        guard let n = v as? NSNumber, CFGetTypeID(n) == CFBooleanGetTypeID() else { return nil }
        return n.boolValue
    }
}
