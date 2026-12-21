import Foundation

/// What the TV says about itself in its hello and every heartbeat, with the
/// Android TV app's field names (HubClient.kt `heartbeat`, backend tv/tv_api.py).
/// `platform: tvos` is this app's own word: the server then never tries to
/// reach it over ADB, update it, or call it offline while it is simply closed
/// (backend tv/platform.py).
struct TVIdentity: Equatable {
    var version: String
    var bundleId: String
    /// "AppleTV14,1".
    var model: String
    /// "tvOS 26.2".
    var system: String

    func report(hello: Bool, homeVisible: Bool, morning: Bool, haConnected: Bool) -> [String: Any] {
        [
            "type": hello ? "hello" : "heartbeat",
            "platform": "tvos",
            "version": version,
            "package": bundleId,
            "distribution": "appstore",
            "model": model,
            "os": system,
            "awake": true,
            "home_visible": homeVisible,
            "screensaver_active": false,
            "morning": morning,
            "ha_connected": haConnected,
            "ha_via": "proxy",
            // The pages the server may open here (backend voice/actions.py `tv_pages`).
            "pages": ["lists"],
        ]
    }
}

/// The TV's persistent connection to the server: its config, Home Assistant
/// through the server (`ha_subscribe`, `ha_call`, `ha_forecast`, `ha_calendar`),
/// music mode's pushes and the server's commands. It connects out and
/// reconnects from wherever it is; nothing connects in to an Apple TV.
@MainActor
final class HubClient {
    /// What the socket brings, for the house model.
    struct Handlers {
        var connected: (Bool) -> Void = { _ in }
        var config: (J) -> Void = { _ in }
        var haStates: (J) -> Void = { _ in }
        var music: (MusicDirective) -> Void = { _ in }
        var command: (_ action: String, _ data: J) -> Void = { _, _ in }
        var actionResult: (_ action: String, _ ok: Bool, _ error: String) -> Void = { _, _, _ in }
        var notesChanged: () -> Void = {}
        /// The hello's and heartbeat's words, asked for each time.
        var report: (_ hello: Bool) -> [String: Any] = { _ in [:] }
    }

    var handlers = Handlers()
    private let connector: HubConnector
    private let heartbeatSeconds: TimeInterval
    private let retrySeconds: [TimeInterval]
    private var socket: HubSocket?
    /// What waits to be sent, in order: one writer per socket drains it.
    private var outbox: AsyncStream<String>.Continuation?
    private var loop: Task<Void, Never>?
    private var nextId = 1
    private var pending: [Int: CheckedContinuation<J?, Never>] = [:]
    private(set) var isConnected = false

    init(connector: HubConnector, heartbeatSeconds: TimeInterval = 30,
         retrySeconds: [TimeInterval] = [2, 4, 8, 15, 30, 60]) {
        self.connector = connector
        self.heartbeatSeconds = heartbeatSeconds
        self.retrySeconds = retrySeconds
    }

    /// Connect and stay connected until `stop()`.
    func start(hub: String, token: String) {
        stop()
        guard let url = TVPairLogic.socketURL(hub: hub) else { return }
        loop = Task { [weak self] in
            var failures = 0
            while !Task.isCancelled {
                guard let self else { return }
                let opened = await self.session(url: url, token: token)
                if Task.isCancelled { return }
                failures = opened ? 0 : failures + 1
                let waits = self.retrySeconds
                let wait = waits.isEmpty ? 0 : waits[min(failures, waits.count - 1)]
                try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
            }
        }
    }

    func stop() {
        loop?.cancel()
        loop = nil
        outbox?.finish()
        outbox = nil
        socket?.close()
        socket = nil
        dropPending()
        if isConnected {
            isConnected = false
            handlers.connected(false)
        }
    }

