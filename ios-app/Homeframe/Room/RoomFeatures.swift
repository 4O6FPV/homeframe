import Combine
import Foundation
import UIKit
import WebKit

/// The board's page, for the app to ask and tell: a weak hold on the web view
/// that shows it (`BoardWebView` attaches itself).
@MainActor
final class PageBridge: PageAsking {
    private weak var view: WKWebView?
    /// The page finished loading: what it must be told again.
    var onLoaded: () -> Void = {}

    func attach(_ view: WKWebView) { self.view = view }

    /// The web view that shows the board, for the remote view's picture (RemoteViewGlass.swift).
    var webView: WKWebView? { view }

    func loaded() { onLoaded() }

    /// The script's value; nil with no page, an error, or no answer in three
    /// seconds (a hung page never answers).
    func evaluate(_ script: String) async -> Any? {
        guard let view else { return nil }
        return await withCheckedContinuation { (continuation: CheckedContinuation<Any?, Never>) in
            var answered = false
            func answer(_ value: Any?) {
                guard !answered else { return }
                answered = true
                continuation.resume(returning: value is NSNull ? nil : value)
            }
            view.evaluateJavaScript(script) { value, _ in answer(value) }
            DispatchQueue.main.asyncAfter(
                deadline: .now() + Double(AlarmPolicy.askTimeoutMs) / 1000) { answer(nil) }
        }
    }
}

/// The server's alarm calls, with the device's key (tv-app/tablet AgentClient.kt).
struct AlarmClient: AlarmServing {
    let base: String
    let token: String
    let transport: Transport

    func alarmConfig() async -> [String: Any]? {
        if case .ok(let object) = await AgentClient(base: base, token: token, transport: transport)
            .fetchConfig() { return object }
        return nil
    }

    /// `POST /api/agent/alarms/{id}/snooze|dismiss` with `at`, when it was pressed.
    func alarmAction(id: String, kind: String, at: Int64) async -> Int? {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        guard let name = id.addingPercentEncoding(withAllowedCharacters: allowed),
              let url = URL(string: "\(base)/api/agent/alarms/\(name)/\(kind)"),
              let (_, response) = try? await transport.send(
                Requests.json(url, body: ["at": at], token: token)) else { return nil }
        // A proxy's 502 is a server that is not there, as far as a press is concerned.
        return response.statusCode >= 500 ? nil : response.statusCode
    }
}

/// What a room's screen does beyond showing its board: its alarms, the
/// intercom's sound and camera, the voice satellite and its media player
/// (Voice/), the Music Assistant speaker (Speaker/), the sleep sound (Sleep/) and the admin's remote view (RemoteView/). `RoomModel` owns one as a room's screen and none as
/// someone's own app (the Android app's phone mode starts neither: there the
/// board's page rings and calls by itself, as in any browser).
@MainActor
final class RoomFeatures {
    let page: PageBridge
    let alarms: AlarmCenter
    let intercom: IntercomEngine
    /// The app may use the microphone, so it can hold a call (`intercom` in the report).
    let canIntercom: () -> Bool
    /// The screen as a Home Assistant voice satellite; it runs only while the server says so.
    let voice: VoiceSatellite?
    /// The admin's look at the screen, and its tap.
    let remote: RemoteView?
    /// The front camera in a live call, when the household turned that on.
    let camera: CallCamera?
    /// The device has a front camera (`intercom_camera` in the report).
    let canCallCamera: () -> Bool
    /// Rain, a fan, the sea, through the night.
    let sleep: SleepPlayer?
    /// The screen as a Music Assistant speaker (Sendspin); it runs only while the server says so.
    let speaker: SpeakerPlayer?
    private let askMicrophone: () -> Void
    private var watching: [AnyCancellable] = []
    /// Once a second: the wake word's microphone follows the app's other sounds.
    private var micWatch: Task<Void, Never>?

