import Foundation
import Observation

/// The first run: find the server (or take its address), show the code, wait.
@MainActor
@Observable
final class PairingModel {
    enum Step: Equatable {
        /// Browsing the network for an announcement.
        case looking
        /// Nothing announced itself: trying the last server and homeframe.local.
        case tryingKnown
        /// Choose a server, or type an address (`found` may be empty).
        case choose(found: [FoundServer])
        /// Asking `server` for a code.
        case connecting(server: String)
        /// The code to enter in the admin.
        case code(server: String, code: String)
    }

    enum Problem: Equatable {
        case badAddress
        case cannotReach(String)
        case refused(PairLogic.Refusal)
        case lostServer
        case couldNotSave
    }

    private(set) var step: Step = .looking
    private(set) var problem: Problem?
    var typedAddress = ""

    private let finder: ServerFinder
    /// The pairing calls' transport: its wait is held by the server for up to 25 s.
    private let transport: Transport
    private let lastServer: String
    private let label: String
    private let form: String
    private let skipDiscovery: Bool
    /// The server and what it handed over; false when the key could not be kept.
    private let onPaired: (String, PairLogic.Paired) -> Bool
    private var work: Task<Void, Never>?

    init(finder: ServerFinder, transport: Transport, lastServer: String, label: String,
         form: String, skipDiscovery: Bool = false, typedAddress: String = "",
         onPaired: @escaping (String, PairLogic.Paired) -> Bool) {
        self.finder = finder
        self.transport = transport
        self.lastServer = lastServer
        self.label = label
        self.form = form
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

    /// The address somebody typed.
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
        let flow = PairFlow(
            client: PairClient(base: base, transport: transport), label: label, form: form)
        work = Task {
            do {
                let paired = try await flow.run { [weak self] event in
                    switch event {
                    case .code(let code):
                        self?.problem = nil
                        self?.step = .code(server: base, code: code)
                    case .lostServer:
                        self?.problem = .lostServer
                    }
                }
                if !self.onPaired(base, paired) {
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
