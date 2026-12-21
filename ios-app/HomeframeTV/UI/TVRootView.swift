import SwiftUI

/// The whole app's view: pairing, or the house with its screens.
struct TVRootView: View {
    @ObservedObject var app: TVAppModel
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        Group {
            switch app.phase {
            case .setup(let model):
                TVSetupView(model: model)
            case .house(let house):
                TVHouseView(house: house, app: app)
            }
        }
        .preferredColorScheme(.dark)
        .onChange(of: scenePhase) { _, phase in app.active(phase == .active) }
        .onOpenURL { app.open($0) }
    }
}

/// The paired app: the home screen, the screens over it, and what the server
/// says over any of them.
struct TVHouseView: View {
    @ObservedObject var house: TVHouse
    let app: TVAppModel

    var body: some View {
        NavigationStack(path: $house.path) {
            TVHomeView(house: house)
                .navigationDestination(for: TVScreen.self) { screen in
                    switch screen {
                    case .lights: TVLightsView(house: house)
                    case .cameras: TVCamerasView(house: house)
                    case .camera(let camera): TVCameraFullView(house: house, camera: camera)
                    case .music: TVMusicView(house: house)
                    case .brief: TVBriefView(house: house)
                    case .lists: TVListsView(house: house)
                    case .settings: TVSettingsView(house: house, app: app)
                    }
                }
        }
        .tvBanner(house)
        .overlay(alignment: .top) {
            if house.ready && !house.hubConnected {
                Label(TVL10n.reconnecting, systemImage: "wifi.exclamationmark")
                    .font(TVStyle.caption)
                    .foregroundStyle(.white)
                    .padding(.horizontal, 26)
                    .padding(.vertical, 12)
                    .background(Color.black.opacity(0.7), in: Capsule())
                    .padding(.top, 24)
                    .accessibilityIdentifier("reconnecting")
            }
        }
    }
}

/// The server's words (a doorbell, a note, a refusal) over a screen. A screen
/// presented over the others (music's queue, its search) carries its own, or
/// what is said would be hidden under it.
private struct TVBannerOverlay: ViewModifier {
    @ObservedObject var house: TVHouse

    func body(content: Content) -> some View {
        content
            .overlay(alignment: .topTrailing) {
                if let banner = house.banner {
                    TVBannerView(banner: banner, house: house)
                        .padding(.top, TVStyle.marginY)
                        .padding(.trailing, TVStyle.marginX)
                        .transition(.move(edge: .trailing).combined(with: .opacity))
                        .task(id: banner.id) {
                            try? await Task.sleep(nanoseconds: UInt64(banner.seconds * 1_000_000_000))
                            if house.banner?.id == banner.id { house.banner = nil }
                        }
                }
            }
            .animation(.easeOut(duration: 0.25), value: house.banner)
    }
}

extension View {
    func tvBanner(_ house: TVHouse) -> some View { modifier(TVBannerOverlay(house: house)) }
}

/// A doorbell, a note, a refusal: said over the open app for a few seconds.
struct TVBannerView: View {
    let banner: TVBanner
    @ObservedObject var house: TVHouse

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            if let camera = banner.camera, let url = house.snapshotURL(camera, height: 480) {
                TVRemoteImage(url: url, server: house.server, refresh: CameraLogic.fullInterval) {
                    Color.black.opacity(0.4)
                }
                .frame(width: 560, height: 315)
                .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
            }
            if !banner.title.isEmpty {
                Text(banner.title).font(TVStyle.font(34, .semibold)).foregroundStyle(.white)
            }
            if !banner.message.isEmpty {
                Text(banner.message).font(TVStyle.font(28)).foregroundStyle(TVStyle.sub).lineLimit(4)
            }
        }
        .padding(26)
        .frame(width: 612, alignment: .leading)
        .background(Color(red: 0.07, green: 0.09, blue: 0.12).opacity(0.96),
                    in: RoundedRectangle(cornerRadius: TVStyle.radius, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: TVStyle.radius, style: .continuous)
            .stroke(Theme.accent.opacity(0.8), lineWidth: 2))
        .shadow(color: .black.opacity(0.5), radius: 30, y: 12)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("banner")
    }
}

/// The ground every screen stands on when there is no wallpaper: the board's
/// dark paper with a little light in one corner.
struct TVGround: View {
    var body: some View {
        ZStack {
            Theme.paper
            RadialGradient(colors: [Color(red: 0.16, green: 0.20, blue: 0.27), .clear],
                           center: .topTrailing, startRadius: 0, endRadius: 1300)
        }
        .ignoresSafeArea()
    }
}