    init(page: PageBridge, alarms: AlarmCenter, intercom: IntercomEngine,
         canIntercom: @escaping () -> Bool, askMicrophone: @escaping () -> Void = {},
         voice: VoiceSatellite? = nil, remote: RemoteView? = nil,
         camera: CallCamera? = nil, canCallCamera: @escaping () -> Bool = { false },
         sleep: SleepPlayer? = nil, speaker: SpeakerPlayer? = nil) {
        self.page = page
        self.speaker = speaker
        self.camera = camera
        self.canCallCamera = canCallCamera
        self.sleep = sleep
        self.alarms = alarms
        self.intercom = intercom
        self.canIntercom = canIntercom
        self.askMicrophone = askMicrophone
        self.voice = voice
        self.remote = remote
        page.onLoaded = { [weak alarms, weak voice] in
            alarms?.tellPage()
            voice?.tellPageAgain()
        }
        // A call or the app's own alarm ring has the sound: no run starts, and
        // one that is running gives way the moment an alarm starts to ring.
        voice?.blocked = { [weak alarms, weak intercom] in
            alarms?.busy == true || intercom?.busy == true
        }
        voice?.media?.blocked = { [weak alarms, weak intercom] in
            alarms?.busy == true || intercom?.busy == true
        }
        alarms.$current.sink { [weak voice] ring in
            if ring != nil {
                voice?.cancel()
                voice?.media?.stop()
            }
        }.store(in: &watching)
        // The sleep sound dips while the assistant listens or speaks.
        voice?.$state.sink { [weak sleep] state in
            sleep?.duck(state != .idle)
        }.store(in: &watching)
        // The music gives way to the app's other sounds (SpeakerFocus).
        speaker?.holds = { [weak alarms, weak intercom, weak voice] in
            var held: Set<SpeakerFocus.Hold> = []
            if let voice, voice.state != .idle { held.insert(.voice) }
            if voice?.media?.sounding == true { held.insert(.media) }
            if intercom?.busy == true { held.insert(.intercom) }
            if alarms?.busy == true { held.insert(.alarm) }
            return held
        }
    }

