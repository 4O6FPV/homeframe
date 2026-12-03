package app.homeframe.tablet.speaker

import android.content.Context
import android.os.Build
import android.util.Log
import app.homeframe.tablet.BuildConfig
import app.homeframe.tablet.Prefs
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * `speaker` in the agent config (backend models/panel.py `TabletSpeaker`, #85):
 * whether this tablet is a speaker, the name it goes by in Music Assistant and the
 * Sendspin server to dial (null: look on the network). Off until the server says.
 */
data class SpeakerConfig(
    val enabled: Boolean = false,
    val serverUrl: String? = null,
    val playerName: String? = null,
) {
    companion object {
        private val URL = Regex("^wss?://[^\\s/?#]+(/[^\\s?#]*)?$")

        /**
         * What runs: the server's `speaker` when it sent one (it decides); from a server
         * that predates it, the ADB trial switch ([app.homeframe.tablet.Prefs.speakerTrial]:
         * "on", or the address to dial). Off otherwise.
         */
        fun effective(served: SpeakerConfig?, trial: String): SpeakerConfig? = served ?: when {
            trial == "on" -> SpeakerConfig(enabled = true)
            URL.matches(trial) -> SpeakerConfig(enabled = true, serverUrl = trial)
            else -> null
        }

        fun from(o: JsonObject): SpeakerConfig = SpeakerConfig(
            enabled = (o["enabled"] as? JsonPrimitive)?.booleanOrNull ?: false,
            serverUrl = (o["server_url"] as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf { URL.matches(it) },
            playerName = (o["player_name"] as? JsonPrimitive)?.takeIf { it.isString }?.content?.trim()?.take(64)?.ifEmpty { null },
        )
    }
}

/** What the report says of the speaker (`speaker`), while it is on. */
data class SpeakerReport(val state: String, val server: String?, val error: String?) {
    fun toJson(): JsonObject = buildJsonObject {
        put("state", state)
        server?.let { put("server", it.take(64)) }
        error?.let { put("error", it.take(120)) }
    }
}

/**
 * The tablet as a speaker for Music Assistant (docs/TABLET-APP.md, "The tablet as a
 * speaker"): a Sendspin player, connected while the served `speaker` says on, playing
 * in sync with the house's other speakers. Its music gives way to the tablet's other
 * sounds ([SpeakerFocus]). The Home Assistant media player is the voice satellite's
 * ESPHome device (VoiceSatellite), which runs for it while this is on.
 */
@android.annotation.SuppressLint("StaticFieldLeak") // only the application context is held
object Speaker {
    private const val TAG = "HfSpeaker"
    private var client: SendspinClient? = null
    private var audio: SyncAudio? = null
    private var running: SpeakerConfig? = null

    val on: Boolean get() = running != null

    @Synchronized
    fun follow(ctx: Context, cfg: SpeakerConfig?) {
        val want = cfg?.takeIf { it.enabled }
        if (want == running) return
        stop()
        if (want == null) return
        Prefs.init(ctx)
        val store = PrefsSendspinStore
        val sink = SyncAudio(clock = { client?.session?.clockMap }, outputDelayMs = { store.outputDelayMs }, focus = { SpeakerFocus.level() })
        val name = want.playerName ?: "Homeframe ${Prefs.panelId.ifEmpty { "tablet" }}"
        val info = mapOf(
            "product_name" to "${Build.MANUFACTURER} ${Build.MODEL}".trim(),
            "manufacturer" to "Homeframe",
            "software_version" to BuildConfig.VERSION_NAME,
        )
        val c = SendspinClient(ctx.applicationContext, want.serverUrl) { wire ->
            SendspinSession(store, wire, sink, name, info, now = { System.nanoTime() / 1000 }, log = { Log.i(TAG, it) })
        }
        audio = sink
        client = c
        running = want
        c.start()
        Log.i(TAG, "speaker on${if (want.serverUrl == null) " (looking for Music Assistant)" else ""}")
    }

    @Synchronized
    fun stop() {
        if (running == null) return
        client?.stop()
        client = null
        audio?.end()
        audio = null
        running = null
        Log.i(TAG, "speaker off")
    }

    fun report(): SpeakerReport? {
        val c = client ?: return null
        val s = c.session
        val state = when {
            s == null -> "connecting"
            s.state == SpeakerState.PLAYING && audio?.playing == true -> "playing"
            s.state == SpeakerState.CONNECTING -> "connecting"
            else -> "connected"
        }
        return SpeakerReport(state = state, server = s?.serverName, error = if (state == "connecting") c.lastError else null)
    }
}

/** The client's identity, pairing records and player settings, in the app's Prefs. */
object PrefsSendspinStore : SendspinStore {
    private fun bytes(key: String): ByteArray? = Prefs.speakerString(key).takeIf { it.isNotEmpty() }
        ?.let { runCatching { B64u.decode(it) }.getOrNull() }?.takeIf { it.size == 32 }

    private fun kept(key: String, make: () -> ByteArray): ByteArray =
        bytes(key) ?: make().also { Prefs.setSpeakerString(key, B64u.encode(it)) }

    override val privateKey: ByteArray get() = kept("private_key") { Noise.newPrivateKey() }
    override val pairingPsk: ByteArray get() = kept("pairing_psk") { ByteArray(32).also { java.security.SecureRandom().nextBytes(it) } }

    override fun records(): Map<String, ByteArray> = PairingRecords.parse(Prefs.speakerString("records"))

    @Synchronized
    override fun saveRecord(serverId: String, psk: ByteArray) {
        Prefs.setSpeakerString("records", PairingRecords.put(Prefs.speakerString("records"), serverId, psk, SendspinStore.MAX_RECORDS))
    }

    @Synchronized
    override fun removeRecord(serverId: String) {
        Prefs.setSpeakerString("records", PairingRecords.remove(Prefs.speakerString("records"), serverId))
    }

    override var lastPlaybackServer: String
        get() = Prefs.speakerString("last_playback_server")
        set(v) = Prefs.setSpeakerString("last_playback_server", v)
    override var outputDelayMs: Int
        get() = Prefs.speakerString("output_delay_ms").toIntOrNull() ?: 0
        set(v) = Prefs.setSpeakerString("output_delay_ms", v.toString())
    override var volume: Int
        get() = Prefs.speakerString("volume").toIntOrNull()?.coerceIn(0, 100) ?: 50
        set(v) = Prefs.setSpeakerString("volume", v.toString())
    override var muted: Boolean
        get() = Prefs.speakerString("muted") == "1"
        set(v) = Prefs.setSpeakerString("muted", if (v) "1" else "")
}

/** Pairing records as kept: `serverId=psk` lines, newest last. Pure, for the tests. */
object PairingRecords {
    fun parse(text: String): Map<String, ByteArray> = text.lines().mapNotNull { line ->
        val (id, psk) = line.split('=', limit = 2).takeIf { it.size == 2 } ?: return@mapNotNull null
        val key = runCatching { B64u.decode(psk) }.getOrNull()?.takeIf { it.size == 32 } ?: return@mapNotNull null
        id to key
    }.toMap(LinkedHashMap())

    fun put(text: String, serverId: String, psk: ByteArray, max: Int): String {
        val all = LinkedHashMap(parse(text))
        all.remove(serverId)
        all[serverId] = psk
        // At capacity the oldest goes (a pairing never fails for lack of room).
        while (all.size > max) all.remove(all.keys.first())
        return all.entries.joinToString("\n") { "${it.key}=${B64u.encode(it.value)}" }
    }

    fun remove(text: String, serverId: String): String =
        parse(text).filterKeys { it != serverId }.entries.joinToString("\n") { "${it.key}=${B64u.encode(it.value)}" }
}
