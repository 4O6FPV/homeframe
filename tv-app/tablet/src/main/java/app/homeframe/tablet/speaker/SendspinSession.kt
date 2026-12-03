package app.homeframe.tablet.speaker

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject
import java.security.SecureRandom

/** The PCM the tablet plays: what it lists in `client/hello` and takes in `stream/start`. */
data class PcmFormat(val sampleRate: Int = 48_000, val channels: Int = 2, val bitDepth: Int = 16) {
    val bytesPerFrame: Int get() = channels * bitDepth / 8
}

/** The player's end of a session: the audio thread ([SyncAudio]) on the tablet. */
interface PlayerSink {
    fun start(format: PcmFormat)
    /** Drop what is buffered; with [fromServerUs], only what plays at or after it. */
    fun clear(fromServerUs: Long?)
    fun end()
    /** One audio chunk: [serverUs] is when its first frame plays (server clock). */
    fun chunk(serverUs: Long, data: ByteArray, offset: Int, length: Int)
    /** The server's volume and mute for this player (0..100). */
    fun volume(volume: Int, muted: Boolean)
}

/** The socket under a session. */
interface SendspinWire {
    fun sendText(text: String)
    fun sendBinary(bytes: ByteArray)
    fun close(why: String)
}

/**
 * What the client keeps (Sendspin, "Identities", "Pairing records"): its Curve25519
 * identity, its pairing PSK, its pairing records (server id to long-term PSK, at most
 * [MAX_RECORDS]), and its player settings. Prefs on the tablet.
 */
interface SendspinStore {
    val privateKey: ByteArray
    val pairingPsk: ByteArray
    fun records(): Map<String, ByteArray>
    fun saveRecord(serverId: String, psk: ByteArray)
    fun removeRecord(serverId: String)
    var lastPlaybackServer: String
    var outputDelayMs: Int
    var volume: Int
    var muted: Boolean

    companion object { const val MAX_RECORDS = 5 }
}

/** How the session stands, for the report and the logs. */
enum class SpeakerState { CONNECTING, CONNECTED, PLAYING }

/**
 * One Sendspin connection, from `client/init` to `client/goodbye`, as a client with
 * the `player@v1` role (github.com/Sendspin/spec, 1.0): the cleartext init, the Noise
 * `KKpsk2` handshake (the server initiates), then encrypted JSON and audio. Unpaired
 * access is on, so Music Assistant plays to the tablet as soon as it connects (its
 * "guest" approval); the pairing-PSK method is offered as the spec requires, and a
 * pairing it runs is kept.
 *
 * Not thread-safe: the transport calls it from one thread ([SendspinClient]).
 * Times are the client's monotonic microseconds ([now]).
 */
