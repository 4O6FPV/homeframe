import Foundation

/// The listening socket Home Assistant connects to; the app's is `EspServer`
/// (Network.framework), the tests' is a list of what was sent.
@MainActor
protocol EspLink: AnyObject {
    /// A message from the connected client.
    var onMessage: (EspMessage) -> Void { get set }
    /// A client connected (true) or the one there went away (false).
    var onClient: (Bool) -> Void { get set }
    /// The socket could not listen; why, in a few words for the report.
    var onFailed: (String) -> Void { get set }
    /// Listen on `port` and announce `name` as an ESPHome device with these TXT records.
    func start(name: String, port: UInt16, txt: [String: String])
    func send(_ message: EspMessage)
    func dropClient()
    func stop()
}

/// The microphone, behind a protocol so everything after it runs in tests on
/// made-up sound: 16 kHz mono PCM16, in chunks, off the main thread.
@MainActor
protocol VoiceMicrophone: AnyObject {
    /// False when it would not open (no permission, no input on this device).
    func start(onPcm: @escaping @Sendable (Data) -> Void) -> Bool
    func stop()
}

enum VoiceSound {
    /// "Go ahead": played before the microphone opens.
    case wake
    /// The run failed.
    case error
}

/// What the satellite plays.
@MainActor
protocol VoiceSpeaker: AnyObject {
    /// The addresses one after the other (a reply; a chime and an
    /// announcement); `done` once, true when they played to the end.
    func play(_ urls: [String], done: @escaping @MainActor (Bool) -> Void)
    func chime(_ sound: VoiceSound, done: @escaping @MainActor () -> Void)
    /// A finished timer rings until told to stop.
    func ring(_ on: Bool)
    /// Stop whatever plays; its `done` is not called.
    func stop()
}

/// **The wake-word seam.** The app's detector is `MicroWakeWordDetector`
/// (Voice/WakeWord/): the Android app's microWakeWord models and front end,
/// run on the device. With a detector the satellite keeps the microphone
/// open while it is in front, connected and nothing else of the app's
/// sounds, hands every chunk to `heard(in:)`, and starts a run with the
/// phrase it returns, exactly as a tap does (`VoiceSatellite.heard`).
/// The satellite calls a detector only on its own serial queue
/// (`VoiceSatellite.wakeQueue`), never on the main thread: the models run
/// there, and only a phrase heard comes back to the main actor.
/// Without one it is tap-to-talk and the microphone is closed except during a run.
protocol WakeWordDetecting: AnyObject {
    /// The wake words there is a model for; Home Assistant's select shows them.
    var words: [EspWakeWord] { get }
    /// Listen for these ids from now on, at the admin's sensitivity
    /// (`WakeSensitivity`; nil is each model's own cutoff).
    func listen(for ids: [String], sensitivity: String?)
    /// The phrase heard in this chunk of 16 kHz mono PCM16, or nil.
    func heard(in pcm: Data) -> String?
}

/// Why a tap on the microphone button started nothing.
enum VoiceHint: Equatable {
    /// Home Assistant has not connected to this device (yet).
    case notConnected
    /// iOS has not allowed the microphone.
    case noMicrophone
    /// A call or an alarm has the sound.
    case busy
    /// Home Assistant's Mute Microphone switch is on.
    case muted
}

enum VoicePolicy {
    /// The ESPHome native API's port, where Home Assistant connects.
    static let port: UInt16 = 6053
    /// The API version spoken (the Android app's): Home Assistant accepts it.
    static let apiMajor: UInt32 = 1
    static let apiMinor: UInt32 = 10
    /// The ESPHome release whose protocol this is, as the Android app says it.
    static let esphomeVersion = "2025.9.0"
    /// Audio kept while Home Assistant has not started the run yet (about 4 s
    /// of 20 ms chunks); the oldest goes first.
    static let maxBuffered = 200
    /// The microphone is never open longer than this for one run, whatever
    /// Home Assistant says or does not say.
    static let listenLimitMs: Int64 = 30_000
    /// A run that has not ended by now is given up.
    static let runLimitMs: Int64 = 5 * 60_000
    /// An error stays on the page this long before idle takes it away (the page's own 4 s).
    static let errorHoldMs: Int64 = 4_000
    /// A hint under the button stays this long.
    static let hintMs: Int64 = 4_000
    /// A timer nobody stops rings this long (the Voice PE's 15 minutes).
    static let maxRingMs: Int64 = 15 * 60_000
    /// Home Assistant's error when speech to text heard no words.
    static let noTextCode = "stt-no-text-recognized"

