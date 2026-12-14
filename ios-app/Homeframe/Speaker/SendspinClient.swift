import Foundation
import Network

/// Finds a Sendspin server on the network: the first `_sendspin-server._tcp`
/// service, as `ws://host:port/path`; nil after a while without one.
protocol SendspinFinding: AnyObject {
    func find(_ done: @escaping (String?) -> Void)
    func cancel()
}

/// The device's Sendspin connection (tv-app/tablet speaker/SendspinClient.kt):
/// it dials Music Assistant's Sendspin server (client-initiated, spec
/// "Establishing a connection") and keeps dialing, with a backoff from 2 s to
/// 60 s, until `stop`. The address is the served one; without it, the first
/// Sendspin server announced on the network.
///
/// Everything the session does runs on one queue; the socket's callbacks only
/// stamp the arrival time and hand over.
final class SendspinClient: NSObject, URLSessionWebSocketDelegate {
    private let url: String?
    private let finder: SendspinFinding
    private let newSession: (SendspinWire) -> SendspinSession
    private let queue = DispatchQueue(label: "app.homeframe.sendspin")
    private var urlSession: URLSession!
    private var task: URLSessionWebSocketTask?
    private var ticker: DispatchSourceTimer?
    private var pinger: DispatchSourceTimer?
    private var stopped = false
    private var backoffMs = 2_000
    private var current: Int = 0
    private var retryAt: DispatchWorkItem?

    private let statusLock = NSLock()
    private var sessionValue: SendspinSession?
    private var errorValue: String?

    /// The live session (nil between connections), and why the last connection failed.
    var session: SendspinSession? { statusLock.lock(); defer { statusLock.unlock() }; return sessionValue }
    var lastError: String? { statusLock.lock(); defer { statusLock.unlock() }; return errorValue }

    /// A snapshot for the report: the session's state, the server's name.
    func status() -> (state: SpeakerState?, server: String?, error: String?) {
        queue.sync {
            let s = session
            return (s?.state, s?.serverName, lastError)
        }
    }

    init(url: String?, finder: SendspinFinding, newSession: @escaping (SendspinWire) -> SendspinSession) {
        self.url = url
        self.finder = finder
        self.newSession = newSession
        super.init()
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 5
        config.waitsForConnectivity = false
        urlSession = URLSession(configuration: config, delegate: self, delegateQueue: nil)
    }

    func start() {
        queue.async { self.connect() }
        let t = DispatchSource.makeTimerSource(queue: queue)
        t.schedule(deadline: .now() + .milliseconds(100), repeating: .milliseconds(100))
        t.setEventHandler { [weak self] in self?.session?.tick() }
        t.resume()
        ticker = t
        // WebSocket pings: Sendspin's liveness.
        let p = DispatchSource.makeTimerSource(queue: queue)
        p.schedule(deadline: .now() + 15, repeating: 15)
        p.setEventHandler { [weak self] in
            guard let self, let task = self.task, self.session != nil else { return }
            let generation = self.current
            task.sendPing { [weak self] error in
                if error != nil { self?.gone(generation, "no answer to a ping") }
            }
        }
        p.resume()
        pinger = p
    }

    func stop() {
        queue.async {
            self.stopped = true
            self.ticker?.cancel()
            self.pinger?.cancel()
            self.retryAt?.cancel()
            self.finder.cancel()
            self.session?.goodbye("shutdown")
            self.session?.closed()
            self.setSession(nil)
            self.task?.cancel(with: .normalClosure, reason: nil)
            self.task = nil
            self.urlSession.finishTasksAndInvalidate()
        }
    }

    /// Back in front: a connection that is waiting to retry tries now.
    func nudge() {
        queue.async {
            guard !self.stopped, self.session == nil, let pending = self.retryAt else { return }
            pending.cancel()
            self.backoffMs = 2_000
            self.connect()
        }
    }

    private func setSession(_ s: SendspinSession?) {
        statusLock.lock(); sessionValue = s; statusLock.unlock()
    }

    private func setError(_ e: String?) {
        statusLock.lock(); errorValue = e; statusLock.unlock()
    }

    private func connect() {
        retryAt = nil
        guard !stopped else { return }
        if let url { return dial(url) }
        finder.find { [weak self] found in
            guard let self else { return }
            self.queue.async {
                guard !self.stopped else { return }
                guard let found else {
                    self.setError("no Music Assistant found")
                    return self.retry()
                }
                self.dial(found)
            }
        }
    }

    private func dial(_ address: String) {
        guard let target = URL(string: address), ["ws", "wss"].contains(target.scheme ?? "") else {
            setError("bad address")
            return retry()
        }
        current += 1
        let generation = current
        let wire = Wire(client: self, generation: generation)
        let s = newSession(wire)
        setSession(s)
        var request = URLRequest(url: target)
        request.timeoutInterval = 5
        let t = urlSession.webSocketTask(with: request)
        t.maximumMessageSize = 8 * 1024 * 1024
        task = t
        NSLog("HfSpeaker: connecting to Music Assistant")
        t.resume()
        receive(t, generation)
    }

    private func receive(_ t: URLSessionWebSocketTask, _ generation: Int) {
        t.receive { [weak self] result in
            let arrival = MonoClock.nowUs()
            guard let self else { return }
            self.queue.async {
                guard self.current == generation, let s = self.session else { return }
                switch result {
                case .success(.string(let text)):
                    s.onText(text)
                case .success(.data(let data)):
                    s.onBinary(data, arrivalUs: arrival)
                    if s.state != .connecting { self.backoffMs = 2_000 }
                case .failure(let error):
                    return self.gone(generation, Self.describe(error))
                @unknown default:
                    break
                }
                if self.current == generation { self.receive(t, generation) }
            }
        }
    }

