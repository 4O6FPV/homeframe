import Foundation
import XCTest
@testable import Homeframe

/// A small fake of the server's endpoints the app calls (backend
/// api/pairing.py, api/agent.py, api/health.py), in memory: no test touches a
/// network. Every request is kept, to assert what was sent and how.
final class FakeServer: Transport, @unchecked Sendable {
    struct Call {
        let method: String
        let host: String
        let path: String
        let body: [String: Any]
        let token: String?
    }

    private let lock = NSLock()
    private var kept: [Call] = []
    private var issued = 0

    /// What each `/api/pair/wait` answers, in order; the last one repeats.
    var waits: [[String: Any]] = [["status": "waiting"]]
    /// A status for `/api/pair/start` to refuse with.
    var startStatus = 200
    /// Paths that fail as a server that is not there.
    var down: Set<String> = []
    var healthz: [String: Any] = ["status": "ok", "setup_complete": true, "version": "1.0.0"]
    var config: [String: Any] = ["kiosk_path": "/panel", "heartbeat_seconds": 30, "exit_pin": NSNull()]
    var reportReply: [String: Any] = ["ok": true, "kiosk_path": "/panel", "heartbeat_seconds": 30]
    /// What `GET /api/agent/personal` and `POST /api/agent/use` answer (panels/personal.py `summary`).
    var personal: [String: Any] = ["use": "personal", "person": ["name": "Sam", "user_id": "sam"],
                                   "public_url": NSNull(), "messages": []]
    /// A status for `POST /api/agent/use` to refuse with.
    var useStatus = 200
    /// Hosts that do not answer at all (a phone away from its home network).
    var deadHosts: Set<String> = []
    /// The only key the agent endpoints take.
    var validToken = "key-1"

    var calls: [Call] { locked { kept } }
    /// NSLock.withLock is iOS 16's; the tests run on 15 too.
    private func locked<T>(_ work: () -> T) -> T {
        lock.lock()
        defer { lock.unlock() }
        return work()
    }

    func calls(to path: String) -> [Call] { calls.filter { $0.path == path } }

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let path = request.url?.path ?? ""
        let body = request.httpBody.flatMap {
            try? JSONSerialization.jsonObject(with: $0) as? [String: Any]
        } ?? [:]
        let call = Call(method: request.httpMethod ?? "GET", host: request.url?.host ?? "", path: path, body: body,
                        token: request.value(forHTTPHeaderField: "X-Panel-Token"))
        let (status, answer): (Int, [String: Any]) = locked {
            kept.append(call)
            return route(call)
        }
        if down.contains(path) || deadHosts.contains(request.url?.host ?? "") {
            throw URLError(.cannotConnectToHost)
        }
        let data = try JSONSerialization.data(withJSONObject: answer)
        let response = HTTPURLResponse(
            url: request.url!, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!
        return (data, response)
    }

    private func route(_ call: Call) -> (Int, [String: Any]) {
        switch call.path {
        case "/healthz":
            return (200, healthz)
        case "/api/pair/start":
            if startStatus != 200 { return (startStatus, ["detail": "refused"]) }
            issued += 1
            return (200, ["pair_id": "pair-\(issued)", "secret": "secret-\(issued)",
                          "code": "10\(issued)-20\(issued)", "expires_in": 600, "invited": false])
        case "/api/pair/wait":
            let asked = kept.filter { $0.path == "/api/pair/wait" }.count
            return (200, waits[min(asked - 1, waits.count - 1)])
        case "/api/pair/cancel":
            return (200, ["ok": true])
        case "/api/agent/config":
            return call.token == validToken ? (200, config) : (401, ["detail": "no"])
        case "/api/agent/report":
            return call.token == validToken ? (200, reportReply) : (401, ["detail": "no"])
        case "/api/agent/personal":
            return call.token == validToken ? (200, personal) : (401, ["detail": "no"])
        case "/api/agent/use":
            if call.token != validToken { return (401, ["detail": "no"]) }
            if useStatus != 200 { return (useStatus, ["detail": "refused"]) }
            personal["use"] = call.body["use"]
            return (200, personal)
        default:
            return (404, ["detail": "Not Found"])
        }
    }
}

@MainActor
final class FakeGlass: Glass {
    var levels: [Int] = []
    var restored = 0
    var awake: Bool?
    var reading = DeviceReading(battery: 71, plugged: true, charging: true, network: "wifi",
                                guidedAccess: false)

    func setBrightness(percent: Int, rampMs: Int) { levels.append(percent) }
    func restoreBrightness() { restored += 1 }
    func keepAwake(_ on: Bool) { awake = on }
    func readDevice() -> DeviceReading { reading }
}

extension XCTestCase {
    /// Defaults of the test's own, emptied before and after.
    func scratchDefaults() -> UserDefaults {
        let name = "hf.tests.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        addTeardownBlock { defaults.removePersistentDomain(forName: name) }
        return defaults
    }

    /// Wait for something another task does, without sleeping longer than it takes.
    @MainActor
    func eventually(_ what: String, timeout: TimeInterval = 5, _ done: @escaping () -> Bool) async {
        let deadline = Date().addingTimeInterval(timeout)
        while !done() {
            if Date() > deadline { return XCTFail("never happened: \(what)") }
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
    }
}
