import Combine
import Foundation

/// What the app knows about the device it runs on.
struct DeviceIdentity {
    /// What it calls itself to the admin, beside the code ("iPad (iPad16,3)").
    var label: String
    /// "tablet" or "phone".
    var form: String
    var appVersion: String

    var isPhone: Bool { form == "phone" }
}

/// Switches for development and UI tests, from launch arguments
/// (`-hf.debug.server http://192.0.2.10:8080`). Read in debug builds only.
struct DebugOptions {
    /// The server to ask for a code at once; with it the network is not searched.
    var server: String?
    var skipDiscovery = false
    /// Forget any saved pairing at launch.
    var reset = false
    /// Start as a room's screen of this server without pairing (and without saving).
    var roomServer: String?
    /// "room" or "personal": skip the first screen's question.
    var use: Use?

    static func fromLaunchArguments(_ defaults: UserDefaults = .standard) -> DebugOptions {
        #if DEBUG
        return DebugOptions(
            server: defaults.string(forKey: "hf.debug.server"),
            skipDiscovery: defaults.bool(forKey: "hf.debug.skipDiscovery"),
            reset: defaults.bool(forKey: "hf.debug.reset"),
            roomServer: defaults.string(forKey: "hf.debug.roomServer"),
            use: Use.parse(defaults.string(forKey: "hf.debug.use")))
        #else
        return DebugOptions()
        #endif
    }
}

/// The whole app: the first screen's question, pairing, the board (as a room's
/// screen or someone's own app), or a screen the server no longer knows.
@MainActor
final class AppModel: ObservableObject {
    enum Phase {
        /// "How will you use this device?", with what is offered first.
        case chooseUse(suggested: Use)
        case setup(PairingModel)
        case screen(RoomModel)
        /// The key was refused: removed in the admin, or the screen was paired again elsewhere.
        case removed
    }

    /// Why the use could not be switched from the settings.
    enum UseProblem: Equatable {
        case nobodyChosen
        case failed
    }

    @Published private(set) var phase: Phase
    /// The settings are open.
    @Published var settingsShown = false
    /// The exit PIN is being asked for, before a room screen's settings open.
    @Published var pinAsked = false
    /// Five taps on a room's screen with no exit PIN: said, and nothing opens.
    @Published var exitDisabledShown = false
    @Published private(set) var useProblem: UseProblem?
    @Published private(set) var switchingUse = false

    private let store: PairingStore
    private let glass: Glass
    private let transport: Transport
    private let pairTransport: Transport
    let device: DeviceIdentity
    private let options: DebugOptions
    /// False in the tests: no directive socket is opened.
    private let liveSockets: Bool

    init(store: PairingStore, glass: Glass, transport: Transport, pairTransport: Transport,
         device: DeviceIdentity, options: DebugOptions = DebugOptions(), liveSockets: Bool = true) {
        self.liveSockets = liveSockets
        self.store = store
        self.glass = glass
        self.transport = transport
        self.pairTransport = pairTransport
        self.device = device
        self.options = options
        phase = .removed
        if options.reset { store.clear() }
        if let server = options.roomServer, let base = PairLogic.normalize(server) {
            enterScreen(Pairing(serverURL: base, panelId: "debug", token: "debug", discoverySecret: ""),
                        use: options.use ?? .room)
        } else if let pairing = store.load() {
            enterScreen(pairing, use: Use.current(stored: store.use?.rawValue, paired: true) ?? .room)
        } else if let use = options.use ?? store.use {
            enterSetup(use)
        } else {
            phase = .chooseUse(suggested: Use.suggested(isPhone: device.isPhone))
        }
    }

    /// The board on show, in either use.
    var screen: RoomModel? {
        if case .screen(let screen) = phase { return screen }
        return nil
    }

    /// The first screen's answer.
    func choose(_ use: Use) {
        guard case .chooseUse = phase else { return }
        store.use = use
        enterSetup(use)
    }

    /// From pairing, back to the first screen's question.
    func chooseAgain() {
        guard case .setup(let model) = phase else { return }
        model.stop()
        store.use = nil
        phase = .chooseUse(suggested: model.use)
    }

