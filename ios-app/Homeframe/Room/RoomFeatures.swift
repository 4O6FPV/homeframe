import Foundation
import WebKit

/// The board's page, for the app to ask and tell: a weak hold on the web view
/// that shows it (`BoardWebView` attaches itself).
@MainActor
final class PageBridge: PageAsking {
    private weak var view: WKWebView?
    /// The page finished loading: what it must be told again.
    var onLoaded: () -> Void = {}

    func attach(_ view: WKWebView) { self.view = view }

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

/// What a room's screen does beyond showing its board: its alarms and the
/// intercom's sound. `RoomModel` owns one as a room's screen and none as
/// someone's own app (the Android app's phone mode starts neither: there the
/// board's page rings and calls by itself, as in any browser).
@MainActor
final class RoomFeatures {
    let page: PageBridge
    let alarms: AlarmCenter
    let intercom: IntercomEngine
    /// The app may use the microphone, so it can hold a call (`intercom` in the report).
    let canIntercom: () -> Bool
    private let askMicrophone: () -> Void

    init(page: PageBridge, alarms: AlarmCenter, intercom: IntercomEngine,
         canIntercom: @escaping () -> Bool, askMicrophone: @escaping () -> Void = {}) {
        self.page = page
        self.alarms = alarms
        self.intercom = intercom
        self.canIntercom = canIntercom
        self.askMicrophone = askMicrophone
        page.onLoaded = { [weak alarms] in alarms?.tellPage() }
    }

    /// The app's own: notifications, the audio session, a real socket.
    static func live(pairing: Pairing, transport: Transport) -> RoomFeatures {
        let page = PageBridge()
        let alarms = AlarmCenter(
            store: AlarmStore(), notifier: AlarmNotifications(),
            sounder: AlarmSounder(sounds: AlarmSounds(server: pairing.serverURL)), page: page,
            server: AlarmClient(base: pairing.serverURL, token: pairing.token, transport: transport))
        #if DEBUG
        DebugHooks.attach(alarms)
        #endif
        let intercom = IntercomEngine(
            server: pairing.serverURL, token: pairing.token, sound: IntercomAudio(),
            transport: transport,
            connect: { url, token, onFrame in
                URLSessionIntercomSocket(url: url, token: token, onFrame: onFrame)
            })
        return RoomFeatures(page: page, alarms: alarms, intercom: intercom,
                            canIntercom: { IntercomPermission.granted },
                            askMicrophone: { IntercomPermission.ask { _ in } })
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

    func start(wake: @escaping () -> Void) {
        alarms.onWake = wake
        alarms.start()
        // A room's screen can be called: iOS asks for the microphone once,
        // while the person setting the screen up is still there.
        askMicrophone()
    }

    func stop() {
        alarms.stop()
        intercom.stopAll()
    }

    /// The directives that are this file's business; true when one was.
    func handle(_ directive: Directive) -> Bool {
        if case .intercom(let call) = directive {
            intercom.follow(call)
            return true
        }
        return false
    }
}
