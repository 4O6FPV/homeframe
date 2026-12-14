import Foundation

/// `voice` in the agent config (backend models/panel.py `TabletVoice`, as
/// tv-app/tablet Voice.kt reads it): whether this screen is a Home Assistant
/// voice satellite, the wake words the admin chose, and the ESPHome name it
/// goes by. Off until the server says so.
struct VoiceConfig: Equatable {
    var enabled = false
    var wakeWord = "okay_nabu"
    var secondWakeWord: String? = "hey_jarvis"
    /// The admin's wake word sensitivity: `less`, `more` or `most`; nil is
    /// each model's own cutoff (`WakeSensitivity`, as the Pi's agent reads it).
    var sensitivity: String?
    /// The ESPHome device name; nil until served (then `homeframe-<panel id>`).
    var deviceName: String?
    /// On a Kid or Guest screen (docs/PERMISSIONS.md "Voice"): `kid` or `guest`
    /// when the voice runs through Homeframe's scoped assistant.
    var scoped: String?
    /// Why a Kid or Guest screen's voice is off whatever is stored: `routing`,
    /// `profile_off` or `ended`. The server also serves `enabled: false` then.
    var heldWhy: String?

    static let scopes: Set<String> = ["kid", "guest"]
    static let held: Set<String> = ["routing", "profile_off", "ended"]

    /// The wake words the server chose, in order, at most two, no repeats.
    var wakeWords: [String] {
        var out: [String] = []
        for word in [wakeWord, secondWakeWord].compactMap({ $0 }) where !out.contains(word) {
            out.append(word)
        }
        return Array(out.prefix(2))
    }

    static func from(_ o: [String: Any]) -> VoiceConfig {
        var out = VoiceConfig()
        out.enabled = Wire.bool(o["enabled"]) ?? false
        if let word = Wire.string(o["wake_word"]), isWordId(word) { out.wakeWord = word }
        if let second = o["second_wake_word"] {
            if second is NSNull {
                out.secondWakeWord = nil
            } else if let word = Wire.string(second), isWordId(word) {
                out.secondWakeWord = word
            }
        }
        out.sensitivity = [Wire.string(o["sensitivity"]), Wire.string(o["wake_sensitivity"])]
            .compactMap { $0 }.first.flatMap { WakeSensitivity.factors[$0] == nil ? nil : $0 }
        out.deviceName = [Wire.string(o["device_name"]), Wire.string(o["name"])]
            .compactMap { $0 }.first.flatMap { isName($0) ? $0 : nil }
        out.scoped = Wire.string(o["scoped"]).flatMap { scopes.contains($0) ? $0 : nil }
        out.heldWhy = Wire.string(o["held_why"]).flatMap { held.contains($0) ? $0 : nil }
        return out
    }

    /// `^[a-z0-9_]{1,64}$`.
    static func isWordId(_ text: String) -> Bool {
        (1...64).contains(text.unicodeScalars.count) && text.unicodeScalars.allSatisfy {
            ($0 >= "a" && $0 <= "z") || ($0 >= "0" && $0 <= "9") || $0 == "_"
        }
    }

    /// ESPHome's rule for a name: `^[a-z0-9][a-z0-9-]{0,30}$`.
    static func isName(_ text: String) -> Bool {
        func plain(_ s: Unicode.Scalar) -> Bool { (s >= "a" && s <= "z") || (s >= "0" && s <= "9") }
        guard let first = text.unicodeScalars.first, plain(first),
              text.unicodeScalars.count <= 31 else { return false }
        return text.unicodeScalars.allSatisfy { plain($0) || $0 == "-" }
    }

    /// The server's rule (models/panel.py `TabletVoice.device_name`), for a
    /// server that served no name.
    static func defaultName(panelId: String) -> String {
        let cleaned = String(panelId.lowercased().map { $0 == "_" ? "-" : $0 }.filter {
            $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-")
        })
        let trimmed = cleaned.trimmingCharacters(in: CharacterSet(charactersIn: "-"))
        return trimmed.isEmpty ? "homeframe-tablet" : String("homeframe-\(trimmed)".prefix(31))
    }

    /// The name Home Assistant shows for the device.
    static func friendlyName(deviceName: String) -> String {
        let room = deviceName.hasPrefix("homeframe-") ? String(deviceName.dropFirst(10)) : deviceName
        return room.isEmpty ? "Homeframe" : "Homeframe \(room)"
    }

    /// A locally administered unicast MAC: Home Assistant's id for this
    /// satellite, made up once and kept (`random` gives six bytes).
    static func newMac(random: () -> UInt8 = { UInt8.random(in: 0...255) }) -> String {
        var bytes = (0..<6).map { _ in random() }
        bytes[0] = (bytes[0] & 0xFC) | 0x02
        return bytes.map { String(format: "%02X", $0) }.joined(separator: ":")
    }
}

