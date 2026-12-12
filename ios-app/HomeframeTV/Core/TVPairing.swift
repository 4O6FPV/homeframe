import Foundation

/// What pairing handed the Apple TV: the whole of what it keeps
/// (ENDPOINT-CONTRACT.md). No Home Assistant address or token: this app reaches
/// Home Assistant only through the server (backend tv/ha_proxy.py), and says
/// `platform: tvos` so the server hands it none (api/pairing.py `_bind_tv`).
struct TVPairing: Equatable {
    /// The TVs' listener (`/api/tv/ws`, port 8520 unless the house moved it).
    var hubURL: String
    /// The admin address the code was asked at: tried first when set up again.
    var pairServer: String
    var tvId: String
    var room: String
    var token: String
    var discoverySecret: String
}

/// Setting the Apple TV up by a code, as the Android TV app does
/// (tv-app/app Pairing.kt; docs/ADD-A-SCREEN.md, "the pairing protocol"): ask the
/// server for a code (`kind: tv`), show it, and wait for somebody to add it as a
/// TV in the admin. The shared parts are Common/PairLogic.swift and PairLoop.swift.
enum TVPairLogic {
    /// The TV port when the server's answer names no address (backend settings).
    static let defaultTVPort = 8520

    /// What this app says when it asks for a code.
    static func startBody(label: String) -> [String: Any] {
        ["kind": "tv", "platform": "tvos", "label": String(label.prefix(60))]
    }

    struct Delivery: Equatable {
        let tvId: String
        let room: String
        let token: String
        let hubURL: String
        let discoverySecret: String
    }

    enum ParseError: Error { case notAnObject, pairedWithoutKey }

    static func parseWait(_ body: Data) throws -> PairWait<Delivery> {
        let answer = J(data: body)
        guard answer.raw is [String: Any] else { throw ParseError.notAnObject }
        switch answer["status"].str {
        case "paired":
            let token = answer["token"].str, room = answer["room"].str
            if token.isEmpty || room.isEmpty { throw ParseError.pairedWithoutKey }
            return .paired(Delivery(
                tvId: answer["tv_id"].str, room: room, token: token,
                hubURL: answer["hub_url"].str, discoverySecret: answer["discovery_secret"].str))
        case "expired":
            return .expired
        default:
            return .waiting
        }
    }

    /// The TVs' listener: the server's own answer, else the host the code was
    /// asked at, on the TV port (Pairing.kt `hubUrl`).
    static func hubURL(given: String, base: String, tvPort: Int = defaultTVPort) -> String {
        var given = given
        while given.hasSuffix("/") { given.removeLast() }
        if !given.isEmpty { return given }
        let parts = base.components(separatedBy: "://")
        let scheme = parts.count > 1 ? parts[0] : "http"
        let rest = parts.count > 1 ? parts[1] : base
        let hostPort = String(rest.prefix { $0 != "/" })
        var host = hostPort
        if hostPort.hasPrefix("["), let end = hostPort.firstIndex(of: "]") {
            host = String(hostPort[...end])
        } else if let colon = hostPort.lastIndex(of: ":") {
            host = String(hostPort[..<colon])
        }
        return "\(scheme)://\(host):\(tvPort)"
    }

    /// The socket's address: `ws://…/api/tv/ws`. The key rides in a header, never here.
    static func socketURL(hub: String) -> URL? {
        var base = hub
        while base.hasSuffix("/") { base.removeLast() }
        if base.hasPrefix("https://") {
            base = "wss://" + base.dropFirst("https://".count)
        } else if base.hasPrefix("http://") {
            base = "ws://" + base.dropFirst("http://".count)
        } else {
            return nil
        }
        return URL(string: base + "/api/tv/ws")
    }
}
