import Combine
import Foundation

/// What the app keeps about its alarms between launches, in its defaults
/// (the Android app's Prefs): the block as last served, when, what went off,
/// its own snoozes, and the presses the server has not taken yet.
final class AlarmStore {
    private let defaults: UserDefaults
    private static let keys = ["served", "syncedAt", "fired", "snoozes", "pageSnoozes", "scheduled", "queue"]

    init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    private func key(_ name: String) -> String { "hf.alarms.\(name)" }

    var served: AlarmsConfig? {
        get { AlarmsConfig.parse(defaults.string(forKey: key("served"))) }
        set { defaults.set(newValue.map { Wire.text($0.json) }, forKey: key("served")) }
    }

    /// When the server was last heard with rules, on this device's clock (epoch ms).
    var syncedAt: Int64 {
        get { Int64(defaults.double(forKey: key("syncedAt"))) }
        set { defaults.set(Double(newValue), forKey: key("syncedAt")) }
    }

    var fired: Set<String> {
        get { Set(defaults.stringArray(forKey: key("fired")) ?? []) }
        set { defaults.set(newValue.sorted(), forKey: key("fired")) }
    }

    var snoozes: [AlarmRing] {
        get { AlarmRing.parseList(defaults.string(forKey: key("snoozes"))) }
        set { defaults.set(AlarmRing.listText(newValue), forKey: key("snoozes")) }
    }

    /// Snoozes pressed on the board while the server was away.
    var pageSnoozes: [AlarmRing] {
        get { AlarmRing.parseList(defaults.string(forKey: key("pageSnoozes"))) }
        set { defaults.set(AlarmRing.listText(newValue), forKey: key("pageSnoozes")) }
    }

    /// The rings set here now: these ring whether the server answers or not.
    var scheduled: [AlarmRing] {
        get { AlarmRing.parseList(defaults.string(forKey: key("scheduled"))) }
        set { defaults.set(AlarmRing.listText(newValue), forKey: key("scheduled")) }
    }

    var queue: [AlarmAction] {
        get { AlarmQueue.parse(defaults.string(forKey: key("queue"))) }
        set { defaults.set(AlarmQueue.text(newValue), forKey: key("queue")) }
    }

    func clear() { Self.keys.forEach { defaults.removeObject(forKey: key($0)) } }
}

/// The notifications that stand in for a ring while the app is not in front.
@MainActor
protocol AlarmNotifying: AnyObject {
    /// These rings, and no others, are waiting as notifications.
    func replace(with rings: [AlarmRing])
    /// The app is about to ring this one itself.
    func remove(key: String)
    /// The app is in front again: what iOS showed meanwhile has done its work.
    func removeDelivered()
    func removeAll()
}

/// The ring's sound.
@MainActor
protocol AlarmSounding: AnyObject {
    func start(_ ring: AlarmRing)
    func stop()
    /// Keep copies of the sounds these rings use.
    func keep(_ rings: [AlarmRing])
}

/// The board, asked what it is doing.
@MainActor
protocol PageAsking: AnyObject {
    /// The script's value, or nil when there is no page or no answer in time.
    func evaluate(_ script: String) async -> Any?
}

/// The server's two calls an alarm needs.
protocol AlarmServing {
    /// The config, or nil when the server did not answer.
    func alarmConfig() async -> [String: Any]?
    /// Snooze or dismiss; the status, or nil when the server could not be reached.
    func alarmAction(id: String, kind: String, at: Int64) async -> Int?
}

/// The app's side of the alarms, as a room's screen: the Android app's
/// AlarmScheduler, AlarmDue, AlarmRinging and AlarmActions in one place.
///
/// - In front (a room's screen under Guided Access always is): a timer comes
///   due at each ring; the page rings it if it can, else the app does, with
///   its own sound and its own Snooze and Dismiss.
/// - Not in front: iOS runs no timer for an app it has suspended, so every
///   ring ahead also waits as a local notification. It makes a sound once and
///   shows the alarm; opening the app from it rings properly.
@MainActor
final class AlarmCenter: ObservableObject {
    /// The alarm the app itself is ringing now.
    @Published private(set) var current: AlarmRing?
    /// The next ring set here, for the waiting face.
    @Published private(set) var next: AlarmRing?

