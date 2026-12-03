package app.homeframe.tablet.speaker

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * A whole Sendspin session against a server made of the spec (and this module's own
 * Noise initiator, which NoiseTest holds to the reference library): the cleartext init,
 * the handshake, hello, activation, clock bursts, the first state, a stream, a command,
 * and the refusals.
 */
class SendspinSessionTest {
    private class MemoryStore : SendspinStore {
        override val privateKey = ByteArray(32) { (it + 33).toByte() }
        override val pairingPsk = ByteArray(32) { (it + 7).toByte() }
        val saved = LinkedHashMap<String, ByteArray>()
        override fun records() = saved.toMap()
        override fun saveRecord(serverId: String, psk: ByteArray) { saved[serverId] = psk }
        override fun removeRecord(serverId: String) { saved.remove(serverId) }
        override var lastPlaybackServer = ""
        override var outputDelayMs = 0
        override var volume = 50
        override var muted = false
    }

    private class Sink : PlayerSink {
        val events = mutableListOf<String>()
        val chunks = mutableListOf<Pair<Long, ByteArray>>()
        override fun start(format: PcmFormat) { events += "start ${format.sampleRate}" }
        override fun clear(fromServerUs: Long?) { events += "clear $fromServerUs" }
        override fun end() { events += "end" }
        override fun chunk(serverUs: Long, data: ByteArray, offset: Int, length: Int) { chunks += serverUs to data.copyOfRange(offset, offset + length) }
        override fun volume(volume: Int, muted: Boolean) { events += "volume $volume $muted" }
    }

    /** The server's side, driven by hand. */
    private inner class Server(val psk: ByteArray = SendspinSession.SENTINEL_PSK, val category: String = "sn") {
        val staticKey = ByteArray(32) { (it + 1).toByte() }
        val id = B64u.encode(Noise.publicKey(staticKey))
        var transport: NoiseTransport? = null
        val texts = mutableListOf<String>()
        val received = mutableListOf<JsonObject>()
        var closed: String? = null
        val wire = object : SendspinWire {
            override fun sendText(text: String) { texts += text }
            override fun sendBinary(bytes: ByteArray) {
                val plain = transport!!.receive.decryptWithAd(ByteArray(0), bytes)
                assertEquals(0, plain[0].toInt())
                received += Json.parseToJsonElement(String(plain, 1, plain.size - 1)).jsonObject
            }
            override fun close(why: String) { closed = why }
        }

        fun text(type: String, payload: JsonObject) = buildJsonObject { put("type", type); put("payload", payload) }.toString()

        /** Init and handshake; returns the session's state after them. */
        fun connect(s: SendspinSession) {
            s.start()
            val init = Json.parseToJsonElement(texts.last()).jsonObject
            assertEquals("client/init", init["type"]!!.jsonPrimitive.content)
            val payload = init["payload"]!!.jsonObject
            assertEquals(Noise.SUITE, payload["suite"]!!.jsonPrimitive.content)
            assertEquals(1, payload["version"]!!.jsonPrimitive.int)
            val clientKey = B64u.decode(payload["client_id"]!!.jsonPrimitive.content)
            val serverInit = text("server/init", buildJsonObject { put("server_id", id); put("version", 1) })
            val hs = KKpsk2Handshake(true, staticKey, clientKey, texts.last().toByteArray() + serverInit.toByteArray())
            val m1 = hs.writeMessage1(buildJsonObject {
                put("psk_id", SendspinSession.pskId(psk)); put("psk_category", category)
            }.toString().toByteArray())
            s.onText(serverInit)
            s.onText(text("noise/handshake", buildJsonObject { put("data", B64u.encode(m1)) }))
            val answer = Json.parseToJsonElement(texts.last()).jsonObject
            assertEquals("noise/handshake", answer["type"]!!.jsonPrimitive.content)
            val (p2, t) = hs.readMessage2(B64u.decode(answer["payload"]!!.jsonObject["data"]!!.jsonPrimitive.content), psk)
            assertEquals("{}", String(p2))
            transport = t
        }

        fun send(s: SendspinSession, type: String, payload: JsonObject, at: Long = 0) {
            val body = buildJsonObject { put("type", type); put("payload", payload) }.toString().toByteArray()
            s.onBinary(transport!!.send.encryptWithAd(ByteArray(0), byteArrayOf(0) + body), at)
        }

        fun sendRaw(s: SendspinSession, plain: ByteArray, at: Long = 0) =
            s.onBinary(transport!!.send.encryptWithAd(ByteArray(0), plain), at)

        fun last(type: String): JsonObject? = received.lastOrNull { it["type"]!!.jsonPrimitive.content == type }?.get("payload")?.jsonObject
        fun count(type: String) = received.count { it["type"]!!.jsonPrimitive.content == type }
    }

