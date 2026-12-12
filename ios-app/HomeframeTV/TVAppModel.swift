import Combine
import Foundation
import UIKit

/// Switches for development and UI tests, from launch arguments
/// (`-hf.debug.server http://192.0.2.10:8080`). Read in debug builds only.
struct TVDebugOptions {
    /// The server to ask for a code at once; with it the network is not searched.
    var server: String?
    var skipDiscovery = false
    /// Forget any saved pairing at launch.
    var reset = false
    /// Open on this screen once paired ("music", "cameras", "camera:front_door", "brief", "lights").
    var screen: String?

    static func fromLaunchArguments(_ defaults: UserDefaults = .standard) -> TVDebugOptions {
        #if DEBUG
        return TVDebugOptions(
            server: defaults.string(forKey: "hf.debug.server"),
            skipDiscovery: defaults.bool(forKey: "hf.debug.skipDiscovery"),
            reset: defaults.bool(forKey: "hf.debug.reset"),
            screen: defaults.string(forKey: "hf.debug.screen"))
        #else
        return TVDebugOptions()
        #endif
    }
}

/// The whole app: pairing, or the house.
@MainActor
final class TVAppModel: ObservableObject {
    enum Phase {
        case setup(TVPairingModel)
        case house(TVHouse)
    }

    @Published private(set) var phase: Phase

    private let store: TVStore
    private let transport: Transport
    private let pairTransport: Transport
    private let connector: HubConnector
    private let identity: TVIdentity
    private let label: String
    private let options: TVDebugOptions
    private let shelf: TopShelfWriter?
    /// A Top Shelf link that arrived before the house was up.
    private var wanted: TVScreen?

    init(store: TVStore, transport: Transport, pairTransport: Transport, connector: HubConnector,
         identity: TVIdentity, label: String, options: TVDebugOptions = TVDebugOptions(),
         shelf: TopShelfWriter? = nil) {
        self.store = store
        self.transport = transport
        self.pairTransport = pairTransport
        self.connector = connector
        self.identity = identity
        self.label = label
        self.options = options
        self.shelf = shelf
        if options.reset { store.clear() }
        // A placeholder until `enter` below; Swift wants every property set first.
        phase = .setup(TVPairingModel(
            finder: ServerFinder(transport: transport), transport: pairTransport, lastServer: "",
            label: label, skipDiscovery: true, onPaired: { _, _ in false }))
        if let pairing = store.load() {
            enter(pairing)
        } else {
            beginSetup()
        }
        if let name = options.screen {
            let parts = name.split(separator: ":", maxSplits: 1).map(String.init)
            wanted = TVScreen.named(parts[0], item: parts.count > 1 ? parts[1] : nil)
            applyWanted()
        }
    }

    private func beginSetup() {
        let model = TVPairingModel(
            finder: ServerFinder(transport: transport), transport: pairTransport,
            lastServer: store.lastServer, label: label,
            skipDiscovery: options.skipDiscovery || options.server != nil,
            typedAddress: options.server ?? "",
            onPaired: { [weak self] base, delivery in self?.paired(base, delivery) ?? false })
        phase = .setup(model)
        if options.server != nil { model.connectTyped() } else { model.search() }
    }

    private func paired(_ base: String, _ delivery: TVPairLogic.Delivery) -> Bool {
        let pairing = TVPairing(
            hubURL: TVPairLogic.hubURL(given: delivery.hubURL, base: base), pairServer: base,
            tvId: delivery.tvId, room: delivery.room, token: delivery.token,
            discoverySecret: delivery.discoverySecret)
        guard store.save(pairing) else { return false }
        enter(pairing)
        return true
    }

    private func enter(_ pairing: TVPairing) {
        let house = TVHouse(pairing: pairing, connector: connector, transport: transport,
                            identity: identity, shelf: shelf,
                            onMoved: { [weak self] hub in self?.store.move(hub: hub) })
        phase = .house(house)
        house.start()
        applyWanted()
    }

    /// Forget this TV's pairing and start again (the settings' "Set up again").
    func unpair() {
        if case .house(let house) = phase { house.stop() }
        store.clear()
        shelf?.clear()
        beginSetup()
    }