    /// How many rings wait as notifications: iOS keeps 64 for the whole app.
    static let maxNotifications = 24
    /// The app takes a ring's notification back this long before it rings it itself.
    static let leadMs: Int64 = 3_000
    private static let syncedEveryMs: Int64 = 3 * 60_000

    private let store: AlarmStore
    private let notifier: AlarmNotifying
    private let sounder: AlarmSounding
    private let page: PageAsking
    private let server: AlarmServing
    private let now: () -> Int64
    private let sleep: (Int64) async -> Void
    /// The glass wakes for a ring (the room's screen is asked to).
    var onWake: () -> Void = {}

    private var waiting: [AlarmRing] = []
    private var timer: Task<Void, Never>?
    private var watch: Task<Void, Never>?
    private var draining = false
    private var inFront = true
    private var running = false
    private var lastOk: Int64 = 0
    private var lastFail: Int64 = 0
    private var ringingHere: Set<String> = []

    init(store: AlarmStore, notifier: AlarmNotifying, sounder: AlarmSounding, page: PageAsking,
         server: AlarmServing,
         now: @escaping () -> Int64 = { Int64(Date().timeIntervalSince1970 * 1000) },
         sleep: @escaping (Int64) async -> Void = { ms in
             try? await Task.sleep(nanoseconds: UInt64(max(ms, 0)) * 1_000_000)
         }) {
        self.store = store
        self.notifier = notifier
        self.sounder = sounder
        self.page = page
        self.server = server
        self.now = now
        self.sleep = sleep
    }

    // MARK: the room's screen

    /// The alarms as last served are set again: the server may not answer for a while.
    func start() {
        running = true
        sync()
    }

    /// The screen is going away. The notifications stay: they are what rings
    /// when the app is not there.
    func stop() {
        running = false
        timer?.cancel()
        watch?.cancel()
        if current != nil {
            sounder.stop()
            current = nil
        }
        waiting = []
    }

    /// Not a room's screen any more (unpaired, or someone's own app now): a
    /// room's alarms are not a phone's. Everything set here is taken back.
    func forget() {
        stop()
        notifier.removeAll()
        store.clear()
        next = nil
    }

    func foregrounded() {
        inFront = true
        guard running else { return }
        notifier.removeDelivered()
        sync()
    }

    func backgrounded() {
        inFront = false
        timer?.cancel()
        // The ring due in the next seconds had its notification taken back: set it again.
        if running { sync() }
    }

    // MARK: the server's word

    /// A config answer or a report's reply.
    func heard(_ object: [String: Any]) {
        lastOk = now()
        if let block = object["alarms"] as? [String: Any] {
            let cfg = AlarmsConfig.from(block)
            served(cfg)
            heardRinging(cfg.ringing)
        }
        if !store.queue.isEmpty { Task { await self.drain() } }
        Task { await self.readPageSnoozes() }
    }

    func unreachable() { lastFail = now() }

    /// The served block; only a change touches what is set.
    func served(_ cfg: AlarmsConfig) {
        let time = now()
        let changed = store.served != cfg
        let moved = cfg.rules != nil
            && (changed || !(0...Self.syncedEveryMs).contains(time - store.syncedAt))
        if moved { store.syncedAt = time }
        // Every reply, not only a change: a sound that failed to download is tried again.
        sounder.keep(AlarmRules.expected(cfg, syncedAt: store.syncedAt, now: time))
        if changed { store.served = cfg }
        if changed || moved { sync() }
    }

    /// An alarm the server says rings here that it did not say before wakes
    /// the glass: the page rings it, and a dark screen would hide it.
    private func heardRinging(_ ringing: [String]?) {
        let queued = Set(store.queue.map(\.id))
        let fresh = AlarmPolicy.newlyRinging(before: ringingHere, ringing: ringing).subtracting(queued)
        ringingHere = Set(ringing ?? [])
        if !fresh.isEmpty && current == nil { onWake() }
    }

    /// Snoozes pressed on the board with the server away ring here too.
    func readPageSnoozes() async {
        let answer = await page.evaluate(AlarmPolicy.snoozesScript)
        guard let rings = AlarmPolicy.pageSnoozes(answer, served: store.served?.upcoming ?? []),
              rings != store.pageSnoozes else { return }
        store.pageSnoozes = rings
        sync()
    }

