import Foundation

/// The addresses the app makes from the server's (tv-app/tablet Logic.kt `Urls`).
enum Urls {
    private static func trimmed(_ server: String) -> String {
        var base = server
        while base.hasSuffix("/") { base.removeLast() }
        return base
    }

    /// `/panel?token=…`, the way the Pi agent and the Android app home their kiosk.
    static func kiosk(server: String, path: String, token: String) -> String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        let encoded = token.addingPercentEncoding(withAllowedCharacters: allowed) ?? ""
        let separator = path.contains("?") ? "&" : "?"
        return "\(trimmed(server))\(path)\(separator)token=\(encoded)"
    }

    /// A navigate target made absolute against the server.
    static func absolute(server: String, url: String) -> String {
        if url.hasPrefix("http://") || url.hasPrefix("https://") { return url }
        if url.hasPrefix("/") { return trimmed(server) + url }
        return url
    }

    /// The directive socket (`WS /api/agent/ws`).
    static func websocket(server: String) -> String {
        var base = trimmed(server)
        if base.hasPrefix("https://") {
            base = "wss://" + base.dropFirst("https://".count)
        } else if base.hasPrefix("http://") {
            base = "ws://" + base.dropFirst("http://".count)
        }
        return base + "/api/agent/ws"
    }

    /// A URL with its query (where the token rides) cut off, for the log.
    static func bare(_ url: String) -> String {
        String(url.prefix { $0 != "?" })
    }

    /// Only the server itself is "home"; anything else the page opens is not the app's business.
    static func onServer(server: String, url: String?) -> Bool {
        guard let url else { return false }
        let base = trimmed(server)
        guard url.hasPrefix(base) else { return false }
        // "http://host:8080" must not claim "http://host:80801/…".
        let rest = url.dropFirst(base.count)
        return rest.isEmpty || rest.hasPrefix("/") || rest.hasPrefix("?") || rest.hasPrefix("#")
    }
}
