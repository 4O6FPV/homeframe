package app.homeframe.tablet.speaker

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

/**
 * The Noise handshake against the Python `noiseprotocol` library that Music Assistant's
 * Sendspin server (aiosendspin) uses: the same keys, prologue and PSK give the same
 * bytes, so the tablet and the server agree on the wire.
 */
class NoiseTest {
    private fun range(from: Int) = ByteArray(32) { (from + it).toByte() }
    private fun hex(s: String) = ByteArray(s.length / 2) { s.substring(2 * it, 2 * it + 2).toInt(16).toByte() }

    private val serverStatic = range(1)
    private val clientStatic = range(33)
    private val serverEphemeral = range(65)
    private val clientEphemeral = range(97)
    private val prologue = """{"type":"client/init"}{"type":"server/init"}""".toByteArray()
    private val payload1 = """{"psk_id":"x","psk_category":"sn"}""".toByteArray()

    // Made with noiseprotocol 0.3.1 (Noise_KKpsk2_25519_AESGCM_SHA256), the Sentinel PSK.
    private val m1 = hex("64b101b1d0be5a8704bd078f9895001fc03e8e9f9522f188dd128d9846d484666e34496dc391082b306f45e9ed4830cff2bb2abb80fb177448dbca31e3a5dfb0aa4cc119bd1361c7afe8dfeb8df6e4caf0ad")
    private val m2 = hex("244fe3b963e899dd295baffce248d3530f3a9a7479ba063002680ebfe7adad492cd5386bed349e22247662178612c373c7f4")
    private val h = hex("dcd2a930bf1179a0ac4fc42842e58c636ce4ad422c2b7a4035b69cedd1214ec3")
    private val t1 = hex("c918b667987f0750d5070dc8a88c1ff1e993bff9f48ea763a43941da37e571b522bd")
    private val t2 = hex("f47153267f504a2a300eb7c9424e5e263380b438589f38b86b324a22bd4668")

    @Test fun `public keys are X25519's`() {
        assertArrayEquals(hex("07a37cbc142093c8b755dc1b10e86cb426374ad16aa853ed0bdfc0b2b86d1c7c"), Noise.publicKey(serverStatic))
        assertArrayEquals(hex("5869aff450549732cbaaed5e5df9b30a6da31cb0e5742bad5ad4a1a768f1a67b"), Noise.publicKey(clientStatic))
    }

    @Test fun `the sentinel PSK and its id are the spec's constants`() {
        assertArrayEquals(hex("1b5e24dbc1aed95fc2a5a338a90c05df44bd10f5ec1f4cd66cbf86272767b9d3"), SendspinSession.SENTINEL_PSK)
        assertEquals("GFsV9tLaSQm9HcFWpKsgYQOr7wFTvNUtkmFwuVz3zoo", SendspinSession.pskId(SendspinSession.SENTINEL_PSK))
    }

    @Test fun `the responder answers the server's message 1 as the reference does`() {
        val client = KKpsk2Handshake(false, clientStatic, Noise.publicKey(serverStatic), prologue, clientEphemeral)
        assertArrayEquals(payload1, client.readMessage1(m1))
        val (message2, transport) = client.writeMessage2("{}".toByteArray(), SendspinSession.SENTINEL_PSK)
        assertArrayEquals(m2, message2)
        assertArrayEquals(h, transport.handshakeHash)
        assertArrayEquals("\u0000hello from server".toByteArray(), transport.receive.decryptWithAd(ByteArray(0), t1))
        assertArrayEquals(t2, transport.send.encryptWithAd(ByteArray(0), "\u0000hi from client".toByteArray()))
    }

    @Test fun `the initiator writes the reference's message 1 and reads its message 2`() {
        val server = KKpsk2Handshake(true, serverStatic, Noise.publicKey(clientStatic), prologue, serverEphemeral)
        assertArrayEquals(m1, server.writeMessage1(payload1))
        val (p2, transport) = server.readMessage2(m2, SendspinSession.SENTINEL_PSK)
        assertArrayEquals("{}".toByteArray(), p2)
        assertArrayEquals(t1, transport.send.encryptWithAd(ByteArray(0), "\u0000hello from server".toByteArray()))
    }

    @Test fun `a wrong PSK fails message 2, and a tampered message fails at once`() {
        val server = KKpsk2Handshake(true, serverStatic, Noise.publicKey(clientStatic), prologue, serverEphemeral)
        server.writeMessage1(payload1)
        assertThrows(NoiseException::class.java) { server.readMessage2(m2, ByteArray(32)) }
        val client = KKpsk2Handshake(false, clientStatic, Noise.publicKey(serverStatic), prologue, clientEphemeral)
        val bad = m1.copyOf().also { it[it.size - 1] = (it[it.size - 1] + 1).toByte() }
        assertThrows(NoiseException::class.java) { client.readMessage1(bad) }
    }

    @Test fun `transport nonces count up, so a replayed message fails`() {
        val client = KKpsk2Handshake(false, clientStatic, Noise.publicKey(serverStatic), prologue, clientEphemeral)
        client.readMessage1(m1)
        val (_, transport) = client.writeMessage2("{}".toByteArray(), SendspinSession.SENTINEL_PSK)
        transport.receive.decryptWithAd(ByteArray(0), t1)
        assertThrows(NoiseException::class.java) { transport.receive.decryptWithAd(ByteArray(0), t1) }
    }
}
