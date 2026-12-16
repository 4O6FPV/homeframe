import SwiftUI

/// The cameras, all at once. Each is Frigate's latest frame, asked for again
/// every few seconds; Select on one opens it full screen, live when the
/// server offers that (docs/APPLE-TV.md).
struct TVCamerasView: View {
    @ObservedObject var house: TVHouse
    @FocusState private var focus: String?

    var body: some View {
        let cameras = house.config.cameras
        ZStack {
            Color.black.ignoresSafeArea()
            if cameras.isEmpty || house.config.cameraSnapshotBase.isEmpty {
                VStack(spacing: 18) {
                    Image(systemName: "video.slash").font(.system(size: 70)).foregroundStyle(TVStyle.sub)
                    Text(TVL10n.cameraReason(key: house.config.cameraMessageKey, message: house.config.cameraMessage))
                        .font(TVStyle.body).foregroundStyle(.white)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: 1100)
                }
                .accessibilityIdentifier("cameras-none")
            } else {
                VStack(alignment: .leading, spacing: 24) {
                    HStack(alignment: .firstTextBaseline) {
                        TVScreenTitle(title: TVL10n.cameras)
                        Spacer()
                        TVHint(words: house.config.cameraLiveBase.isEmpty ? TVL10n.camerasStills : TVL10n.camerasStillsThenLive)
                    }
                    let columns = CameraLogic.columns(cameras.count)
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 30), count: columns),
                              spacing: 30) {
                        ForEach(cameras, id: \.self) { camera in
                            Button { house.show(.camera(camera)) } label: {
                                CameraStill(house: house, camera: camera, height: 480,
                                            refresh: CameraLogic.gridInterval)
                                    .aspectRatio(16 / 9, contentMode: .fit)
                                    .overlay(alignment: .bottomLeading) { CameraName(name: house.cameraName(camera)) }
                                    .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
                            }
                            .buttonStyle(TVButtonStyle(radius: 20, grow: 1.03))
                            .focused($focus, equals: camera)
                            .accessibilityLabel(house.cameraName(camera))
                            .accessibilityIdentifier("camera-\(camera)")
                        }
                    }
                    .frame(maxWidth: columns == 1 ? 1200 : .infinity)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, TVStyle.marginX)
                .padding(.vertical, TVStyle.marginY - 10)
            }
        }
        .toolbar(.hidden, for: .navigationBar)
    }
}

private struct CameraName: View {
    let name: String

    var body: some View {
        Text(name)
            .font(TVStyle.font(27, .semibold))
            .foregroundStyle(.white)
            .padding(.horizontal, 18).padding(.vertical, 8)
            .background(Color.black.opacity(0.6), in: Capsule())
            .padding(16)
    }
}

struct CameraStill: View {
    @ObservedObject var house: TVHouse
    let camera: String
    let height: Int
    let refresh: TimeInterval
    var contentMode: ContentMode = .fill

    var body: some View {
        TVRemoteImage(url: house.snapshotURL(camera, height: height), server: house.server, refresh: refresh,
                      contentMode: contentMode, staleWords: TVL10n.cameraNotAnswering) {
            ZStack {
                Color(white: 0.08)
                ProgressView()
            }
        }
    }
}

/// One camera full screen. Left and right switch camera. Live video when the
/// server offers it, over the refreshing still: the still shows until the
/// first frame, and again (with the reason said) if live video does not start
/// or stops, with another try half a minute later.
struct TVCameraFullView: View {
    @ObservedObject var house: TVHouse
    @State var camera: String
    @StateObject private var live = TVLivePlayer()
    @FocusState private var focused: Bool

    var body: some View {
        ZStack {
            Color.black
            // The video under the still, never hidden: a player whose layer is
            // transparent is not fed frames, and would never say it is playing.
            if live.phase == .starting || live.phase == .live {
                TVLiveVideo(player: live.player)
                    .accessibilityHidden(true)
            }
            if live.phase != .live {
                CameraStill(house: house, camera: camera, height: 1080, refresh: CameraLogic.fullInterval,
                            contentMode: .fit)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            VStack {
                Spacer()
                HStack(alignment: .bottom) {
                    CameraName(name: house.cameraName(camera))
                    Spacer()
                    Text(note)
                        .font(TVStyle.font(25))
                        .foregroundStyle(.white.opacity(0.8))
                        .padding(.horizontal, 18).padding(.vertical, 8)
                        .background(Color.black.opacity(0.6), in: Capsule())
                        .padding(16)
                        .accessibilityIdentifier("camera-note")
                }
            }
            .padding(.horizontal, TVStyle.marginX - 16)
            .padding(.bottom, TVStyle.marginY - 16)
        }
        .ignoresSafeArea()
        .focusable()
        .focused($focused)
        .onMoveCommand { direction in
            let all = house.config.cameras
            guard all.count > 1, let index = all.firstIndex(of: camera) else { return }
            switch direction {
            case .left: camera = all[(index - 1 + all.count) % all.count]
            case .right: camera = all[(index + 1) % all.count]
            default: break
            }
        }
        .onAppear { focused = true }
        .task(id: LiveKey(camera: camera, base: house.config.cameraLiveBase)) {
            live.start(house.liveVideo(camera))
        }
        .task(id: live.phase) {
            // It failed: the stills are up; try live video again later.
            guard live.phase == .failed else { return }
            try? await Task.sleep(nanoseconds: UInt64(CameraLogic.liveRetrySeconds * 1_000_000_000))
            if !Task.isCancelled { live.start(house.liveVideo(camera)) }
        }
        .onDisappear { live.stop() }
        .accessibilityLabel(house.cameraName(camera))
        .accessibilityValue(note)
        .accessibilityIdentifier("camera-full")
        .toolbar(.hidden, for: .navigationBar)
    }

    private struct LiveKey: Hashable {
        let camera: String
        let base: String
    }

    /// The corner's words: what the picture is, then what the remote does.
    private var note: String {
        let what: String
        switch live.phase {
        case .live: what = TVL10n.cameraLive
        case .starting: what = TVL10n.cameraLiveStarting
        case .failed: what = TVL10n.cameraLiveFailed
        case .stills: what = TVL10n.cameraStillsEachSecond
        }
        return house.config.cameras.count > 1 ? "\(TVL10n.cameraSwitchHint)  ·  \(what)" : what
    }
}
