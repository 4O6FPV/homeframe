import XCTest
@testable import HomeframeTV

func json(_ text: String) -> J { J(text: text) }

func entity(_ id: String, _ state: String, _ attrs: [String: Any] = [:], changed: Double = 0) -> EntityState {
    EntityState(id: id, state: state, attrs: attrs, changed: changed)
}

func states(_ list: EntityState...) -> [String: EntityState] {
    Dictionary(uniqueKeysWithValues: list.map { ($0.id, $0) })
}

/// A fixed place and language, so times read the same on every machine.
enum Fixed {
    static let zone = TimeZone(identifier: "America/Chicago")!
    static let locale = Locale(identifier: "en_US")
    static var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        return calendar
    }

    static func date(_ year: Int, _ month: Int, _ day: Int, _ hour: Int = 0, _ minute: Int = 0) -> Date {
        calendar.date(from: DateComponents(year: year, month: month, day: day, hour: hour, minute: minute))!
    }
}

/// The server's end of the TV's socket, in memory.
final class FakeHubSocket: HubSocket, @unchecked Sendable {
    private let lock = NSLock()
    private var sentLines: [String] = []
    private var incoming: AsyncStream<String>.Continuation!
    private var lines: AsyncStream<String>.Iterator
    private(set) var closed = false

    init() {
        var made: AsyncStream<String>.Continuation!
        let stream = AsyncStream<String> { made = $0 }
        incoming = made
        lines = stream.makeAsyncIterator()
    }

    /// What the TV sent, decoded, in order.
    var sent: [J] {
        lock.lock(); defer { lock.unlock() }
        return sentLines.map { J(text: $0) }
    }

    func sent(type: String) -> [J] { sent.filter { $0["type"].str == type } }

    /// The server says something.
    func say(_ message: [String: Any]) { incoming.yield(JSONText.encode(message)) }

    /// The server hangs up.
    func hangUp() { incoming.finish() }

    func send(_ text: String) async throws {
        lock.lock(); defer { lock.unlock() }
        sentLines.append(text)
    }

    func receive() async throws -> String {
        guard let line = await lines.next() else { throw URLError(.networkConnectionLost) }
        return line
    }

    func close() {
        lock.lock(); closed = true; lock.unlock()
        incoming.finish()
    }
}

final class FakeHubConnector: HubConnector, @unchecked Sendable {
    private let lock = NSLock()
    private var made: [FakeHubSocket] = []
    private var calls: [(URL, String)] = []

    var sockets: [FakeHubSocket] { lock.lock(); defer { lock.unlock() }; return made }
    var dialed: [(url: URL, token: String)] {
        lock.lock(); defer { lock.unlock() }
        return calls.map { (url: $0.0, token: $0.1) }
    }

    func connect(_ url: URL, token: String) -> HubSocket {
        lock.lock(); defer { lock.unlock() }
        let socket = FakeHubSocket()
        made.append(socket)
        calls.append((url, token))
        return socket
    }
}

/// The server's HTTP side: canned answers by path, and what was asked.
final class FakeTVServer: Transport, @unchecked Sendable {
    struct Call {
        let method: String
        let url: URL
        let body: J
        let token: String?
    }

    private let lock = NSLock()
    private var kept: [Call] = []
    /// path → (status, body); a path not here is a server that is not there.
    var answers: [String: (Int, [String: Any])] = [:]
    /// What each `/api/pair/wait` answers, in order; the last one repeats.
    var waits: [[String: Any]] = [["status": "waiting"]]

    var calls: [Call] { lock.lock(); defer { lock.unlock() }; return kept }
    func calls(_ path: String) -> [Call] { calls.filter { $0.url.path == path } }

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let url = request.url!
        let body = J(data: request.httpBody ?? Data())
        lock.lock()
        kept.append(Call(method: request.httpMethod ?? "GET", url: url, body: body,
                         token: request.value(forHTTPHeaderField: "x-device-token")))
        var answer = answers[url.path]
        if url.path == "/api/pair/wait" {
            answer = (200, waits.count > 1 ? waits.removeFirst() : waits[0])
        }
        lock.unlock()
        guard let (status, reply) = answer else { throw URLError(.cannotConnectToHost) }
        let data = try JSONSerialization.data(withJSONObject: reply)
        return (data, HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil)!)
    }
}

extension XCTestCase {
    /// Wait, on the main actor, until `condition` holds.
    @MainActor
    func until(_ what: String = "", seconds: TimeInterval = 3, file: StaticString = #filePath,
               line: UInt = #line, _ condition: () -> Bool) async {
        let end = Date().addingTimeInterval(seconds)
        while !condition() {
            if Date() > end {
                XCTFail("never happened: \(what)", file: file, line: line)
                return
            }
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
    }
}
