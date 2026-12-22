import Foundation

/// The personal app's check with its server while nobody is looking at its
/// board: the messages for its person, shown as notifications, and what its
/// widgets need to know. What the Android app's `Personal.poll` does
/// (tv-app/tablet Personal.kt), asked on every open, by iOS's background
/// refresh when iOS allows it, and when a push from the server says so.
@MainActor
final class PersonalSync {
    private let store: PairingStore
    let prefs: PersonalPrefs
    private let files: SharedFiles
    private let notifier: Notifying
    private let send: HTTPSend
    private let form: String
    /// Ask the widgets (and the control) to draw themselves again.
    var reloadWidgets: () -> Void = {}

    init(store: PairingStore, prefs: PersonalPrefs, files: SharedFiles, notifier: Notifying,
         send: @escaping HTTPSend, form: String) {
        self.store = store
        self.prefs = prefs
        self.files = files
        self.notifier = notifier
        self.send = send
        self.form = form
    }

    /// Paired at all, in either use.
    var pairedAtAll: Bool { store.load() != nil }

    /// Paired, and someone's own app.
    var personal: Bool { store.load() != nil && store.use == .personal }

    private func client(recheckLan: Bool = false) -> PersonalClient? {
        guard let pairing = store.load() else { return nil }
        let known = store.known
        let bases = ServerChoice.order(
            lan: pairing.serverURL, publicURL: known.publicURL, lastGood: known.lastGood,
            recheckLan: recheckLan)
        return PersonalClient(bases: bases, token: pairing.token, send: send)
    }

    /// Tell the widgets what the app is and where its server is. Called at
    /// launch and whenever pairing, the use or the control's scene changes.
    func publishLink() {
        let pairing = store.load()
        let known = store.known
        var link = AppLink()
        if let pairing, store.use == .personal {
            link = AppLink(
                personal: true, lan: pairing.serverURL, publicURL: known.publicURL,
                lastGood: known.lastGood, person: files.link.person,
                tileEntity: prefs.tileEntity, tileName: prefs.tileName)
        }
        #if targetEnvironment(simulator)
        SharedCredentials.keepForSimulator(link.personal ? pairing?.token : nil, files: files)
        #endif
        let before = files.link
        guard link != before else { return }
        files.save(link)
        if !link.personal { files.remove("snapshot") }
        reloadWidgets()
    }

    enum Polled: Equatable {
        /// Not someone's own app: nothing was asked.
        case notPersonal
        case unreachable
        case rejected
        /// The server answered; how many notifications were posted.
        case answered(posted: Int)
    }

    /// One check: the new messages as notifications, the widgets' next event.
    @discardableResult
    func poll(recheckLan: Bool = false) async -> Polled {
        guard personal, let client = client(recheckLan: recheckLan) else { return .notPersonal }
        switch await client.personal(form: form) {
        case .unreachable: return .unreachable
        case .rejected: return .rejected
        case .ok(_, let object):
            let posted = await absorb(object)
            // The server answers: what was added or ticked with no connection goes now.
            await flushOutbox()
            return .answered(posted: posted)
        }
    }

    // MARK: the offline queue, quick add

    /// The queue of what waits to be sent (Shared/Outbox.swift), over this app's addresses.
    var outbox: Outbox {
        let store = store
        return Outbox(files: files, token: { store.load()?.token }, send: send, bases: {
            guard let pairing = store.load() else { return [] }
            let known = store.known
            return ServerChoice.order(lan: pairing.serverURL, publicURL: known.publicURL,
                                      lastGood: known.lastGood, recheckLan: false)
        })
    }