    /// What `DeviceInfoResponse` offers. Without a media player entity: the
    /// reply and announcements are played from the addresses Home Assistant gives.
    static let features = EspVoiceFeature.voiceAssistant | EspVoiceFeature.apiAudio
        | EspVoiceFeature.timers | EspVoiceFeature.announce | EspVoiceFeature.startConversation

    /// The mDNS TXT records of an ESPHome device (tv-app/tablet voice/Nsd.kt).
    /// No `api_encryption`: plaintext, so Home Assistant asks for no key.
    static func txt(mac: String, friendlyName: String) -> [String: String] {
        ["version": esphomeVersion, "mac": mac.replacingOccurrences(of: ":", with: "").lowercased(),
         "friendly_name": friendlyName, "platform": "HOST", "board": "host", "network": "wifi"]
    }
}

/// A room's screen as a Home Assistant voice satellite, speaking what the
/// Android app's satellite speaks (tv-app/tablet voice/, built from Ava): an
/// ESPHome native API device that Home Assistant connects to, a run asked for
/// with `VoiceAssistantRequest`, the microphone streamed as
/// `VoiceAssistantAudio`, the run's events followed to the reply, which is
/// played from the address Home Assistant gives. Announcements, timers and
/// follow-up questions as on Android. The page hears the same
/// `homeframe-voice` events and draws the same edge light and pill.
///
/// What is different on an iPhone or iPad:
///
/// - **The wake word only in front.** With a detector (`WakeWordDetecting`)
///   the microphone listens for the wake word while the app is in front and
///   Home Assistant is connected, as the tablet's does; iOS gives an app no
///   microphone once it is behind another app or the screen is locked. A
///   tap on the microphone button starts a run too. Without a detector it
///   is tap to talk: the microphone is closed except from the "go ahead"
///   sound to the end of what was said, and never longer than
///   `VoicePolicy.listenLimitMs`.
/// - **Only in front.** iOS closes an app's listening socket soon after it
///   leaves the front, so the satellite stops then and starts again when the
///   app is back. A room's screen under Guided Access is always in front.
/// - **A media player whose volume is the app's own** (`VoiceMediaPlayer`):
///   an app cannot set the device's volume.
/// - **The tablet's two switches** (`VoiceSwitch`): Mute Microphone keeps the
///   microphone closed (a tap says so), Enable Wake Sound plays the "go
///   ahead" sound before a run listens.
@MainActor
final class VoiceSatellite: ObservableObject {
    /// The server turned the satellite on: the microphone button is shown.
    @Published private(set) var offered = false
    /// Home Assistant is connected and listening for runs.
    @Published private(set) var connected = false
    @Published private(set) var state: VoiceState = .idle
    /// A finished timer is ringing.
    @Published private(set) var ringing = false
    @Published private(set) var hint: VoiceHint?
    /// Home Assistant's Mute Microphone switch: the microphone stays closed.
    @Published private(set) var micMuted = false

    struct Device {
        var panelId: String
        var appVersion: String
        /// "Apple iPad", "Apple iPhone".
        var model: String
    }

