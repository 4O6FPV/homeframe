import Foundation
import Observation

/// What the app knows about the device it runs on.
struct DeviceIdentity {
    /// What it calls itself to the admin, beside the code ("iPad (iPad16,3)").
    var label: String
    /// "tablet" or "phone".
    var form: String
    var appVersion: String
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

    static func fromLaunchArguments(_ defaults: UserDefaults = .standard) -> DebugOptions {
        #if DEBUG
        return DebugOptions(
            server: defaults.string(forKey: "hf.debug.server"),
            skipDiscovery: defaults.bool(forKey: "hf.debug.skipDiscovery"),
            reset: defaults.bool(forKey: "hf.debug.reset"),
            roomServer: defaults.string(forKey: "hf.debug.roomServer"))
        #else
        return DebugOptions()
        #endif
    }
}

/// The whole app: not paired (the first run), a room's screen, or a screen the
/// server no longer knows.
@MainActor
@Observable
final class AppModel {
    enum Phase {
        case setup(PairingModel)
        case room(RoomModel)
        /// The key was refused: removed in the admin, or the screen was paired again elsewhere.
        case removed
    }

    private(set) var phase: Phase
    /// The hidden settings are open.
    var settingsShown = false
    /// The exit PIN is being asked for, before the settings open.
    var pinAsked = false

    private let store: PairingStore
    private let glass: Glass
    private let transport: Transport
    private let pairTransport: Transport
    private let device: DeviceIdentity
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
            enterRoom(Pairing(serverURL: base, panelId: "debug", token: "debug", discoverySecret: ""))
        } else if let pairing = store.load() {
            enterRoom(pairing)
        } else {
            enterSetup()
        }
    }

    var room: RoomModel? {
        if case .room(let room) = phase { return room }
        return nil
    }

    private func enterSetup() {
        let model = PairingModel(
            finder: ServerFinder(transport: transport), transport: pairTransport,
            lastServer: store.lastServer, label: device.label, form: device.form,
            skipDiscovery: options.skipDiscovery || options.server != nil,
            typedAddress: options.server ?? "",
            onPaired: { [weak self] base, paired in self?.paired(base: base, paired) ?? false })
        phase = .setup(model)
        if options.server != nil { model.connectTyped() } else { model.search() }
    }

    private func enterRoom(_ pairing: Pairing) {
        let room = RoomModel(
            pairing: pairing, glass: glass, transport: transport, appVersion: device.appVersion,
            runsSocket: liveSockets)
        room.onRejected = { [weak self] in self?.rejected() }
        room.onSettingsAsked = { [weak self] in self?.askSettings() }
        phase = .room(room)
        room.start()
    }

    /// Pairing handed over the key: keep it, and become the room's screen.
    func paired(base: String, _ paired: PairLogic.Paired) -> Bool {
        let pairing = Pairing(serverURL: base, panelId: paired.panelId, token: paired.token,
                              discoverySecret: paired.discoverySecret)
        guard store.save(pairing) else { return false }
        if case .setup(let model) = phase { model.stop() }
        enterRoom(pairing)
        return true
    }

    /// The key was refused. Nothing is forgotten yet: a proxy in front of the
    /// server can answer 401 for a while too, and "Try again" must still work.
    private func rejected() {
        guard let room else { return }
        room.stop()
        settingsShown = false
        pinAsked = false
        phase = .removed
    }

    /// From the removed screen: the saved key once more.
    func tryAgain() {
        guard case .removed = phase else { return }
        if let pairing = store.load() { enterRoom(pairing) } else { enterSetup() }
    }

    /// Forget the server and ask for a new code.
    func unpair() {
        room?.stop()
        store.clear()
        settingsShown = false
        pinAsked = false
        enterSetup()
    }

    /// Five taps in the corner. With an exit PIN set in the admin, it is asked
    /// for first. With none, the settings open: an iPad has no ADB for the
    /// admin to set it up again through, so a screen with no PIN must not be a
    /// screen with no way out. Guided Access is what locks an iPad to the app.
    func askSettings() {
        guard !settingsShown, !pinAsked else { return }
        if room?.config.exitPin != nil {
            pinAsked = true
        } else {
            settingsShown = true
        }
    }

    /// True when the PIN is the screen's, and then the settings open.
    func submit(pin: String) -> Bool {
        guard let expected = room?.config.exitPin, pin == expected else { return false }
        pinAsked = false
        settingsShown = true
        return true
    }
}
