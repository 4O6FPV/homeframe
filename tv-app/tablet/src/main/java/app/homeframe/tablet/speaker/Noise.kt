package app.homeframe.tablet.speaker

import com.google.crypto.tink.subtle.X25519
import java.security.MessageDigest
import java.util.Base64
import javax.crypto.AEADBadTagException
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * The Noise Protocol Framework (noiseprotocol.org, revision 34) as Sendspin uses it:
 * the `KKpsk2` pattern over `25519_AESGCM_SHA256` (Sendspin spec, "Encryption").
 * Written from the Noise specification; X25519 is Tink's.
 *
 * AES-GCM is the suite this client announces: it is the one cipher the JVM and every
 * Android version both have under the same name, so the unit tests run exactly the
 * code the tablet runs. A Sendspin server must take either suite.
 */
object Noise {
    const val SUITE = "25519_AESGCM_SHA256"
    const val PROTOCOL = "Noise_KKpsk2_$SUITE"
    const val DH_LEN = 32
    const val HASH_LEN = 32
    const val TAG_LEN = 16
    /** A Noise message is at most this long, tag included. */
    const val MAX_MESSAGE = 65535

    fun publicKey(private: ByteArray): ByteArray = X25519.publicFromPrivate(private)
    fun newPrivateKey(): ByteArray = X25519.generatePrivateKey()
    fun dh(private: ByteArray, public: ByteArray): ByteArray = X25519.computeSharedSecret(private, public)

    fun sha256(vararg parts: ByteArray): ByteArray =
        MessageDigest.getInstance("SHA-256").apply { parts.forEach { update(it) } }.digest()

    fun hmac(key: ByteArray, vararg parts: ByteArray): ByteArray =
        Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key, "HmacSHA256")); parts.forEach { update(it) } }.doFinal()

    /** Noise's HKDF: two or three 32-byte outputs. */
    fun hkdf(chainingKey: ByteArray, ikm: ByteArray, outputs: Int): List<ByteArray> {
        val temp = hmac(chainingKey, ikm)
        val o1 = hmac(temp, byteArrayOf(1))
        val o2 = hmac(temp, o1, byteArrayOf(2))
        if (outputs == 2) return listOf(o1, o2)
        return listOf(o1, o2, hmac(temp, o2, byteArrayOf(3)))
    }
}

/** base64url without padding, as Sendspin writes keys, ids and handshake messages. */
object B64u {
    private val enc = Base64.getUrlEncoder().withoutPadding()
    private val dec = Base64.getUrlDecoder()
    fun encode(b: ByteArray): String = enc.encodeToString(b)
    fun decode(s: String): ByteArray = dec.decode(s)
}

class NoiseException(message: String) : Exception(message)

/** A key and its nonce counter: AES-256-GCM with the nonce `0^32 || n` (big-endian). */
class CipherState(private var key: ByteArray? = null) {
    var nonce = 0L
        private set

    val hasKey: Boolean get() = key != null

    fun initializeKey(k: ByteArray?) {
        key = k?.copyOf(32)
        nonce = 0
    }

    private fun iv(n: Long): ByteArray = ByteArray(12).also { b ->
        for (i in 0 until 8) b[4 + i] = (n ushr (56 - 8 * i)).toByte()
    }

    private fun cipher(mode: Int, k: ByteArray, n: Long, ad: ByteArray): Cipher =
        Cipher.getInstance("AES/GCM/NoPadding").apply {
            init(mode, SecretKeySpec(k, "AES"), GCMParameterSpec(Noise.TAG_LEN * 8, iv(n)))
            if (ad.isNotEmpty()) updateAAD(ad)
        }

    fun encryptWithAd(ad: ByteArray, plaintext: ByteArray): ByteArray {
        val k = key ?: return plaintext
        if (nonce == -1L) throw NoiseException("nonce exhausted")
        val out = cipher(Cipher.ENCRYPT_MODE, k, nonce, ad).doFinal(plaintext)
        nonce++
        return out
    }

    fun decryptWithAd(ad: ByteArray, ciphertext: ByteArray): ByteArray {
        val k = key ?: return ciphertext
        if (nonce == -1L) throw NoiseException("nonce exhausted")
        val out = try {
            cipher(Cipher.DECRYPT_MODE, k, nonce, ad).doFinal(ciphertext)
        } catch (e: AEADBadTagException) {
            throw NoiseException("authentication failed")
        } catch (e: javax.crypto.BadPaddingException) {
            throw NoiseException("authentication failed")
        }
        nonce++
        return out
    }
}

/** The handshake's chaining key and hash (Noise section 5.2). */
class SymmetricState(protocolName: String) {
    var ck: ByteArray
        private set
    var h: ByteArray
        private set
    val cipher = CipherState()

    init {
        val name = protocolName.toByteArray(Charsets.US_ASCII)
        h = if (name.size <= Noise.HASH_LEN) name.copyOf(Noise.HASH_LEN) else Noise.sha256(name)
        ck = h.copyOf()
    }

    fun mixKey(ikm: ByteArray) {
        val (newCk, k) = Noise.hkdf(ck, ikm, 2)
        ck = newCk
        cipher.initializeKey(k)
    }

    fun mixHash(data: ByteArray) {
        h = Noise.sha256(h, data)
    }

    fun mixKeyAndHash(ikm: ByteArray) {
        val (newCk, tempH, k) = Noise.hkdf(ck, ikm, 3)
        ck = newCk
        mixHash(tempH)
        cipher.initializeKey(k)
    }

