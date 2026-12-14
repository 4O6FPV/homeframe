import Foundation
import UIKit

/// `speaker` in the agent config (backend models/panel.py `TabletSpeaker`,
/// as tv-app/tablet speaker/Speaker.kt reads it): whether this screen is a
/// speaker, the name it goes by in Music Assistant and the Sendspin server to
/// dial (nil: look on the network). Off until the server says.
struct SpeakerConfig: Equatable {
    var enabled = false
    var serverUrl: String?
    var playerName: String?

    /// `^wss?://[^\s/?#]+(/[^\s?#]*)?$`
    static func isAddress(_ text: String) -> Bool {
        text.range(of: #"^wss?://[^\s/?#]+(/[^\s?#]*)?$"#, options: .regularExpression) != nil
    }

    static func from(_ o: [String: Any]) -> SpeakerConfig {
        var out = SpeakerConfig()
        out.enabled = Wire.bool(o["enabled"]) ?? false
        out.serverUrl = Wire.string(o["server_url"]).flatMap { isAddress($0) ? $0 : nil }
        out.playerName = Wire.string(o["player_name"]).flatMap { name -> String? in
            let trimmed = String(name.trimmingCharacters(in: .whitespacesAndNewlines).prefix(64))
            return trimmed.isEmpty ? nil : trimmed
        }
        return out
    }

    /// What runs: the server's `speaker` when it sent one (it decides); from a
    /// server that predates it, the trial switch (`-hf.speakerTrial on`, or the
    /// address to dial). Off otherwise.
    static func effective(served: SpeakerConfig?, trial: String) -> SpeakerConfig? {
        if let served { return served }
        if trial == "on" { return SpeakerConfig(enabled: true) }
        if isAddress(trial) { return SpeakerConfig(enabled: true, serverUrl: trial) }
        return nil
    }
}

/// What the report says of the speaker (`speaker`), while it is on.
struct SpeakerReport: Equatable {
    var state: String
    var server: String?
    var error: String?

    var json: [String: Any] {
        var out: [String: Any] = ["state": state]
        if let server { out["server"] = String(server.prefix(64)) }
        if let error { out["error"] = String(error.prefix(120)) }
        return out
    }
}

/// What else in the app is speaking, and how loud the music may be under it
/// (tv-app/tablet speaker/SpeakerFocus.kt). The music keeps its place on the
/// server's timeline throughout (in sync with the other speakers); only its
/// loudness here changes:
///
/// - the voice satellite listening, thinking or replying, Home Assistant
///   playing something on the media player, and the page's own chimes (the
///   server says when: `duck(for:)`): ducked;
/// - an intercom call or message, and an alarm ringing: silent.
///
/// The sleep sound plays over it as it is. Thread-safe: the audio thread reads it.
final class SpeakerFocus {
    static let ducked: Float = 0.2

    enum Hold: CaseIterable {
        case voice, media, intercom, alarm
        var level: Float {
            switch self {
            case .voice, .media: return SpeakerFocus.ducked
            case .intercom, .alarm: return 0
            }
        }
    }

    private let lock = NSLock()
    private var holds: Set<Hold> = []
    private var duckedUntil: UInt64 = 0
    private let nowNs: () -> UInt64

    init(nowNs: @escaping () -> UInt64 = { DispatchTime.now().uptimeNanoseconds }) {
        self.nowNs = nowNs
    }

    func set(_ active: Set<Hold>) {
        lock.lock(); holds = active; lock.unlock()
    }

    /// Ducked for a while: one of the page's chimes (the server's `speaker_duck`).
    func duck(forMs ms: Int) {
        lock.lock(); duckedUntil = nowNs() + UInt64(max(ms, 0)) * 1_000_000; lock.unlock()
    }

    /// The music's gain now (0...1).
    func level() -> Float {
        lock.lock(); defer { lock.unlock() }
        let held = Self.level(holds)
        return nowNs() < duckedUntil ? min(held, Self.ducked) : held
    }

    static func level(_ active: Set<Hold>) -> Float {
        active.map(\.level).min() ?? 1
    }
}

/// The client's identity, pairing records and player settings: the keys in the
/// keychain, the levels in the app's defaults.
final class AppSendspinStore: SendspinStore {
    private let secrets: SecretStore
    private let defaults: UserDefaults
    private let lock = NSLock()
    private var cachedRecords: [(String, Data)]?

