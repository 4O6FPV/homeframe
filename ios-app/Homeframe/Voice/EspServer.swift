import Foundation
import Network

/// The satellite's listening socket: TCP on the ESPHome native API's port,
/// announced over Bonjour as `<name>._esphomelib._tcp` with ESPHome's TXT
/// records, which is how Home Assistant discovers a device (the Android
/// app's voice/Server.kt and Nsd.kt). One client at a time: a new connection
/// replaces the last (Home Assistant reconnecting). Plaintext frames only.
///
/// Nothing received is logged but the fact of a connection: never the audio,
/// an address or a URL.
@MainActor
final class EspServer: EspLink {
    var onMessage: (EspMessage) -> Void = { _ in }
    var onClient: (Bool) -> Void = { _ in }
    var onFailed: (String) -> Void = { _ in }

    /// Debug runs only (`-hf.debug.voiceLoopback YES`): listen and announce on
    /// the loopback interface alone, so a simulator on a development Mac is
    /// not announced to the home network (where a real Home Assistant would
    /// discover it).
    private let loopbackOnly: Bool
    private let queue = DispatchQueue(label: "app.homeframe.voice.server")

    init(loopbackOnly: Bool = false) { self.loopbackOnly = loopbackOnly }

    private var listener: NWListener?
    private var client: Client?

    /// One connection and its unfinished frame.
    private final class Client: @unchecked Sendable {
        let connection: NWConnection
        var framer = EspFramer()
        init(_ connection: NWConnection) { self.connection = connection }
    }

    func start(name: String, port: UInt16, txt: [String: String]) {
        stop()
        guard let nwPort = NWEndpoint.Port(rawValue: port) else { return onFailed("bad port") }
        let parameters = NWParameters.tcp
        parameters.allowLocalEndpointReuse = true
        parameters.includePeerToPeer = false
        if loopbackOnly { parameters.requiredInterfaceType = .loopback }
        guard let listener = try? NWListener(using: parameters, on: nwPort) else {
            return onFailed("port \(port) is in use")
        }
        listener.service = NWListener.Service(
            name: name, type: "_esphomelib._tcp", txtRecord: NWTXTRecord(txt))
        listener.stateUpdateHandler = { [weak self] state in
            guard case .failed(let error) = state else { return }
            let why = "\(error)".contains("48") || "\(error)".lowercased().contains("in use")
                ? "port \(port) is in use" : "the socket failed"
            Task { @MainActor in self?.onFailed(why) }
        }
        listener.newConnectionHandler = { [weak self] connection in
            Task { @MainActor in self?.accept(connection) }
        }
        self.listener = listener
        listener.start(queue: queue)
    }

    private func accept(_ connection: NWConnection) {
        guard listener != nil else { return connection.cancel() }
        let fresh = Client(connection)
        if let old = client {
            old.connection.cancel()
            onClient(false)
        }
        client = fresh
        connection.stateUpdateHandler = { [weak self, weak fresh] state in
            switch state {
            case .failed, .cancelled:
                Task { @MainActor in
                    guard let self, let fresh, self.client === fresh else { return }
                    self.client = nil
                    self.onClient(false)
                }
            default:
                break
            }
        }
        connection.start(queue: queue)
        onClient(true)
        receive(fresh)
    }

    /// Called on the socket's queue, one read at a time.
    private nonisolated func receive(_ client: Client) {
        client.connection.receive(minimumIncompleteLength: 1, maximumLength: 64 * 1024) {
            [weak self, weak client] data, _, done, error in
            guard let self, let client else { return }
            var messages: [EspMessage] = []
            var broken = false
            if let data, !data.isEmpty {
                do {
                    messages = try client.framer.push(data)
                } catch {
                    // An encrypted hello from a client that wants a key ends here too.
                    broken = true
                }
            }
            if !messages.isEmpty {
                // The main queue, not a task: the messages of a run arrive in their order.
                DispatchQueue.main.async {
                    guard self.client === client else { return }
                    messages.forEach(self.onMessage)
                }
            }
            if broken || done || error != nil {
                client.connection.cancel()
                return
            }
            self.receive(client)
        }
    }

    func send(_ message: EspMessage) {
        client?.connection.send(content: message.frame, completion: .contentProcessed { _ in })
    }

    func dropClient() {
        guard let old = client else { return }
        client = nil
        // After what is queued has gone out (the disconnect's answer).
        old.connection.send(content: nil, contentContext: .finalMessage, isComplete: true,
                            completion: .contentProcessed { _ in old.connection.cancel() })
        onClient(false)
    }

    func stop() {
        client?.connection.cancel()
        client = nil
        listener?.cancel()
        listener = nil
    }
}
