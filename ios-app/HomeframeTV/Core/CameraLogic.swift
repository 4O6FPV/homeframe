import Foundation

/// Where a camera's pictures come from: the address the server works out from
/// its Frigate connection (config `camera_snapshot_base`; CamerasActivity.kt
/// `CameraUrls`). The server also sends an RTSP stream address for the Android
/// TV app's player; tvOS's player cannot play RTSP, so this app shows Frigate's
/// latest frame and asks for a new one every few seconds.
enum CameraLogic {
    /// Seconds between frames: one camera full screen, and the grid.
    static let fullInterval: TimeInterval = 1
    static let gridInterval: TimeInterval = 4

    private static func base(_ base: String, hub: String) -> String? {
        var trimmed = base.trimmingCharacters(in: .whitespaces)
        while trimmed.hasSuffix("/") { trimmed.removeLast() }
        if trimmed.isEmpty { return nil }
        // "/api/tv/frigate": a Frigate that needs a sign-in, read through the
        // server with this TV's key.
        if trimmed.hasPrefix("/") { return hub.isEmpty ? nil : hub + trimmed }
        return trimmed
    }

    /// Frigate's latest frame of `camera`, `height` pixels high.
    static func snapshot(base: String, hub: String, camera: String, height: Int) -> URL? {
        guard let root = Self.base(base, hub: hub),
              let name = camera.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed)
        else { return nil }
        return URL(string: "\(root)/\(name)/latest.webp?h=\(height)")
    }

    /// Whether a request to `url` carries the TV's key: only the server's own
    /// addresses, never Frigate's.
    static func needsKey(_ url: URL, hub: String) -> Bool {
        !hub.isEmpty && url.absoluteString.hasPrefix(hub + "/")
    }

    /// A camera by the household's name for it, else its own, tidied.
    static func name(_ camera: String, names: [String: String]) -> String {
        if let name = names[camera], !name.trimmingCharacters(in: .whitespaces).isEmpty { return name }
        return camera.replacingOccurrences(of: "_", with: " ").capitalizedFirst
    }

    /// The grid's columns for `count` cameras on a 16:9 screen.
    static func columns(_ count: Int) -> Int {
        switch count {
        case ...1: return 1
        case 2...4: return 2
        case 5...9: return 3
        default: return 4
        }
    }
}
