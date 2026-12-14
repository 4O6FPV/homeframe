import Foundation

/// What arrives on `WS /api/agent/ws`, in the Pi agent's shapes
/// (backend core/directives.py; tv-app/tablet Directives.kt). The ones this
/// app does not act on (volume…)
/// are `ignored`, as an agent ignores any directive it does not know.
enum Directive: Equatable {
    /// `{"type":"screen_power","on":bool}`: the backlight, not the page.
    case screenPower(on: Bool)
    /// `{"type":"screensaver","state":"on"|"off","mode":…}`: the page rests itself; we track it.
    case screensaver(on: Bool, mode: String?)
    /// `{"type":"brightness","percent":0..100,"ramp_ms":n}`.
    case brightness(percent: Int, rampMs: Int)
    case navigate(url: String)
    case reload
    /// `{"type":"agent_config"}`: something in our config changed; fetch it again.
    case reconfigure
    /// `{"type":"use","use":"room"|"personal"}`: the admin changed what the app is for (#90).
    case use(Use)
    /// `{"type":"intercom","call":{…}}`: a call to or from this screen changed (IntercomEngine).
    case intercom(IntercomCall)
    /// `{"type":"alarms"}`: the house's alarms changed (set, ringing, answered): report now,
    /// so the reply's `alarms` block is here at once.
    case alarmsChanged
    /// `{"type":"screenshot"}`: an admin asked to see the glass (RemoteView).
    case screenshot
    /// `{"type":"remote_tap","x":…,"y":…}`: the admin's finger, in CSS pixels of the page.
    case remoteTap(x: Double, y: Double)
    /// `{"type":"speaker_duck","seconds":n}`: the page is chiming; the speaker's music dips that long.
    case speakerDuck(seconds: Int)
    /// The server checking on us; answered with `{"type":"pong"}`.
    case ping
    case ignored(type: String?)

    /// A directive from one socket frame; a frame that is not a JSON object is nil.
    static func parse(_ text: String) -> Directive? {
        guard let data = text.data(using: .utf8),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return nil }
        return from(object)
    }

    static func from(_ object: [String: Any]) -> Directive {
        let type = object["type"] as? String
        switch type {
        case "screen_power":
            return .screenPower(on: bool(object["on"]) ?? false)
        case "screensaver":
            return .screensaver(on: object["state"] as? String != "off", mode: object["mode"] as? String)
        case "brightness":
            guard let percent = number(object["percent"]) else { return .ignored(type: type) }
            let ramp = number(object["ramp_ms"]) ?? 0
            return .brightness(percent: clamp(percent, 0, 100), rampMs: clamp(ramp, 0, 30_000))
        case "navigate":
            guard let url = object["url"] as? String, !url.isEmpty else { return .ignored(type: type) }
            return .navigate(url: url)
        case "reload":
            return .reload
        case "agent_config":
            return .reconfigure
        case "use":
            guard let use = Use.parse(object["use"] as? String) else { return .ignored(type: type) }
            return .use(use)
        case "intercom":
            guard let call = (object["call"] as? [String: Any]).flatMap(IntercomCall.from) else {
                return .ignored(type: type)
            }
            return .intercom(call)
        case "alarms":
            return .alarmsChanged
        case "screenshot":
            return .screenshot
        case "remote_tap":
            // Numbers only, as the Android app reads them: a string is not a place.
            guard let x = Wire.number(object["x"]), let y = Wire.number(object["y"]) else {
                return .ignored(type: type)
            }
            return .remoteTap(x: x, y: y)
        case "speaker_duck":
            return .speakerDuck(seconds: clamp(number(object["seconds"]) ?? 3, 1, 30))
        case "ping":
            return .ping
        default:
            return .ignored(type: type)
        }
    }

    /// JSON's true and false only: NSNumber would let 1 pass for true.
    private static func bool(_ value: Any?) -> Bool? {
        guard let number = value as? NSNumber, CFGetTypeID(number) == CFBooleanGetTypeID() else {
            return nil
        }
        return number.boolValue
    }

    private static func number(_ value: Any?) -> Double? {
        if let text = value as? String { return Double(text) }
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID() else {
            return nil
        }
        let double = number.doubleValue
        return double.isFinite ? double : nil
    }

    private static func clamp(_ value: Double, _ low: Int, _ high: Int) -> Int {
        Int(min(max(value, Double(low)), Double(high)))
    }
}
