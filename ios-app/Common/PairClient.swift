import Foundation

/// The server refused: its status, for the words (`PairLogic.Refusal`).
struct PairRefused: Error, Equatable {
    let status: Int
    var refusal: PairLogic.Refusal { PairLogic.Refusal(status: status) }
}

/// The device's three calls (backend api/pairing.py): start, wait, cancel. All
/// POST with a JSON body; neither the secret nor the key is ever in a URL.
/// Shared by the iPhone and iPad app and the Apple TV app; what each says
/// about itself is its own (Homeframe/Net/PairFlow.swift, HomeframeTV/Core/TVPairing.swift).
struct PairClient: Sendable {
    let base: String
    let transport: Transport

    struct Started: Equatable, Sendable {
        let pairId: String
        let secret: String
        let code: String
    }

    private func post(_ path: String, _ body: [String: Any]) async throws -> Data {
        guard let url = URL(string: base + path) else { throw URLError(.badURL) }
        let (data, response) = try await transport.send(Requests.json(url, body: body))
        guard (200..<300).contains(response.statusCode) else {
            throw PairRefused(status: response.statusCode)
        }
        return data
    }

    /// Ask for a code. `body` is the device's own words about itself: its `kind`
    /// (`tablet`, `tv`), `platform`, `label`, and what else its kind says.
    func start(body: [String: Any]) async throws -> Started {
        let data = try await post("/api/pair/start", body)
        guard let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let pairId = object["pair_id"] as? String, let secret = object["secret"] as? String,
              let code = object["code"] as? String, !pairId.isEmpty, !secret.isEmpty, !code.isEmpty
        else { throw URLError(.cannotParseResponse) }
        return Started(pairId: pairId, secret: secret, code: code)
    }

    /// The wait's answer as the server sent it. Held by the server for up to 25 s.
    func waitAnswer(_ started: Started) async throws -> Data {
        try await post("/api/pair/wait", ["pair_id": started.pairId, "secret": started.secret])
    }

    func cancel(_ started: Started) async {
        _ = try? await post("/api/pair/cancel", ["pair_id": started.pairId, "secret": started.secret])
    }
}