class SendspinSession(
    private val store: SendspinStore,
    private val wire: SendspinWire,
    private val player: PlayerSink,
    private val name: String,
    private val deviceInfo: Map<String, String> = emptyMap(),
    private val now: () -> Long,
    private val random: SecureRandom = SecureRandom(),
    /** A fixed ephemeral key for the tests; random otherwise. */
    private val ephemeral: () -> ByteArray = { Noise.newPrivateKey() },
    private val log: (String) -> Unit = {},
) {
    companion object {
        val FORMAT = PcmFormat()
        /** About eight seconds of the PCM above. */
        const val BUFFER_CAPACITY = 1_500_000
        const val REQUIRED_LEAD_TIME_MS = 300
        const val MIN_BUFFER_MS = 250
        const val BURST = 8
        const val TIME_REPLY_TIMEOUT_US = 1_000_000L
        val SENTINEL_PSK: ByteArray = Noise.sha256("sendspin-sentinel-psk-v1".toByteArray())
        fun pskId(psk: ByteArray): String = B64u.encode(Noise.sha256("sendspin-psk-id-v1".toByteArray(), psk))
        private val json = Json { ignoreUnknownKeys = true }
    }

    private enum class Phase { INIT_SENT, AWAIT_NOISE_1, AWAIT_HELLO, AWAIT_ACTIVATE, ACTIVE, CLOSED }
    private enum class Category(val wire: String) { LONG_TERM("lt"), PAIRING("pr"), SENTINEL("sn") }

    private var phase = Phase.INIT_SENT
    private val publicKey = Noise.publicKey(store.privateKey)
    val clientId: String = B64u.encode(publicKey)
    private var clientInit = ByteArray(0)
    private var serverInit = ByteArray(0)
    var serverId: String? = null; private set
    var serverName: String? = null; private set
    private var serverStatic = ByteArray(0)
    private var transport: NoiseTransport? = null
    private var matched: Category = Category.SENTINEL
    /** A re-handshake under way (the server's message 1 read, ours not yet answered). */
    private var rehandshake: KKpsk2Handshake? = null

    private var activatedOnce = false
    private var activities: Set<String> = emptySet()
    private var activeRoles: Set<String> = emptySet()
    private var pairingIndex = 0
    private var pendingLongTermPsk: ByteArray? = null
    private var stateSent = false
    private var streaming = false
    var playbackState: String = "stopped"; private set
    var groupName: String? = null; private set

    // Fragmented binary messages being put back together.
    private var fragmentType = -1
    private var fragment = java.io.ByteArrayOutputStream()

    // Clock synchronization (spec "Clock synchronization").
    val clock = TimeFilter()
    @Volatile var clockMap: ClockMap? = null; private set
    private var burstSent = 0
    private var burstT1 = -1L
    private var burstBest: LongArray? = null
    private var nextBurstAt = 0L

    val state: SpeakerState get() = when {
        phase != Phase.ACTIVE -> SpeakerState.CONNECTING
        streaming -> SpeakerState.PLAYING
        else -> SpeakerState.CONNECTED
    }

    val playerActive: Boolean get() = phase == Phase.ACTIVE && "player@v1" in activeRoles && "playback" in activities

    // --- the cleartext start ---------------------------------------------------

    fun start() {
        val init = buildJsonObject {
            put("type", "client/init")
            putJsonObject("payload") {
                put("client_id", clientId)
                put("version", 1)
                put("suite", Noise.SUITE)
            }
        }.toString()
        clientInit = init.toByteArray(Charsets.UTF_8)
        wire.sendText(init)
    }

    /** A text message: only the cleartext handshake is text. */
    fun onText(text: String) {
        val msg = parse(text) ?: return fail("not JSON")
        val type = msg.str("type")
        val payload = msg["payload"] as? JsonObject ?: return fail("no payload")
        when {
            phase == Phase.INIT_SENT && type == "server/error" -> fail("server error: ${payload.str("reason")}")
            phase == Phase.INIT_SENT && type == "server/init" -> {
                val id = payload.str("server_id") ?: return fail("server/init without server_id")
                if (payload.int("version") != 1) return fail("server speaks core version ${payload.int("version")}")
                val key = runCatching { B64u.decode(id) }.getOrNull()
                if (key == null || key.size != 32 || id.length != 43) return fail("bad server_id")
                serverInit = text.toByteArray(Charsets.UTF_8)
                serverId = id
                serverStatic = key
                phase = Phase.AWAIT_NOISE_1
            }
            phase == Phase.AWAIT_NOISE_1 && type == "noise/handshake" -> {
                val data = payload.str("data")?.let { runCatching { B64u.decode(it) }.getOrNull() } ?: return fail("bad handshake")
                val answer = handshake(data, prologue = clientInit + serverInit, initial = true) ?: return
                wire.sendText(buildJsonObject {
                    put("type", "noise/handshake")
                    putJsonObject("payload") { put("data", B64u.encode(answer.first)) }
                }.toString())
                transport = answer.second
                phase = Phase.AWAIT_HELLO
            }
            // Cleartext once encrypted is a silent failure (spec "Failure handling").
            else -> fail("unexpected text ${type ?: "?"} in $phase")
        }
    }

    /**
     * Reads Noise message 1 and answers it: the PSK the server names, else (on the
     * first handshake only) the Sentinel. Null when the handshake failed (closed).
     */
    private fun handshake(message1: ByteArray, prologue: ByteArray, initial: Boolean): Pair<ByteArray, NoiseTransport>? {
        val hs = KKpsk2Handshake(initiator = false, localStatic = store.privateKey, remoteStatic = serverStatic,
            prologue = prologue, localEphemeral = ephemeral())
        val inner = try { hs.readMessage1(message1) } catch (e: NoiseException) { fail("message 1: ${e.message}"); return null }
        val p = parse(String(inner, Charsets.UTF_8)) ?: run { fail("message 1 payload"); return null }
        val pskId = p.str("psk_id")
        val category = Category.entries.firstOrNull { it.wire == p.str("psk_category") }
        if (pskId == null || category == null) { fail("message 1 payload"); return null }
        val found: ByteArray? = when (category) {
            Category.SENTINEL -> SENTINEL_PSK.takeIf { pskId(it) == pskId }
            Category.PAIRING -> store.pairingPsk.takeIf { pskId(it) == pskId }
            Category.LONG_TERM -> store.records().entries.firstOrNull { pskId(it.value) == pskId }?.let { (server, psk) ->
                // A record is bound to the server it was made with.
                if (server != serverId) { fail("pairing record for another server"); return null }
                psk
            }
        }
        val (psk, used) = when {
            found != null -> found to category
            initial -> SENTINEL_PSK to Category.SENTINEL // the Sentinel fallback
            else -> { fail("re-handshake to an unknown PSK"); return null }
        }
        val out = try { hs.writeMessage2("{}".toByteArray(), psk) } catch (e: NoiseException) { fail("message 2: ${e.message}"); return null }
        matched = used
        log("handshake done (${used.wire})")
        return out
    }

    // --- encrypted messages ------------------------------------------------------

    /** A binary message: a Noise transport message (or, before the handshake, a failure). */
    fun onBinary(bytes: ByteArray, arrivalUs: Long) {
        val t = transport ?: return fail("binary before the handshake")
        val plain = try { t.receive.decryptWithAd(ByteArray(0), bytes) } catch (e: NoiseException) { return fail("decrypt: ${e.message}") }
        if (plain.isEmpty()) return fail("empty message")
        val type = plain[0].toInt() and 0xFF
        if (type == 1) return onFragment(plain, arrivalUs)
        if (fragmentType >= 0) return fail("message inside a fragmented one")
        dispatch(type, plain, 1, plain.size - 1, arrivalUs)
    }

    private fun onFragment(plain: ByteArray, arrivalUs: Long) {
        if (plain.size < 2) return fail("fragment without flags")
        val flags = plain[1].toInt() and 0xFF
        if (flags and 0xFC != 0) return fail("fragment flags")
        val first = flags and 2 != 0
        val last = flags and 1 != 0
        val dataAt: Int
        if (first) {
            if (fragmentType >= 0) return fail("fragment restarted")
            if (plain.size < 3) return fail("fragment without type")
            fragmentType = plain[2].toInt() and 0xFF
            if (fragmentType == 1) return fail("fragment of a fragment")
            fragment = java.io.ByteArrayOutputStream()
            dataAt = 3
        } else {
            if (fragmentType < 0) return fail("fragment out of sequence")
            dataAt = 2
        }
        fragment.write(plain, dataAt, plain.size - dataAt)
        if (fragment.size() > 4 * 1024 * 1024) return fail("fragmented message too large")
        if (last) {
            val type = fragmentType
            val whole = fragment.toByteArray()
            fragmentType = -1
            fragment = java.io.ByteArrayOutputStream()
            dispatch(type, whole, 0, whole.size, arrivalUs)
        }
    }

    private fun dispatch(type: Int, data: ByteArray, offset: Int, length: Int, arrivalUs: Long) {
        when (type) {
            0 -> {
                val msg = parse(String(data, offset, length, Charsets.UTF_8))
                val kind = msg?.str("type")
                val payload = msg?.get("payload") as? JsonObject
                if (msg == null || kind == null || payload == null) return fail("bad JSON message")
                onJson(kind, payload, arrivalUs)
            }
            4 -> {
                if (length < 12) return fail("short audio chunk")
                // Audio only while playing (unavailable or not playing: discarded).
                if (!playerActive || !streaming) return
                var ts = 0L
                for (i in 0 until 8) ts = (ts shl 8) or (data[offset + i].toLong() and 0xFF)
                player.chunk(ts, data, offset + 12, length - 12)
            }
            // Other roles' binary types: not ours, ignored.
        }
    }

    private fun onJson(type: String, p: JsonObject, arrivalUs: Long) {
        when (phase) {
            Phase.AWAIT_HELLO -> if (type == "server/hello") {
                serverName = p.str("name")?.take(64)
                sendJson("client/hello", hello())
                phase = Phase.AWAIT_ACTIVATE
            } else {
                return fail("$type before server/hello")
            }
            Phase.AWAIT_ACTIVATE -> if (type == "server/activate") {
                phase = Phase.ACTIVE
                activate(p, first = !activatedOnce)
                activatedOnce = true
            } else if (!activatedOnce) {
                return fail("$type before server/activate")
            }
            // else: a re-handshake's leftovers under the old keys, before its activation
            Phase.ACTIVE -> active(type, p, arrivalUs)
            else -> return
        }
    }

    private fun active(type: String, p: JsonObject, arrivalUs: Long) {
        when (type) {
            "server/activate" -> activate(p, first = false)
            "server/time" -> timeReply(p, arrivalUs)
            "server/command" -> command(p)
            "stream/start" -> (p["player"] as? JsonObject)?.let { streamStart(it) }
            "stream/clear" -> if (roles(p, "player")) {
                val from = (p["from_timestamp"] as? JsonPrimitive)?.longOrNull
                if (streaming) player.clear(from)
            }
            "stream/end" -> if (roles(p, "player") && streaming) {
                streaming = false
                player.end()
            }
            "group/update" -> {
                playbackState = p.str("playback_state") ?: playbackState
                groupName = p.str("group_name")?.take(64)
            }
            "server/unpair" -> if (matched == Category.LONG_TERM) {
                serverId?.let { store.removeRecord(it) }
                goodbye("unpaired")
            }
            "server/pair-finalize" -> pendingLongTermPsk?.let { psk ->
                serverId?.let { store.saveRecord(it, psk) }
                pendingLongTermPsk = null
                log("paired")
            }
            "pair/abort" -> pendingLongTermPsk = null
            "noise/handshake" -> rehandshake(p)
            // server/state and anything newer: ignored, as the spec asks.
        }
    }

    /** Which roles a `stream/clear` or `stream/end` names: all when it names none. */
    private fun roles(p: JsonObject, role: String): Boolean {
        val list = p["roles"] as? JsonArray ?: return true
        return list.any { (it as? JsonPrimitive)?.content == role }
    }

    private fun hello(): JsonObject = buildJsonObject {
        put("name", name.take(64).ifEmpty { "Homeframe tablet" })
        if (deviceInfo.isNotEmpty()) putJsonObject("device_info") {
            deviceInfo.forEach { (k, v) -> put(k, v.take(64)) }
        }
        putJsonArray("supported_roles") { add(JsonPrimitive("player@v1")) }
        putJsonObject("player@v1_support") {
            putJsonArray("supported_formats") {
                add(buildJsonObject {
                    put("codec", "pcm")
                    put("channels", FORMAT.channels)
                    put("sample_rate", FORMAT.sampleRate)
                    put("bit_depth", FORMAT.bitDepth)
                })
            }
            put("buffer_capacity", BUFFER_CAPACITY)
        }
        putJsonObject("supported_pair_methods") {
            putJsonObject("pairing_psk") { putJsonArray("locations") { add(JsonPrimitive("operator")) } }
        }
        putJsonObject("unpaired_access") { put("enabled", true) }
    }

    private fun allowed(acts: Set<String>): Boolean = when (matched) {
        Category.LONG_TERM -> acts.isEmpty() || acts == setOf("playback")
        // Unpaired access is on: any of [], [pairing], [playback], [playback, pairing].
        else -> acts.all { it == "playback" || it == "pairing" }
    }

    private fun activate(p: JsonObject, first: Boolean) {
        val acts = (p["activities"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content }?.toSet()
            ?: return fail("server/activate without activities")
        val sentRoles = (p["active_roles"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content }?.toSet()
        if (!allowed(acts)) return goodbye("unauthorized")
        val capable = allowed(acts + "playback")
        val roles = when {
            sentRoles != null -> sentRoles
            first -> emptySet()
            !capable -> emptySet()
            else -> activeRoles
        }
        if (roles.isNotEmpty() && !capable) return goodbye("unauthorized")
        if (roles.any { it != "player@v1" }) return fail("a role this client did not offer: $roles")
        val hadPlayer = "player@v1" in activeRoles
        val hadPlayback = "playback" in activities
        activities = acts
        activeRoles = roles
        if ((hadPlayer && "player@v1" !in roles) || (hadPlayback && "playback" !in acts)) {
            if (streaming) { streaming = false; player.end() }
        }
        if ("playback" in acts) serverId?.let { if (store.lastPlaybackServer != it) store.lastPlaybackServer = it }
        if (first) nextBurstAt = now()
        if ("player@v1" in roles && (!hadPlayer || first)) stateSent = false
        if (roles.isNotEmpty()) maybeSendState()
        if ("pairing" in acts) pairing(p)
    }

    private fun pairing(p: JsonObject) {
        pairingIndex++
        val method = (p["pairing"] as? JsonObject)?.str("method")
        if (method != "pairing_psk" || matched != Category.PAIRING) {
            sendJson("pair/abort", buildJsonObject { put("reason", "method_not_supported") })
            return
        }
        val ltPsk = ByteArray(32).also { random.nextBytes(it) }
        pendingLongTermPsk = ltPsk
        sendJson("client/pair-init", buildJsonObject { put("pairing_index", pairingIndex) })
        sendJson("client/pair-finalize", buildJsonObject { put("long_term_psk", B64u.encode(ltPsk)) })
    }

    /** An in-band re-handshake: message 1 encrypted under the old keys, ours answered under them too. */
    private fun rehandshake(p: JsonObject) {
        val t = transport ?: return
        val data = p.str("data")?.let { runCatching { B64u.decode(it) }.getOrNull() } ?: return fail("bad handshake")
        val answer = handshake(data, prologue = t.handshakeHash, initial = false) ?: return
        sendJson("noise/handshake", buildJsonObject { put("data", B64u.encode(answer.first)) })
        transport = answer.second
        pairingIndex = 0
        // The first message under the new keys is a server/activate.
        phase = Phase.AWAIT_ACTIVATE
    }

    private fun command(p: JsonObject) {
        val c = p["player"] as? JsonObject ?: return
        if ("player@v1" !in activeRoles) return
        when (c.str("command")) {
            "volume" -> c.int("volume")?.takeIf { it in 0..100 }?.let { store.volume = it } ?: return fail("volume out of range")
            "mute" -> c.bool("mute")?.let { store.muted = it } ?: return
            "set_output_delay" -> if (canSetDelay) {
                c.int("output_delay_ms")?.takeIf { it in 0..5000 }?.let { store.outputDelayMs = it } ?: return fail("delay out of range")
            } else return
            else -> return
        }
        player.volume(store.volume, store.muted)
        sendState()
    }

    /** A client holding a pairing record lists `set_output_delay` only on a paired session. */
    private val canSetDelay: Boolean get() = matched == Category.LONG_TERM || store.records().isEmpty()

    private fun streamStart(o: JsonObject) {
        if (!playerActive) return
        val f = PcmFormat(o.int("sample_rate") ?: 0, o.int("channels") ?: 0, o.int("bit_depth") ?: 0)
        if (o.str("codec") != "pcm" || f != FORMAT) return fail("a format this client did not offer: ${o.str("codec")} $f")
        // An in-place update of the same format changes nothing.
        if (!streaming) {
            streaming = true
            player.volume(store.volume, store.muted)
            player.start(f)
        }
    }

    private fun maybeSendState() {
        if (stateSent || phase != Phase.ACTIVE || activeRoles.isEmpty()) return
        // A player sends its first state only once the clock is synchronized.
        if ("player@v1" in activeRoles && clock.count < 1) return
        sendState()
    }

    private fun sendState() {
        stateSent = true
        sendJson("client/state", buildJsonObject {
            put("available", true)
            if ("player@v1" in activeRoles) putJsonObject("player") {
                put("volume", store.volume)
                put("muted", store.muted)
                put("output_delay_ms", store.outputDelayMs.coerceIn(0, 5000))
                put("required_lead_time_ms", REQUIRED_LEAD_TIME_MS)
                put("min_buffer_ms", MIN_BUFFER_MS)
                putJsonArray("supported_commands") {
                    add(JsonPrimitive("volume"))
                    add(JsonPrimitive("mute"))
                    if (canSetDelay) add(JsonPrimitive("set_output_delay"))
                }
            }
        })
    }

    /** The tablet's own volume keys or Home Assistant moved the player's volume: the server hears it. */
    fun localVolume(volume: Int, muted: Boolean) {
        store.volume = volume.coerceIn(0, 100)
        store.muted = muted
        player.volume(store.volume, store.muted)
        if (stateSent && "player@v1" in activeRoles) sendState()
    }

    // --- clock synchronization ----------------------------------------------------

    /** Called often (every 100 ms): starts bursts, ends one whose reply is late. */
    fun tick() {
        if (phase != Phase.ACTIVE) return
        val t = now()
        if (burstT1 >= 0) {
            if (t - burstT1 > TIME_REPLY_TIMEOUT_US) endBurst(valid = false)
            return
        }
        if (t >= nextBurstAt) {
            burstSent = 0
            burstBest = null
            sendTime()
        }
    }

    private fun sendTime() {
        burstT1 = now()
        burstSent++
        sendJson("client/time", buildJsonObject { put("client_transmitted", burstT1) })
    }

    private fun timeReply(p: JsonObject, arrivalUs: Long) {
        val t1 = (p["client_transmitted"] as? JsonPrimitive)?.longOrNull ?: return
        val t2 = (p["server_received"] as? JsonPrimitive)?.longOrNull ?: return
        val t3 = (p["server_transmitted"] as? JsonPrimitive)?.longOrNull ?: return
        if (t1 != burstT1) return // a late reply to a burst that ended
        val measurement = ((t2 - t1) + (t3 - arrivalUs)) / 2
        val maxError = ((arrivalUs - t1) - (t3 - t2)) / 2
        val best = burstBest
        if (maxError > 0 && (best == null || maxError < best[1])) burstBest = longArrayOf(measurement, maxError, arrivalUs)
        burstT1 = -1
        if (burstSent < BURST) sendTime() else endBurst(valid = true)
    }

    private fun endBurst(valid: Boolean) {
        burstT1 = -1
        val best = burstBest
        if (valid && best != null) {
            clock.update(best[0], best[1], best[2])
            clockMap = ClockMap.of(clock)
            maybeSendState()
        }
        // Quick bursts until the filter settles, then every five seconds (at most ten apart).
        nextBurstAt = now() + if (clock.count < 5) 1_000_000L else 5_000_000L
    }

    // --- endings ----------------------------------------------------------------------

    fun goodbye(reason: String) {
        if (phase == Phase.CLOSED) return
        if (transport != null && phase != Phase.AWAIT_NOISE_1) sendJson("client/goodbye", buildJsonObject { put("reason", reason) })
        close("goodbye: $reason")
    }

    /** The connection is gone (closed by either side). */
    fun closed() {
        if (phase == Phase.CLOSED) return
        phase = Phase.CLOSED
        if (streaming) { streaming = false; player.end() }
    }

    private fun fail(why: String) {
        log("closing: $why")
        close(why)
    }

    private fun close(why: String) {
        closed()
        wire.close(why)
    }

    private fun sendJson(type: String, payload: JsonObject) {
        val t = transport ?: return
        val body = buildJsonObject { put("type", type); put("payload", payload) }.toString().toByteArray(Charsets.UTF_8)
        wire.sendBinary(t.send.encryptWithAd(ByteArray(0), byteArrayOf(0) + body))
    }

    private fun parse(text: String): JsonObject? = runCatching { json.parseToJsonElement(text) as? JsonObject }.getOrNull()
}

private fun JsonObject.str(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content
private fun JsonObject.int(key: String): Int? = (this[key] as? JsonPrimitive)?.takeIf { !it.isString }?.intOrNull
private fun JsonObject.bool(key: String): Boolean? = (this[key] as? JsonPrimitive)?.takeIf { !it.isString }?.booleanOrNull

/** The time filter's mapping at one moment: safe to read from the audio thread. */
data class ClockMap(val offset: Double, val drift: Double, val lastUpdate: Long) {
    fun serverTime(clientUs: Long): Long = clientUs + Math.round(offset + drift * (clientUs - lastUpdate))
    fun clientTime(serverUs: Long): Long = Math.round((serverUs - offset + drift * lastUpdate) / (1 + drift))

    companion object {
        fun of(f: TimeFilter): ClockMap = ClockMap(f.offset, f.usedDrift, f.lastUpdate)
    }
}