    private let link: EspLink
    private let microphone: VoiceMicrophone
    private let speaker: VoiceSpeaker
    private let detector: WakeWordDetecting?
    /// Where the detector runs: every `listen` and `heard(in:)`, in order, off the main thread.
    nonisolated static let wakeQueue = DispatchQueue(label: "app.homeframe.voice.wakeword", qos: .userInitiated)
    /// The `media_player` entity; nil leaves Home Assistant no entity at all.
    let media: VoiceMediaPlayer?
    private let page: PageAsking
    private let defaults: UserDefaults
    private let device: Device
    private let port: UInt16
    /// iOS allows the microphone.
    private let permitted: () -> Bool
    /// Ask for it when nobody has answered yet; the answer.
    private let askPermission: (@escaping @MainActor (Bool) -> Void) -> Void
    private let now: () -> Int64
    private let sleep: (Int64) async -> Void
    /// The glass wakes for a run, as for a touch.
    var onWake: () -> Void = {}
    /// A call or the app's own alarm ring has the sound: no run starts.
    var blocked: () -> Bool = { false }
    /// Another of the app's sounds plays (music, the media player, the sleep
    /// sound): the wake word is not listened for meanwhile, so iOS's voice
    /// processing does not turn them down. A tap still starts a run.
    var othersSounding: () -> Bool = { false }
    private var askedForWakeWord = false

    private var config = VoiceConfig()
    private var inFront = true
    private var listening = false
    private var runningName: String?
    private var linkError: String?
    private var clientUp = false
    private var subscribed = false

    // One run.
    private var runId = 0
    private var requested = false
    private var runActive = false
    private var micOpen = false
    /// The microphone is open now (a run is listening).
    private(set) var micRunning = false
    private var buffer: [Data] = []
    private var ttsStreamUrl: String?
    private var ttsPlayed = false
    private var continueConversation = false
    private var text: String?
    private var sentBytes = 0
    private var sentPeak = 0
    private var watchdog: Task<Void, Never>?
    private var pump: Task<Void, Never>?

    // Timers.
    private var pending: [String: VoiceTimer] = [:]
    private var ringingTimer: VoiceTimer?
    private var ringLimit: Task<Void, Never>?

    // The page.
    private var pageState: VoiceState = .idle
    private var pageText: String?
    private var idleAfterError: Task<Void, Never>?
    private var hintGone: Task<Void, Never>?

    init(link: EspLink, microphone: VoiceMicrophone, speaker: VoiceSpeaker,
         detector: WakeWordDetecting? = nil, media: VoiceMediaPlayer? = nil,
         page: PageAsking, defaults: UserDefaults = .standard,
         device: Device, port: UInt16 = VoicePolicy.port,
         permitted: @escaping () -> Bool,
         askPermission: @escaping (@escaping @MainActor (Bool) -> Void) -> Void = { done in
             Task { @MainActor in done(false) }
         },
         now: @escaping () -> Int64 = { Int64(Date().timeIntervalSince1970 * 1000) },
         sleep: @escaping (Int64) async -> Void = { ms in
             try? await Task.sleep(nanoseconds: UInt64(max(ms, 0)) * 1_000_000)
         }) {
        self.link = link
        self.microphone = microphone
        self.speaker = speaker
        self.detector = detector
        self.media = media
        self.page = page
        self.defaults = defaults
        self.device = device
        self.port = port
        self.permitted = permitted
        self.askPermission = askPermission
        self.now = now
        self.sleep = sleep
        micMuted = VoiceSwitch.muteMicrophone.value(in: defaults)
        media?.send = { [weak link] message in link?.send(message) }
        link.onMessage = { [weak self] message in self?.handle(message) }
        link.onClient = { [weak self] up in self?.client(up) }
        link.onFailed = { [weak self] why in
            NSLog("HfVoice: the satellite cannot listen (%@)", why)
            self?.linkError = why
        }
    }

    // MARK: the server's word

    /// The served `voice`, after every config read.
    func follow(_ served: VoiceConfig) {
        config = served
        guard served.enabled else { return shutdown() }
        // Home Assistant knows a device by its name: a new name is a new start.
        if listening, name != runningName { stopListening() }
        offered = true
        listenFor(served.wakeWords, sensitivity: served.sensitivity)
        if inFront { startListening() }
    }

