import Foundation

/// The TV's socket to the server (`WS /api/tv/ws`), as text messages. The
/// app's is a `URLSessionWebSocketTask`; the tests' is a fake in memory.
protocol HubSocket: AnyObject, Sendable {
    func send(_ text: String) async throws
    /// The next message; throws when the socket closed.
    func receive() async throws -> String
    func close()
}

protocol HubConnector: Sendable {
    /// A socket to `url`, with the TV's key in the `x-device-token` header (never in the address).
    func connect(_ url: URL, token: String) -> HubSocket
}

struct SessionHubConnector: HubConnector {
    func connect(_ url: URL, token: String) -> HubSocket {
        var request = URLRequest(url: url)
        request.setValue(token, forHTTPHeaderField: "x-device-token")
        request.timeoutInterval = 15
        let task = URLSession.shared.webSocketTask(with: request)
        task.maximumMessageSize = 16 * 1024 * 1024
        task.resume()
        return SessionHubSocket(task: task)
    }
}

final class SessionHubSocket: HubSocket, @unchecked Sendable {
    private let task: URLSessionWebSocketTask

    init(task: URLSessionWebSocketTask) { self.task = task }

    func send(_ text: String) async throws { try await task.send(.string(text)) }

    func receive() async throws -> String {
        while true {
            switch try await task.receive() {
            case .string(let text): return text
            case .data(let data):
                if let text = String(data: data, encoding: .utf8) { return text }
            @unknown default: continue
            }
        }
    }

    func close() { task.cancel(with: .goingAway, reason: nil) }
}
