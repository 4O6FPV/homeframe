package app.homeframe.tablet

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
            )
        }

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

    /** `window.dispatchEvent(new CustomEvent('homeframe-voice', {detail: {state, text?}}))`, safely quoted. */
    fun script(state: String, text: String?): String {
        val detail = buildJsonObject {
            put("state", state)
            if (!text.isNullOrBlank()) put("text", text.take(500))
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