    private func enterSetup(_ use: Use) {
        let model = PairingModel(
            finder: ServerFinder(transport: transport), transport: pairTransport,
            lastServer: store.lastServer, label: device.label, form: device.form, use: use,
            skipDiscovery: options.skipDiscovery || options.server != nil,
            typedAddress: options.server ?? "",
            onPaired: { [weak self] base, paired in self?.paired(base: base, paired) ?? false })
        phase = .setup(model)
        if options.server != nil { model.connectTyped() } else { model.search() }
    }

    private func enterScreen(_ pairing: Pairing, use: Use) {
        let screen = RoomModel(
            pairing: pairing, use: use, glass: glass, transport: transport,
            appVersion: device.appVersion, form: device.form, known: store.known,
            runsSocket: liveSockets,
            features: liveSockets ? RoomFeatures.make(use: use, pairing: pairing, transport: transport) : nil)
        screen.onRejected = { [weak self] in self?.rejected() }
        screen.onSettingsAsked = { [weak self] in self?.askSettings() }
        screen.onUseChanged = { [weak self] use in self?.become(use) }
        screen.onServersKnown = { [weak self] known in self?.store.known = known }
        phase = .screen(screen)
        screen.start()
    }

    /// Pairing handed over the key: keep it, and show the board. What the
    /// admin made the device wins over what was chosen on it.
    func paired(base: String, _ paired: PairLogic.Paired) -> Bool {
        let pairing = Pairing(serverURL: base, panelId: paired.panelId, token: paired.token,
                              discoverySecret: paired.discoverySecret)
        guard store.save(pairing) else { return false }
        var chosen = Use.room
        if case .setup(let model) = phase {
            chosen = model.use
            model.stop()
        }
        let use = Use.parse(paired.use) ?? chosen
        store.use = use
        enterScreen(pairing, use: use)
        return true
    }

    /// The server says the app is for something else now, or the settings
    /// switched it: the same key, the other way of being open.
    private func become(_ use: Use) {
        guard let screen, screen.use != use else { return }
        screen.stop()
        settingsShown = false
        pinAsked = false
        store.use = use
        enterScreen(screen.pairing, use: use)
    }

    /// From the settings: ask the server to make the app the other thing
    /// (`POST /api/agent/use`). Becoming someone's own needs an account chosen
    /// in the admin first; the server says so and nothing changes.
    func switchUse(to use: Use) async {
        guard let screen, !switchingUse else { return }
        switchingUse = true
        useProblem = nil
        let answer = await AgentClient(
            base: screen.server, token: screen.pairing.token, transport: transport).setUse(use)
        switchingUse = false
        switch answer {
        case .switched: become(use)
        case .nobodyChosen: useProblem = .nobodyChosen
        case .rejected: rejected()
        case .failed: useProblem = .failed
        }
    }

    /// The key was refused. Nothing is forgotten yet: a proxy in front of the
    /// server can answer 401 for a while too, and "Try again" must still work.
    private func rejected() {
        guard let screen else { return }
        screen.stop()
        settingsShown = false
        pinAsked = false
        phase = .removed
    }

    /// From the removed screen: the saved key once more.
    func tryAgain() {
        guard case .removed = phase else { return }
        if let pairing = store.load() {
            enterScreen(pairing, use: Use.current(stored: store.use?.rawValue, paired: true) ?? .room)
        } else {
            unpair()
        }
    }

    /// Forget the server and start over at the first screen's question.
    func unpair() {
        screen?.stop()
        if liveSockets { RoomFeatures.forgetAll() }
        store.clear()
        settingsShown = false
        pinAsked = false
        phase = .chooseUse(suggested: Use.suggested(isPhone: device.isPhone))
    }

    /// A room's screen, five taps in the corner: exactly the Android app's
    /// rule (KioskActivity.showExitPrompt). With an exit PIN set in the admin
    /// it is asked for; with none there is no way in, and the screen says so.
    /// Someone's own app has no PIN: its settings open from its board's menu.
    func askSettings() {
        guard let screen, !settingsShown, !pinAsked, !exitDisabledShown else { return }
        useProblem = nil
        if screen.use == .personal {
            settingsShown = true
        } else if screen.config.exitPin != nil {
            pinAsked = true
        } else {
            exitDisabledShown = true
        }
    }

    /// True when the PIN is the screen's, and then the settings open.
    func submit(pin: String) -> Bool {
        guard let expected = screen?.config.exitPin, pin == expected else { return false }
        pinAsked = false
        settingsShown = true
        return true
    }
}