    /// The name Home Assistant finds the device under.
    var name: String { config.deviceName ?? VoiceConfig.defaultName(panelId: device.panelId) }

    /// Home Assistant's id for this satellite, made up once and kept.
    var mac: String {
        if let kept = defaults.string(forKey: "hf.voice.mac"), kept.count == 17 { return kept }
        let made = VoiceConfig.newMac()
        defaults.set(made, forKey: "hf.voice.mac")
        return made
    }

    /// Not a satellite any more: the socket closed, nothing listening.
    func shutdown() {
        let was = offered
        stopListening()
        offered = false
        pending = [:]
        if was { NSLog("HfVoice: voice satellite off") }
    }

    func foregrounded() {
        inFront = true
        if offered { startListening() }
    }

    /// iOS closes a listening socket of an app that is not in front: stop
    /// cleanly now, so Home Assistant sees the device go.
    func backgrounded() {
        inFront = false
        stopListening()
    }

    private func startListening() {
        guard !listening else { return }
        listening = true
        linkError = nil
        runningName = name
        let friendly = VoiceConfig.friendlyName(deviceName: name)
        link.start(name: name, port: port, txt: VoicePolicy.txt(mac: mac, friendlyName: friendly))
        NSLog("HfVoice: voice satellite %@ listening on port %d", name, Int(port))
    }

    private func stopListening() {
        guard listening else { return }
        media?.stop()
        media?.subscribe(false)
        resetAll()
        listening = false
        runningName = nil
        link.stop()
        clientUp = false
        subscribed = false
        connected = false
        syncMicrophone()
    }

    // MARK: Home Assistant

    private func client(_ up: Bool) {
        clientUp = up
        subscribed = false
        connected = false
        NSLog("HfVoice: Home Assistant %@", up ? "connected" : "disconnected")
        media?.subscribe(false)
        resetAll()
        syncMicrophone()
    }

    private var info: EspDeviceInfo {
        EspDeviceInfo(
            name: name, macAddress: mac, esphomeVersion: VoicePolicy.esphomeVersion,
            model: String(device.model.prefix(64)), projectName: "homeframe.ios",
            projectVersion: device.appVersion, manufacturer: "Homeframe",
            friendlyName: VoiceConfig.friendlyName(deviceName: name),
            voiceAssistantFlags: VoicePolicy.features)
    }

    func handle(_ message: EspMessage) {
        switch message {
        case .helloRequest:
            link.send(.helloResponse(major: VoicePolicy.apiMajor, minor: VoicePolicy.apiMinor,
                                     server: "Homeframe \(device.appVersion)", name: name))
        case .authRequest:
            link.send(.authResponse(invalid: false))
        case .disconnectRequest:
            link.send(.disconnectResponse)
            link.dropClient()
        case .pingRequest:
            link.send(.pingResponse)
        case .deviceInfoRequest:
            link.send(.deviceInfoResponse(info))
        case .listEntitiesRequest:
            if let media { link.send(media.entity) }
            VoiceSwitch.allCases.forEach { link.send($0.entity) }
            link.send(.listEntitiesDone)
        case .subscribeStates:
            media?.subscribe(true)
            VoiceSwitch.allCases.forEach { link.send(.switchState(key: $0.rawValue, state: $0.value(in: defaults))) }
        case .switchCommand(let key, let on):
            if let which = VoiceSwitch(rawValue: key) { setSwitch(which, on) }
        case .mediaPlayerCommand(let request):
            media?.handle(request)
        case .subscribeVoiceAssistant(let subscribe):
            subscribed = subscribe
            connected = clientUp && subscribe
            if !subscribe { resetAll() }
            askForWakeWord()
            syncMicrophone()
        case .configurationRequest:
            link.send(configuration)
        case .setConfiguration(let active):
            let known = active.filter { id in detector?.words.contains { $0.id == id } == true }
            if !known.isEmpty { listenFor(known, sensitivity: config.sensitivity) }
        case .announceRequest(let media, _, let preannounce, let startConversation):
            announce(media: media, preannounce: preannounce, startConversation: startConversation)
        case .voiceEvent(let type, let data):
            event(type, data)
        case .timerEvent(let type, let id, let name, let total, let left, let active):
            timer(VoiceTimer.from(type: type, id: id, name: name, total: total, left: left,
                                  active: active, nowMs: now()), type: type)
        default:
            break
        }
    }

