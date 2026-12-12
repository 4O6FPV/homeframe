import Foundation

/// What one camera full screen shows.
enum LivePhase: Equatable {
    /// The server offers no live video (or it failed): Frigate's latest frame, refreshed.
    case stills
    /// Live video was asked for and has not shown a frame yet: stills meanwhile.
    case starting
    case live
    /// Live video did not start or stopped: stills, and another try later.
    case failed
}

/// What the player says while a camera's live video is up.
enum LiveEvent: Equatable {
    /// The first frame is on screen, or frames came back after a stall.
    case playing
    /// The player gave up (the server refused, the stream ended).
    case failed
    /// No frame for this many seconds.
    case waited(TimeInterval)
}

/// Where a camera's pictures come from: the address the server works out from
/// its Frigate connection (config `camera_snapshot_base`; CamerasActivity.kt
/// `CameraUrls`). The server also sends an RTSP stream address for the Android
/// TV app's player; tvOS's player cannot play RTSP. One camera full screen is
/// live video as HLS through the server when it offers that (config
/// `camera_live_base`, backend tv/frigate_proxy.py); the grid, and a camera
/// whose live video does not start, show Frigate's latest frame, asked for
/// again every few seconds.
enum CameraLogic {
    /// How long live video may take to show its first frame, and how long it
    /// may stall, before the screen says so and goes back to stills.
    static let liveStartSeconds: TimeInterval = 25
    static let liveStallSeconds: TimeInterval = 12
    /// After a failure, live video is tried again this much later.
    static let liveRetrySeconds: TimeInterval = 30

    /// The camera's live video (an HLS playlist) on the server; nil when the
    /// server offers none: an older server, no Frigate, or no ffmpeg there.
    static func live(base: String, hub: String, camera: String) -> URL? {
        guard base.trimmingCharacters(in: .whitespaces).hasPrefix("/") || base.hasPrefix("http"),
              let root = Self.base(base, hub: hub),
              let name = camera.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed)
        else { return nil }
        return URL(string: "\(root)/\(name)/live.m3u8")
    }

    /// The headers the player sends with the playlist and every segment: the
    /// TV's key, and only to the server's own addresses.
    static func liveHeaders(_ url: URL, hub: String, token: String) -> [String: String] {
        needsKey(url, hub: hub) && !token.isEmpty ? ["x-device-token": token] : [:]
    }

    /// What the screen shows after `event`, having shown `was`.
    static func phase(_ was: LivePhase, after event: LiveEvent) -> LivePhase {
        switch (was, event) {
        case (.stills, _): return .stills
        case (_, .playing): return .live
        case (_, .failed): return .failed
        case (.starting, .waited(let seconds)): return seconds >= liveStartSeconds ? .failed : .starting
        case (.live, .waited(let seconds)): return seconds >= liveStallSeconds ? .failed : .live
        case (.failed, .waited): return .failed
        }
    }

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
