import Foundation
import XCTest
@testable import Homeframe

/// A small fake of the server's endpoints someone's own app calls beyond its
/// board (backend api/agent.py, api/messages.py), in memory.
final class PersonalServer: @unchecked Sendable {
    struct Call {
        let method: String
        let host: String
        let path: String
        let query: String
        let body: [String: Any]
        let headers: [String: String]
    }

    private let lock = NSLock()
    private var kept: [Call] = []

    /// What `GET /api/agent/personal` answers.
    var personal: [String: Any] = ["use": "personal", "person": ["name": "Sam", "user_id": "sam"],
                                   "public_url": NSNull(), "messages": [], "next_event": NSNull()]
    /// Status and answer of `POST /api/agent/personal/do`.
    var doAnswer: (Int, [String: Any]) = (200, ["ok": true])
    var tileAnswer: (Int, [String: Any]) = (200, ["ok": true])
    var tileChoices: [[String: Any]] = [["entity_id": "scene.goodnight", "name": "Goodnight"]]
    var pushAnswer: (Int, [String: Any]) = (200, ["ok": true, "enabled": false])
    /// `GET /api/agent/personal/quick`, `GET /api/agent/personal/inbox`, and a decision's answer.
    var quickAnswer: (Int, [String: Any]) = (200, [:])
    var inboxAnswer: (Int, [String: Any]) = (200, ["items": []])
    var decideAnswer: (Int, [String: Any]) = (200, [:])
    /// Hosts that do not answer at all.
    var deadHosts: Set<String> = []
    var validToken = "key-1"

    var calls: [Call] {
        lock.lock()
        defer { lock.unlock() }
        return kept
    }

    func calls(to path: String) -> [Call] { calls.filter { $0.path == path } }

    var send: HTTPSend {
        { [self] request in try respond(request) }
    }

    private func respond(_ request: URLRequest) throws -> (Data, HTTPURLResponse) {
        let url = request.url!
        let body = request.httpBody.flatMap {
            try? JSONSerialization.jsonObject(with: $0) as? [String: Any]
        } ?? [:]
        let call = Call(method: request.httpMethod ?? "GET", host: url.host ?? "", path: url.path,
                        query: url.query ?? "", body: body, headers: request.allHTTPHeaderFields ?? [:])
        lock.lock()
        kept.append(call)
        lock.unlock()
        if deadHosts.contains(call.host) { throw URLError(.cannotConnectToHost) }
        let (status, answer) = route(call)
        return (try JSONSerialization.data(withJSONObject: answer),
                HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!)
    }

    private func route(_ call: Call) -> (Int, [String: Any]) {
        guard call.headers["X-Panel-Token"] == validToken else { return (401, ["detail": "no"]) }
        switch call.path {
        case "/api/agent/personal": return (200, personal)
        case "/api/agent/personal/do": return doAnswer
        case "/api/agent/personal/push": return pushAnswer
        case "/api/agent/personal/quick": return quickAnswer
        case "/api/agent/personal/inbox": return inboxAnswer
        case "/api/agent/tile":
            return call.method == "POST" ? tileAnswer : (200, ["choices": tileChoices])
        default:
            if call.path.hasPrefix("/api/agent/personal/inbox/") { return decideAnswer }
            if call.path.hasPrefix("/api/messages/"), call.path.hasSuffix("/seen") {
                // The server's CSRF check: a cookie and a header that match.
                let nonce = call.headers["X-CSRF-Token"] ?? ""
                let pair = !nonce.isEmpty && call.headers["Cookie"] == "hadash_csrf=\(nonce)"
                return pair ? (200, ["ok": true]) : (403, ["detail": "csrf"])
            }
            return (404, ["detail": "Not Found"])
        }
    }
}

/// The phone's notifications, recorded.
final class FakeMessageNotifier: Notifying {
    var allowed: NotifyPermission = .allowed
    var posted: [LocalNote] = []
    var cleared: [[String]?] = []
    var requests = 0

    func permission() async -> NotifyPermission { allowed }
    func request() async -> Bool {
        requests += 1
        allowed = .allowed
        return true
    }
    func post(_ note: LocalNote) async { posted.append(note) }
    var shown: [PlainNote] = []
    func show(_ note: PlainNote) async { shown.append(note) }
    var clearedIdentifiers: [String] = []
    func clear(identifiers: [String]) { clearedIdentifiers += identifiers }
    func clear(messageIds: [String]?) { cleared.append(messageIds) }
}

extension XCTestCase {
    /// A folder of the test's own, standing in for the app group.
    func scratchFiles() -> SharedFiles {
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("hf-tests-\(UUID().uuidString)")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        return SharedFiles(directory: folder)
    }
}

/// XCTAssertEqual for something awaited (its own autoclosure is not async).
func assertSame<T: Equatable>(_ got: @autoclosure () async -> T, _ wanted: T,
                              file: StaticString = #filePath, line: UInt = #line) async {
    let value = await got()
    XCTAssertEqual(value, wanted, file: file, line: line)
}
