import Foundation

/// The hidden way to the settings: `count` taps inside the top-left `corner`
/// square within `window` seconds, as on the Android app (five taps, 96 points,
/// three seconds). A tap anywhere else starts the count over, so ordinary use of
/// the corner tile never trips it. The glass's own top left, whichever way the
/// language reads: a place somebody was told about, not part of the layout.
struct ExitTapDetector {
    var count = 5
    var window: TimeInterval = 3
    private var taps: [TimeInterval] = []

    static let corner: Double = 96

    mutating func onTap(x: Double, y: Double, at time: TimeInterval,
                        corner: Double = ExitTapDetector.corner) -> Bool {
        if x > corner || y > corner || x < 0 || y < 0 {
            taps.removeAll()
            return false
        }
        taps.append(time)
        taps.removeAll { time - $0 > window }
        if taps.count >= count {
            taps.removeAll()
            return true
        }
        return false
    }
}

/// How long to wait before the next try: doubling from `initial` to `cap`,
/// jittered so a house of screens does not knock on the server in step.
struct Backoff {
    let initial: TimeInterval
    let cap: TimeInterval
    /// A number in 0..<1; the tests pass a fixed one.
    var random: () -> Double = { Double.random(in: 0..<1) }
    private var current: TimeInterval

    init(initial: TimeInterval, cap: TimeInterval) {
        self.initial = initial
        self.cap = cap
        current = initial
    }

    /// Between 75% and 125% of the step, then the step doubles up to the cap.
    mutating func next() -> TimeInterval {
        let step = current
        current = min(current * 2, cap)
        return step * (0.75 + 0.5 * random())
    }

    mutating func reset() { current = initial }
}

/// What `/api/agent/config` (and the report's reply) tells the app. Absent keys
/// change nothing: a reply that does not mention a key must not mean "back to
/// the default" (ENDPOINT-CONTRACT.md).
struct AgentConfig: Equatable {
    var kioskPath = "/panel"
    var heartbeatSeconds = 30
    /// The PIN the hidden settings ask for; nil when the admin set none.
    var exitPin: String?
    /// What the admin made the app: a room's screen or someone's own; nil until said.
    var use: Use?
    /// The house's address away from home, "" for none.
    var publicURL = ""

    func merged(_ object: [String: Any]) -> AgentConfig {
        var out = self
        if let path = object["kiosk_path"] as? String, path.hasPrefix("/") { out.kioskPath = path }
        if let seconds = object["heartbeat_seconds"] as? Int, (5...3600).contains(seconds) {
            out.heartbeatSeconds = seconds
        }
        // A config answer always carries the key (null: no PIN); a report's reply never does.
        if let pin = object["exit_pin"] {
            let text = (pin as? String)?.trimmingCharacters(in: .whitespaces) ?? ""
            out.exitPin = text.isEmpty ? nil : text
        }
        // Its use rides in the config (backend panels/personal.py `summary`), never in a report's reply.
        if let use = Use.parse(object["use"] as? String) { out.use = use }
        if object["public_url"] != nil { out.publicURL = PersonalState.from(object).publicURL }
        return out
    }
}

/// Everything a report says (`POST /api/agent/report`, backend api/agent.py
/// `AgentReport`); `json` is the wire shape. The keys are the Android app's, with
/// `platform: "ios"`, and only what an iPhone or iPad can say truthfully.
/// `lockdown` is Guided Access, the one lock iOS has: `guided_access` while a
/// session holds the device to the app, `none` otherwise. Nothing is said
/// about whether "off" is truly dark.
/// Free storage and uptime are left out on purpose: Apple lets an app read
/// them only for uses that stay on the device.
struct DeviceReport: Equatable {
    var screenState: String
    var brightness: Int
    var appVersion: String
    var touched: Bool
    var appForeground: Bool
    /// Percent; nil when iPadOS would not say (the simulator, monitoring off).
    var battery: Int?
    var plugged: Bool?
    var charging: Bool?
    var network: String?
    /// Guided Access holds the device to this app; nil when it cannot be told.
    var guidedAccess: Bool?
    /// The app can hold an intercom call: it may use the microphone. Nil as someone's own app.
    var intercom: Bool?
    /// The device has a front camera to show in a call (`intercom_camera`). Nil as someone's own app.
    var intercomCamera: Bool?
    /// The voice satellite's own state, while the server has it on (Voice/VoiceConfig.swift).
    var voice: VoiceReport?
    /// The Music Assistant speaker's state, while the server has it on (Speaker/).
    var speaker: SpeakerReport?

    var json: [String: Any] {
        var out: [String: Any] = [
            "platform": "ios",
            "screen_state": screenState,
            "brightness": min(max(brightness, 0), 100),
            "agent_version": String(appVersion.prefix(32)),
            "touched": touched,
            "app_foreground": appForeground,
        ]
        if let battery { out["battery"] = min(max(battery, 0), 100) }
        if let plugged { out["plugged"] = plugged }
        if let charging { out["charging"] = charging }
        if let network, network == "wifi" || network == "ethernet" { out["network"] = network }
        if let intercom { out["intercom"] = intercom }
        if let intercomCamera { out["intercom_camera"] = intercomCamera }
        if let voice { out["voice"] = voice.json }
        if let speaker { out["speaker"] = speaker.json }
        if let guidedAccess { out["lockdown"] = guidedAccess ? "guided_access" : "none" }
        return out
    }

    /// `UIDevice.batteryLevel` (0...1, or -1 for unknown) as a percent.
    static func percent(level: Float) -> Int? {
        level < 0 ? nil : Int((level * 100).rounded())
    }
}
