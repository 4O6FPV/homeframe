import Foundation

/// The iPhone and iPad app's pairing: the shared loop (Common/PairLoop.swift)
/// with what this app says about itself (`kind: tablet`, `platform: ios`) and
/// the answer a screen or a personal app gets.
struct PairFlow {
    let client: PairClient
    let label: String
    let form: String
    var use: Use = .room
    /// The admin's QR code's invite: sent with the first ask only, as it is spent by it.
    var invite: String?
    /// Between tries after a failed wait; the tests pass 0.
    var retrySeconds: TimeInterval = 2
    /// Failed waits in a row before the code is given up for a new one.
    var lostAfter = 3

    typealias Event = PairEvent

    func run(onEvent: @escaping @MainActor (Event) -> Void) async throws -> PairLogic.Paired {
        let loop = PairLoop<PairLogic.Paired>(
            client: client,
            body: { first in
                PairClient.appBody(label: label, form: form, use: use, invite: first ? invite : nil)
            },
            parse: { data in
                switch try PairLogic.parseWait(data) {
                case .waiting: return .waiting
                case .expired: return .expired
                case .paired(let paired): return .paired(paired)
                }
            },
            retrySeconds: retrySeconds, lostAfter: lostAfter)
        return try await loop.run(onEvent: onEvent)
    }
}

extension PairClient {
    /// What the iPhone and iPad app says when it asks for a code. `label`: what
    /// the device calls itself, shown to the admin beside the code. `use`: what
    /// it was chosen for on the first screen (a hint; the admin's choice wins).
    /// `invite`: from the admin's QR code, when it was scanned.
    static func appBody(label: String, form: String, use: Use, invite: String? = nil) -> [String: Any] {
        var body: [String: Any] = [
            "kind": "tablet",
            "platform": "ios",
            "label": String(label.prefix(60)),
            "use": use.rawValue,
            "form": form,
        ]
        if let invite { body["invite"] = invite }
        return body
    }

    func start(label: String, form: String, use: Use, invite: String? = nil) async throws -> Started {
        try await start(body: Self.appBody(label: label, form: form, use: use, invite: invite))
    }

    func wait(_ started: Started) async throws -> PairLogic.Wait {
        try PairLogic.parseWait(try await waitAnswer(started))
    }
}