    /// The wake words this device has, which are on, and how many may be:
    /// none at all without a detector, and Home Assistant offers no choice.
    private var configuration: EspMessage {
        guard let detector else { return .configurationResponse(available: [], active: [], max: 0) }
        let available = detector.words
        return .configurationResponse(
            available: available,
            active: config.wakeWords.filter { id in available.contains { $0.id == id } }, max: 2)
    }

    /// The wake sound plays before a run listens.
    var wakeSound: Bool { VoiceSwitch.wakeSound.value(in: defaults) }

    /// Home Assistant switched one of the switches: kept, said back, and a
    /// muted microphone closes now (a run that is listening is given up).
    func setSwitch(_ which: VoiceSwitch, _ on: Bool) {
        defaults.set(on, forKey: which.defaultsKey)
        if which == .muteMicrophone {
            micMuted = on
            // Listening now: given up. A reply playing goes on; nothing listens after it.
            if on, state == .listening { cancel() }
            syncMicrophone()
        }
        NSLog("HfVoice: %@ %@", which.objectId, on ? "on" : "off")
        if clientUp { link.send(.switchState(key: which.rawValue, state: on)) }
    }

    // MARK: a run

    /// The microphone button. Starts a run; pressed during one, ends it
    /// ("never mind"); pressed while a timer rings, stops the ringing.
    func talk() {
        if ringingTimer != nil { return stopTimer() }
        if state != .idle || requested { return cancel() }
        guard offered else { return }
        guard connected else { return say(.notConnected) }
        guard !blocked() else { return say(.busy) }
        guard !micMuted else { return say(.muted) }
        guard permitted() else {
            askPermission { [weak self] allowed in
                if allowed { self?.talk() } else { self?.say(.noMicrophone) }
            }
            return
        }
        start(phrase: "", continued: false)
    }

    /// A chunk off the microphone. During a run it goes to Home Assistant; at
    /// rest a wake-word detector, if there is one, listens for its phrase.
    func heard(_ pcm: Data) {
        if state == .listening && micOpen {
            guard runActive else {
                buffer.append(pcm)
                if buffer.count > VoicePolicy.maxBuffered { buffer.removeFirst(buffer.count - VoicePolicy.maxBuffered) }
                return
            }
            flush()
            send(pcm)
        } else if state == .idle, !requested, let detector, connected, !blocked() {
            // The models run on the wake word's queue; only a phrase heard comes back here.
            let box = WakeBox(detector: detector)
            Self.wakeQueue.async { [weak self] in
                guard let phrase = box.detector.heard(in: pcm) else { return }
                Task { @MainActor in self?.woke(phrase) }
            }
        }
    }

    /// The detector's words from now on (those it has a model for, at most two), on its queue.
    private func listenFor(_ ids: [String], sensitivity: String?) {
        guard let detector else { return }
        let known = Array(ids.filter { id in detector.words.contains { $0.id == id } }.prefix(2))
        let box = WakeBox(detector: detector)
        Self.wakeQueue.async { box.detector.listen(for: known, sensitivity: sensitivity) }
    }

    /// The detector handed to its queue, the only place it is used.
    private struct WakeBox: @unchecked Sendable { let detector: WakeWordDetecting }

    /// The detector heard its phrase: a run, as a tap starts one, if nothing
    /// changed while it listened.
    private func woke(_ phrase: String) {
        guard state == .idle, !requested, connected, inFront, !blocked(), !micMuted else { return }
        if ringingTimer != nil { stopTimer() } else { start(phrase: phrase, continued: false) }
    }