    /// The app came to the front or left it: an Apple TV app is only connected while open.
    func active(_ isActive: Bool) {
        guard case .house(let house) = phase else { return }
        if isActive { house.start() } else { house.stop() }
    }

    /// A Top Shelf item was chosen.
    func open(_ url: URL) {
        guard let link = TVLink.parse(url) else { return }
        if link.screen == "home" {
            if case .house(let house) = phase { house.path = [] }
            return
        }
        wanted = TVScreen.named(link.screen, item: link.item)
        applyWanted()
    }

    private func applyWanted() {
        guard let screen = wanted, case .house(let house) = phase else { return }
        wanted = nil
        house.path = [screen]
    }
}

/// The first run: find the server (or take its address), show the pairing
/// code, wait for somebody to add this TV in the admin.
@MainActor
final class TVPairingModel: ObservableObject {
    enum Step: Equatable {
        case looking
        case tryingKnown
        /// Choose a server, or type an address (`found` may be empty).
        case choose(found: [FoundServer])
        case connecting(server: String)
        case code(server: String, code: String)
    }

    enum Problem: Equatable {
        case badAddress
        case cannotReach(String)
        case refused(PairLogic.Refusal)
        case lostServer
        case couldNotSave
    }

    @Published private(set) var step: Step = .looking
    @Published private(set) var problem: Problem?
    @Published var typedAddress = ""

    private let finder: ServerFinder
    private let transport: Transport
    private let lastServer: String
    private let label: String
    private let skipDiscovery: Bool
    var retrySeconds: TimeInterval = 2
    private let onPaired: (String, TVPairLogic.Delivery) -> Bool
    private var work: Task<Void, Never>?

    init(finder: ServerFinder, transport: Transport, lastServer: String, label: String,
         skipDiscovery: Bool = false, typedAddress: String = "",
         onPaired: @escaping (String, TVPairLogic.Delivery) -> Bool) {
        self.finder = finder
        self.transport = transport
        self.lastServer = lastServer
        self.label = label
        self.skipDiscovery = skipDiscovery
        self.typedAddress = typedAddress
        self.onPaired = onPaired
        if skipDiscovery { step = .choose(found: []) }
    }

    /// Look for the server; one that is alone is asked for a code at once.
    func search() {
        work?.cancel()
        problem = nil
        if skipDiscovery {
            step = .choose(found: [])
            return
        }
        step = .looking
        work = Task { [finder, lastServer] in
            var found = await finder.browse()
            if Task.isCancelled { return }
            if found.isEmpty {
                self.step = .tryingKnown
                if let known = await finder.fallback(last: lastServer) { found = [known] }
                if Task.isCancelled { return }
            }
            if found.count == 1 {
                self.pair(with: found[0].base)
            } else {
                self.step = .choose(found: found)
            }
        }
    }

    func connectTyped() {
        guard let base = PairLogic.normalize(typedAddress) else {
            problem = .badAddress
            return
        }
        pair(with: base)
    }

    func pair(with base: String) {
        work?.cancel()
        problem = nil
        step = .connecting(server: base)
        let label = label
        let loop = PairLoop<TVPairLogic.Delivery>(
            client: PairClient(base: base, transport: transport),
            body: { _ in TVPairLogic.startBody(label: label) },
            parse: TVPairLogic.parseWait, retrySeconds: retrySeconds)
        work = Task {
            do {
                let delivery = try await loop.run { [weak self] event in
                    switch event {
                    case .code(let code):
                        self?.problem = nil
                        self?.step = .code(server: base, code: code)
                    case .lostServer:
                        self?.problem = .lostServer
                    }
                }
                if !self.onPaired(base, delivery) {
                    self.problem = .couldNotSave
                    self.step = .choose(found: [])
                }
            } catch let refused as PairRefused {
                self.problem = .refused(refused.refusal)
                self.step = .choose(found: [])
            } catch is CancellationError {
                // Somebody chose another server; the code was given back.
            } catch {
                self.problem = .cannotReach(base)
                self.step = .choose(found: [])
            }
        }
    }

    /// Back to choosing a server; the code on show is given back.
    func useAnotherServer() {
        work?.cancel()
        problem = nil
        step = .choose(found: [])
    }

    func stop() {
        work?.cancel()
        work = nil
    }
}