    // MARK: what is set

    /// Sets what is wanted and takes out what is not.
    func sync() {
        let time = now()
        let fired = AlarmPlan.pruneFired(store.fired, now: time)
        let snoozes = AlarmPlan.pruneSnoozes(store.snoozes, fired: fired, now: time)
        let pageSnoozes = AlarmPlan.pruneSnoozes(store.pageSnoozes, fired: fired, now: time)
        let served = store.served
        let server = AlarmRules.expected(served, syncedAt: store.syncedAt, now: time)
            + AlarmPlan.stillDue(scheduled: store.scheduled, ringing: served?.ringing, fired: fired,
                                 now: time)
        let wanted = AlarmPlan.wanted(server: server, snoozes: snoozes + pageSnoozes, fired: fired,
                                      now: time)
        if store.fired != fired { store.fired = fired }
        if store.snoozes != snoozes { store.snoozes = snoozes }
        if store.pageSnoozes != pageSnoozes { store.pageSnoozes = pageSnoozes }
        if store.scheduled != wanted { store.scheduled = wanted }
        let ahead = wanted.filter { $0.at > time }
        next = ahead.first
        notifier.replace(with: Array(ahead.prefix(Self.maxNotifications)))
        arm(wanted)
    }

    /// The timer for the next ring. Only in front: behind another app iOS
    /// stops the clock, and the notification is what rings.
    private func arm(_ wanted: [AlarmRing]) {
        timer?.cancel()
        guard running, inFront, let ring = wanted.first else { return }
        timer = Task { [weak self] in
            guard let self else { return }
            let lead = ring.at - Self.leadMs - self.now()
            if lead > 0 { await self.sleep(lead) }
            if Task.isCancelled { return }
            // Ours now: the notification would be a second ring on top of the app's.
            self.notifier.remove(key: ring.key)
            let rest = ring.at - self.now()
            if rest > 0 { await self.sleep(rest) }
            if Task.isCancelled { return }
            Task { await self.due(ring) }
        }
    }

    // MARK: a ring is due

    /// The page rings it if it can, else the app does (AlarmDue on Android).
    func due(_ ring: AlarmRing) async {
        guard !store.fired.contains(ring.key) else { return }
        store.fired = store.fired.union([ring.key])
        sync()
        if AlarmPolicy.tooLate(at: ring.at, now: now()) {
            NSLog("HfAlarm: alarm came due too late to ring; skipped")
            return
        }
        let started = now()
        let recentlyUp = AlarmPolicy.recentlyUp(lastOk: lastOk, lastFail: lastFail, now: started)
        let probe = Probe()
        // Is the server there now? Only worth asking when it was a moment ago.
        if recentlyUp { Task { probe.answer = await self.server.alarmConfig() != nil } }
        while running {
            let answer = await page.evaluate(AlarmPolicy.askScript)
            let pageRings = !AlarmPolicy.nativeShouldRing(id: ring.id, answer: answer)
            switch AlarmPolicy.who(pageRings: pageRings, waitedMs: now() - started,
                                   recentlyUp: recentlyUp, probe: probe.answer) {
            case .page:
                NSLog("HfAlarm: the page is ringing the alarm; waking the screen for it")
                onWake()
                return
            case .native:
                NSLog("HfAlarm: the page is not ringing the alarm (%@); the app rings it",
                      !recentlyUp || probe.answer != true ? "server away" : "page silent")
                startRinging(ring)
                return
            case .wait:
                await sleep(AlarmPolicy.pageAskEveryMs)
            }
        }
    }

    @MainActor private final class Probe { var answer: Bool? }

    /// The app rings it: the sound, the face (`current`), and the checks on the page and the server.
    private func startRinging(_ incoming: AlarmRing) {
        let (ring, queue) = AlarmPolicy.arrive(current: current, waiting: waiting, incoming: incoming)
        waiting = queue
        guard ring == incoming, current != incoming else { return }
        current = ring
        sounder.start(ring)
        onWake()
        watch?.cancel()
        watch = Task { [weak self] in await self?.watch(ring) }
    }

