import Foundation
import Security

/// The app group: the one folder the app and its widget extension both read.
enum AppGroup {
    /// `group.<the app's bundle id>`, from the target's Info.plist (Config/Base.xcconfig).
    static var id: String {
        Bundle.main.object(forInfoDictionaryKey: "HFAppGroup") as? String ?? "group.app.homeframe.ios"
    }

    /// The app's own bundle id, in the app and in its extension alike.
    static var appBundleId: String {
        Bundle.main.object(forInfoDictionaryKey: "HFAppBundleId") as? String ?? "app.homeframe.ios"
    }

    static var directory: URL? {
        FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: id)
    }
}

/// Small JSON files in the app group (or, in the tests, a folder of their own).
struct SharedFiles {
    let directory: URL?

    static var group: SharedFiles { SharedFiles(directory: AppGroup.directory) }

    private func url(_ name: String) -> URL? { directory?.appendingPathComponent(name + ".json") }

    func read<T: Decodable>(_ type: T.Type, _ name: String) -> T? {
        guard let url = url(name), let data = try? Data(contentsOf: url) else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }

    @discardableResult
    func write<T: Encodable>(_ value: T, _ name: String) -> Bool {
        guard let url = url(name), let data = try? JSONEncoder().encode(value) else { return false }
        return (try? data.write(to: url, options: .atomic)) != nil
    }

    func remove(_ name: String) {
        if let url = url(name) { try? FileManager.default.removeItem(at: url) }
    }

    var link: AppLink { read(AppLink.self, "link") ?? AppLink() }
    func save(_ link: AppLink) { write(link, "link") }

    var snapshot: WidgetSnapshot { read(WidgetSnapshot.self, "snapshot") ?? WidgetSnapshot() }
    func save(_ snapshot: WidgetSnapshot) { write(snapshot, "snapshot") }
}

/// The device key, for the widget extension: read from the keychain item the
/// app keeps it in (Store/PairingStore.swift). The app and the extension share
/// one keychain access group (Config/*.entitlements), which needs a signed
/// build: **not proven on a real device yet**.
enum SharedCredentials {
    static let account = "panel-token"

    static func token(files: SharedFiles = .group) -> String? {
        let query: [CFString: Any] = [
            kSecClass: kSecClassGenericPassword, kSecAttrService: AppGroup.appBundleId,
            kSecAttrAccount: account, kSecReturnData: true, kSecMatchLimit: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        if SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
           let data = item as? Data, let token = String(data: data, encoding: .utf8), !token.isEmpty {
            return token
        }
        #if targetEnvironment(simulator)
        // An unsigned simulator build has no keychain (PairingStore's
        // `SimulatorSecrets`): there, and only there, the app leaves the key
        // in the group for its widgets.
        return files.read(String.self, simulatorKeyFile)
        #else
        return nil
        #endif
    }

    #if targetEnvironment(simulator)
    static let simulatorKeyFile = "simulator-key"

    /// The simulator only: see `token`.
    static func keepForSimulator(_ token: String?, files: SharedFiles = .group) {
        if let token, !token.isEmpty {
            files.write(token, simulatorKeyFile)
        } else {
            files.remove(simulatorKeyFile)
        }
    }
    #endif
}
