import Combine
import Foundation

/// The glass itself: its brightness, and what the device says about itself.
/// The app's is UIKit's (`DeviceGlass`); the tests' records what was asked.
@MainActor
protocol Glass: AnyObject {
    /// 0...100, walked over `rampMs` when that is more than nothing.
    func setBrightness(percent: Int, rampMs: Int)
    /// Give the brightness back to what the person had set.
    func restoreBrightness()
    /// Hold Auto-Lock off, so the screen stays on.
    func keepAwake(_ on: Bool)
    func readDevice() -> DeviceReading
}

struct DeviceReading: Equatable {
    var battery: Int?
    var plugged: Bool?
    var charging: Bool?
    var network: String?
    var foreground = true
    /// A Guided Access session holds the device to this app.
    var guidedAccess: Bool?
}

/// The addresses a personal app has learned, kept between launches.
struct KnownServers: Equatable {
    /// The house's address away from home, "" for none.
    var publicURL = ""
    /// The address that answered last.
    var lastGood = ""
}

/// The paired board in a web view, in one of the app's two uses (`Use`).
///
/// As a **room's screen** it is kept honest with the server the way the
/// Android app's service is (tv-app/tablet AgentService.kt): its config, a
/// report every `heartbeatSeconds`, the directive socket, the screen held on,
/// the server's brightness and "off", and the hidden exit.
///
/// As **someone's personal app** it is the Android app's phone mode
/// (Personal.kt): the person's board, a check-in on every open
/// (`GET /api/agent/personal`), the house's public address when away, and
/// nothing of a kiosk: no keep-awake, no brightness, no socket, no reports.
@MainActor
final class RoomModel: ObservableObject {
    let pairing: Pairing
    let use: Use
    @Published private(set) var config = AgentConfig()
    /// The page to show; a change loads it.
    @Published private(set) var pageURL: URL?
    /// Counts up to ask the web view for the same page again.
    @Published private(set) var reloads = 0
    /// The page would not load: the waiting face is up and a retry is due.
    @Published private(set) var offline = false
    /// The server asked for the screen off: black, at the lowest brightness.
    @Published private(set) var blackout = false
    /// Whose app it is, as the server last said.
    @Published private(set) var person: String?
    private(set) var known: KnownServers

    private var controller: ScreenController
    private var exitTaps = ExitTapDetector()
    private var loadBackoff = Backoff(initial: 2, cap: 10)
    private var socketBackoff = Backoff(initial: 2, cap: 30)
    private var touched = false
    private var tasks: [Task<Void, Never>] = []
    private var retry: Task<Void, Never>?
    private var checkIn: Task<Void, Never>?
    private let glass: Glass
    private let transport: Transport
    private let appVersion: String
    private let form: String
    private let runsSocket: Bool
    /// A room's screen's alarms and intercom (Room/RoomFeatures.swift); none as someone's own app.
    let features: RoomFeatures?
    /// The key was refused: the screen was removed in the admin, or paired again.
    var onRejected: () -> Void = {}
    /// Five taps in the corner of a room's screen.
    var onSettingsAsked: () -> Void = {}
    /// The server says the app is for something else now (the admin switched it).
    var onUseChanged: (Use) -> Void = { _ in }
    /// A personal app learned an address: keep it.
    var onServersKnown: (KnownServers) -> Void = { _ in }

    init(pairing: Pairing, use: Use = .room, glass: Glass, transport: Transport,
         appVersion: String, form: String = "tablet", known: KnownServers = KnownServers(),
         runsSocket: Bool = true, features: RoomFeatures? = nil) {
        self.features = use == .room ? features : nil
        self.pairing = pairing
        self.use = use
        self.glass = glass
        self.transport = transport
        self.appVersion = appVersion
        self.form = form
        self.known = known
        self.runsSocket = runsSocket
        let server = pairing.serverURL
        controller = ScreenController(serverURL: { server })
        pageURL = home
    }

    /// The address the board loads from. A room's screen lives at home; a
    /// personal app follows its person out of the house.
    var server: String {
        guard use == .personal else { return pairing.serverURL }
        return ServerChoice.current(
            lan: pairing.serverURL, publicURL: known.publicURL, lastGood: known.lastGood)
    }