    private var clock = 1_000_000L
    private val store = MemoryStore()
    private val sink = Sink()

    private fun session(server: Server) = SendspinSession(
        store, server.wire, sink, "Living room", mapOf("manufacturer" to "Homeframe"), now = { clock },
    )

    private fun activate(srv: Server, s: SendspinSession, acts: List<String> = listOf("playback"), roles: List<String>? = listOf("player@v1")) =
        srv.send(s, "server/activate", buildJsonObject {
            putJsonArray("activities") { acts.forEach { add(JsonPrimitive(it)) } }
            if (roles != null) putJsonArray("active_roles") { roles.forEach { add(JsonPrimitive(it)) } }
        })

    /** Answers client/time messages until the burst ends: the server's clock is ours + 5 s. */
    private fun syncBurst(srv: Server, s: SendspinSession) {
        s.tick()
        repeat(SendspinSession.BURST) {
            val t1 = srv.last("client/time")!!["client_transmitted"]!!.jsonPrimitive.long
            clock += 2_000
            srv.send(s, "server/time", buildJsonObject {
                put("client_transmitted", t1); put("server_received", t1 + 5_000_000 + 1_000); put("server_transmitted", t1 + 5_000_000 + 1_000)
            }, at = clock)
        }
    }

    private fun ready(): Pair<Server, SendspinSession> {
        val srv = Server()
        val s = session(srv)
        srv.connect(s)
        srv.send(s, "server/hello", buildJsonObject { put("name", "Music Assistant") })
        activate(srv, s)
        syncBurst(srv, s)
        return srv to s
    }

    @Test fun `hello offers one PCM player, the pairing PSK method and guest access`() {
        val srv = Server()
        val s = session(srv)
        srv.connect(s)
        assertEquals(SpeakerState.CONNECTING, s.state)
        srv.send(s, "server/hello", buildJsonObject { put("name", "Music Assistant") })
        val hello = srv.last("client/hello")!!
        assertEquals("Living room", hello["name"]!!.jsonPrimitive.content)
        assertEquals(listOf("player@v1"), (hello["supported_roles"] as JsonArray).map { it.jsonPrimitive.content })
        val format = (hello["player@v1_support"]!!.jsonObject["supported_formats"] as JsonArray).single().jsonObject
        assertEquals("pcm", format["codec"]!!.jsonPrimitive.content)
        assertEquals(48000, format["sample_rate"]!!.jsonPrimitive.int)
        assertTrue(hello["unpaired_access"]!!.jsonObject["enabled"]!!.jsonPrimitive.content.toBoolean())
        assertNotNull(hello["supported_pair_methods"]!!.jsonObject["pairing_psk"])
        assertEquals("Music Assistant", s.serverName)
    }

