import Foundation
import Network

struct FoundServer: Equatable, Identifiable {
    let name: String
    let base: String
    var id: String { base }
}

/// Finding the server on the network, as the Android app does (Pairing.kt
/// `PairFinder`): browse for its announcement (`_homeframe._tcp`, else the older
/// `_hadash._tcp`), and when nothing announced itself, try the server this
/// device used before and the well-known names. Only servers that answer
/// `/healthz` as Homeframe are offered: an announcement can come from a server
/// on another network.
struct ServerFinder {
    static let services = ["_homeframe._tcp", "_hadash._tcp"]

    let transport: Transport

    func isHomeframe(_ base: String) async -> Bool {
        guard let url = URL(string: base + "/healthz"),
              let (data, response) = try? await transport.send(Requests.get(url)),
              (200..<300).contains(response.statusCode)
        else { return false }
        return PairLogic.isHomeframe(data)
    }

    /// The servers that announced themselves within `window` seconds and answer.
    func browse(window: TimeInterval = 4) async -> [FoundServer] {
        let browser = BonjourBrowser()
        let announced = await browser.find(services: Self.services, window: window)
        var out: [FoundServer] = []
        for server in announced where !out.contains(where: { $0.base == server.base }) {
            if await isHomeframe(server.base) { out.append(server) }
        }
        return out
    }

    /// The first of `PairLogic.candidates` that answers as a Homeframe server.
    /// All are asked at once, so the wait is one timeout; the order decides.
    func fallback(last: String) async -> FoundServer? {
        let candidates = PairLogic.candidates(last: last)
        let answers = await withTaskGroup(of: (Int, Bool).self) { group -> [Int: Bool] in
            for (index, base) in candidates.enumerated() {
                group.addTask { (index, await isHomeframe(base)) }
            }
            var seen: [Int: Bool] = [:]
            for await (index, ok) in group { seen[index] = ok }
            return seen
        }
        guard let first = candidates.indices.first(where: { answers[$0] == true }) else { return nil }
        let base = candidates[first]
        let name = base.components(separatedBy: "://").last ?? base
        return FoundServer(name: name, base: base)
    }
}

/// Bonjour, through Network.framework: each announced service is connected to
/// once, over IPv4, to learn the address and port it resolves to.
private final class BonjourBrowser: @unchecked Sendable {
    private let queue = DispatchQueue(label: "app.homeframe.finder")
    private var browsers: [NWBrowser] = []
    private var connections: [NWConnection] = []
    private var found: [FoundServer] = []

    func find(services: [String], window: TimeInterval) async -> [FoundServer] {
        await withCheckedContinuation { continuation in
            queue.async {
                for service in services {
                    let browser = NWBrowser(
                        for: .bonjour(type: service, domain: nil), using: NWParameters())
                    browser.browseResultsChangedHandler = { [weak self] results, _ in
                        for result in results { self?.resolve(result.endpoint) }
                    }
                    browser.start(queue: self.queue)
                    self.browsers.append(browser)
                }
                self.queue.asyncAfter(deadline: .now() + window) {
                    self.browsers.forEach { $0.cancel() }
                    self.connections.forEach { $0.cancel() }
                    continuation.resume(returning: self.found)
                }
            }
        }
    }

    private func resolve(_ endpoint: NWEndpoint) {
        guard case .service(let name, _, _, _) = endpoint else { return }
        let parameters = NWParameters.tcp
        if let ip = parameters.defaultProtocolStack.internetProtocol as? NWProtocolIP.Options {
            ip.version = .v4
        }
        let connection = NWConnection(to: endpoint, using: parameters)
        connection.stateUpdateHandler = { [weak self] state in
            guard case .ready = state, let self else { return }
            if case .hostPort(let host, let port) = connection.currentPath?.remoteEndpoint,
               case .ipv4(let address) = host {
                // "192.0.2.10%en0" carries the interface; the address alone is the server's.
                let text = "\(address)".components(separatedBy: "%")[0]
                let base = "http://\(text):\(port.rawValue)"
                if !self.found.contains(where: { $0.base == base }) {
                    self.found.append(FoundServer(name: name, base: base))
                }
            }
            connection.cancel()
        }
        connection.start(queue: queue)
        connections.append(connection)
    }
}