    fun encryptAndHash(plaintext: ByteArray): ByteArray =
        cipher.encryptWithAd(h, plaintext).also { mixHash(it) }

    fun decryptAndHash(ciphertext: ByteArray): ByteArray =
        cipher.decryptWithAd(h, ciphertext).also { mixHash(ciphertext) }

    /** The two transport keys: the initiator sends with the first. */
    fun split(): Pair<CipherState, CipherState> {
        val (k1, k2) = Noise.hkdf(ck, ByteArray(0), 2)
        return CipherState(k1) to CipherState(k2)
    }
}

/** A finished handshake: what to send with, what to receive with, and the hash `h`. */
class NoiseTransport(val send: CipherState, val receive: CipherState, val handshakeHash: ByteArray)

/**
 * `KKpsk2`: both static keys known beforehand, the PSK mixed in at the end of the
 * second message.
 *
 * ```
 * KKpsk2:
 *   -> s
 *   <- s
 *   ...
 *   -> e, es, ss
 *   <- e, ee, se, psk
 * ```
 *
 * Sendspin's server is the initiator and the client the responder, whoever opened the
 * socket. The responder learns which PSK to use from message 1's payload, so [psk] is
 * given only at [writeMessage2] (or [readMessage2] on the initiator's side, for tests).
 */
class KKpsk2Handshake(
    val initiator: Boolean,
    private val localStatic: ByteArray,
    private val remoteStatic: ByteArray,
    prologue: ByteArray,
    /** The ephemeral key: random unless a test fixes it. */
    private val localEphemeral: ByteArray = Noise.newPrivateKey(),
) {
    private val ss = SymmetricState(Noise.PROTOCOL)
    private var remoteEphemeral: ByteArray? = null
    private var step = 0

    init {
        ss.mixHash(prologue)
        val localPub = Noise.publicKey(localStatic)
        // The pre-messages: the initiator's static key, then the responder's.
        if (initiator) { ss.mixHash(localPub); ss.mixHash(remoteStatic) } else { ss.mixHash(remoteStatic); ss.mixHash(localPub) }
    }

    /** Initiator: `e, es, ss` and the payload. */
    fun writeMessage1(payload: ByteArray): ByteArray {
        check(initiator && step == 0)
        step = 1
        val e = Noise.publicKey(localEphemeral)
        ss.mixHash(e)
        ss.mixKey(e) // a PSK handshake mixes every ephemeral into the key too
        ss.mixKey(Noise.dh(localEphemeral, remoteStatic)) // es
        ss.mixKey(Noise.dh(localStatic, remoteStatic)) // ss
        return e + ss.encryptAndHash(payload)
    }

    /** Responder: message 1's payload (decrypted without the PSK, which comes later). */
    fun readMessage1(message: ByteArray): ByteArray {
        check(!initiator && step == 0)
        if (message.size < Noise.DH_LEN + Noise.TAG_LEN) throw NoiseException("message 1 too short")
        step = 1
        val re = message.copyOfRange(0, Noise.DH_LEN)
        remoteEphemeral = re
        ss.mixHash(re)
        ss.mixKey(re)
        ss.mixKey(dh(localStatic, re)) // es: the initiator's e with our s
        ss.mixKey(dh(localStatic, remoteStatic)) // ss
        return ss.decryptAndHash(message.copyOfRange(Noise.DH_LEN, message.size))
    }

    /** Responder: `e, ee, se, psk` and the payload; the handshake is then done. */
    fun writeMessage2(payload: ByteArray, psk: ByteArray): Pair<ByteArray, NoiseTransport> {
        check(!initiator && step == 1)
        step = 2
        val re = remoteEphemeral!!
        val e = Noise.publicKey(localEphemeral)
        ss.mixHash(e)
        ss.mixKey(e)
        ss.mixKey(dh(localEphemeral, re)) // ee
        ss.mixKey(dh(localEphemeral, remoteStatic)) // se: the initiator's s with our e
        ss.mixKeyAndHash(psk)
        val out = e + ss.encryptAndHash(payload)
        val (c1, c2) = ss.split()
        return out to NoiseTransport(send = c2, receive = c1, handshakeHash = ss.h.copyOf())
    }

    /** Initiator: message 2 (for the tests' server). */
    fun readMessage2(message: ByteArray, psk: ByteArray): Pair<ByteArray, NoiseTransport> {
        check(initiator && step == 1)
        if (message.size < Noise.DH_LEN + Noise.TAG_LEN) throw NoiseException("message 2 too short")
        step = 2
        val re = message.copyOfRange(0, Noise.DH_LEN)
        ss.mixHash(re)
        ss.mixKey(re)
        ss.mixKey(dh(localEphemeral, re)) // ee
        ss.mixKey(dh(localStatic, re)) // se
        ss.mixKeyAndHash(psk)
        val payload = ss.decryptAndHash(message.copyOfRange(Noise.DH_LEN, message.size))
        val (c1, c2) = ss.split()
        return payload to NoiseTransport(send = c1, receive = c2, handshakeHash = ss.h.copyOf())
    }

    private fun dh(private: ByteArray, public: ByteArray): ByteArray = try {
        Noise.dh(private, public)
    } catch (e: java.security.InvalidKeyException) {
        throw NoiseException("bad public key")
    }
}