    /// Every address that is the server's own (for links, and for the app bridge).
    var servers: [String] {
        use == .personal
            ? [pairing.serverURL, known.publicURL].filter { !$0.isEmpty }
            : [pairing.serverURL]
    }

    /// `/panel?token=…` on the server: never a board's own address, so the
    /// admin moving this screen to another board survives a restart.
    var home: URL? {
        URL(string: Urls.kiosk(server: server, path: config.kioskPath, token: pairing.token))
    }

    private func client(_ base: String? = nil) -> AgentClient {
        AgentClient(base: base ?? pairing.serverURL, token: pairing.token, transport: transport)
    }

    func start() {
        guard tasks.isEmpty else { return }
        if use == .personal {
            // Someone's own app: the phone sleeps when its owner says, as with any app.
            checkInNow()
            return
        }
        glass.keepAwake(true)
        features?.start(wake: { [weak self] in self?.wake() },
                        covered: { [weak self] in self?.blackout == true || self?.offline == true })
        tasks.append(Task { await self.heartbeats() })
        if runsSocket { tasks.append(Task { await self.directives() }) }
    }

    func stop() {
        tasks.forEach { $0.cancel() }
        tasks = []
        retry?.cancel()
        checkIn?.cancel()
        guard use == .room else { return }
        features?.stop()
        glass.keepAwake(false)
        glass.restoreBrightness()
    }

    // MARK: the server, as a room's screen

    private func heartbeats() async {
        await refreshConfig()
        while !Task.isCancelled {
            await reportOnce()
            try? await Task.sleep(nanoseconds: UInt64(config.heartbeatSeconds) * 1_000_000_000)
        }
    }

    func refreshConfig() async {
        switch await client().fetchConfig() {
        case .ok(let object): adopt(object)
        case .rejected: onRejected()
        case .unreachable: features?.alarms.unreachable()
        }
    }

    func reportOnce() async {
        let reading = glass.readDevice()
        let wasTouched = touched
        touched = false
        let report = DeviceReport(
            screenState: controller.reportedState, brightness: controller.brightness,
            appVersion: appVersion, touched: wasTouched, appForeground: reading.foreground,
            battery: reading.battery, plugged: reading.plugged, charging: reading.charging,
            network: reading.network, guidedAccess: reading.guidedAccess,
            intercom: features?.canIntercom(), intercomCamera: features?.canCallCamera(),
            voice: features?.voice?.report, speaker: features?.speaker?.report)
        switch await client().report(report) {
        case .ok(let object): adopt(object)
        case .rejected: onRejected()
        // The touch is still news for the report that does arrive.
        case .unreachable:
            touched = touched || wasTouched
            features?.alarms.unreachable()
        }
    }

    private func adopt(_ object: [String: Any]) {
        let before = config
        config = config.merged(object)
        if let said = config.use, said != use {
            onUseChanged(said)
            return
        }
        if config.kioskPath != before.kioskPath { goHome() }
        features?.heard(object)
    }

    private func directives() async {
        while !Task.isCancelled {
            guard let socket = DirectiveSocket(server: pairing.serverURL, token: pairing.token)
            else { return }
            let began = Date()
            let refused = await socket.run { [weak self] directive in self?.handle(directive) }
            if Task.isCancelled { return }
            if refused {
                onRejected()
                return
            }
            // A session that held for a while was a good one: start the waits over.
            if Date().timeIntervalSince(began) > 60 { socketBackoff.reset() }
            try? await Task.sleep(nanoseconds: UInt64(socketBackoff.next() * 1_000_000_000))
        }
    }

    // MARK: the server, as someone's own app

    /// On every open: which address answers, whose app this is, and whether
    /// the admin made it a room's screen meanwhile.
    func checkInNow() {
        guard use == .personal else { return }
        checkIn?.cancel()
        checkIn = Task { await self.checkInOnce() }
    }

