import CryptoKit
import Foundation

/// The Noise Protocol Framework (noiseprotocol.org, revision 34) as Sendspin
/// uses it: the `KKpsk2` pattern over `25519_AESGCM_SHA256` (Sendspin spec,
/// "Encryption"), as tv-app/tablet speaker/Noise.kt does it. X25519, AES-GCM,
/// SHA-256 and HMAC are CryptoKit's (iOS 13 and later).
enum Noise {
    static let suite = "25519_AESGCM_SHA256"
    static let protocolName = "Noise_KKpsk2_\(suite)"
    static let dhLen = 32
    static let hashLen = 32
    static let tagLen = 16

    static func publicKey(_ privateKey: Data) -> Data {
        guard let key = try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: privateKey) else {
            return Data(count: 32)
        }
        return key.publicKey.rawRepresentation
    }

    static func newPrivateKey() -> Data {
        Curve25519.KeyAgreement.PrivateKey().rawRepresentation
    }

    static func dh(_ privateKey: Data, _ publicKey: Data) throws -> Data {
        do {
            let mine = try Curve25519.KeyAgreement.PrivateKey(rawRepresentation: privateKey)
            let theirs = try Curve25519.KeyAgreement.PublicKey(rawRepresentation: publicKey)
            let secret = try mine.sharedSecretFromKeyAgreement(with: theirs)
            return secret.withUnsafeBytes { Data($0) }
        } catch {
            throw NoiseError("bad public key")
        }
    }

    static func sha256(_ parts: Data...) -> Data {
        var hash = SHA256()
        for part in parts { hash.update(data: part) }
        return Data(hash.finalize())
    }

    static func hmac(_ key: Data, _ parts: Data...) -> Data {
        var mac = HMAC<SHA256>(key: SymmetricKey(data: key))
        for part in parts { mac.update(data: part) }
        return Data(mac.finalize())
    }

    /// Noise's HKDF: two or three 32-byte outputs.
    static func hkdf(_ chainingKey: Data, _ ikm: Data, outputs: Int) -> [Data] {
        let temp = hmac(chainingKey, ikm)
        let o1 = hmac(temp, Data([1]))
        let o2 = hmac(temp, o1, Data([2]))
        if outputs == 2 { return [o1, o2] }
        return [o1, o2, hmac(temp, o2, Data([3]))]
    }
}

/// base64url without padding, as Sendspin writes keys, ids and handshake messages.
enum B64u {
    static func encode(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    static func decode(_ text: String) -> Data? {
        // Padding or the standard alphabet is not base64url.
        guard !text.contains("="), !text.contains("+"), !text.contains("/") else { return nil }
        var s = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        if s.count % 4 == 1 { return nil }
        while s.count % 4 != 0 { s += "=" }
        return Data(base64Encoded: s)
    }
}

struct NoiseError: Error, Equatable {
    let message: String
    init(_ message: String) { self.message = message }
}

/// A key and its nonce counter: AES-256-GCM with the nonce `0^32 || n` (big-endian).
final class CipherState {
    private var key: Data?
    private(set) var nonce: UInt64 = 0

    init(_ key: Data? = nil) { self.key = key }

    var hasKey: Bool { key != nil }

    func initializeKey(_ k: Data?) {
        key = k.map { Data($0.prefix(32)) }
        nonce = 0
    }

    private func iv(_ n: UInt64) -> Data {
        var bytes = [UInt8](repeating: 0, count: 12)
        for i in 0..<8 { bytes[4 + i] = UInt8(truncatingIfNeeded: n >> (56 - 8 * UInt64(i))) }
        return Data(bytes)
    }

    func encrypt(ad: Data, _ plaintext: Data) throws -> Data {
        guard let key else { return plaintext }
        if nonce == UInt64.max { throw NoiseError("nonce exhausted") }
        let box = try AES.GCM.seal(plaintext, using: SymmetricKey(data: key),
                                   nonce: AES.GCM.Nonce(data: iv(nonce)), authenticating: ad)
        nonce += 1
        return box.ciphertext + box.tag
    }

    func decrypt(ad: Data, _ ciphertext: Data) throws -> Data {
        guard let key else { return ciphertext }
        if nonce == UInt64.max { throw NoiseError("nonce exhausted") }
        guard ciphertext.count >= Noise.tagLen else { throw NoiseError("authentication failed") }
        let body = Data(ciphertext.prefix(ciphertext.count - Noise.tagLen))
        let tag = Data(ciphertext.suffix(Noise.tagLen))
        let out: Data
        do {
            let box = try AES.GCM.SealedBox(nonce: AES.GCM.Nonce(data: iv(nonce)), ciphertext: body, tag: tag)
            out = try AES.GCM.open(box, using: SymmetricKey(data: key), authenticating: ad)
        } catch {
            throw NoiseError("authentication failed")
        }
        nonce += 1
        return out
    }
}

/// The handshake's chaining key and hash (Noise section 5.2).
final class SymmetricState {
    private(set) var ck: Data
    private(set) var h: Data
    let cipher = CipherState()

    init(protocolName: String) {
        let name = Data(protocolName.utf8)
        if name.count <= Noise.hashLen {
            h = name + Data(count: Noise.hashLen - name.count)
        } else {
            h = Noise.sha256(name)
        }
        ck = h
    }

    func mixKey(_ ikm: Data) {
        let out = Noise.hkdf(ck, ikm, outputs: 2)
        ck = out[0]
        cipher.initializeKey(out[1])
    }

    func mixHash(_ data: Data) {
        h = Noise.sha256(h, data)
    }