    /// While the app rings: the page taking over (the network is back), the
    /// server saying it no longer rings here (answered on another screen),
    /// and the 30 minutes the server itself gives a ring.
    private func watch(_ ring: AlarmRing) async {
        let began = now()
        var sinceServer: Int64 = 0
        while !Task.isCancelled {
            await sleep(AlarmPolicy.pollMs)
            if Task.isCancelled || current != ring { return }
            if now() - began >= AlarmPolicy.ringLimitMs { return end() }
            let answer = await page.evaluate(AlarmPolicy.askScript)
            if Task.isCancelled || current != ring { return }
            if !AlarmPolicy.nativeShouldRing(id: ring.id, answer: answer) {
                NSLog("HfAlarm: the page took over the ring; the app stops")
                return end()
            }
            sinceServer += AlarmPolicy.pollMs
            guard sinceServer >= AlarmPolicy.serverPollMs else { continue }
            sinceServer = 0
            let config = await server.alarmConfig()
            if Task.isCancelled || current != ring { return }
            if AlarmPolicy.serverEnded(id: ring.id, config: config) {
                NSLog("HfAlarm: the server says the alarm no longer rings here; the app stops")
                return end()
            }
        }
    }

    // MARK: the presses

    /// Ring again in its snooze minutes, whatever the server hears.
    func snooze() {
        guard let ring = current else { return }
        store.snoozes = store.snoozes + [AlarmPlan.snoozed(ring, now: now())]
        send(id: ring.id, kind: AlarmQueue.snooze)
        end()
    }

    func dismiss() {
        guard let ring = current else { return }
        send(id: ring.id, kind: AlarmQueue.dismiss)
        end()
    }

    /// A press on a ring's notification (AlarmNotificationActions.swift), made
    /// while the app was not in front: answered as on the app's own ring. The
    /// ring does not ring again when the app opens; a snooze waits as a
    /// notification of its own. Returns once the server was told, or could not be.
    func answered(_ ring: AlarmRing, snooze: Bool) async {
        if current == ring {
            if snooze { self.snooze() } else { dismiss() }
        } else {
            store.fired = store.fired.union([ring.key])
            if snooze { store.snoozes = store.snoozes + [AlarmPlan.snoozed(ring, now: now())] }
            notifier.remove(key: ring.key)
            store.queue = AlarmQueue.add(
                store.queue,
                AlarmAction(id: ring.id, kind: snooze ? AlarmQueue.snooze : AlarmQueue.dismiss, atMs: now()))
            tellPage()
            sync()
        }
        await drain()
    }

    /// Ends this ring here, then rings the next one waiting, if any.
    private func end() {
        watch?.cancel()
        sounder.stop()
        current = nil
        let (following, rest) = AlarmPolicy.next(waiting: waiting, now: now())
        waiting = rest
        if let following { startRinging(following) }
        sync()
    }

    /// Every press goes into the queue first and leaves it only once the
    /// server has settled it, so a press made offline arrives later.
    private func send(id: String, kind: String) {
        store.queue = AlarmQueue.add(store.queue, AlarmAction(id: id, kind: kind, atMs: now()))
        tellPage()
        Task { await self.drain() }
    }

    /// Sends what is queued, oldest first; stops at the first press the server did not take.
    func drain() async {
        guard !draining else { return }
        draining = true
        defer { draining = false }
        let queue = AlarmQueue.prune(store.queue, now: now())
        store.queue = queue
        guard !queue.isEmpty else { return }
        for action in queue {
            let code = await server.alarmAction(id: action.id, kind: action.kind, at: action.atMs)
            NSLog("HfAlarm: %@ sent: %@", action.kind, code.map(String.init) ?? "no answer; kept")
            if !AlarmQueue.settled(code) { break }
            store.queue = store.queue.filter { $0 != action }
        }
        tellPage()
    }

    /// Tells the page which alarms have a press on its way, so the board does
    /// not ring one answered here before the press lands. Also on every page load.
    func tellPage() {
        let script = AlarmPolicy.answeredScript(Set(store.queue.map(\.id)))
        Task { _ = await self.page.evaluate(script) }
    }

    /// An alarm rings here now, by the app or (as the server last said) the page.
    var busy: Bool { current != nil }
}
