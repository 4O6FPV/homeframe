import Foundation
import Observation

/// The glass itself: its brightness, and what the device says about itself.
/// The app's is UIKit's (`DeviceGlass`); the tests' records what was asked.
@MainActor
protocol Glass: AnyObject {
    /// 0...100, walked over `rampMs` when that is more than nothing.
    func setBrightness(percent: Int, rampMs: Int)
    /// Give the brightness back to what the person had set.
    func restoreBrightness()
    /// Hold iPadOS's Auto-Lock off, so the screen stays on.
    func keepAwake(_ on: Bool)
    func readDevice() -> DeviceReading
}

struct DeviceReading: Equatable {
    var battery: Int?
    var plugged: Bool?
    var charging: Bool?
    var network: String?
    var foreground = true
}

/// A room's screen: the paired board in a web view, kept honest with the
/// server the way the Android app's service is (tv-app/tablet AgentService.kt):
/// its config, a report every `heartbeatSeconds`, and the directive socket.
@MainActor
@Observable
final class RoomModel {
    let pairing: Pairing
    private(set) var config = AgentConfig()
    /// The page to show; a change loads it.
    private(set) var pageURL: URL?
    /// Counts up to ask the web view for the same page again.
    private(set) var reloads = 0
    /// The page would not load: the waiting face is up and a retry is due.
    private(set) var offline = false
    /// The server asked for the screen off: black, at the lowest brightness.
    private(set) var blackout = false

    @ObservationIgnored private var controller: ScreenController
    @ObservationIgnored private var exitTaps = ExitTapDetector()
    @ObservationIgnored private var loadBackoff = Backoff(initial: 2, cap: 10)
    @ObservationIgnored private var socketBackoff = Backoff(initial: 2, cap: 30)
    @ObservationIgnored private var touched = false
    @ObservationIgnored private var tasks: [Task<Void, Never>] = []
    @ObservationIgnored private var retry: Task<Void, Never>?
    private let glass: Glass
    private let transport: Transport
    private let appVersion: String
    private let runsSocket: Bool
    /// The key was refused: the screen was removed in the admin, or paired again.
    var onRejected: () -> Void = {}
    /// Five taps in the corner.
    var onSettingsAsked: () -> Void = {}

    init(pairing: Pairing, glass: Glass, transport: Transport, appVersion: String,
         runsSocket: Bool = true) {
        self.pairing = pairing
        self.glass = glass
        self.transport = transport
        self.appVersion = appVersion
        self.runsSocket = runsSocket
        let server = pairing.serverURL
        controller = ScreenController(serverURL: { server })
        pageURL = home
    }

    /// `/panel?token=…` on the server: never a board's own address, so the
    /// admin moving this screen to another board survives a restart.
    var home: URL? {
        URL(string: Urls.kiosk(
            server: pairing.serverURL, path: config.kioskPath, token: pairing.token))
    }

    private var client: AgentClient {
        AgentClient(base: pairing.serverURL, token: pairing.token, transport: transport)
    }

    func start() {
        guard tasks.isEmpty else { return }
        glass.keepAwake(true)
        tasks.append(Task { await self.heartbeats() })
        if runsSocket { tasks.append(Task { await self.directives() }) }
    }

    func stop() {
        tasks.forEach { $0.cancel() }
        tasks = []
        retry?.cancel()
        glass.keepAwake(false)
        glass.restoreBrightness()
    }

    // MARK: the server

    private func heartbeats() async {
        await refreshConfig()
        while !Task.isCancelled {
            await reportOnce()
            try? await Task.sleep(nanoseconds: UInt64(config.heartbeatSeconds) * 1_000_000_000)
        }
    }

    func refreshConfig() async {
        switch await client.fetchConfig() {
        case .ok(let object): adopt(object)
        case .rejected: onRejected()
        case .unreachable: break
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
            network: reading.network)
        switch await client.report(report) {
        case .ok(let object): adopt(object)
        case .rejected: onRejected()
        // The touch is still news for the report that does arrive.
        case .unreachable: touched = touched || wasTouched
        }
    }

    private func adopt(_ object: [String: Any]) {
        let before = config
        config = config.merged(object)
        if config.kioskPath != before.kioskPath { goHome() }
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

    // MARK: the glass

    func handle(_ directive: Directive) {
        perform(controller.handle(directive))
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
        touched = true
        perform(controller.onTouch())
        if exitTaps.onTap(x: x, y: y, at: time) { onSettingsAsked() }
    }

    /// Back in front after being behind another app: wear the server's level again.
    func foregrounded() {
        glass.setBrightness(percent: blackout ? 0 : controller.brightness, rampMs: 0)
    }

    func backgrounded() {
        glass.restoreBrightness()
    }

    // MARK: the page

    func goHome() {
        pageURL = home
        reloads += 1
    }

    func pageLoaded() {
        offline = false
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
        pageURL = home
        reloads += 1
    }
}
