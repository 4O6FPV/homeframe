import SwiftUI
import UIKit

enum TVAppInfo {
    /// The app's version, as the server and the admin see it.
    static var version: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0"
    }

    static var bundleId: String { Bundle.main.bundleIdentifier ?? "app.homeframe.ios" }

    /// The hardware's own name for itself ("AppleTV14,1").
    static var model: String {
        var info = utsname()
        uname(&info)
        let machine = withUnsafeBytes(of: &info.machine) { raw in
            String(decoding: raw.prefix { $0 != 0 }, as: UTF8.self)
        }
        #if targetEnvironment(simulator)
        return "Simulator (\(machine))"
        #else
        return machine
        #endif
    }

    static var identity: TVIdentity {
        TVIdentity(version: version, bundleId: bundleId, model: model,
                   system: "tvOS \(UIDevice.current.systemVersion)")
    }

    /// What this TV calls itself to the admin, beside the code.
    static var label: String {
        let name = UIDevice.current.name
        return name.isEmpty || name == "Apple TV" ? "Apple TV" : "Apple TV (\(name))"
    }
}

/// Homeframe for Apple TV (docs/APPLE-TV.md): the home screen, the cameras,
/// music and the morning brief, native, for the Siri Remote.
@main
struct HomeframeTVApp: App {
    /// Nil while the unit tests run inside the app: nothing of it starts then,
    /// so no test ever searches a network or opens a socket.
    @MainActor private static let model: TVAppModel? = makeModel()

    var body: some Scene {
        WindowGroup {
            if let app = HomeframeTVApp.model {
                TVRootView(app: app)
            } else {
                Color.black.ignoresSafeArea()
            }
        }
    }

    @MainActor private static func makeModel() -> TVAppModel? {
        if NSClassFromString("XCTestCase") != nil { return nil }
        return TVAppModel(
            store: TVStore(secrets: KeychainSecrets.forThisBuild(service: TVAppInfo.bundleId)),
            transport: SessionTransport(),
            // Pairing's wait is held by the server for up to 25 s.
            pairTransport: SessionTransport(waitSeconds: 40),
            connector: SessionHubConnector(),
            identity: TVAppInfo.identity,
            label: TVAppInfo.label,
            options: .fromLaunchArguments(),
            shelf: TopShelfWriter(files: .group))
    }
}
