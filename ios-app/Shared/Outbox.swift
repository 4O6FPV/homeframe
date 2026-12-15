import Foundation

/// The personal app's offline queue (the Android app's `Outbox`, `Pending`
/// and `OutboxPolicy`: tv-app/tablet Quick.kt, QuickLogic.kt). What was added
/// or ticked with no connection waits in the app group and is sent, oldest
/// first, when the server answers again. Each item carries its own id
/// (`client_id`), so the server does it once however often it is sent
/// (backend panels/quick.py `_Done`). Compiled into the app and its widget
/// extension: a tick on the widget is queued by the extension itself.

/// One thing waiting to be sent: an action of `POST /api/agent/personal/do`.
struct Pending: Codable, Equatable, Identifiable {
    /// The action's `client_id`.
    var id: String
    /// "chore", "claim", "fed", "event", "task", "todo", "meal" or "message".
    var kind: String
    /// What the person calls it, for "Couldn't add …".
    var label: String
    /// The action as JSON text, without its `client_id`.
    var body: String
    /// When it was made, in milliseconds.
    var addedAt: Double
    var tries = 0

    init(id: String = Outbox.newId(), kind: String, label: String, body: [String: Any], addedAt: Date) {
        self.id = id
        self.kind = kind
        self.label = label
        self.body = (try? JSONSerialization.data(withJSONObject: body, options: [.sortedKeys]))
            .map { String(decoding: $0, as: UTF8.self) } ?? "{}"
        self.addedAt = (addedAt.timeIntervalSince1970 * 1000).rounded()
    }

    var action: [String: Any] {
        (body.data(using: .utf8).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]) ?? [:]
    }

    var added: Date { Date(timeIntervalSince1970: addedAt / 1000) }

    /// A tick's chore, and what it asks for.
    var choreId: String? { kind == "chore" ? action["chore_id"] as? String : nil }
    var done: Bool { action["done"] as? Bool ?? true }

    /// A chore up for grabs claimed on the widget (#136).
    static func claim(choreId: String, name: String, id: String = Outbox.newId(), at: Date) -> Pending {
        Pending(id: id, kind: "claim", label: name, body: ["kind": "claim", "chore_id": choreId], addedAt: at)
    }

    /// A pet fed from the widget (#136).
    static func fed(petId: String, name: String, id: String = Outbox.newId(), at: Date) -> Pending {
        Pending(id: id, kind: "fed", label: name, body: ["kind": "fed", "pet_id": petId], addedAt: at)
    }

    /// A chore ticked (or unticked) on the widget.
    static func tick(choreId: String, name: String, done: Bool, id: String = Outbox.newId(), at: Date) -> Pending {
        Pending(id: id, kind: "chore", label: name,
                body: ["kind": "chore", "chore_id": choreId, "done": done], addedAt: at)
    }
}

/// What the server's answer to an action means for the queue.
enum Outcome: Equatable {
    case sent
    /// Never as sent (a refusal, a bad request): dropped, and the person is told.
    case drop
    /// Later: no answer, the server busy or away, a proxy's sign-in page.
    case retry
}

enum OutboxPolicy {
    /// The most kept waiting at once; the oldest give way.
    static let maxItems = 100
    /// After this many failed tries over days, an item is given up.
    static let maxTries = 200
    /// A tick this fresh is sent as it is; an older one is first held against
    /// the server's state (`ChoreTicks.settle`).
    static let freshSeconds: TimeInterval = 60

    static func outcome(status: Int?) -> Outcome {
        guard let status else { return .retry }
        if (200..<300).contains(status) { return .sent }
        // 401: the key was revoked or a sign-in page answered; kept for when it is fixed.
        if status == 408 || status == 429 || status == 401 { return .retry }
        if (400..<500).contains(status) { return .drop }
        return .retry
    }
}

/// The chore ticks in the queue: what the widget shows, and which still count.
enum ChoreTicks {
    /// The server's chores with every tick still waiting already applied, so
    /// a tick shows at once and stays until the server has it.
    static func applied(_ chores: [ChoreItem], queue: [Pending]) -> [ChoreItem] {
        var asked: [String: Bool] = [:]
        for item in queue { if let id = item.choreId { asked[id] = item.done } }
        return chores.map { chore in
            var next = chore
            if let done = asked[chore.id] { next.done = done }
            return next
        }
    }

