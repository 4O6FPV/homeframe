import Foundation

/// One HTTP exchange, as a closure: the app passes its `Transport`, the widget
/// extension a `URLSession`, the tests a fake server.
typealias HTTPSend = @Sendable (URLRequest) async throws -> (Data, HTTPURLResponse)

enum SharedHTTP {
    /// The widget extension's: short waits, nothing kept.
    static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 8
        config.timeoutIntervalForResource = 12
        config.waitsForConnectivity = false
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        return URLSession(configuration: config)
    }()

    static let send: HTTPSend = { request in
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw URLError(.badServerResponse) }
        return (data, http)
    }
}

/// The calls of someone's own app, beyond its board (backend api/agent.py,
/// "the Homeframe app as someone's own"): what the Android app's
/// `AgentClient.kt` calls the same way. The credential is the device key in
/// `X-Panel-Token`; neither it nor a URL carrying it is ever logged.
struct PersonalClient {
    /// The server's addresses, in the order to try them (`ServerChoice`, `AppLink.bases`).
    let bases: [String]
    let token: String
    let send: HTTPSend

    enum Answer {
        /// The address that answered, and what it said.
        case ok(base: String, object: [String: Any])
        /// 401 or 403 from that address.
        case rejected(base: String)
        case unreachable
    }

    /// What a write came to: the status (nil: no answer) and the answer's JSON.
    struct Result {
        var status: Int?
        var object: [String: Any] = [:]

        var ok: Bool { status.map { (200..<300).contains($0) } ?? false }
        /// The server's own words for a refusal.
        var detail: String? { object["detail"] as? String }
    }

