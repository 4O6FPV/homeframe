import Foundation

/// Setting a device up by a code, as the Android apps do
/// (tv-app/tablet Pairing.kt; docs/ADD-A-SCREEN.md, "the pairing protocol";
/// backend api/pairing.py): find the server or take a typed address, ask it for
/// a code (`kind: tablet`, `platform: ios`; the Apple TV app says `kind: tv`,
/// `platform: tvos`), show it, and wait. Adopting the code
/// in the admin answers the wait once with the panel's id, its key and the
/// discovery secret. The start's secret stays in memory; nothing here is logged.
enum PairLogic {
    static let defaultPort = 8080

    /// "192.168.0.5" becomes "http://192.168.0.5:8080"; nil for nothing usable.
    static func normalize(_ typed: String, defaultPort: Int = PairLogic.defaultPort) -> String? {
        var text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        while text.hasSuffix("/") { text.removeLast() }
        if text.isEmpty || text.contains(where: \.isWhitespace) { return nil }
        let lower = text.lowercased()
        let scheme: String
        if lower.hasPrefix("http://") {
            scheme = "http"
        } else if lower.hasPrefix("https://") {
            scheme = "https"
        } else if text.contains("://") {
            return nil
        } else {
            scheme = "http"
        }
        if let range = text.range(of: "://") { text = String(text[range.upperBound...]) }
        let hostPort = String(text.prefix { $0 != "/" })
        if hostPort.isEmpty || hostPort.hasPrefix(":") { return nil }
        var host = hostPort
        var hasPort = false
        if let colon = hostPort.lastIndex(of: ":") {
            let tail = hostPort[hostPort.index(after: colon)...]
            if !tail.isEmpty, tail.allSatisfy({ $0.isASCII && $0.isNumber }) {
                guard let port = Int(tail), (1...65535).contains(port) else { return nil }
                hasPort = true
                host = String(hostPort[..<colon])
            }
        }
        let allowed = host.allSatisfy { $0.isLetter || $0.isNumber || $0 == "." || $0 == "-" }
        if host.isEmpty || !allowed { return nil }
        if hasPort { return "\(scheme)://\(hostPort)" }
        return scheme == "https" ? "https://\(host)" : "http://\(host):\(defaultPort)"
    }

    /// The name the server is reached at when nobody set one up ("homeframe.local").
    static let wellKnown = "homeframe"

    /// Where to look after the announcements found nothing, in order: the server
    /// this device was last paired to, then the well-known names. Each once.
    static func candidates(last: String) -> [String] {
        var out: [String] = []
        func add(_ base: String) { if !out.contains(base) { out.append(base) } }
        if let known = normalize(last) { add(known) }
        add("http://\(wellKnown).local:\(defaultPort)")
        add("http://\(wellKnown):\(defaultPort)")
        return out
    }

    /// A `/healthz` answer that is a Homeframe server's (backend api/health.py),
    /// not any web server's.
    static func isHomeframe(_ body: Data) -> Bool {
        guard let object = try? JSONSerialization.jsonObject(with: body) as? [String: Any] else {
            return false
        }
        return object["status"] as? String == "ok"
            && object["setup_complete"] != nil && object["version"] != nil
    }

    /// What the app runs on, as the admin's suggested name says it.
    static func form(isPhone: Bool) -> String { isPhone ? "phone" : "tablet" }

    enum Wait: Equatable {
        case waiting
        case expired
        case paired(Paired)
    }

    struct Paired: Equatable {
        let panelId: String
        let token: String
        let discoverySecret: String
        /// What the admin made it: "room" or "personal"; nil from a server that does not say.
        let use: String?
    }

    enum ParseError: Error { case notAnObject, pairedWithoutKey }

    static func parseWait(_ body: Data) throws -> Wait {
        guard let object = try? JSONSerialization.jsonObject(with: body) as? [String: Any] else {
            throw ParseError.notAnObject
        }
        func text(_ key: String) -> String { object[key] as? String ?? "" }
        switch text("status") {
        case "paired":
            if text("token").isEmpty { throw ParseError.pairedWithoutKey }
            let use = ["room", "personal"].contains(text("use")) ? text("use") : nil
            return .paired(Paired(panelId: text("panel_id"), token: text("token"),
                                  discoverySecret: text("discovery_secret"), use: use))
        case "expired":
            return .expired
        default:
            return .waiting
        }
    }

    /// The code as a person reads it: the server's "123-456" stays, six bare
    /// characters are split in the middle.
    static func shown(_ code: String) -> String {
        let bare = code.filter { !$0.isWhitespace }
        guard bare.count == 6 else { return bare }
        return bare.prefix(3) + " " + bare.suffix(3)
    }

    /// The code for VoiceOver, a character at a time ("1 2 3 4 5 6"): never
    /// "one hundred twenty-three".
    static func spoken(_ code: String) -> String {
        code.filter { $0.isLetter || $0.isNumber }.map(String.init).joined(separator: " ")
    }

    /// Why the server would not give a code, by its status.
    enum Refusal: Equatable {
        case notOnHomeNetwork, tooMany, serverTooOld, other(Int)

        init(status: Int) {
            switch status {
            case 403: self = .notOnHomeNetwork
            case 429: self = .tooMany
            case 404: self = .serverTooOld
            default: self = .other(status)
            }
        }
    }
}