    /// Which waiting ticks to send, and which have lost, once the server says
    /// how their chores are now (`chores`: nil when it did not say).
    ///
    /// A tick loses when it is older than its chore's current state:
    /// - a later tick of the same chore is in the queue (the last one counts);
    /// - it was made on an earlier day (today's chore is a new one);
    /// - the chore is not on their list today any more;
    /// - the chore already is what the tick asks for (someone ticked it on
    ///   another screen since: its state moved after the phone last saw it).
    static func settle(_ ticks: [Pending], chores: [ChoreItem]?, now: Date,
                       calendar: Calendar = .current) -> (send: [Pending], lost: [Pending]) {
        var last: [String: String] = [:]
        for tick in ticks { if let id = tick.choreId { last[id] = tick.id } }
        var send: [Pending] = [], lost: [Pending] = []
        for tick in ticks {
            guard let id = tick.choreId else { continue }
            let current = chores?.first { $0.id == id }
            let stale = last[id] != tick.id
                || !calendar.isDate(tick.added, inSameDayAs: now)
                || (chores != nil && (current == nil || current?.done == tick.done))
            if stale { lost.append(tick) } else { send.append(tick) }
        }
        return (send, lost)
    }
}

/// The claims and feedings in the queue (#136): shown at once on the widget,
/// as the Android app's `ChoresView` does, until the server has them.
enum WidgetQueue {
    /// The kinds the chores widget queues; their answer is its fresh state.
    static let kinds: Set<String> = ["chore", "claim", "fed"]

    static func apply(_ snapshot: WidgetSnapshot, queue: [Pending], now: Date) -> WidgetSnapshot {
        var next = snapshot
        let claimed = queue.filter { $0.kind == "claim" }.compactMap { $0.action["chore_id"] as? String }
        if let grabs = snapshot.grabs {
            let added = claimed.compactMap { id in grabs.first { $0.id == id } }
                .filter { grab in !(snapshot.chores ?? []).contains { $0.id == grab.id } }
                .map { ChoreItem(id: $0.id, name: $0.name, points: $0.points, done: true) }
            if !added.isEmpty { next.chores = (snapshot.chores ?? []) + added }
            next.grabs = grabs.filter { !claimed.contains($0.id) }
        }
        let feedings = queue.filter { $0.kind == "fed" }
        if let pets = snapshot.pets, !feedings.isEmpty {
            let stamp = ISO8601DateFormatter().string(from: now)
            next.pets = pets.map { pet in
                var pet = pet
                for item in feedings where item.action["pet_id"] as? String == pet.id {
                    if item.action["undo"] as? Bool == true { pet.fed = Array(pet.fed.dropLast()) }
                    else { pet.fed.append(Feeding(at: stamp, byName: nil)) }
                }
                return pet
            }
        }
        return next
    }
}

/// The queue itself, in the app group (`outbox.json`).
struct Outbox {
    var files: SharedFiles = .group
    var token: () -> String? = { SharedCredentials.token() }
    var send: HTTPSend = SharedHTTP.send
    var now: () -> Date = { Date() }
    var calendar: Calendar = .current
    /// The addresses to try; the widgets' own link when nil.
    var bases: (() -> [String])?

    static func newId() -> String { UUID().uuidString.lowercased() }

    /// What a flush came to, per item it dealt with.
    struct Report: Equatable {
        var outcomes: [String: Outcome] = [:]
        /// The server's words for a refusal, per item.
        var said: [String: String] = [:]
        /// Items dropped for good (refused, or tried too often), to tell the person.
        var dropped: [Pending] = []
        /// Ticks that lost to their chore's current state: nothing to tell.
        var lost: [Pending] = []
        var changedChores = false
    }

    var items: [Pending] { files.read([Pending].self, "outbox") ?? [] }

    private func change(_ transform: ([Pending]) -> [Pending]) {
        // Read again each time: the app and its widget extension both write here.
        let next = transform(items)
        if next.isEmpty { files.remove("outbox") } else { files.write(next, "outbox") }
    }

    /// Queue it. Past the cap the oldest give way (returned, to be said).
    @discardableResult
    func add(_ item: Pending) -> [Pending] {
        var over: [Pending] = []
        change { all in
            let next = all.filter { $0.id != item.id } + [item]
            over = Array(next.prefix(max(0, next.count - OutboxPolicy.maxItems)))
            return Array(next.dropFirst(over.count))
        }
        return over
    }

