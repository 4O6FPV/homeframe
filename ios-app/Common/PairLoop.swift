import Foundation

/// What a wait answered, whatever the device is.
enum PairWait<Paired> {
    case waiting
    case expired
    case paired(Paired)
}

/// What the screen showing the code needs to know while pairing runs.
enum PairEvent: Equatable {
    /// A code to show.
    case code(String)
    /// The server stopped answering; a new code is being asked for.
    case lostServer
}

/// Pairing from a server's address to its key: ask for a code, show it, wait,
/// and ask again when the code runs out or the server is lost for a while. The
/// same loop for every Apple device; `body` and `parse` are the device's own.
struct PairLoop<Paired> {
    let client: PairClient
    /// What the device says about itself when it asks for a code. `first` is
    /// true for the first ask only (an invite is spent by it).
    let body: (_ first: Bool) -> [String: Any]
    let parse: (Data) throws -> PairWait<Paired>
    /// Between tries after a failed wait; the tests pass 0.
    var retrySeconds: TimeInterval = 2
    /// Failed waits in a row before the code is given up for a new one.
    var lostAfter = 3

    /// Returns once the admin adopted the code. Throws `PairRefused` (or the
    /// network's error) when the server will not give a first code at all;
    /// after that it keeps trying until cancelled, and a cancelled wait tells
    /// the server to forget the code.
    func run(onEvent: @escaping @MainActor (PairEvent) -> Void) async throws -> Paired {
        var started = try await client.start(body: body(true))
        await onEvent(.code(started.code))
        var failures = 0
        while true {
            do {
                try Task.checkCancellation()
                switch try parse(try await client.waitAnswer(started)) {
                case .paired(let paired):
                    return paired
                case .waiting:
                    failures = 0
                    // A wait answered at once (a proxy that holds nothing) must not
                    // spin: older iOS runs these tasks on very few threads.
                    await Task.yield()
                case .expired:
                    failures = 0
                    started = try await restart(onEvent, lost: false)
                }
            } catch {
                if Task.isCancelled || error is CancellationError {
                    // From a task of its own: a cancelled one sends nothing.
                    let client = client, abandoned = started
                    await Task.detached { await client.cancel(abandoned) }.value
                    throw CancellationError()
                }
                failures += 1
                try? await Task.sleep(nanoseconds: UInt64(retrySeconds * 1_000_000_000))
                if failures >= lostAfter {
                    failures = 0
                    if let again = try? await restart(onEvent, lost: true) { started = again }
                }
            }
        }
    }

    private func restart(
        _ onEvent: @escaping @MainActor (PairEvent) -> Void, lost: Bool
    ) async throws -> PairClient.Started {
        if lost { await onEvent(.lostServer) }
        let started = try await client.start(body: body(false))
        await onEvent(.code(started.code))
        return started
    }
}