    func checkInOnce() async {
        let order = ServerChoice.order(
            lan: pairing.serverURL, publicURL: known.publicURL, lastGood: known.lastGood,
            recheckLan: true)
        for base in order {
            let answer = await client(base).personal(form: form)
            if Task.isCancelled { return }
            switch answer {
            case .ok(let object):
                let state = PersonalState.from(object)
                person = state.person
                learned(KnownServers(publicURL: state.publicURL, lastGood: base))
                if let said = state.use, said != use { onUseChanged(said) }
                return
            case .rejected:
                // At home the server itself said no: the key is gone. Away, it may
                // be a proxy's sign-in in front of the house: its page is shown, and
                // the person signs in there once.
                if base == pairing.serverURL {
                    onRejected()
                } else {
                    learned(KnownServers(publicURL: known.publicURL, lastGood: base))
                }
                return
            case .unreachable:
                continue
            }
        }
    }

    private func learned(_ now: KnownServers) {
        let before = server
        guard now != known else { return }
        known = now
        onServersKnown(now)
        if server != before { goHome() }
    }

    // MARK: the glass

    func handle(_ directive: Directive) {
        if case .use(let said) = directive {
            if said != use { onUseChanged(said) }
            return
        }
        guard use == .room else { return }
        if directive == .alarmsChanged {
            Task { await self.reportOnce() }
            return
        }
        if features?.handle(directive) == true { return }
        perform(controller.handle(directive))
    }

    /// An alarm rings here: the glass comes on for it, as for a touch.
    private func wake() {
        perform(controller.onTouch())
    }

    private func perform(_ actions: [ScreenAction]) {
        for action in actions {
            switch action {
            case .powerOn:
                blackout = false
                glass.setBrightness(percent: controller.brightness, rampMs: 0)
            case .powerOff:
                blackout = true
                glass.setBrightness(percent: 0, rampMs: 0)
            case .setBrightness(let percent, let rampMs):
                if !blackout { glass.setBrightness(percent: percent, rampMs: rampMs) }
            case .navigate(let url):
                // Only the server's own pages: the screen is not a browser.
                if Urls.onServer(server: pairing.serverURL, url: url), let target = URL(string: url) {
                    pageURL = target
                }
            case .reload:
                reloads += 1
            case .reconfigure:
                Task { await self.refreshConfig() }
            case .pong:
                break
            }
        }
    }

    /// A finger on the glass at (x, y), in points from the top left.
    func touch(x: Double, y: Double, at time: TimeInterval = Date().timeIntervalSinceReferenceDate) {
        guard use == .room else { return }
        touched = true
        perform(controller.onTouch())
        if exitTaps.onTap(x: x, y: y, at: time) { onSettingsAsked() }
    }

    /// Back in front after being behind another app.
    func foregrounded() {
        if use == .personal {
            checkInNow()
            return
        }
        features?.foregrounded()
        // Wear the server's level again.
        glass.setBrightness(percent: blackout ? 0 : controller.brightness, rampMs: 0)
    }

    func backgrounded() {
        guard use == .room else { return }
        features?.backgrounded()
        glass.restoreBrightness()
    }

    /// What the settings say about Guided Access, read when they open.
    var guidedAccess: Bool? { glass.readDevice().guidedAccess }

    // MARK: the page

    func goHome() {
        pageURL = home
        reloads += 1
    }

    func pageLoaded() {
        offline = false
        features?.page.loaded()
        loadBackoff.reset()
        retry?.cancel()
    }

    /// The page's own frame failed (no answer, or a 5xx): the waiting face,
    /// and another try after a wait that grows to ten seconds. A server
    /// restarting is back in about fifteen.
    func pageFailed() {
        offline = true
        retry?.cancel()
        let wait = loadBackoff.next()
        retry = Task {
            try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
            if Task.isCancelled { return }
            self.retryNow()
        }
    }

    func retryNow() {
        retry?.cancel()
        if use == .personal {
            // Away from home the other address may be the one that answers.
            checkIn?.cancel()
            checkIn = Task {
                await self.checkInOnce()
                if Task.isCancelled { return }
                self.goHome()
            }
            return
        }
        pageURL = home
        reloads += 1
    }
}