    private func flush() {
        let kept = buffer
        buffer = []
        kept.forEach(send)
    }

    private func send(_ pcm: Data) {
        sentBytes += pcm.count
        sentPeak = max(sentPeak, VoiceLevel.peak(pcm))
        link.send(.voiceAudio(pcm, end: false))
    }

    private func start(phrase: String, continued: Bool) {
        resetAll()
        runId += 1
        let id = runId
        text = nil
        requested = true
        micOpen = false
        if !continued {
            onWake()
            Task { _ = await self.page.evaluate(VoiceEvents.wakeScript) }
        }
        set(.listening)
        // Home Assistant starts the run while the "go ahead" sound plays; the
        // microphone opens after it, so the sound is not in what is heard.
        link.send(.voiceRequest(start: true, phrase: phrase))
        if continued || !wakeSound {
            openMicrophone(id)
        } else {
            speaker.chime(.wake) { [weak self] in self?.openMicrophone(id) }
        }
        watchdog = Task { [weak self, sleep] in
            await sleep(VoicePolicy.listenLimitMs)
            guard !Task.isCancelled, let self, self.runId == id else { return }
            if self.state == .listening {
                NSLog("HfVoice: still listening after %d s; the run is given up", Int(VoicePolicy.listenLimitMs / 1000))
                return self.cancel()
            }
            await sleep(VoicePolicy.runLimitMs - VoicePolicy.listenLimitMs)
            guard !Task.isCancelled, self.runId == id else { return }
            NSLog("HfVoice: the run never ended; given up")
            self.cancel()
        }
    }

    private func openMicrophone(_ id: Int) {
        guard runId == id, state == .listening, !micOpen else { return }
        micOpen = true
        syncMicrophone()
        if !micRunning {
            NSLog("HfVoice: the microphone would not open")
            fail(L10n.voiceNoMicrophone)
        }
    }

    /// The wake word needs the microphone: asked for once, when Home
    /// Assistant first connects, if nobody has answered yet (then a tap asks).
    private func askForWakeWord() {
        guard detector != nil, connected, inFront, !permitted(), !askedForWakeWord else { return }
        askedForWakeWord = true
        askPermission { [weak self] allowed in
            if allowed { self?.syncMicrophone() }
        }
    }

    /// Something the microphone depends on changed elsewhere (a sound of the
    /// app's started or stopped, a call or an alarm): open or close it now.
    func refreshMicrophone() { syncMicrophone() }

    /// The microphone is open exactly when something listens to it: a run
    /// that is listening, or a wake-word detector at rest.
    private func syncMicrophone() {
        let streaming = state == .listening && micOpen && !micMuted
        let waking = detector != nil && connected && inFront && permitted() && !blocked() && !micMuted
            && (state != .idle || !othersSounding())
        let wanted = streaming || waking
        if wanted && !micRunning {
            // In order, onto the main actor: a few seconds may wait, never more.
            var made: AsyncStream<Data>.Continuation?
            let stream = AsyncStream<Data>(bufferingPolicy: .bufferingNewest(250)) { made = $0 }
            guard let feed = made else { return }
            guard microphone.start(onPcm: { feed.yield($0) }) else {
                feed.finish()
                return
            }
            micRunning = true
            pump = Task { [weak self] in
                for await pcm in stream {
                    guard let self, !Task.isCancelled else { return }
                    self.heard(pcm)
                }
            }
        } else if !wanted && micRunning {
            micRunning = false
            pump?.cancel()
            pump = nil
            microphone.stop()
        }
    }