    /// Send what waits. What the server refused for good is said once, as a
    /// notification, unless a sheet in front says it itself (`quiet`).
    @discardableResult
    func flushOutbox(quiet: Set<String> = []) async -> Outbox.Report {
        guard personal else { return Outbox.Report() }
        let report = await outbox.flush()
        if report.changedChores || !report.lost.isEmpty { reloadWidgets() }
        let tell = report.dropped.filter { !quiet.contains($0.id) }
        if !tell.isEmpty, await notifier.permission() == .allowed {
            for item in tell {
                await notifier.show(PlainNote(
                    identifier: InboxNames.droppedPrefix + item.id, title: InboxL10n.outboxDropped(item.label),
                    body: report.said[item.id] ?? "", thread: InboxNames.thread))
            }
        }
        return report
    }

    /// Quick add: queue it and try to send it now. `.retry` when it waits in
    /// the queue for a connection; with `.drop`, the server's words.
    func submit(_ item: Pending) async -> (Outcome, String?) {
        guard personal else { return (.drop, nil) }
        outbox.add(item)
        let report = await flushOutbox(quiet: [item.id])
        return (report.outcomes[item.id] ?? .retry, report.said[item.id])
    }

    /// What quick add offers, as last known; `known` false before the server ever said.
    var quickChoices: (choices: QuickChoices, known: Bool) {
        guard let kept = prefs.quickChoices else { return (QuickChoices(), false) }
        return (QuickChoices.from(kept), true)
    }

    /// Ask the server what quick add offers now (a calendar added since, a new profile).
    @discardableResult
    func refreshQuickChoices() async -> QuickChoices? {
        guard personal, let answer = await client()?.quickChoices() else { return nil }
        prefs.quickChoices = answer
        return QuickChoices.from(answer)
    }

    // MARK: the household inbox

    /// The household inbox's notifications: an item that is new, or that was read again and proposes more.
    private func notifyInbox(_ waiting: [InboxWaiting]) async -> Int {
        let known = prefs.inboxNotified
        let fresh = InboxNotifyPolicy.fresh(waiting, known: known)
        var posted = 0
        if !fresh.isEmpty, prefs.notifyMessages {
            // Not allowed (yet): kept for when notifications are.
            guard await notifier.permission() == .allowed else { return 0 }
            for item in fresh {
                await notifier.show(PlainNote(
                    identifier: InboxNames.identifier(item.id),
                    title: item.headline.trimmingCharacters(in: .whitespaces).isEmpty ? InboxL10n.inboxTitle : item.headline,
                    body: InboxL10n.inboxNotifyText, thread: InboxNames.thread,
                    info: [InboxNames.itemKey: item.id]))
                posted += 1
            }
        }
        prefs.inboxNotified = InboxNotifyPolicy.remembered(waiting, known: known)
        return posted
    }

    /// What the household inbox holds for this person.
    enum InboxAnswer: Equatable {
        case items([InboxEntry])
        case away
    }

    func inbox() async -> InboxAnswer {
        guard let result = await client()?.inbox(), result.ok else { return .away }
        return .items(InboxEntry.parseAll(result.object))
    }

    /// Approve (with edits) or reject one proposal: the item as it is after,
    /// or the server's words for why not (nil: it did not answer).
    enum Decided: Equatable {
        case done(InboxEntry)
        case failed(String?)
    }

    func decide(item: String, proposal: String, approve: Bool, edits: [String: Any]? = nil) async -> Decided {
        guard let result = await client()?.decide(item: item, proposal: proposal, approve: approve, edits: edits),
              let status = result.status else { return .failed(nil) }
        guard (200..<300).contains(status) else { return .failed(result.detail.map { String($0.prefix(200)) }) }
        let entry = InboxEntry.from(result.object, id: result.object["id"] as? String ?? item)
        // Nothing of it left to decide: its notification has done its work.
        if !entry.proposals.contains(where: \.waiting) { notifier.clear(identifiers: [InboxNames.identifier(item)]) }
        return .done(entry)
    }

    /// A code that links this person's Signal: or the server's words for why not
    /// (nil: it did not answer).
    enum SignalCoded: Equatable {
        case made(ChatLink)
        case failed(String?)
    }

