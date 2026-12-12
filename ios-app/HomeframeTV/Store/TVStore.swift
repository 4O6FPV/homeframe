import Foundation

/// The pairing on disk: the addresses, the TV's id and room in the app's
/// defaults, the key and the discovery secret in the keychain
/// (Common/Secrets.swift). Nothing else is kept (ENDPOINT-CONTRACT.md).
final class TVStore {
    private let defaults: UserDefaults
    private let secrets: SecretStore

    private enum Key {
        static let hub = "hf.tv.hub"
        static let pairServer = "hf.tv.pairServer"
        static let lastServer = "hf.tv.lastServer"
        static let tvId = "hf.tv.id"
        static let room = "hf.tv.room"
        static let token = "tv-token"
        static let discovery = "tv-discovery-secret"
    }

    init(defaults: UserDefaults = .standard, secrets: SecretStore) {
        self.defaults = defaults
        self.secrets = secrets
    }

    /// The server this TV was last paired to: tried first when it is set up again.
    var lastServer: String { defaults.string(forKey: Key.lastServer) ?? "" }

    func load() -> TVPairing? {
        guard let hub = defaults.string(forKey: Key.hub), !hub.isEmpty,
              let token = secrets.get(Key.token), !token.isEmpty else { return nil }
        return TVPairing(hubURL: hub, pairServer: defaults.string(forKey: Key.pairServer) ?? "",
                         tvId: defaults.string(forKey: Key.tvId) ?? "",
                         room: defaults.string(forKey: Key.room) ?? "",
                         token: token, discoverySecret: secrets.get(Key.discovery) ?? "")
    }

    /// False when the key could not be kept: the pairing is then not saved at all.
    @discardableResult
    func save(_ pairing: TVPairing) -> Bool {
        guard secrets.set(Key.token, pairing.token) else { return false }
        if pairing.discoverySecret.isEmpty {
            secrets.delete(Key.discovery)
        } else {
            _ = secrets.set(Key.discovery, pairing.discoverySecret)
        }
        defaults.set(pairing.hubURL, forKey: Key.hub)
        defaults.set(pairing.pairServer, forKey: Key.pairServer)
        defaults.set(pairing.pairServer, forKey: Key.lastServer)
        defaults.set(pairing.tvId, forKey: Key.tvId)
        defaults.set(pairing.room, forKey: Key.room)
        return true
    }

    /// The server said where it is now (its config's `hub_url`): follow it.
    func move(hub: String) {
        defaults.set(hub, forKey: Key.hub)
    }

    /// Forget the pairing; the last server's address stays, as the first place to look.
    func clear() {
        secrets.delete(Key.token)
        secrets.delete(Key.discovery)
        for key in [Key.hub, Key.pairServer, Key.tvId, Key.room] { defaults.removeObject(forKey: key) }
    }
}
