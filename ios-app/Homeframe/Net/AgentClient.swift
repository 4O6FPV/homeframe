import Foundation

/// What a call to the server came to.
enum AgentAnswer {
    case ok([String: Any])
    /// A 401 or 403: the key was revoked (the screen was removed, or paired again).
    case rejected
    /// No answer, or one that was not the server's (a proxy's error page).
    case unreachable
}

/// The agent protocol's two HTTP calls, as the Pi agent and the Android app
/// make them (tv-app/tablet AgentClient.kt). The credential is the panel's key
/// in `X-Panel-Token`. Neither it nor a URL carrying it is ever logged.
struct AgentClient {
    let base: String
    let token: String
    let transport: Transport

    func fetchConfig() async -> AgentAnswer {
        guard let url = URL(string: base + "/api/agent/config") else { return .unreachable }
        return await call(Requests.get(url, token: token))
    }

    func report(_ report: DeviceReport) async -> AgentAnswer {
        guard let url = URL(string: base + "/api/agent/report") else { return .unreachable }
        return await call(Requests.json(url, body: report.json, token: token))
    }

    /// Someone's own app checking in (`GET /api/agent/personal`): its use, its
    /// person and the house's public address. `form` is "phone" or "tablet".
    func personal(form: String) async -> AgentAnswer {
        guard let url = URL(string: base + "/api/agent/personal?form=\(form)") else { return .unreachable }
        return await call(Requests.get(url, token: token))
    }

    /// What switching the use came to (`POST /api/agent/use`).
    enum UseAnswer: Equatable {
        case switched
        /// 409: nobody is chosen for this app in the admin yet.
        case nobodyChosen
        case rejected
        case failed
    }

    func setUse(_ use: Use) async -> UseAnswer {
        guard let url = URL(string: base + "/api/agent/use"),
              let (_, response) = try? await transport.send(
                Requests.json(url, body: ["use": use.rawValue], token: token))
        else { return .failed }
        switch response.statusCode {
        case 200..<300: return .switched
        case 409: return .nobodyChosen
        case 401, 403: return .rejected
        default: return .failed
        }
    }

    private func call(_ request: URLRequest) async -> AgentAnswer {
        guard let (data, response) = try? await transport.send(request) else { return .unreachable }
        if response.statusCode == 401 || response.statusCode == 403 { return .rejected }
        guard (200..<300).contains(response.statusCode),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return .unreachable }
        return .ok(object)
    }
}

/// One session of the directive socket (`WS /api/agent/ws`): `run` returns when
/// it ends, and the caller connects again after a wait. Liveness is
/// application-level, as the Pi's: our own `ping` every `pingSeconds`, and a
/// session with no frame for three of those is treated as dead whatever the
/// transport says.
final class DirectiveSocket {
    private let url: URL
    private let token: String
    private let session: URLSession
    private let pingSeconds: TimeInterval

    init?(server: String, token: String, pingSeconds: TimeInterval = 20) {
        guard let url = URL(string: Urls.websocket(server: server)) else { return nil }
        self.url = url
        self.token = token
        self.pingSeconds = pingSeconds
        session = URLSession(configuration: .ephemeral)
    }

    /// Returns true when the server refused the key (401/403 on the upgrade).
    @discardableResult
    func run(onDirective: @escaping @MainActor (Directive) -> Void) async -> Bool {
        var request = URLRequest(url: url)
        request.setValue(token, forHTTPHeaderField: "X-Panel-Token")
        let task = session.webSocketTask(with: request)
        task.resume()
        let lastFrame = LastFrame()
        let pinger = Task { [pingSeconds] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: UInt64(pingSeconds * 1_000_000_000))
                if Task.isCancelled { return }
                if await lastFrame.age() > pingSeconds * 3 {
                    task.cancel(with: .goingAway, reason: nil)
                    return
                }
                try? await task.send(.string(#"{"type":"ping"}"#))
            }
        }
        defer {
            pinger.cancel()
            task.cancel(with: .goingAway, reason: nil)
        }
        while !Task.isCancelled {
            guard let message = try? await task.receive() else { break }
            await lastFrame.touch()
            guard case .string(let text) = message, let directive = Directive.parse(text) else {
                continue
            }
            if directive == .ping {
                try? await task.send(.string(#"{"type":"pong"}"#))
            } else if case .ignored = directive {
                continue
            } else {
                await onDirective(directive)
            }
        }
        let status = (task.response as? HTTPURLResponse)?.statusCode
        return status == 401 || status == 403
    }
}

private actor LastFrame {
    private var at = Date()
    func touch() { at = Date() }
    func age() -> TimeInterval { Date().timeIntervalSince(at) }
}