    /// One connection, from open to close. True when the server answered at all.
    private func session(url: URL, token: String) async -> Bool {
        let socket = connector.connect(url, token: token)
        self.socket = socket
        var opened = false
        let (lines, outbox) = AsyncStream<String>.makeStream()
        self.outbox = outbox
        let writer = Task {
            for await text in lines { try? await socket.send(text) }
        }
        let beat = Task { [weak self, heartbeatSeconds] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: UInt64(heartbeatSeconds * 1_000_000_000))
                if Task.isCancelled { return }
                await self?.heartbeat()
            }
        }
        defer {
            beat.cancel()
            outbox.finish()
            writer.cancel()
            socket.close()
            if self.socket === socket {
                self.socket = nil
                self.outbox = nil
            }
            dropPending()
            if isConnected {
                isConnected = false
                handlers.connected(false)
            }
        }
        do {
            while !Task.isCancelled {
                let text = try await socket.receive()
                if !opened {
                    // The server's first word is this TV's config: it knows the key.
                    opened = true
                    isConnected = true
                    handlers.connected(true)
                    send(handlers.report(true))
                }
                handle(J(text: text))
            }
        } catch {
            // Closed, refused (an unknown key closes with 4401) or the network went: try again.
        }
        return opened
    }

    private func heartbeat() {
        if isConnected { send(handlers.report(false)) }
    }

    private func handle(_ message: J) {
        if let directive = MusicLogic.directive(message) {
            handlers.music(directive)
            return
        }
        switch message["type"].str {
        case "config":
            handlers.config(message)
        case "ha_states":
            handlers.haStates(message)
        case "ha_result", "tv_answer":
            if let id = message["id"].int, let waiting = pending.removeValue(forKey: id) {
                waiting.resume(returning: message)
            }
        case "command":
            handlers.command(message["action"].str, message["data"])
        case "action_result":
            handlers.actionResult(message["action"].str, message["ok"].bool ?? false, message["error"].str)
        case "notes_changed":
            handlers.notesChanged()
        default:
            break
        }
    }

    /// False when there is no open socket to send on.
    @discardableResult
    func send(_ message: [String: Any]) -> Bool {
        guard socket != nil, isConnected, let outbox else { return false }
        outbox.yield(JSONText.encode(message))
        return true
    }

    /// A question with an answer (`ha_call`, `ha_forecast`, `ha_calendar`): the
    /// server's `ha_result`, or nil when it never came.
    func request(_ message: [String: Any], timeout: TimeInterval = 20) async -> J? {
        let id = nextId
        nextId += 1
        var body = message
        body["id"] = id
        guard send(body) else { return nil }
        Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(timeout * 1_000_000_000))
            self?.pending.removeValue(forKey: id)?.resume(returning: nil)
        }
        return await withCheckedContinuation { continuation in
            pending[id] = continuation
        }
    }

    private func dropPending() {
        let waiting = pending
        pending = [:]
        for continuation in waiting.values { continuation.resume(returning: nil) }
    }

    // MARK: what the TV asks

    func subscribe(_ entityIds: [String]) {
        send(["type": "ha_subscribe", "entity_ids": entityIds])
    }

    /// The answer's `ok`; false when refused or unanswered.
    @discardableResult
    func call(_ call: ServiceCall) async -> J? {
        var message = call.message(id: 0)
        message["id"] = nil
        return await request(message)
    }

    func forecast(entity: String, kind: String) async -> [ForecastPoint] {
        guard !entity.isEmpty,
              let answer = await request(["type": "ha_forecast", "entity_id": entity, "kind": kind]),
              answer["ok"].bool == true else { return [] }
        return HomeLogic.forecast(answer)
    }

    func calendar(_ calendars: [String], start: Date, end: Date) async -> [CalEvent]? {
        if calendars.isEmpty { return [] }
        let format = ISO8601DateFormatter()
        guard let answer = await request([
            "type": "ha_calendar", "entity_ids": calendars,
            "start": format.string(from: start), "end": format.string(from: end),
        ]), answer["ok"].bool == true else { return nil }
        return HomeLogic.events(answer)
    }

    /// The lists page (#241): every list this TV may read; nil when not answered.
    func lists() async -> [HouseList]? {
        ListsLogic.parse(await request(["type": "tv_lists"]))
    }

    /// An item ticked off (or back on); false when refused or unanswered.
    func listCheck(list: String, uid: String, done: Bool) async -> Bool {
        await request(["type": "tv_list_check", "list": list, "uid": uid, "done": done])?["ok"].bool == true
    }

    /// A task's details (#239): nil when saved, else the server's words ("" when unanswered).
    func listUpdate(list: String, uid: String, patch: [String: Any]) async -> String? {
        var message = patch
        message["type"] = "tv_list_update"
        message["list"] = list
        message["uid"] = uid
        guard let answer = await request(message) else { return "" }
        return answer["ok"].bool == true ? nil : answer["error"].str
    }

    /// A one-press button, run by the server (backend tv/actions.py).
    @discardableResult
    func action(_ action: String, data: [String: Any]) -> Bool {
        let id = nextId
        nextId += 1
        return send(["type": "tv_action", "id": "a\(id)", "action": action, "data": data])
    }

    func refreshConfig() { send(["type": "get_config"]) }

    func event(_ kind: String, detail: String = "") {
        send(["type": "event", "kind": kind, "detail": detail])
    }
}