    @Test fun `the first state waits for the clock, then says the player's levels`() {
        val srv = Server()
        val s = session(srv)
        srv.connect(s)
        srv.send(s, "server/hello", buildJsonObject { put("name", "MA") })
        activate(srv, s)
        assertNull(srv.last("client/state"))
        syncBurst(srv, s)
        assertEquals(SendspinSession.BURST, srv.count("client/time"))
        val state = srv.last("client/state")!!
        assertEquals(true, state["available"]!!.jsonPrimitive.content.toBoolean())
        val player = state["player"]!!.jsonObject
        assertEquals(50, player["volume"]!!.jsonPrimitive.int)
        assertEquals(0, player["output_delay_ms"]!!.jsonPrimitive.int)
        // The burst's best exchange: server clock ahead by 5 s, the reply 1 ms each way.
        assertEquals(5_000_000.0, s.clock.offset, 1.0)
        assertEquals(srv.id, store.lastPlaybackServer)
        assertEquals(SpeakerState.CONNECTED, s.state)
    }

    @Test fun `a stream plays its chunks, clears, takes commands and ends`() {
        val (srv, s) = ready()
        srv.send(s, "stream/start", buildJsonObject {
            put("server_transmitted", 1)
            putJsonObject("player") { put("codec", "pcm"); put("sample_rate", 48000); put("channels", 2); put("bit_depth", 16) }
        })
        assertEquals(SpeakerState.PLAYING, s.state)
        val audio = byteArrayOf(4) + java.nio.ByteBuffer.allocate(12).putLong(123_456_789L).putInt(250_000).array() + byteArrayOf(1, 2, 3, 4)
        srv.sendRaw(s, audio)
        assertEquals(123_456_789L, sink.chunks.single().first)
        assertArrayEquals(byteArrayOf(1, 2, 3, 4), sink.chunks.single().second)
        srv.send(s, "stream/clear", buildJsonObject { put("server_transmitted", 2); put("from_timestamp", 99) })
        srv.send(s, "server/command", buildJsonObject { putJsonObject("player") { put("command", "volume"); put("volume", 30) } })
        assertEquals(30, store.volume)
        assertEquals(30, srv.last("client/state")!!["player"]!!.jsonObject["volume"]!!.jsonPrimitive.int)
        srv.send(s, "server/command", buildJsonObject { putJsonObject("player") { put("command", "mute"); put("mute", true) } })
        assertTrue(store.muted)
        srv.send(s, "stream/end", buildJsonObject { putJsonArray("roles") { add(JsonPrimitive("player")) } })
        assertEquals(listOf("volume 50 false", "start 48000", "clear 99", "volume 30 false", "volume 30 true", "end"), sink.events)
        assertEquals(SpeakerState.CONNECTED, s.state)
        assertNull(srv.closed)
    }

    @Test fun `a fragmented message is put back together`() {
        val (srv, s) = ready()
        srv.send(s, "stream/start", buildJsonObject {
            putJsonObject("player") { put("codec", "pcm"); put("sample_rate", 48000); put("channels", 2); put("bit_depth", 16) }
        })
        val body = java.nio.ByteBuffer.allocate(12).putLong(42L).putInt(0).array() + ByteArray(8) { it.toByte() }
        srv.sendRaw(s, byteArrayOf(1, 2, 4) + body.copyOfRange(0, 10))
        srv.sendRaw(s, byteArrayOf(1, 1) + body.copyOfRange(10, body.size))
        assertEquals(42L, sink.chunks.single().first)
        assertEquals(8, sink.chunks.single().second.size)
        // A fragment out of sequence is a protocol error.
        srv.sendRaw(s, byteArrayOf(1, 1, 9))
        assertNotNull(srv.closed)
    }

    @Test fun `a format it never offered closes the connection`() {
        val (srv, s) = ready()
        srv.send(s, "stream/start", buildJsonObject {
            putJsonObject("player") { put("codec", "opus"); put("sample_rate", 48000); put("channels", 2); put("bit_depth", 16) }
        })
        assertNotNull(srv.closed)
        assertFalse("start 48000" in sink.events)
    }

