import Foundation

/// The server refused: its status, for the words (`PairLogic.Refusal`).
struct PairRefused: Error, Equatable {
    let status: Int
    var refusal: PairLogic.Refusal { PairLogic.Refusal(status: status) }
}

/// The device's three calls (backend api/pairing.py): start, wait, cancel. All
/// POST with a JSON body; neither the secret nor the key is ever in a URL.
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

    /// `label`: what the device calls itself, shown to the admin beside the code.
    /// `use`: what it was chosen for on the first screen (a hint; the admin's
    /// choice wins). `invite`: from the admin's QR code, when it was scanned.
    func start(label: String, form: String, use: Use, invite: String? = nil) async throws -> Started {
        var body: [String: Any] = [
            "kind": "tablet",
            "platform": "ios",
            "label": String(label.prefix(60)),
            "use": use.rawValue,
            "form": form,
        ]
        if let invite { body["invite"] = invite }
        let data = try await post("/api/pair/start", body)
        guard let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let pairId = object["pair_id"] as? String, let secret = object["secret"] as? String,
              let code = object["code"] as? String, !pairId.isEmpty, !secret.isEmpty, !code.isEmpty
        else { throw URLError(.cannotParseResponse) }
        return Started(pairId: pairId, secret: secret, code: code)
    }

    /// Held by the server for up to 25 s.
    func wait(_ started: Started) async throws -> PairLogic.Wait {
        try PairLogic.parseWait(try await post(
            "/api/pair/wait", ["pair_id": started.pairId, "secret": started.secret]))
    }

    func cancel(_ started: Started) async {
        _ = try? await post("/api/pair/cancel", ["pair_id": started.pairId, "secret": started.secret])
    }
}