    func signalCode() async -> SignalCoded { await chatCode(signal: true) }
    func telegramCode() async -> SignalCoded { await chatCode(signal: false) }

    private func chatCode(signal: Bool) async -> SignalCoded {
        let sent = signal ? await client()?.signalCode() : await client()?.telegramCode()
        guard let result = sent, result.status != nil else { return .failed(nil) }
        guard result.ok, let made = ChatLink.parse(result.object, site: signal ? "https://signal.me/" : "https://t.me/") else {
            return .failed(result.detail.map { String($0.prefix(200)) })
        }
        return .made(made)
    }

    /// What an answer of `GET /api/agent/personal` means for the phone.
    @discardableResult
    func absorb(_ object: [String: Any]) async -> Int {
        let state = PersonalState.from(object)
        if state.use == .room {
            // The admin made it a room's screen: the board follows at its next
            // open (RoomModel); a wall has no notifications.
            notifier.clear(messageIds: nil)
            return 0
        }
        var link = files.link
        if link.personal, link.person != (state.person ?? "") {
            link.person = state.person ?? ""
            files.save(link)
        }
        let before = files.snapshot
        let snapshot = before.merged(object, at: Date())
        files.save(snapshot)
        if snapshot.nextEvent != before.nextEvent { reloadWidgets() }
        let messages = await notify(InboxMessage.parseAll(object["messages"]))
        return messages + (await notifyInbox(InboxWaiting.parseAll(object["inbox"])))
    }

    private func notify(_ messages: [InboxMessage]) async -> Int {
        let known = prefs.notified
        let fresh = InboxPolicy.fresh(messages, notified: known)
        var posted = 0
        if !fresh.isEmpty, prefs.notifyMessages {
            // Not allowed (yet): kept for when notifications are.
            guard await notifier.permission() == .allowed else { return 0 }
            for message in fresh {
                await notifier.post(LocalNote(
                    messageId: message.id,
                    title: message.from.isEmpty ? PersonalL10n.notifyTitle : PersonalL10n.notifyFrom(message.from),
                    body: message.text))
                posted += 1
            }
        }
        prefs.notified = InboxPolicy.remembered(messages, notified: known)
        return posted
    }

    /// A push from the server showed this message already: the next check does not show it again.
    func noteShown(_ messageId: String) {
        var known = prefs.notified
        guard !known.contains(messageId) else { return }
        known.insert(messageId, at: 0)
        prefs.notified = Array(known.prefix(InboxPolicy.remembered))
    }

    /// A message opened from its notification, or answered with **Got it**:
    /// seen everywhere, and its notification put away.
    func seen(_ messageId: String) async {
        notifier.clear(messageIds: [messageId])
        // No longer new on the messages widget (#241), whatever the server answers:
        // its next answer says again.
        let before = files.snapshot
        let after = before.seen(messageId)
        if after != before {
            files.save(after)
            reloadWidgets()
        }
        guard let client = client() else { return }
        _ = await client.messageSeen(id: messageId)
    }

    /// Give the server this device's Apple Push Notification token. True when it took it.
    @discardableResult
    func registerPush(environment: String, bundleId: String) async -> Bool {
        let token = prefs.pushToken
        guard personal, !token.isEmpty, let client = client() else { return false }
        return await client.registerPush(token: token, environment: environment, bundleId: bundleId).ok
    }

    /// The scenes and scripts the control may run; nil when the server did not answer.
    func tileChoices() async -> [TileChoice]? {
        await client()?.tileChoices()
    }

    func chooseTile(_ choice: TileChoice) {
        prefs.tileEntity = choice.entityId
        prefs.tileName = choice.name
        publishLink()
        // The link may be unchanged in every other way; the control's name is not.
        reloadWidgets()
    }

    /// Unpaired: nothing of the pairing is left on the phone.
    func forget() {
        notifier.clear(messageIds: nil)
        outbox.clear()
        prefs.forget()
        publishLink()
    }
}