    /// The app's own: notifications, the audio session, a real socket.
    static func live(pairing: Pairing, transport: Transport) -> RoomFeatures {
        let page = PageBridge()
        let sounds = AlarmSounds(server: pairing.serverURL)
        let alarms = AlarmCenter(
            store: AlarmStore(), notifier: AlarmNotifications(sounds: sounds),
            sounder: AlarmSounder(sounds: sounds), page: page,
            server: AlarmClient(base: pairing.serverURL, token: pairing.token, transport: transport))
        AlarmNotificationActions.attach(alarms)
        #if DEBUG
        DebugHooks.attach(alarms)
        #endif
        let callSound = IntercomAudio()
        let intercom = IntercomEngine(
            server: pairing.serverURL, token: pairing.token, sound: callSound,
            transport: transport,
            connect: { url, token, onFrame in
                URLSessionIntercomSocket(url: url, token: token, onFrame: onFrame)
            })
        // The music of the screen as a speaker: its own player of the one audio session.
        let speakerSession = AppSpeakerSession()
        let music = SpeakerPlayer.live(panelId: pairing.panelId, session: speakerSession)
        // The sound is one device's: the satellite leaves the audio session
        // alone while an alarm rings, a call is on or the speaker plays music.
        let othersHaveSound: () -> Bool = { [weak alarms, weak intercom, weak music] in
            alarms?.busy == true || intercom?.busy == true || music?.sounding == true
        }
        var fakeMicrophone = false
        var loopback = false
        var port = VoicePolicy.port
        #if DEBUG
        fakeMicrophone = SyntheticMicrophone.wanted
        // `-hf.debug.voiceLoopback YES`: never announced beyond the Mac a simulator runs on.
        loopback = UserDefaults.standard.bool(forKey: "hf.debug.voiceLoopback")
        // `-hf.debug.voicePort 6054`: two simulators on one Mac share its ports.
        if let asked = UInt16(exactly: UserDefaults.standard.integer(forKey: "hf.debug.voicePort")), asked > 1024 {
            port = asked
        }
        #endif
        // The media player and the sleep sound, made below: closing the
        // microphone leaves the session to them too.
        var laterSounds: () -> Bool = { false }
        let micKeeps: () -> Bool = { othersHaveSound() || laterSounds() }
        let microphone: VoiceMicrophone
        #if DEBUG
        microphone = fakeMicrophone ? SyntheticMicrophone() : VoiceMicrophoneAudio(keepsSession: micKeeps)
        #else
        microphone = VoiceMicrophoneAudio(keepsSession: micKeeps)
        #endif
        let speaker = VoicePlayer()
        // What Home Assistant plays on the media player: a player of its own, no time limit.
        let mediaSpeaker = VoicePlayer(limit: nil)
        let media = VoiceMediaPlayer(speaker: mediaSpeaker)
        // Its volume is the replies' and announcements' too, as the tablet's media stream is.
        media.onGain = { [weak speaker] level in speaker?.gain = level }
        speaker.gain = media.level
        let voice = VoiceSatellite(
            link: EspServer(loopbackOnly: loopback), microphone: microphone, speaker: speaker,
            detector: MicroWakeWordDetector.bundled(), media: media,
            page: page,
            device: VoiceSatellite.Device(
                panelId: pairing.panelId,
                appVersion: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0",
                model: "Apple \(UIDevice.current.model)"),
            port: port,
            permitted: { fakeMicrophone || IntercomPermission.granted },
            askPermission: { done in IntercomPermission.ask(done) })
        let sleepOutput = AVSleepOutput()
        let sleep = SleepPlayer(output: sleepOutput, files: SleepSoundFiles(server: pairing.serverURL))
        // One audio session for every sound of the app: none lets it go while another plays.
        speaker.keepsSession = { [weak voice, weak media, weak sleep] in
            othersHaveSound() || voice?.micRunning == true || media?.sounding == true || sleep?.playing == true
        }
        mediaSpeaker.keepsSession = { [weak voice, weak sleep] in
            othersHaveSound() || voice?.micRunning == true || voice?.state != .idle || sleep?.playing == true
        }
        callSound.keepsSession = { [weak sleep, weak music] in sleep?.playing == true || music?.sounding == true }
        speakerSession.othersHaveSound = { [weak alarms, weak intercom, weak voice, weak media, weak sleep] in
            alarms?.busy == true || intercom?.busy == true || voice?.micRunning == true
                || media?.sounding == true || sleep?.playing == true
        }
        let sleepHolds: () -> Bool = { [weak voice, weak media] in
            othersHaveSound() || voice?.micRunning == true || voice?.state != .idle || media?.sounding == true
        }
        sleep.othersHaveSound = sleepHolds
        sleepOutput.othersHaveSound = sleepHolds
        laterSounds = { [weak media, weak sleep] in media?.sounding == true || sleep?.playing == true }
        // The wake word waits while the app plays something of its own (VoiceSatellite `othersSounding`).
        voice.othersSounding = { [weak media, weak sleep, weak music] in
            media?.sounding == true || sleep?.playing == true || music?.sounding == true
        }
        #if DEBUG
        VoiceDebugHooks.attach(voice)
        #endif
        let client = RemoteViewClient(base: pairing.serverURL, token: pairing.token, transport: transport)
        let remote = RemoteView(
            glass: page, page: page, upload: { await client.upload($0) },
            inFront: { UIApplication.shared.applicationState == .active })
        let capture: CallCapture
        #if DEBUG
        capture = TestPictureCapture.wanted ? TestPictureCapture() : FrontCameraCapture()
        #else
        capture = FrontCameraCapture()
        #endif
        let camera = CallCamera(
            server: pairing.serverURL, token: pairing.token, capture: capture, page: page,
            permission: SystemCameraPermission(),
            inFront: { UIApplication.shared.applicationState == .active },
            connect: { url, token, opened, closed in
                URLSessionPictureSocket(url: url, token: token, opened: opened, closed: closed)
            })
        return RoomFeatures(page: page, alarms: alarms, intercom: intercom,
                            canIntercom: { IntercomPermission.granted },
                            askMicrophone: { IntercomPermission.ask { _ in } },
                            voice: voice, remote: remote, camera: camera,
                            canCallCamera: { SystemCameraPermission.available }, sleep: sleep,
                            speaker: music)
    }

