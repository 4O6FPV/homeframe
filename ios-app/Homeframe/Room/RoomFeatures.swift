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
/// intercom's sound, the voice satellite (Voice/) and the admin's remote
/// view (RemoteView/). `RoomModel` owns one as a room's screen and none as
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
    private let askMicrophone: () -> Void
    private var watching: [AnyCancellable] = []

    init(page: PageBridge, alarms: AlarmCenter, intercom: IntercomEngine,
         canIntercom: @escaping () -> Bool, askMicrophone: @escaping () -> Void = {},
         voice: VoiceSatellite? = nil, remote: RemoteView? = nil) {
        self.page = page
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
        alarms.$current.sink { [weak voice] ring in
            if ring != nil { voice?.cancel() }
        }.store(in: &watching)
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
        let intercom = IntercomEngine(
            server: pairing.serverURL, token: pairing.token, sound: IntercomAudio(),
            transport: transport,
            connect: { url, token, onFrame in
                URLSessionIntercomSocket(url: url, token: token, onFrame: onFrame)
            })
        // The sound is one device's: the satellite leaves the audio session
        // alone while an alarm rings or a call is on.
        let othersHaveSound: () -> Bool = { [weak alarms, weak intercom] in
            alarms?.busy == true || intercom?.busy == true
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
        let microphone: VoiceMicrophone
        #if DEBUG
        microphone = fakeMicrophone ? SyntheticMicrophone() : VoiceMicrophoneAudio(keepsSession: othersHaveSound)
        #else
        microphone = VoiceMicrophoneAudio(keepsSession: othersHaveSound)
        #endif
        let speaker = VoicePlayer()
        let voice = VoiceSatellite(
            link: EspServer(loopbackOnly: loopback), microphone: microphone, speaker: speaker, page: page,
            device: VoiceSatellite.Device(
                panelId: pairing.panelId,
                appVersion: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0",
                model: "Apple \(UIDevice.current.model)"),
            port: port,
            permitted: { fakeMicrophone || IntercomPermission.granted },
            askPermission: { done in IntercomPermission.ask(done) })
        speaker.keepsSession = { [weak voice] in othersHaveSound() || voice?.micRunning == true }
        #if DEBUG
        VoiceDebugHooks.attach(voice)
        #endif
        let client = RemoteViewClient(base: pairing.serverURL, token: pairing.token, transport: transport)
        let remote = RemoteView(
            glass: page, page: page, upload: { await client.upload($0) },
            inFront: { UIApplication.shared.applicationState == .active })
        return RoomFeatures(page: page, alarms: alarms, intercom: intercom,
                            canIntercom: { IntercomPermission.granted },
                            askMicrophone: { IntercomPermission.ask { _ in } },
                            voice: voice, remote: remote)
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
        // A room's screen can be called: iOS asks for the microphone once,
        // while the person setting the screen up is still there.
        askMicrophone()
    }

    func stop() {
        alarms.stop()
        intercom.stopAll()
        voice?.shutdown()
        remote?.stop()
    }

    /// A config answer or a report's reply: the alarms, and (in a config
    /// answer only) whether this screen is a voice satellite.
    func heard(_ object: [String: Any]) {
        alarms.heard(object)
        if let served = object["voice"] as? [String: Any] { voice?.follow(VoiceConfig.from(served)) }
    }

    func foregrounded() {
        alarms.foregrounded()
        voice?.foregrounded()
    }

    func backgrounded() {
        alarms.backgrounded()
        voice?.backgrounded()
    }

    /// The directives that are this file's business; true when one was.
    func handle(_ directive: Directive) -> Bool {
        switch directive {
        case .intercom(let call):
            // A call takes the microphone: a voice run gives way first.
            switch IntercomPlan.step(call, liveId: intercom.liveId, recordingId: intercom.recordingId) {
            case .startLive, .startRecording: voice?.cancel()
            default: break
            }
            intercom.follow(call)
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