/// The satellite's state as the page hears it (`homeframe-voice`,
/// frontend runtime/voice-indicator.js draws the edge light and the pill).
enum VoiceState: String {
    case idle, listening, thinking, replying, error
}

/// The scripts that tell the page (tv-app/tablet Voice.kt `VoiceEvents`).
enum VoiceEvents {
    /// `window.dispatchEvent(new CustomEvent('homeframe-voice', {detail: {state, text?, scope?}}))`,
    /// safely quoted; the last one stays in `window.__hfVoice`.
    static func script(state: VoiceState, text: String?, scope: String? = nil) -> String {
        var detail: [String: Any] = ["state": state.rawValue]
        if let text, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            detail["text"] = String(text.prefix(500))
        }
        if let scope, VoiceConfig.scopes.contains(scope) { detail["scope"] = scope }
        let json = Self.json(detail)
        return "window.__hfVoice=\(json);window.dispatchEvent(new CustomEvent('homeframe-voice',{detail:\(json)}))"
    }

    /// `homeframe-voice-timers`: the satellite's timers, soonest first.
    static func timersScript(_ timers: [VoiceTimer], nowMs: Int64) -> String {
        let list: [[String: Any]] = timers.map {
            ["id": $0.id, "name": $0.name, "state": $0.state,
             "seconds_left": $0.secondsLeft(nowMs: nowMs), "total_seconds": $0.totalSeconds]
        }
        return "window.dispatchEvent(new CustomEvent('homeframe-voice-timers',{detail:\(json(["timers": list]))}))"
    }

    /// The wake, as the Android app's wake word sends it: the page leaves its rest.
    static let wakeScript =
        "window.dispatchEvent(new CustomEvent('homeframe-sensed',{detail:{kind:'voice'}}))"

    /// JSON that is also safe inside a script: no line separators, no `</`.
    static func json(_ value: Any) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: value, options: [.sortedKeys]),
              let text = String(data: data, encoding: .utf8) else { return "{}" }
        return text.replacingOccurrences(of: "\u{2028}", with: "\\u2028")
            .replacingOccurrences(of: "\u{2029}", with: "\\u2029")
            .replacingOccurrences(of: "<", with: "\\u003c")
    }
}

/// A timer Home Assistant keeps for this satellite ("set a timer for ten minutes").
struct VoiceTimer: Equatable {
    enum Kind: Equatable {
        case ringing
        case running(endsAtMs: Int64)
        case paused(secondsLeft: Int64)
    }

    var id: String
    var name: String
    var totalSeconds: Int64
    var kind: Kind

    static func from(type: Int, id: String, name: String, total: UInt32, left: UInt32, active: Bool,
                     nowMs: Int64) -> VoiceTimer {
        let kind: Kind
        if type == EspTimerEvent.finished {
            kind = .ringing
        } else if !active {
            kind = .paused(secondsLeft: Int64(left))
        } else {
            kind = .running(endsAtMs: nowMs + Int64(left) * 1000)
        }
        return VoiceTimer(id: id, name: name, totalSeconds: Int64(total), kind: kind)
    }

    var state: String {
        switch kind {
        case .ringing: return "ringing"
        case .running: return "running"
        case .paused: return "paused"
        }
    }

    func secondsLeft(nowMs: Int64) -> Int64 {
        switch kind {
        case .ringing: return 0
        case .running(let endsAtMs): return max((endsAtMs - nowMs + 999) / 1000, 0)
        case .paused(let secondsLeft): return secondsLeft
        }
    }

    /// Ringing first, then the running ones soonest first, then the paused.
    static func sorted(_ timers: [VoiceTimer]) -> [VoiceTimer] {
        func rank(_ timer: VoiceTimer) -> (Int, Int64) {
            switch timer.kind {
            case .ringing: return (0, 0)
            case .running(let endsAtMs): return (1, endsAtMs)
            case .paused(let secondsLeft): return (2, secondsLeft)
            }
        }
        return timers.sorted { rank($0) < rank($1) }
    }
}

/// What the report says of the satellite (`voice`), in the Android app's
/// shape, while it is on. No `media_volume`: an app cannot read or set the
/// device's volume for Home Assistant.
struct VoiceReport: Equatable {
    var state: String
    var connected: Bool
    var muted = false
    var error: String?

    var json: [String: Any] {
        var out: [String: Any] = ["state": state, "connected": connected, "muted": muted]
        if let error { out["error"] = String(error.prefix(120)) }
        return out
    }
}
