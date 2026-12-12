import SwiftUI

enum AppInfo {
    /// The app's version, as the server and the admin see it (`agent_version`).
    static var version: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0"
    }

    static var bundleId: String { Bundle.main.bundleIdentifier ?? "app.homeframe.ios" }
}

@main
struct HomeframeApp: App {
    /// Nil while the unit tests run inside the app: nothing of it starts then,
    /// so no test ever searches a network or opens a socket.
    @MainActor private static let model: AppModel? = makeModel()

    var body: some Scene {
        WindowGroup {
            if let app = HomeframeApp.model {
                RootView(app: app)
            } else {
                Color.black.ignoresSafeArea()
            }
        }
    }

    @MainActor private static func makeModel() -> AppModel? {
        if NSClassFromString("XCTestCase") != nil { return nil }
        let isPhone = UIDevice.current.userInterfaceIdiom == .phone
        return AppModel(
            store: PairingStore(secrets: KeychainSecrets.forThisBuild(service: AppInfo.bundleId)),
            glass: DeviceGlass(),
            transport: SessionTransport(),
            // Pairing's wait is held by the server for up to 25 s.
            pairTransport: SessionTransport(waitSeconds: 40),
            device: DeviceIdentity(label: DeviceGlass.label(), form: PairLogic.form(isPhone: isPhone),
                                   appVersion: AppInfo.version),
            options: .fromLaunchArguments())
    }
}