    init(secrets: SecretStore, defaults: UserDefaults = .standard) {
        self.secrets = secrets
        self.defaults = defaults
    }

    private func kept(_ key: String, make: () -> Data) -> Data {
        lock.lock(); defer { lock.unlock() }
        if let text = secrets.get(key), let data = B64u.decode(text), data.count == 32 { return data }
        let made = make()
        _ = secrets.set(key, B64u.encode(made))
        return made
    }

    var privateKey: Data { kept("private_key") { Noise.newPrivateKey() } }
    var pairingPsk: Data { kept("pairing_psk") { SendspinSession.randomBytes(32) } }

    func records() -> [(String, Data)] {
        lock.lock(); defer { lock.unlock() }
        if let cachedRecords { return cachedRecords }
        let parsed = PairingRecords.parse(secrets.get("records") ?? "")
        cachedRecords = parsed
        return parsed
    }

    func saveRecord(_ serverId: String, _ psk: Data) {
        lock.lock(); defer { lock.unlock() }
        let text = PairingRecords.put(secrets.get("records") ?? "", serverId, psk, max: SendspinLimits.maxRecords)
        _ = secrets.set("records", text)
        cachedRecords = PairingRecords.parse(text)
    }

    func removeRecord(_ serverId: String) {
        lock.lock(); defer { lock.unlock() }
        let text = PairingRecords.remove(secrets.get("records") ?? "", serverId)
        _ = secrets.set("records", text)
        cachedRecords = PairingRecords.parse(text)
    }

    var lastPlaybackServer: String {
        get { defaults.string(forKey: "hf.speaker.lastPlaybackServer") ?? "" }
        set { defaults.set(newValue, forKey: "hf.speaker.lastPlaybackServer") }
    }
    var outputDelayMs: Int {
        get { defaults.integer(forKey: "hf.speaker.outputDelayMs") }
        set { defaults.set(newValue, forKey: "hf.speaker.outputDelayMs") }
    }
    var volume: Int {
        get { defaults.object(forKey: "hf.speaker.volume") == nil ? 50 : min(max(defaults.integer(forKey: "hf.speaker.volume"), 0), 100) }
        set { defaults.set(newValue, forKey: "hf.speaker.volume") }
    }
    var muted: Bool {
        get { defaults.bool(forKey: "hf.speaker.muted") }
        set { defaults.set(newValue, forKey: "hf.speaker.muted") }
    }
}

/// Pairing records as kept: `serverId=psk` lines, newest last.
enum PairingRecords {
    static func parse(_ text: String) -> [(String, Data)] {
        var out: [(String, Data)] = []
        for line in text.split(separator: "\n") {
            let parts = line.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false)
            guard parts.count == 2, let key = B64u.decode(String(parts[1])), key.count == 32 else { continue }
            let id = String(parts[0])
            out.removeAll { $0.0 == id }
            out.append((id, key))
        }
        return out
    }

    static func put(_ text: String, _ serverId: String, _ psk: Data, max: Int) -> String {
        var all = parse(text).filter { $0.0 != serverId }
        all.append((serverId, psk))
        // At capacity the oldest goes (a pairing never fails for lack of room).
        if all.count > max { all.removeFirst(all.count - max) }
        return join(all)
    }

    static func remove(_ text: String, _ serverId: String) -> String {
        join(parse(text).filter { $0.0 != serverId })
    }

    private static func join(_ all: [(String, Data)]) -> String {
        all.map { "\($0.0)=\(B64u.encode($0.1))" }.joined(separator: "\n")
    }
}

/// The device as a speaker for Music Assistant (docs/IPAD-APP.md, "A Music
/// Assistant speaker"): a Sendspin player, connected while the served
/// `speaker` says on, playing in sync with the house's other speakers. Its
/// music gives way to the app's other sounds (`SpeakerFocus`).
@MainActor
final class SpeakerPlayer {
    /// The pieces that touch the world, for the tests to replace.
    struct Parts {
        var store: SendspinStore
        var session: SpeakerSession
        var finder: () -> SendspinFinding
        var silent: Bool
    }