    @Test fun `on a paired session only playback is allowed`() {
        val longTerm = ByteArray(32) { 9 }
        val srv = Server(psk = longTerm, category = "lt")
        store.saved[srv.id] = longTerm
        val s = session(srv)
        srv.connect(s)
        srv.send(s, "server/hello", buildJsonObject { put("name", "MA") })
        activate(srv, s, acts = listOf("pairing"), roles = emptyList())
        assertEquals("unauthorized", srv.last("client/goodbye")!!["reason"]!!.jsonPrimitive.content)
        assertNotNull(srv.closed)
    }

    @Test fun `an unknown long-term PSK falls back to the sentinel`() {
        val srv = Server(psk = ByteArray(32) { 5 }, category = "lt")
        val s = session(srv)
        // The client cannot use the server's PSK: it answers under the Sentinel, so message 2
        // does not verify under the one the server named (the credential-mismatch signal).
        try {
            srv.connect(s)
            throw AssertionError("message 2 verified under a PSK the client does not hold")
        } catch (e: NoiseException) {
            assertNull(srv.closed)
        }
    }

    @Test fun `the pairing PSK flow keeps a record and re-handshakes to it`() {
        val srv = Server(psk = store.pairingPsk, category = "pr")
        val s = session(srv)
        srv.connect(s)
        srv.send(s, "server/hello", buildJsonObject { put("name", "MA") })
        srv.send(s, "server/activate", buildJsonObject {
            putJsonArray("activities") { add(JsonPrimitive("pairing")) }
            putJsonArray("active_roles") {}
            putJsonObject("pairing") { put("method", "pairing_psk") }
        })
        assertEquals(1, srv.last("client/pair-init")!!["pairing_index"]!!.jsonPrimitive.int)
        val ltPsk = B64u.decode(srv.last("client/pair-finalize")!!["long_term_psk"]!!.jsonPrimitive.content)
        assertTrue(store.saved.isEmpty())
        srv.send(s, "server/pair-finalize", buildJsonObject {})
        assertArrayEquals(ltPsk, store.saved[srv.id])
        // The re-handshake, inside the old keys, with the old handshake hash as its prologue.
        val clientKey = Noise.publicKey(store.privateKey)
        val hs = KKpsk2Handshake(true, srv.staticKey, clientKey, srv.transport!!.handshakeHash)
        val m1 = hs.writeMessage1(buildJsonObject { put("psk_id", SendspinSession.pskId(ltPsk)); put("psk_category", "lt") }.toString().toByteArray())
        srv.send(s, "noise/handshake", buildJsonObject { put("data", B64u.encode(m1)) })
        val m2 = B64u.decode(srv.last("noise/handshake")!!["data"]!!.jsonPrimitive.content)
        srv.transport = hs.readMessage2(m2, ltPsk).second
        activate(srv, s)
        syncBurst(srv, s)
        assertNotNull(srv.last("client/state"))
        assertNull(srv.closed)
    }

    @Test fun `a pairing method it does not offer is refused, the connection kept`() {
        val (srv, s) = ready()
        srv.send(s, "server/activate", buildJsonObject {
            putJsonArray("activities") { add(JsonPrimitive("playback")); add(JsonPrimitive("pairing")) }
            putJsonObject("pairing") { put("method", "static_pairing_code") }
        })
        assertEquals("method_not_supported", srv.last("pair/abort")!!["reason"]!!.jsonPrimitive.content)
        assertNull(srv.closed)
    }

    @Test fun `cleartext after the handshake is a silent failure`() {
        val (srv, s) = ready()
        s.onText(srv.text("server/hello", buildJsonObject {}))
        assertNotNull(srv.closed)
        assertEquals(0, srv.count("client/goodbye"))
    }

    @Test fun `a late reply ends the burst without feeding the clock`() {
        val srv = Server()
        val s = session(srv)
        srv.connect(s)
        srv.send(s, "server/hello", buildJsonObject { put("name", "MA") })
        activate(srv, s)
        s.tick()
        clock += SendspinSession.TIME_REPLY_TIMEOUT_US + 1
        s.tick()
        assertEquals(0, s.clock.count)
        assertNull(srv.last("client/state"))
    }
}