    /// For a use: a room's screen gets its features; someone's own app gets
    /// none, and a room's alarms set here before are taken back.
    static func make(use: Use, pairing: Pairing, transport: Transport) -> RoomFeatures? {
        if use == .room { return live(pairing: pairing, transport: transport) }
        forgetAll()
        return nil
    }

    /// Unpaired, or not a room's screen any more: no alarm of the room rings here.
    static func forgetAll() {
        AlarmNotifications().removeAll()
        AlarmStore().clear()
    }

    /// `covered`: the app itself covers the board (black for "off", the waiting face).
    func start(wake: @escaping () -> Void, covered: @escaping () -> Bool = { false }) {
        voice?.onWake = wake
        remote?.onWake = wake
        remote?.covered = { [weak alarms] in covered() || alarms?.busy == true }
        alarms.onWake = wake
        alarms.start()
        // A server that does not serve `speaker` yet: the trial switch decides.
        speaker?.heard(nil)
        // A room's screen can be called: iOS asks for the microphone once,
        // while the person setting the screen up is still there.
        askMicrophone()
        micWatch?.cancel()
        if voice != nil {
            micWatch = Task { [weak self] in
                while !Task.isCancelled {
                    try? await Task.sleep(nanoseconds: 1_000_000_000)
                    guard !Task.isCancelled, let voice = self?.voice else { return }
                    voice.refreshMicrophone()
                }
            }
        }
    }

    func stop() {
        micWatch?.cancel()
        micWatch = nil
        alarms.stop()
        intercom.stopAll()
        camera?.stopAll()
        sleep?.stopNow()
        speaker?.stop()
        voice?.shutdown()
        remote?.stop()
    }

    /// A config answer or a report's reply: the alarms, and (in a config
    /// answer only) whether this screen is a voice satellite.
    func heard(_ object: [String: Any]) {
        alarms.heard(object)
        if let served = object["voice"] as? [String: Any] { voice?.follow(VoiceConfig.from(served)) }
        if let served = object["sleep_sound"] as? [String: Any] { sleep?.follow(SleepSoundConfig.from(served)) }
        if let served = object["speaker"] as? [String: Any] { speaker?.heard(SpeakerConfig.from(served)) }
    }

    func foregrounded() {
        alarms.foregrounded()
        voice?.foregrounded()
        speaker?.foregrounded()
        camera?.refresh()
    }

    func backgrounded() {
        alarms.backgrounded()
        voice?.backgrounded()
        camera?.refresh()
    }

    /// The directives that are this file's business; true when one was.
    func handle(_ directive: Directive) -> Bool {
        switch directive {
        case .intercom(let call):
            // A call takes the microphone: a voice run gives way first.
            switch IntercomPlan.step(call, liveId: intercom.liveId, recordingId: intercom.recordingId) {
            case .startLive, .startRecording:
                voice?.cancel()
                voice?.media?.stop()
            default: break
            }
            intercom.follow(call)
            camera?.follow(call)
            return true
        case .speakerDuck(let seconds):
            speaker?.focus.duck(forMs: seconds * 1000)
            return true
        case .screenshot:
            if let remote { Task { await remote.look() } }
            return true
        case .remoteTap(let x, let y):
            if let remote { Task { await remote.tap(x: x, y: y) } }
            return true
        default:
            return false
        }
    }
}