    // MARK: URLSessionWebSocketDelegate

    func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask,
                    didOpenWithProtocol protocol: String?) {
        queue.async {
            guard webSocketTask === self.task, let s = self.session else { return }
            self.setError(nil)
            s.start()
        }
    }

    func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask,
                    didCloseWith closeCode: URLSessionWebSocketTask.CloseCode, reason: Data?) {
        queue.async {
            guard webSocketTask === self.task else { return }
            self.gone(self.current, nil)
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        queue.async {
            guard task === self.task else { return }
            self.gone(self.current, error.map(Self.describe))
        }
    }

    /// On the queue.
    private func gone(_ generation: Int, _ error: String?) {
        guard current == generation, task != nil || session != nil else { return }
        current += 1
        if let error { setError(error) }
        session?.closed()
        setSession(nil)
        task?.cancel(with: .normalClosure, reason: nil)
        task = nil
        if !stopped {
            NSLog("HfSpeaker: Music Assistant connection closed%@", error.map { " (\($0))" } ?? "")
            retry()
        }
    }

    private func retry() {
        guard !stopped else { return }
        let wait = backoffMs
        backoffMs = min(backoffMs * 2, 60_000)
        let item = DispatchWorkItem { [weak self] in self?.connect() }
        retryAt = item
        queue.asyncAfter(deadline: .now() + .milliseconds(wait), execute: item)
    }

    /// A connection error in a few plain words, never the address.
    static func describe(_ error: Error) -> String {
        let e = error as NSError
        guard e.domain == NSURLErrorDomain else { return "connection error" }
        switch e.code {
        case NSURLErrorCannotConnectToHost: return "connection refused"
        case NSURLErrorTimedOut: return "timed out"
        case NSURLErrorCannotFindHost, NSURLErrorDNSLookupFailed: return "host not found"
        case NSURLErrorNotConnectedToInternet, NSURLErrorNetworkConnectionLost: return "network lost"
        case NSURLErrorBadServerResponse: return "not a Sendspin server"
        case NSURLErrorCancelled: return "closed"
        default: return "connection error \(e.code)"
        }
    }

    /// The socket under one session: a closed or replaced connection's sends go nowhere.
    private final class Wire: SendspinWire {
        weak var client: SendspinClient?
        let generation: Int

        init(client: SendspinClient, generation: Int) {
            self.client = client
            self.generation = generation
        }

        private var task: URLSessionWebSocketTask? {
            guard let client, client.current == generation else { return nil }
            return client.task
        }

        func sendText(_ text: String) { task?.send(.string(text)) { _ in } }
        func sendBinary(_ data: Data) { task?.send(.data(data)) { _ in } }
        func close(_ why: String) {
            guard let client, client.current == generation else { return }
            client.task?.cancel(with: .normalClosure, reason: nil)
            // Gone at once: the session already said why; no close event is awaited.
            client.queue.async { client.gone(self.generation, nil) }
        }
    }
}

/// `_sendspin-server._tcp` on the local network (Bonjour), as the Android app
/// looks for it: the first one found, its IPv4 address, its `path` TXT record
/// (default `/sendspin`). Six seconds at most.
final class BonjourSendspinFinder: SendspinFinding {
    private let queue = DispatchQueue(label: "app.homeframe.sendspin.find")
    private var browser: NWBrowser?
    private var resolving: NWConnection?

    func find(_ done: @escaping (String?) -> Void) {
        queue.async {
            self.cancelNow()
            var answered = false
            let finish: (String?) -> Void = { [weak self] result in
                guard !answered else { return }
                answered = true
                self?.cancelNow()
                done(result)
            }
            let browser = NWBrowser(for: .bonjourWithTXTRecord(type: "_sendspin-server._tcp", domain: nil), using: .tcp)
            browser.browseResultsChangedHandler = { [weak self] results, _ in
                guard let self, self.resolving == nil, let first = results.first else { return }
                var path = "/sendspin"
                if case .bonjour(let txt) = first.metadata, let p = txt["path"], p.hasPrefix("/") { path = p }
                self.resolve(first.endpoint, path: path, finish)
            }
            browser.stateUpdateHandler = { state in
                if case .failed = state { finish(nil) }
            }
            self.browser = browser
            browser.start(queue: self.queue)
            self.queue.asyncAfter(deadline: .now() + 6) { finish(nil) }
        }
    }

    /// The service's address: a connection to it says where it went.
    private func resolve(_ endpoint: NWEndpoint, path: String, _ finish: @escaping (String?) -> Void) {
        let params = NWParameters.tcp
        if let ip = params.defaultProtocolStack.internetProtocol as? NWProtocolIP.Options { ip.version = .v4 }
        let c = NWConnection(to: endpoint, using: params)
        resolving = c
        c.stateUpdateHandler = { [weak self] state in
            guard case .ready = state else {
                if case .failed = state { self?.resolving = nil }
                return
            }
            if case .hostPort(let host, let port)? = c.currentPath?.remoteEndpoint, case .ipv4(let address) = host,
               !address.isLoopback {
                let text = "\(address)".split(separator: "%").first.map(String.init) ?? "\(address)"
                finish("ws://\(text):\(port.rawValue)\(path)")
            }
            c.cancel()
        }
        c.start(queue: queue)
    }

    func cancel() { queue.async { self.cancelNow() } }

    private func cancelNow() {
        browser?.cancel()
        browser = nil
        resolving?.cancel()
        resolving = nil
    }
}
