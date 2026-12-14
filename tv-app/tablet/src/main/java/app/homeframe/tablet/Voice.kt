package app.homeframe.tablet

import app.homeframe.tablet.voice.WakeSensitivity
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * `voice` in the agent config (backend models/panel.py `TabletVoice`): whether this
 * tablet is a Home Assistant voice satellite, its wake words and the ESPHome name it
 * goes by. Off until the server says (docs/TABLET-APP.md, Voice satellite).
 */
data class VoiceConfig(
    val enabled: Boolean = false,
    val wakeWord: String = "okay_nabu",
    val secondWakeWord: String? = "hey_jarvis",
    /** The ESPHome device name; null until served (then `homeframe-<panel id>`). */
    val deviceName: String? = null,
    /**
     * On a Kid or Guest screen (docs/PERMISSIONS.md "Voice", #68): `kid` or `guest` when
     * the voice runs through Homeframe's scoped assistant; null for the house's own.
     */
    val scoped: String? = null,
    /**
     * Why a Kid or Guest screen's voice is off whatever is stored: `routing` (Home
     * Assistant does not route it through the scoped assistant yet), `profile_off` or
     * `ended`; null when it is not held.
     */
    val heldWhy: String? = null,
    /**
     * The admin's wake word sensitivity (#275): `less`, `more` or `most`; null is each
     * model's own cutoff ([app.homeframe.tablet.voice.WakeSensitivity]).
     */
    val sensitivity: String? = null,
) {
    /** The wake words the server chose, in order, at most two, no repeats. */
    val wakeWords: List<String> get() = listOfNotNull(wakeWord, secondWakeWord).distinct().take(2)

    companion object {
        private val ID = Regex("^[a-z0-9_]{1,64}$")
        private val NAME = Regex("^[a-z0-9][a-z0-9-]{0,30}$")

        fun from(o: JsonObject): VoiceConfig {
            val d = VoiceConfig()
            val second = o["second_wake_word"]
            return VoiceConfig(
                enabled = o.bool("enabled") ?: false,
                wakeWord = o.str("wake_word")?.takeIf { ID.matches(it) } ?: d.wakeWord,
                secondWakeWord = when {
                    second == null -> d.secondWakeWord
                    second is JsonNull -> null
                    else -> o.str("second_wake_word")?.takeIf { ID.matches(it) } ?: d.secondWakeWord
                },
                deviceName = (o.str("device_name") ?: o.str("name"))?.takeIf { NAME.matches(it) },
                scoped = o.str("scoped")?.takeIf { it in SCOPES },
                heldWhy = o.str("held_why")?.takeIf { it in HELD },
                sensitivity = o.str("sensitivity")?.takeIf { it in WakeSensitivity.FACTORS },
            )
        }

        /** The profiles whose voice is scoped (backend voice/scoped.py). */
        val SCOPES = setOf("kid", "guest")
        /** Why a scoped screen's voice is held off (backend voice/scoped.py `state`). */
        val HELD = setOf("routing", "profile_off", "ended")

        /**
         * What runs: the server's `voice` when it sent one (it is the authority); from a
         * server that predates voice, the ADB trial switch ([Prefs.voiceTrial]), so a
         * tablet can be tried before the server is updated. Off otherwise.
         */
        fun effective(served: VoiceConfig?, trial: Boolean): VoiceConfig = served ?: VoiceConfig(enabled = trial)

        /** ESPHome's rule for a name: lowercase letters, digits and hyphens, at most 31. */
        fun defaultName(panelId: String): String {
            // The server's rule (models/panel.py TabletVoice.device_name), which it also serves.
            val n = panelId.lowercase().replace('_', '-').filter { it.isLetterOrDigit() || it == '-' }.trim('-')
            return if (n.isEmpty()) "homeframe-tablet" else "homeframe-$n".take(31)
        }
    }
}

/**
 * What the app's settings (the PIN menu) say of a limited voice; null when the voice
 * is the house's own or plain off. Only there and on the voice pill's tag: a room's
 * screen never gets a banner about it.
 */
enum class VoiceNote {
    KID, GUEST, NOT_SET_UP, PROFILE_OFF, ENDED;

    companion object {
        fun of(cfg: VoiceConfig?): VoiceNote? = when {
            cfg == null -> null
            cfg.heldWhy == "routing" -> NOT_SET_UP
            cfg.heldWhy == "profile_off" -> PROFILE_OFF
            cfg.heldWhy == "ended" -> ENDED
            cfg.scoped == "kid" -> KID
            cfg.scoped == "guest" -> GUEST
            else -> null
        }
    }
}

/**
 * Which wake words listen. The server's choice is the default; a choice made in Home
 * Assistant (its wake word select, VoiceAssistantSetConfiguration) holds until the
 * server's choice itself changes. Only words the tablet has a model for; never none.
 */
object WakeWordPolicy {
    /**
     * [lastServed] is the server's choice when [current] was decided; [served] is
     * the server's choice now. Returns the words to listen for.
     */
    fun active(served: List<String>, lastServed: List<String>?, current: List<String>, available: Set<String>): List<String> {
        val pick = if (lastServed == null || served != lastServed || current.isEmpty()) served else current
        val ok = pick.filter { it in available }.distinct().take(2)
        return ok.ifEmpty { served.filter { it in available }.take(2).ifEmpty { available.sorted().take(1) } }
    }
}

/** The satellite's state as the page hears it (`homeframe-voice`). */
object VoiceEvents {
    const val IDLE = "idle"
    const val LISTENING = "listening"
    const val THINKING = "thinking"
    const val REPLYING = "replying"
    const val ERROR = "error"
    val STATES = setOf(IDLE, LISTENING, THINKING, REPLYING, ERROR)

    /**
     * `window.dispatchEvent(new CustomEvent('homeframe-voice', {detail: {state, text?, scope?}}))`,
     * safely quoted. `scope` (kid or guest) is the pill's "Voice: kid-safe" tag.
     */
    fun script(state: String, text: String?, scope: String? = null): String {
        val detail = buildJsonObject {
            put("state", state)
            if (!text.isNullOrBlank()) put("text", text.take(500))
            if (scope in VoiceConfig.SCOPES) put("scope", scope)
        }
        return "window.__hfVoice=$detail;window.dispatchEvent(new CustomEvent('homeframe-voice',{detail:$detail}))"
    }

    /** `homeframe-voice-timers`: the satellite's timers, soonest first ({id, name, seconds_left, total_seconds, state}). */
    fun timersScript(timers: List<TimerView>): String {
        val list = buildJsonArray {
            timers.forEach { t ->
                add(buildJsonObject {
                    put("id", t.id)
                    put("name", t.name)
                    put("state", t.state)
                    put("seconds_left", t.secondsLeft)
                    put("total_seconds", t.totalSeconds)
                })
            }
        }
        val detail = buildJsonObject { put("timers", list) }
        return "window.dispatchEvent(new CustomEvent('homeframe-voice-timers',{detail:$detail}))"
    }

    data class TimerView(val id: String, val name: String, val state: String, val secondsLeft: Long, val totalSeconds: Long)
}

/** What the report says of the satellite (`voice`), for the server to show later. */
data class VoiceReport(val state: String, val connected: Boolean, val muted: Boolean, val mediaVolume: Int?, val error: String? = null) {
    fun toJson(): JsonObject = buildJsonObject {
        put("state", state)
        put("connected", connected)
        put("muted", muted)
        mediaVolume?.let { put("media_volume", it.coerceIn(0, 100)) }
        error?.let { put("error", JsonPrimitive(it.take(120))) }
    }
}
