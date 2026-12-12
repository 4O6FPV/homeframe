import Foundation

/// One app, two uses, as the Android app has them (tv-app/tablet
/// PersonalLogic.kt, docs/TABLET-APP.md "Phone mode", #90): a screen for a
/// room (always on, the room's board, the hidden exit, night dimming) or
/// someone's personal app (their own board, opened and left like any app).
/// The server's words for the two are `room` and `personal`; it is the same
/// panel record and the same key either way, so switching never pairs again.
enum Use: String, Equatable {
    case room
    case personal

    /// A served or stored use, or nil for anything else.
    static func parse(_ said: String?) -> Use? { said.flatMap(Use.init(rawValue:)) }

    /// What the first screen offers first: a phone is somebody's own, a tablet
    /// a room's screen (Android: a smallest width under 600 dp).
    static func suggested(isPhone: Bool) -> Use { isPhone ? .personal : .room }

    /// The use this install runs as. One paired before there was a choice (a
    /// key, nothing stored) is a room's screen, as it always was: an update
    /// never asks again. Nil: nobody has chosen yet.
    static func current(stored: String?, paired: Bool) -> Use? {
        parse(stored) ?? (paired ? .room : nil)
    }
}

/// What `GET /api/agent/personal` (and the config, and `POST /api/agent/use`)
/// says about the app's use (backend panels/personal.py `summary`).
struct PersonalState: Equatable {
    var use: Use?
    /// Whose app it is, by name; nil for nobody chosen.
    var person: String?
    /// The house's address away from home, "" for none. Only ever https.
    var publicURL = ""

    static func from(_ object: [String: Any]) -> PersonalState {
        let person = (object["person"] as? [String: Any])?["name"] as? String
        let publicURL = (object["public_url"] as? String).flatMap {
            $0.hasPrefix("https://") ? $0 : nil
        }
        return PersonalState(
            use: Use.parse(object["use"] as? String),
            person: person.flatMap { $0.isEmpty ? nil : $0 },
            publicURL: publicURL ?? "")
    }
}

/// Which address reaches the server: the one on the home network (paired
/// with), or the house's public one when the phone is away. Both get the same
/// device key (Android `ServerChoice`).
enum ServerChoice {
    private static func tidy(_ base: String) -> String {
        var text = base.trimmingCharacters(in: .whitespaces)
        while text.hasSuffix("/") { text.removeLast() }
        return text
    }

    /// The addresses to try, in order. On an open (`recheckLan`) the home one
    /// first, so a phone that came home uses it again; otherwise the one that
    /// answered last.
    static func order(lan: String, publicURL: String, lastGood: String, recheckLan: Bool) -> [String] {
        var all: [String] = []
        for base in [lan, publicURL].map(tidy) where !base.isEmpty && !all.contains(base) {
            all.append(base)
        }
        let good = tidy(lastGood)
        if recheckLan || !all.contains(good) { return all }
        return [good] + all.filter { $0 != good }
    }

    /// The address the board loads from: the last that answered, else the home one.
    static func current(lan: String, publicURL: String, lastGood: String) -> String {
        order(lan: lan, publicURL: publicURL, lastGood: lastGood, recheckLan: false).first ?? lan
    }
}

/// Whether a page the board opens stays in the app (Android `LinkPolicy`).
enum LinkPolicy {
    /// scheme://host:port with the default port said, or nil.
    static func origin(_ url: String) -> String? {
        guard let parts = URLComponents(string: url.trimmingCharacters(in: .whitespaces)),
              let scheme = parts.scheme?.lowercased(), let host = parts.host?.lowercased(),
              !host.isEmpty, scheme == "http" || scheme == "https" else { return nil }
        let port = parts.port ?? (scheme == "https" ? 443 : 80)
        return "\(scheme)://\(host):\(port)"
    }

    /// The server's own pages, at home or away, stay. So does a redirect (a
    /// proxy sending the person to its sign-in page, and back). Anything else
    /// a person taps is the phone's browser's.
    static func staysInApp(url: String, servers: [String], tapped: Bool) -> Bool {
        if !tapped { return true }
        guard let to = origin(url) else { return false }
        return servers.contains { origin($0) == to }
    }
}

/// What the board may ask of the app around it: one thing, its Settings screen
/// (the board's menu has "App settings", frontend core/app-bridge.js). Only
/// someone's own app answers, and only to the server's own pages: a room's
/// screen keeps its hidden exit and its PIN (Android `AppBridge`).
enum AppBridge {
    /// The object's name in the page, the same as the Android app's.
    static let name = "HomeframeApp"
    /// The message handler behind it.
    static let handler = "homeframeApp"

    /// Put in the personal board's page before its own scripts run.
    static let script = """
    (function () {
      if (window.\(name)) return;
      window.\(name) = { openSettings: function () {
        window.webkit.messageHandlers.\(handler).postMessage('settings');
      } };
    })();
    """

    static func maySettings(use: Use, page: String?, servers: [String]) -> Bool {
        guard use == .personal, let page, let from = LinkPolicy.origin(page) else { return false }
        return servers.contains { LinkPolicy.origin($0) == from }
    }
}

/// What the admin's QR code says (Add a screen, #108): the server's address
/// and a one-time invite (`http://192.0.2.10:8080/pair?invite=…`).
struct Scanned: Equatable {
    var base: String
    var invite: String?

    /// Nil for anything else: a code that is not a web address, or one with
    /// something other than `/pair` in its path (Android `PairLogic.parseScan`).
    static func parse(_ text: String) -> Scanned? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let lower = trimmed.lowercased()
        guard lower.hasPrefix("http://") || lower.hasPrefix("https://"),
              let schemeEnd = trimmed.range(of: "://") else { return nil }
        let scheme = trimmed[..<schemeEnd.lowerBound]
        let rest = trimmed[schemeEnd.upperBound...]
        let hostPort = rest.prefix { $0 != "/" && $0 != "?" && $0 != "#" }
        var path = String(rest.dropFirst(hostPort.count).prefix { $0 != "?" && $0 != "#" })
        while path.hasSuffix("/") { path.removeLast() }
        guard path.isEmpty || path == "/pair",
              let base = PairLogic.normalize("\(scheme)://\(hostPort)") else { return nil }
        var invite: String?
        if let mark = rest.firstIndex(of: "?") {
            let query = rest[rest.index(after: mark)...].prefix { $0 != "#" }
            for part in query.split(separator: "&") where part.hasPrefix("invite=") {
                let value = String(part.dropFirst("invite=".count)).removingPercentEncoding ?? ""
                let ours = (16...128).contains(value.count) && value.allSatisfy {
                    $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_")
                }
                invite = ours ? value : nil
                break
            }
        }
        return Scanned(base: base, invite: invite)
    }
}