    func mixKeyAndHash(_ ikm: Data) {
        let out = Noise.hkdf(ck, ikm, outputs: 3)
        ck = out[0]
        mixHash(out[1])
        cipher.initializeKey(out[2])
    }

    func encryptAndHash(_ plaintext: Data) throws -> Data {
        let out = try cipher.encrypt(ad: h, plaintext)
        mixHash(out)
        return out
    }

    func decryptAndHash(_ ciphertext: Data) throws -> Data {
        let out = try cipher.decrypt(ad: h, ciphertext)
        mixHash(ciphertext)
        return out
    }

    /// The two transport keys: the initiator sends with the first.
    func split() -> (CipherState, CipherState) {
        let out = Noise.hkdf(ck, Data(), outputs: 2)
        return (CipherState(out[0]), CipherState(out[1]))
    }
}

/// A finished handshake: what to send with, what to receive with, and the hash `h`.
final class NoiseTransport {
    let send: CipherState
    let receive: CipherState
    let handshakeHash: Data

    init(send: CipherState, receive: CipherState, handshakeHash: Data) {
        self.send = send
        self.receive = receive
        self.handshakeHash = handshakeHash
    }
}

/// `KKpsk2`: both static keys known beforehand, the PSK mixed in at the end of
/// the second message.
///
///     -> s
///     <- s
///     ...
///     -> e, es, ss
///     <- e, ee, se, psk
///
/// Sendspin's server is the initiator and the client the responder, whoever
/// opened the socket. The responder learns which PSK to use from message 1's
/// payload, so the PSK is given only at `writeMessage2` (or `readMessage2` on
/// the initiator's side, for the tests' server).
final class KKpsk2Handshake {
    let initiator: Bool
    private let localStatic: Data
    private let remoteStatic: Data
    private let localEphemeral: Data
    private let ss = SymmetricState(protocolName: Noise.protocolName)
    private var remoteEphemeral: Data?
    private var step = 0

    init(initiator: Bool, localStatic: Data, remoteStatic: Data, prologue: Data,
         localEphemeral: Data = Noise.newPrivateKey()) {
        self.initiator = initiator
        self.localStatic = localStatic
        self.remoteStatic = remoteStatic
        self.localEphemeral = localEphemeral
        ss.mixHash(prologue)
        let localPub = Noise.publicKey(localStatic)
        // The pre-messages: the initiator's static key, then the responder's.
        if initiator {
            ss.mixHash(localPub); ss.mixHash(remoteStatic)
        } else {
            ss.mixHash(remoteStatic); ss.mixHash(localPub)
        }
    }

    /// Initiator: `e, es, ss` and the payload.
    func writeMessage1(_ payload: Data) throws -> Data {
        precondition(initiator && step == 0)
        step = 1
        let e = Noise.publicKey(localEphemeral)
        ss.mixHash(e)
        ss.mixKey(e) // a PSK handshake mixes every ephemeral into the key too
        ss.mixKey(try Noise.dh(localEphemeral, remoteStatic)) // es
        ss.mixKey(try Noise.dh(localStatic, remoteStatic)) // ss
        return e + (try ss.encryptAndHash(payload))
    }

    /// Responder: message 1's payload (decrypted without the PSK, which comes later).
    func readMessage1(_ message: Data) throws -> Data {
        guard !initiator, step == 0 else { throw NoiseError("out of order") }
        let m = Data(message)
        guard m.count >= Noise.dhLen + Noise.tagLen else { throw NoiseError("message 1 too short") }
        step = 1
        let re = Data(m.prefix(Noise.dhLen))
        remoteEphemeral = re
        ss.mixHash(re)
        ss.mixKey(re)
        ss.mixKey(try Noise.dh(localStatic, re)) // es: the initiator's e with our s
        ss.mixKey(try Noise.dh(localStatic, remoteStatic)) // ss
        return try ss.decryptAndHash(Data(m.dropFirst(Noise.dhLen)))
    }

    /// Responder: `e, ee, se, psk` and the payload; the handshake is then done.
    func writeMessage2(_ payload: Data, psk: Data) throws -> (Data, NoiseTransport) {
        guard !initiator, step == 1, let re = remoteEphemeral else { throw NoiseError("out of order") }
        step = 2
        let e = Noise.publicKey(localEphemeral)
        ss.mixHash(e)
        ss.mixKey(e)
        ss.mixKey(try Noise.dh(localEphemeral, re)) // ee
        ss.mixKey(try Noise.dh(localEphemeral, remoteStatic)) // se: the initiator's s with our e
        ss.mixKeyAndHash(psk)
        let out = e + (try ss.encryptAndHash(payload))
        let (c1, c2) = ss.split()
        return (out, NoiseTransport(send: c2, receive: c1, handshakeHash: ss.h))
    }

    /// Initiator: message 2 (for the tests' server).
    func readMessage2(_ message: Data, psk: Data) throws -> (Data, NoiseTransport) {
        precondition(initiator && step == 1)
        let m = Data(message)
        guard m.count >= Noise.dhLen + Noise.tagLen else { throw NoiseError("message 2 too short") }
        step = 2
        let re = Data(m.prefix(Noise.dhLen))
        ss.mixHash(re)
        ss.mixKey(re)
        ss.mixKey(try Noise.dh(localEphemeral, re)) // ee
        ss.mixKey(try Noise.dh(localStatic, re)) // se
        ss.mixKeyAndHash(psk)
        let payload = try ss.decryptAndHash(Data(m.dropFirst(Noise.dhLen)))
        let (c1, c2) = ss.split()
        return (payload, NoiseTransport(send: c1, receive: c2, handshakeHash: ss.h))
    }
}