    let focus: SpeakerFocus
    private let parts: Parts
    private let panelId: String
    private let deviceInfo: [String: String]
    private let trial: String
    private var served: SpeakerConfig?
    private(set) var running: SpeakerConfig?
    private var client: SendspinClient?
    private var audio: SyncAudio?
    /// Who else has sound now, read every quarter second while the speaker is on.
    var holds: () -> Set<SpeakerFocus.Hold> = { [] }
    private var watch: Timer?

    init(panelId: String, deviceInfo: [String: String], parts: Parts, trial: String = "",
         focus: SpeakerFocus = SpeakerFocus()) {
        self.panelId = panelId
        self.deviceInfo = deviceInfo
        self.parts = parts
        self.trial = trial
        self.focus = focus
    }

    var on: Bool { running != nil }

    /// The music is coming out (or a stream is open): the app keeps the audio session for it.
    var sounding: Bool { audio?.streaming == true }

    /// The config's `speaker`, when it carried one; nil: an older server (the trial switch speaks).
    func heard(_ served: SpeakerConfig?) {
        if let served { self.served = served }
        follow(SpeakerConfig.effective(served: self.served, trial: trial))
    }

    func follow(_ cfg: SpeakerConfig?) {
        let want = cfg?.enabled == true ? cfg : nil
        if want == running { return }
        stop()
        guard let want else { return }
        let store = parts.store
        let name = want.playerName ?? "Homeframe \(panelId.isEmpty ? "screen" : panelId)"
        let info = deviceInfo
        let focus = self.focus
        var clientRef: SendspinClient?
        let sink = SyncAudio(clock: { clientRef?.session?.clockMap }, outputDelayMs: { store.outputDelayMs },
                             focus: { focus.level() }, session: parts.session, silent: parts.silent)
        let c = SendspinClient(url: want.serverUrl, finder: parts.finder()) { wire in
            SendspinSession(store: store, wire: wire, player: sink, name: name, deviceInfo: info,
                            now: { MonoClock.nowUs() }, log: { NSLog("HfSpeaker: %@", $0) })
        }
        clientRef = c
        audio = sink
        client = c
        running = want
        c.start()
        startWatching()
        NSLog("HfSpeaker: speaker on%@", want.serverUrl == nil ? " (looking for Music Assistant)" : "")
    }

    func stop() {
        guard running != nil else { return }
        watch?.invalidate()
        watch = nil
        client?.stop()
        client = nil
        audio?.end()
        audio = nil
        running = nil
        NSLog("HfSpeaker: speaker off")
    }

    /// `speaker` in the report, while it is on.
    var report: SpeakerReport? {
        guard let client else { return nil }
        let status = client.status()
        let state: String
        switch status.state {
        case nil, .connecting?: state = "connecting"
        case .playing?: state = audio?.playing == true ? "playing" : "connected"
        case .connected?: state = "connected"
        }
        return SpeakerReport(state: state, server: status.server,
                             error: state == "connecting" ? status.error : nil)
    }

    /// Back in front: a connection waiting to retry tries at once.
    func foregrounded() { client?.nudge() }

    private func startWatching() {
        focus.set(holds())
        let timer = Timer(timeInterval: 0.25, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                self.focus.set(self.holds())
            }
        }
        RunLoop.main.add(timer, forMode: .common)
        watch = timer
    }

    /// The app's own: the keychain, the shared audio session, Bonjour.
    static func live(panelId: String, session: SpeakerSession) -> SpeakerPlayer {
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0"
        var silent = false
        // A launch argument, for a server that does not serve `speaker` yet.
        let trial = UserDefaults.standard.string(forKey: "hf.speakerTrial") ?? ""
        #if DEBUG
        silent = UserDefaults.standard.bool(forKey: "hf.debug.silent")
        #endif
        return SpeakerPlayer(
            panelId: panelId,
            deviceInfo: ["product_name": "Apple \(UIDevice.current.model)", "manufacturer": "Homeframe",
                         "software_version": version],
            parts: Parts(store: AppSendspinStore(secrets: KeychainSecrets.forThisBuild(service: "app.homeframe.speaker")),
                         session: session, finder: { BonjourSendspinFinder() }, silent: silent),
            trial: trial)
    }
}
