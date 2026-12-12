import Foundation
import Security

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