    func clear() { files.remove("outbox") }

    private func client() -> PersonalClient? {
        guard let token = token() else { return nil }
        // The app gives its own addresses; the widget extension reads the link the app left it.
        let link = files.link
        guard let all = bases?() ?? (link.personal ? link.bases : nil), !all.isEmpty else { return nil }
        return PersonalClient(bases: all, token: token, send: send)
    }

    /// Send what waits, oldest first, stopping at the first that cannot go
    /// now (it and the rest wait, in order). `kinds`: only these (the widget
    /// extension sends ticks alone; the app sends everything and says what
    /// was dropped).
    func flush(kinds: Set<String>? = nil) async -> Report {
        var report = Report()
        guard !items.isEmpty, let client = client() else { return report }
        guard OutboxGate.shared.enter(files.directory) else { return report }
        defer { OutboxGate.shared.leave(files.directory) }

        func wanted(_ item: Pending) -> Bool { kinds?.contains(item.kind) ?? true }
        // Ticks that waited are held against the server's state first.
        let ticks = items.filter { $0.kind == "chore" && wanted($0) }
        let waited = ticks.contains { $0.tries > 0 || now().timeIntervalSince($0.added) > OutboxPolicy.freshSeconds }
            || Set(ticks.compactMap(\.choreId)).count < ticks.count
        if waited {
            var chores: [ChoreItem]?
            switch await client.personal(widgets: ["chores"]) {
            case .ok(_, let object):
                chores = ChoreItem.parseAll(object["chores"])
                if object["use"] as? String != "room" {
                    files.save(files.snapshot.merged(object, at: now()))
                    report.changedChores = true
                }
            case .rejected:
                break
            case .unreachable:
                // Still away: everything waits as it is.
                return report
            }
            let (_, lost) = ChoreTicks.settle(ticks, chores: chores, now: now(), calendar: calendar)
            if !lost.isEmpty {
                let gone = Set(lost.map(\.id))
                change { $0.filter { !gone.contains($0.id) } }
                report.lost = lost
                for tick in lost { report.outcomes[tick.id] = .drop }
            }
        }

        for item in items where wanted(item) {
            var action = item.action
            action["client_id"] = item.id
            let result = await client.act(action)
            let outcome = OutboxPolicy.outcome(status: result.status)
            report.outcomes[item.id] = outcome
            if let detail = result.detail { report.said[item.id] = String(detail.prefix(200)) }
            switch outcome {
            case .sent:
                change { $0.filter { $0.id != item.id } }
                if WidgetQueue.kinds.contains(item.kind) {
                    var snapshot = files.snapshot
                    if let chores = ChoreItem.parseAll(result.object["chores"]) {
                        snapshot.chores = chores
                    } else if let id = item.choreId, let at = snapshot.chores?.firstIndex(where: { $0.id == id }) {
                        snapshot.chores?[at].done = item.done
                    }
                    if let grabs = GrabItem.parseAll(result.object["grabs"]) { snapshot.grabs = grabs }
                    if let pets = PetItem.parseAll(result.object["pets"]) { snapshot.pets = pets }
                    snapshot.updatedAt = now()
                    files.save(snapshot)
                    report.changedChores = true
                }
            case .drop:
                change { $0.filter { $0.id != item.id } }
                if item.kind == "chore" { report.lost.append(item) } else { report.dropped.append(item) }
            case .retry:
                if item.tries + 1 >= OutboxPolicy.maxTries {
                    change { $0.filter { $0.id != item.id } }
                    report.dropped.append(item)
                    report.outcomes[item.id] = .drop
                } else {
                    change { $0.map { one in
                        var next = one
                        if one.id == item.id { next.tries += 1 }
                        return next
                    } }
                }
                return report
            }
        }
        return report
    }
}

/// One flush at a time per queue in a process (another process's is made
/// harmless by the server: an action is done once per `client_id`).
final class OutboxGate: @unchecked Sendable {
    static let shared = OutboxGate()
    private let lock = NSLock()
    private var busy: Set<String> = []

    func enter(_ directory: URL?) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return busy.insert(directory?.path ?? "").inserted
    }

    func leave(_ directory: URL?) {
        lock.lock()
        defer { lock.unlock() }
        busy.remove(directory?.path ?? "")
    }
}
