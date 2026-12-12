import Foundation
import Security

/// What pairing handed over: the whole of what the device holds
/// (ENDPOINT-CONTRACT.md: the server's address and the device key, and nothing
/// else; everything about the house is served).
struct Pairing: Equatable {
    var serverURL: String
    var panelId: String
    var token: String
    /// The proof a server found on the network must give (core/discovery.py);
    /// kept for following a server that moved, which this version does not do yet.
    var discoverySecret: String
}

/// Where the two secrets are kept. The app's is the keychain; the tests' is memory.
protocol SecretStore {
    func get(_ key: String) -> String?
    func set(_ key: String, _ value: String) -> Bool
    func delete(_ key: String)
}

final class MemorySecrets: SecretStore {
    private var values: [String: String] = [:]
    func get(_ key: String) -> String? { values[key] }
    func set(_ key: String, _ value: String) -> Bool { values[key] = value; return true }
    func delete(_ key: String) { values[key] = nil }
}

/// The keychain, readable after the first unlock so a wall screen that restarts
/// overnight comes back to its board, and never copied to another device.
struct KeychainSecrets: SecretStore {
    let service: String

    private func query(_ key: String) -> [CFString: Any] {
        [kSecClass: kSecClassGenericPassword, kSecAttrService: service, kSecAttrAccount: key]
    }

    func get(_ key: String) -> String? {
        var query = query(key)
        query[kSecReturnData] = true
        query[kSecMatchLimit] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    func set(_ key: String, _ value: String) -> Bool {
        delete(key)
        var query = query(key)
        query[kSecValueData] = Data(value.utf8)
        query[kSecAttrAccessible] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return SecItemAdd(query as CFDictionary, nil) == errSecSuccess
    }

    func delete(_ key: String) {
        SecItemDelete(query(key) as CFDictionary)
    }
}

#if targetEnvironment(simulator)
/// The simulator only, and only when its keychain refuses: a build made with
/// no signing at all (`CODE_SIGNING_ALLOWED=NO`, as the README builds it) has
/// no keychain to use, and pairing must still be something a developer can
/// try. Never compiled into a build for a real device.
struct SimulatorSecrets: SecretStore {
    let defaults: UserDefaults
    private func name(_ key: String) -> String { "hf.simulator.secret.\(key)" }
    func get(_ key: String) -> String? { defaults.string(forKey: name(key)) }
    func set(_ key: String, _ value: String) -> Bool { defaults.set(value, forKey: name(key)); return true }
    func delete(_ key: String) { defaults.removeObject(forKey: name(key)) }
}
#endif

extension KeychainSecrets {
    /// The keychain, or in an unsigned simulator build that has none, the simulator's stand-in.
    static func forThisBuild(service: String) -> SecretStore {
        let keychain = KeychainSecrets(service: service)
        #if targetEnvironment(simulator)
        let probe = "keychain-probe"
        let works = keychain.set(probe, "1")
        keychain.delete(probe)
        if !works { return SimulatorSecrets(defaults: .standard) }
        #endif
        return keychain
    }
}

/// The pairing on disk: the address and the screen's id in the app's defaults,
/// the key and the discovery secret in the keychain.
final class PairingStore {
    private let defaults: UserDefaults
    private let secrets: SecretStore

    private enum Key {
        static let server = "hf.server"
        static let panel = "hf.panel"
        static let lastServer = "hf.lastServer"
        static let use = "hf.use"
        static let publicURL = "hf.publicURL"
        static let lastGood = "hf.lastGood"
        static let token = "panel-token"
        static let discovery = "discovery-secret"
    }

    init(defaults: UserDefaults = .standard, secrets: SecretStore) {
        self.defaults = defaults
        self.secrets = secrets
    }

    /// The server this device was last paired to: tried first when it is set up again.
    var lastServer: String { defaults.string(forKey: Key.lastServer) ?? "" }

    /// What the app is for, as chosen on the first screen or said by the server; nil: not chosen.
    var use: Use? {
        get { Use.parse(defaults.string(forKey: Key.use)) }
        set { defaults.set(newValue?.rawValue, forKey: Key.use) }
    }

    /// The addresses a personal app learned (the house's public one, the last that answered).
    var known: KnownServers {
        get {
            KnownServers(publicURL: defaults.string(forKey: Key.publicURL) ?? "",
                         lastGood: defaults.string(forKey: Key.lastGood) ?? "")
        }
        set {
            defaults.set(newValue.publicURL, forKey: Key.publicURL)
            defaults.set(newValue.lastGood, forKey: Key.lastGood)
        }
    }

    func load() -> Pairing? {
        guard let server = defaults.string(forKey: Key.server), !server.isEmpty,
              let token = secrets.get(Key.token), !token.isEmpty else { return nil }
        return Pairing(serverURL: server, panelId: defaults.string(forKey: Key.panel) ?? "",
                       token: token, discoverySecret: secrets.get(Key.discovery) ?? "")
    }

    /// False when the key could not be kept: the pairing is then not saved at all.
    @discardableResult
    func save(_ pairing: Pairing) -> Bool {
        guard secrets.set(Key.token, pairing.token) else { return false }
        if pairing.discoverySecret.isEmpty {
            secrets.delete(Key.discovery)
        } else {
            _ = secrets.set(Key.discovery, pairing.discoverySecret)
        }
        defaults.set(pairing.serverURL, forKey: Key.server)
        defaults.set(pairing.panelId, forKey: Key.panel)
        defaults.set(pairing.serverURL, forKey: Key.lastServer)
        return true
    }

    /// Forget the pairing; the last server's address stays, as the first place to look.
    func clear() {
        secrets.delete(Key.token)
        secrets.delete(Key.discovery)
        defaults.removeObject(forKey: Key.server)
        defaults.removeObject(forKey: Key.panel)
        defaults.removeObject(forKey: Key.use)
        defaults.removeObject(forKey: Key.publicURL)
        defaults.removeObject(forKey: Key.lastGood)
    }
}
