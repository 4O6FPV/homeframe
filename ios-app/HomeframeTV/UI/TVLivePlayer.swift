import AVFoundation
import SwiftUI

/// One camera's live video: tvOS's own player on the server's HLS playlist
/// (backend tv/frigate_proxy.py), with the TV's key on every request. It only
/// reports what it sees (`LiveEvent`); `CameraLogic.phase` decides what the
/// screen shows, and the stills stay underneath until a frame is up.
@MainActor
final class TVLivePlayer: ObservableObject {
    @Published private(set) var phase: LivePhase = .stills
    let player = AVPlayer()

    private var statusWatch: NSKeyValueObservation?
    private var controlWatch: NSKeyValueObservation?
    private var endWatch: NSObjectProtocol?
    private var clock: Task<Void, Never>?
    private var warming: Task<Void, Never>?
    /// When frames last moved (or the start was asked).
    private var movedAt = Date()
    private var lastTime = CMTime.invalid

    init() {
        player.isMuted = true
        player.allowsExternalPlayback = false
        // Live: start as soon as there is something to show, do not buffer ahead.
        player.automaticallyWaitsToMinimizeStalling = false
    }

    /// Play `url`; nil shows stills and plays nothing.
    func start(_ video: (url: URL, headers: [String: String])?) {
        stop()
        guard let video else { return }
        phase = .starting
        movedAt = Date()
        clock = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 500_000_000)
                self?.tick()
            }
        }
        // The first ask starts the camera's stream on the server and is
        // answered once there are segments, seconds later. Apple's player
        // handed that slow first answer never leaves "unknown" (tvOS and
        // macOS 26 alike), so the playlist is asked for here first and the
        // player is given the stream once it runs.
        warming = Task { [weak self] in
            let ready = await Self.warm(video.url, headers: video.headers)
            guard !Task.isCancelled, let self else { return }
            if ready { self.play(video) } else { self.take(.failed) }
        }
    }

    /// Whether the server answers the playlist (and so the stream runs).
    nonisolated static func warm(_ url: URL, headers: [String: String]) async -> Bool {
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData,
                                 timeoutInterval: CameraLogic.liveStartSeconds)
        headers.forEach { request.setValue($1, forHTTPHeaderField: $0) }
        guard let (_, response) = try? await URLSession.shared.data(for: request) else { return false }
        return (response as? HTTPURLResponse)?.statusCode == 200
    }

    private func play(_ video: (url: URL, headers: [String: String])) {
        let asset = AVURLAsset(url: video.url, options: ["AVURLAssetHTTPHeaderFieldsKey": video.headers])
        let item = AVPlayerItem(asset: asset)
        item.preferredForwardBufferDuration = 1
        statusWatch = item.observe(\.status) { [weak self] item, _ in
            let failed = item.status == .failed
            Task { @MainActor in if failed { self?.take(.failed) } }
        }
        endWatch = NotificationCenter.default.addObserver(
            forName: .AVPlayerItemFailedToPlayToEndTime, object: item, queue: .main
        ) { [weak self] _ in
            Task { @MainActor in self?.take(.failed) }
        }
        player.replaceCurrentItem(with: item)
        player.play()
    }

    func stop() {
        clock?.cancel()
        clock = nil
        warming?.cancel()
        warming = nil
        statusWatch = nil
        controlWatch = nil
        if let endWatch { NotificationCenter.default.removeObserver(endWatch) }
        endWatch = nil
        player.pause()
        player.replaceCurrentItem(with: nil)
        lastTime = .invalid
        phase = .stills
    }

    /// Twice a second: have frames moved since the last look?
    private func tick() {
        guard phase == .starting || phase == .live else { return }
        guard let item = player.currentItem else {
            take(.waited(Date().timeIntervalSince(movedAt)))  // still asking the server
            return
        }
        let now = item.currentTime()
        let moving = now.isValid && lastTime.isValid && now > lastTime
            && item.status == .readyToPlay && player.timeControlStatus == .playing
        lastTime = now
        if moving {
            movedAt = Date()
            take(.playing)
        } else {
            // A live stream that fell behind its window is brought back to its edge.
            if player.timeControlStatus != .playing, item.status == .readyToPlay { player.play() }
            take(.waited(Date().timeIntervalSince(movedAt)))
        }
    }

    private func take(_ event: LiveEvent) {
        let next = CameraLogic.phase(phase, after: event)
        guard next != phase else { return }
        phase = next
        if next == .failed {
            clock?.cancel()
            warming?.cancel()
            player.pause()
            player.replaceCurrentItem(with: nil)
        }
    }
}

/// The player's picture, with nothing of tvOS's own player around it: no
/// transport bar, nothing that takes the focus.
struct TVLiveVideo: UIViewRepresentable {
    let player: AVPlayer

    func makeUIView(context: Context) -> PlayerView {
        let view = PlayerView()
        view.playerLayer.player = player
        view.playerLayer.videoGravity = .resizeAspect
        view.isUserInteractionEnabled = false
        return view
    }

    func updateUIView(_ view: PlayerView, context: Context) {
        if view.playerLayer.player !== player { view.playerLayer.player = player }
    }

    final class PlayerView: UIView {
        override class var layerClass: AnyClass { AVPlayerLayer.self }
        // swiftlint:disable:next force_cast
        var playerLayer: AVPlayerLayer { layer as! AVPlayerLayer }
    }
}