    private func request(_ base: String, _ path: String, body: [String: Any]? = nil) -> URLRequest? {
        guard let url = URL(string: base + path) else { return nil }
        var request = URLRequest(url: url)
        request.setValue(token, forHTTPHeaderField: "X-Panel-Token")
        if let body {
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        return request
    }

    private func object(_ data: Data) -> [String: Any]? {
        (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }

    /// `GET /api/agent/personal`: its use, its person, the messages for it,
    /// their next event, and for the widgets named their data. Each address in
    /// turn until one answers.
    func personal(form: String? = nil, widgets: [String] = []) async -> Answer {
        var query: [String] = []
        if let form { query.append("form=\(form)") }
        if !widgets.isEmpty { query.append("widgets=\(widgets.joined(separator: ","))") }
        let path = "/api/agent/personal" + (query.isEmpty ? "" : "?" + query.joined(separator: "&"))
        for base in bases {
            guard let request = request(base, path),
                  let (data, response) = try? await send(request) else { continue }
            if response.statusCode == 401 || response.statusCode == 403 { return .rejected(base: base) }
            guard (200..<300).contains(response.statusCode), let object = object(data) else { continue }
            return .ok(base: base, object: object)
        }
        return .unreachable
    }

    /// A write, sent to each address in turn until one answers at all.
    private func post(_ path: String, _ body: [String: Any],
                      prepare: (inout URLRequest) -> Void = { _ in }) async -> Result {
        for base in bases {
            guard var request = request(base, path, body: body) else { continue }
            prepare(&request)
            guard let (data, response) = try? await send(request) else { continue }
            return Result(status: response.statusCode, object: object(data) ?? [:])
        }
        return Result(status: nil)
    }

    /// `POST /api/agent/personal/do`: a chore ticked on the widget. `clientId`
    /// makes the server do it once however often it is sent. The answer
    /// carries their chores as they are now.
    func tickChore(id: String, done: Bool, clientId: String) async -> Result {
        await post("/api/agent/personal/do",
                   ["kind": "chore", "chore_id": id, "done": done, "client_id": clientId])
    }

    /// `POST /api/agent/tile`: run the control's scene or script. The server
    /// refuses anything that locks, opens the garage or sets the alarm.
    func runTile(entityId: String) async -> Result {
        await post("/api/agent/tile", ["entity_id": entityId])
    }

    /// `GET /api/agent/tile`: the scenes and scripts the control may run.
    func tileChoices() async -> [TileChoice]? {
        for base in bases {
            guard let request = request(base, "/api/agent/tile"),
                  let (data, response) = try? await send(request),
                  (200..<300).contains(response.statusCode), let object = object(data) else { continue }
            return TileChoice.parseAll(object["choices"])
        }
        return nil
    }

    /// `POST /api/messages/{id}/seen`: a message opened from its notification
    /// is seen, gone from every screen. The server's CSRF check is a double
    /// submit (a cookie and a header that match); a client that is not a
    /// browser makes up the pair itself, as the Android app does.
    func messageSeen(id: String, nonce: String = UUID().uuidString.replacingOccurrences(of: "-", with: "")) async -> Result {
        guard MessageLink.isId(id) else { return Result(status: nil) }
        return await post("/api/messages/\(id)/seen", [:]) { request in
            request.httpShouldHandleCookies = false
            request.setValue(nonce, forHTTPHeaderField: "X-CSRF-Token")
            request.setValue("hadash_csrf=\(nonce)", forHTTPHeaderField: "Cookie")
        }
    }

    /// `POST /api/agent/personal/push`: this device's Apple Push Notification
    /// token, so a server that has an APNs key can notify it at once.
    /// `environment` is "development" or "production".
    func registerPush(token deviceToken: String, environment: String, bundleId: String) async -> Result {
        await post("/api/agent/personal/push",
                   ["provider": "apns", "token": deviceToken, "environment": environment, "topic": bundleId])
    }
}

/// A scene or script the control may run.
struct TileChoice: Equatable, Identifiable {
    var entityId: String
    var name: String
    var id: String { entityId }

    static func parseAll(_ value: Any?) -> [TileChoice] {
        ((value as? [Any]) ?? []).compactMap { row in
            guard let object = row as? [String: Any], let id = object["entity_id"] as? String,
                  !id.isEmpty else { return nil }
            return TileChoice(entityId: id, name: object["name"] as? String ?? id)
        }
    }
}

/// A link to one message: `homeframe://message/<id>`. A notification from
/// Home Assistant's app or ntfy opens it, and so does a tap on the app's own:
/// the board opens and the message is marked seen (Android `MessageLink`).
enum MessageLink {
    static let scheme = "homeframe"
    static let host = "message"

    static func isId(_ id: String) -> Bool {
        id.count == 12 && id.allSatisfy { ("a"..."f").contains($0) || ("0"..."9").contains($0) }
    }

    static func url(_ id: String) -> URL? { URL(string: "\(scheme)://\(host)/\(id)") }

    /// The message id in a link, or nil when it is not one of ours.
    static func id(_ url: URL) -> String? {
        guard url.scheme?.lowercased() == scheme, url.host?.lowercased() == host else { return nil }
        let id = url.path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        return isId(id) ? id : nil
    }
}

/// What a widget asks the server, and what it falls back to.
struct WidgetLoader {
    var files: SharedFiles = .group
    var token: () -> String? = { SharedCredentials.token() }
    var send: HTTPSend = SharedHTTP.send
    var now: () -> Date = { Date() }

    /// The widget's content: fresh from the server when it answers (and kept
    /// for next time), else what was kept. `widgets` names what else to bring
    /// beside the next event: "chores", "household".
    func load(widgets: [String]) async -> WidgetContent {
        let link = files.link
        guard link.personal else { return .setup }
        guard let token = token(), !link.bases.isEmpty else { return .ready(files.snapshot) }
        let client = PersonalClient(bases: link.bases, token: token, send: send)
        switch await client.personal(widgets: widgets) {
        case .ok(let base, let object):
            if object["use"] as? String == "room" {
                // The admin made it a room's screen; the app follows at its next open.
                return .setup
            }
            let snapshot = files.snapshot.merged(object, at: now())
            files.save(snapshot)
            if base != link.lastGood {
                var next = link
                next.lastGood = base
                files.save(next)
            }
            return .ready(snapshot)
        case .rejected, .unreachable:
            return .ready(files.snapshot)
        }
    }

    /// A chore ticked on the widget: the server's list after it, kept; nil when it did not go.
    func tick(choreId: String, done: Bool, clientId: String = UUID().uuidString) async -> [ChoreItem]? {
        let link = files.link
        guard link.personal, let token = token() else { return nil }
        let result = await PersonalClient(bases: link.bases, token: token, send: send)
            .tickChore(id: choreId, done: done, clientId: clientId)
        guard result.ok else { return nil }
        var snapshot = files.snapshot
        if let chores = ChoreItem.parseAll(result.object["chores"]) {
            snapshot.chores = chores
        } else if let at = snapshot.chores?.firstIndex(where: { $0.id == choreId }) {
            snapshot.chores?[at].done = done
        }
        snapshot.updatedAt = now()
        files.save(snapshot)
        return snapshot.chores
    }

    /// What pressing the control came to.
    enum Ran: Equatable {
        case done
        case personalOnly
        case nothingChosen
        case away
        /// The server said no, in its own words when it gave any.
        case refused(String?)

        var message: String? {
            switch self {
            case .done: return nil
            case .personalOnly: return SharedL10n.controlPersonalOnly
            case .nothingChosen: return SharedL10n.controlChoose
            case .away: return SharedL10n.controlAway
            case .refused(let detail): return detail ?? SharedL10n.controlFailed
            }
        }
    }

    /// The control was pressed: run its scene or script.
    func runTile() async -> Ran {
        let link = files.link
        guard link.personal else { return .personalOnly }
        guard !link.tileEntity.isEmpty else { return .nothingChosen }
        guard let token = token() else { return .away }
        let result = await PersonalClient(bases: link.bases, token: token, send: send)
            .runTile(entityId: link.tileEntity)
        guard let status = result.status else { return .away }
        if (200..<300).contains(status) { return .done }
        return .refused(result.detail.map { String($0.prefix(120)) })
    }
}
