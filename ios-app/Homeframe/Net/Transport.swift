import Foundation

/// One HTTP exchange. The app's is `URLSession`; the tests' is a small fake of
/// the server's endpoints, so nothing in them touches a network.
protocol Transport: Sendable {
    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse)
}

struct SessionTransport: Transport {
    let session: URLSession

    /// `waitSeconds`: how long one answer may take. Pairing's wait is held by
    /// the server for up to 25 s, so its transport allows 40.
    init(waitSeconds: TimeInterval = 15) {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = waitSeconds
        config.timeoutIntervalForResource = waitSeconds + 5
        config.waitsForConnectivity = false
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        session = URLSession(configuration: config)
    }

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw URLError(.badServerResponse) }
        return (data, http)
    }
}

enum Requests {
    static func json(_ url: URL, body: [String: Any], token: String? = nil) -> URLRequest {
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let token { request.setValue(token, forHTTPHeaderField: "X-Panel-Token") }
        request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        return request
    }

    static func get(_ url: URL, token: String? = nil) -> URLRequest {
        var request = URLRequest(url: url)
        if let token { request.setValue(token, forHTTPHeaderField: "X-Panel-Token") }
        return request
    }
}