    private func event(_ type: Int, _ data: [String: String]) {
        guard requested || runActive else {
            NSLog("HfVoice: an event (%d) with no run", type)
            return
        }
        let id = runId
        switch type {
        case EspVoiceEvent.runStart:
            // From here the microphone's audio may be sent.
            runActive = true
            continueConversation = false
            ttsPlayed = false
            ttsStreamUrl = data["url"]
            set(.listening)
            if micOpen { flush() }
        case EspVoiceEvent.sttVadEnd:
            set(.thinking)
        case EspVoiceEvent.sttEnd:
            if let words = data["text"], !words.trimmingCharacters(in: .whitespaces).isEmpty { text = words }
            set(.thinking, force: true)
        case EspVoiceEvent.intentProgress:
            // A pipeline that streams its reply starts it here.
            if data["tts_start_streaming"] == "1", !ttsPlayed, let url = ttsStreamUrl { reply(url, id) }
        case EspVoiceEvent.intentEnd:
            if data["continue_conversation"] == "1" { continueConversation = true }
        case EspVoiceEvent.ttsStart:
            if let words = data["text"], !words.trimmingCharacters(in: .whitespaces).isEmpty { text = words }
            set(.replying, force: true)
        case EspVoiceEvent.ttsEnd:
            // Not streamed: the whole reply, now.
            if !ttsPlayed, let url = data["url"], !url.isEmpty { reply(url, id) }
        case EspVoiceEvent.runEnd:
            // Without a reply the run ends here; with one, when it has played.
            if !ttsPlayed { finish() }
        case EspVoiceEvent.error:
            let code = data["code"] ?? "unknown"
            NSLog("HfVoice: the run failed (%@)", code)
            fail(code == VoicePolicy.noTextCode ? L10n.voiceNoText : nil)
        default:
            break
        }
    }

    private func reply(_ url: String, _ id: Int) {
        ttsPlayed = true
        speaker.play([url]) { [weak self] _ in
            guard let self, self.runId == id else { return }
            self.finish()
        }
    }

    /// The run failed: said on the page, the error sound, then over.
    private func fail(_ words: String?) {
        let id = runId
        if let words { text = words }
        set(.error, force: true)
        speaker.chime(.error) { [weak self] in
            guard let self, self.runId == id else { return }
            self.finish()
        }
    }

    /// The run is over; a follow-up question listens again at once.
    private func finish() {
        let again = continueConversation
        stopRun(played: true)
        if again && connected && !blocked() && !micMuted { start(phrase: "", continued: true) }
    }

    /// "Never mind", a disconnect, a new run: whatever runs is given up.
    func cancel() {
        resetAll()
    }

    private func stopRun(played: Bool) {
        watchdog?.cancel()
        watchdog = nil
        if sentBytes > 0 {
            NSLog("HfVoice: run sent %d bytes of audio, peak %d%@", sentBytes, sentPeak,
                  sentPeak == 0 ? ": all zeros, Home Assistant heard nothing" : "")
        }
        sentBytes = 0
        sentPeak = 0
        if state == .replying {
            speaker.stop()
            if clientUp { link.send(.announceFinished(success: played)) }
        } else if requested || runActive {
            if clientUp { link.send(.voiceRequest(start: false, phrase: "")) }
        }
        requested = false
        runActive = false
        ttsPlayed = false
        ttsStreamUrl = nil
        continueConversation = false
        micOpen = false
        buffer = []
        runId += 1
        set(.idle)
    }

    private func resetAll() {
        if state == .error || state == .listening { speaker.stop() }
        stopRun(played: false)
        if ringingTimer != nil { stopTimer() }
    }

    // MARK: announcements

    /// Home Assistant plays something here (`assist_satellite.announce`); with
    /// `startConversation` the microphone opens after it for the answer.
    private func announce(media: String, preannounce: String, startConversation: Bool) {
        resetAll()
        guard !blocked() else {
            link.send(.announceFinished(success: false))
            return
        }
        runId += 1
        let id = runId
        text = nil
        set(.replying)
        speaker.play([preannounce, media].filter { !$0.isEmpty }) { [weak self] finished in
            guard let self, self.runId == id else { return }
            self.stopRun(played: finished)
            if startConversation && self.connected && !self.blocked() && !self.micMuted {
                self.start(phrase: "", continued: true)
            }
        }
    }

