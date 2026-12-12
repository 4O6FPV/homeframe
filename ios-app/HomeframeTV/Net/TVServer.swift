import Foundation
import UIKit

/// The TV's plain HTTP calls to the server's TV listener, each with its key
/// in the `x-device-token` header: music mode's session
/// (`/api/music/mode`, backend api/music_mode.py) and pictures.
struct TVServer: Sendable {
    let hub: String
    let token: String
    let transport: Transport

    func request(_ path: String, body: [String: Any]? = nil) -> URLRequest? {
        guard let url = URL(string: hub + path) else { return nil }
        return Self.request(url, token: token, body: body)
    }

    static func request(_ url: URL, token: String?, body: [String: Any]? = nil) -> URLRequest {
        var request = URLRequest(url: url)
        if let token { request.setValue(token, forHTTPHeaderField: "x-device-token") }
        if let body {
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        return request
    }

    enum MusicAnswer: Equatable {
        /// The call went through; the session, when the reply carried it.
        case ok(MusicSession?)
        /// Refused, in the server's words when it gave some.
        case refused(String?)
        case unreachable
    }

    /// `GET /api/music/mode` (no body) or `POST /api/music/mode<path>`.
    func music(_ path: String = "", body: [String: Any]? = nil) async -> MusicAnswer {
        await musicReply(path, body: body).answer
    }

    /// The same call, with the reply's own bytes (a guest's add says its place in line).
    func musicReply(_ path: String, body: [String: Any]?) async -> (answer: MusicAnswer, body: Data) {
        guard let request = request("/api/music/mode" + path, body: body),
              let (data, response) = try? await transport.send(request) else { return (.unreachable, Data()) }
        guard (200..<300).contains(response.statusCode) else {
            return (.refused(MusicLogic.errorText(data)), data)
        }
        return (.ok(MusicLogic.replySession(J(data: data))), data)
    }

    /// A picture's bytes; the key goes only to the server's own addresses
    /// (a Frigate the TV reads directly is asked without it).
    func image(_ url: URL) async -> Data? {
        let key = CameraLogic.needsKey(url, hub: hub) ? token : nil
        guard let (data, response) = try? await transport.send(Self.request(url, token: key)),
              (200..<300).contains(response.statusCode), !data.isEmpty else { return nil }
        return data
    }

    /// A path the server gave (a cover: "/api/media/cover?…") as a full address.
    func url(path: String?) -> URL? {
        guard let path, path.hasPrefix("/") else { return nil }
        return URL(string: hub + path)
    }
}