    // MARK: timers

    private func timer(_ timer: VoiceTimer, type: Int) {
        switch type {
        case EspTimerEvent.started, EspTimerEvent.updated:
            pending[timer.id] = timer
        case EspTimerEvent.cancelled:
            pending[timer.id] = nil
        case EspTimerEvent.finished:
            pending[timer.id] = nil
            let fresh = ringingTimer == nil
            ringingTimer = timer
            ringing = true
            if fresh {
                onWake()
                speaker.ring(true)
                ringLimit?.cancel()
                ringLimit = Task { [weak self, sleep] in
                    await sleep(VoicePolicy.maxRingMs)
                    if !Task.isCancelled { self?.stopTimer() }
                }
            }
        default:
            return
        }
        tellTimers()
    }

    func stopTimer() {
        guard ringingTimer != nil else { return }
        ringLimit?.cancel()
        ringLimit = nil
        ringingTimer = nil
        ringing = false
        speaker.ring(false)
        tellTimers()
    }

    /// Ringing first, then soonest first.
    var timers: [VoiceTimer] {
        VoiceTimer.sorted([ringingTimer].compactMap { $0 } + Array(pending.values))
    }

    private func tellTimers() {
        let script = VoiceEvents.timersScript(timers, nowMs: now())
        Task { _ = await self.page.evaluate(script) }
    }

    // MARK: the page, the button, the report

    private func set(_ next: VoiceState, force: Bool = false) {
        let changed = next != state
        state = next
        if changed {
            syncMicrophone()
            media?.duck(next != .idle)
        }
        if changed || force { tellPage(next, text) }
    }

    private func tellPage(_ next: VoiceState, _ words: String?) {
        idleAfterError?.cancel()
        idleAfterError = nil
        // A run that failed ends at once; idle straight after would wipe the
        // error before it could be read. Anything but idle shows at once.
        if next == .idle && pageState == .error && listening {
            idleAfterError = Task { [weak self, sleep] in
                await sleep(VoicePolicy.errorHoldMs)
                if !Task.isCancelled { self?.showPage(.idle, nil) }
            }
            return
        }
        showPage(next, words)
    }

    private func showPage(_ next: VoiceState, _ words: String?) {
        let shown = next == .idle ? nil : words
        guard next != pageState || shown != pageText else { return }
        pageState = next
        pageText = shown
        let script = VoiceEvents.script(state: next, text: shown, scope: config.scoped)
        Task { _ = await self.page.evaluate(script) }
    }

    /// A page that just loaded is told where a run stands.
    func tellPageAgain() {
        guard pageState != .idle else { return }
        let script = VoiceEvents.script(state: pageState, text: pageText, scope: config.scoped)
        Task { _ = await self.page.evaluate(script) }
    }

    private func say(_ what: VoiceHint) {
        hint = what
        hintGone?.cancel()
        hintGone = Task { [weak self, sleep] in
            await sleep(VoicePolicy.hintMs)
            if !Task.isCancelled { self?.hint = nil }
        }
    }

    /// What the report says of the satellite; nil while it is off.
    var report: VoiceReport? {
        guard offered else { return nil }
        let error: String?
        if let linkError {
            error = linkError
        } else if !permitted() {
            error = "no microphone permission"
        } else if !inFront {
            error = "the app is not in front"
        } else {
            error = nil
        }
        return VoiceReport(state: pageState.rawValue, connected: connected, muted: micMuted, error: error)
    }
}

/// How loud a chunk is: its largest sample, for the run's log line.
enum VoiceLevel {
    static func peak(_ pcm: Data) -> Int {
        var peak = 0
        pcm.withUnsafeBytes { raw in
            let count = raw.count / 2
            for i in 0..<count {
                let sample = Int(Int16(bitPattern: UInt16(raw[2 * i]) | UInt16(raw[2 * i + 1]) << 8))
                peak = max(peak, abs(sample))
            }
        }
        return peak
    }
}
