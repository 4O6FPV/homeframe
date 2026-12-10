package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject

internal val json = Json { ignoreUnknownKeys = true }

/**
 * What arrives on `WS /api/agent/ws`, in the Pi agent's shapes
 * (backend/homeframe/core/directives.py, agent/hadash_agent/service.py `on_directive`).
 */
sealed interface Directive {
    /** `{"type":"screen_power","on":bool}`: the backlight, not the page. */
    data class ScreenPower(val on: Boolean) : Directive
    /** `{"type":"screensaver","state":"on"|"off","mode":...}`: the page rests itself; we track it. */
    data class Screensaver(val on: Boolean, val mode: String?) : Directive
    /**
     * `{"type":"brightness","percent":1..100,"ramp_ms":n}`. With `ramp_ms` the glass walks
     * to the level over that long ([BrightnessRamp]): a level that follows the room (#112).
     */
    data class Brightness(val percent: Int, val rampMs: Int = 0) : Directive
    /**
     * `{"type":"volume","percent":0..100,"levels":{…}}`: the media stream (replies, sleep
     * sounds, the page), and each kind of sound's level ([SoundLevels]) from a server that
     * has them. Either may be missing, not both.
     */
    data class Volume(val percent: Int?, val levels: SoundLevels? = null) : Directive
    data class Navigate(val url: String) : Directive
    data object Reload : Directive
    data object Screenshot : Directive
    /** The admin's finger, in CSS pixels of the page (the Pi's CDP convention). */
    data class RemoteTap(val x: Double, val y: Double) : Directive
    /** `{"type":"agent_config"}`: something in our config changed (the camera stream); fetch it again. */
    data object Reconfigure : Directive
    /**
     * `{"type":"camera_presence","house_empty":true|false|null}`: whether the server
     * knows the house to be empty, for a camera in `away` (CameraPolicy). Null is
     * "not known", which keeps that camera off.
     */
    data class CameraPresence(val houseEmpty: Boolean?) : Directive
    /** `{"type":"intercom","call":{…}}`: a call to or from this tablet changed (Intercom.kt). */
    data class IntercomCall(val call: JsonObject) : Directive
    /** `{"type":"use","use":"room"|"personal"}`: the admin made this a room's screen or someone's own app (#90). */
    data class Use(val use: String) : Directive
    /** `{"type":"speaker_duck","seconds":n}`: the page is chiming; the speaker's music dips that long (#85). */
    data class SpeakerDuck(val seconds: Int) : Directive
    /** The server checking on us; answered with `{"type":"pong"}`. */
    data object Ping : Directive
    /** hello, pong, Pi-only directives (kiosk_type, screen_cycle, leave_safe_mode) and anything new. */
    data class Ignored(val type: String?) : Directive

    companion object {
        /** A directive from one socket frame; a frame that is not a JSON object is `null`. */
        fun parse(text: String): Directive? {
            val obj = runCatching { json.parseToJsonElement(text).jsonObject }.getOrNull() ?: return null
            return from(obj)
        }

        fun from(obj: JsonObject): Directive {
            val type = obj.str("type")
            return when (type) {
                "screen_power" -> ScreenPower(obj.bool("on") ?: false)
                "screensaver" -> Screensaver(obj.str("state") != "off", obj.str("mode"))
                "brightness" -> obj.num("percent")?.let {
                    Brightness(it.toInt().coerceIn(0, 100), (obj.num("ramp_ms") ?: 0.0).toInt().coerceIn(0, 30_000))
                } ?: Ignored(type)
                "volume" -> {
                    val percent = obj.num("percent")?.toInt()?.coerceIn(0, 100)
                    val levels = obj.obj("levels")?.let { SoundLevels.from(it) }
                    if (percent == null && levels == null) Ignored(type) else Volume(percent, levels)
                }
                "navigate" -> obj.str("url")?.takeIf { it.isNotEmpty() }?.let { Navigate(it) } ?: Ignored(type)
                "reload" -> Reload
                "screenshot" -> Screenshot
                "remote_tap" -> {
                    val x = obj.num("x"); val y = obj.num("y")
                    if (x == null || y == null || !x.isFinite() || !y.isFinite()) Ignored(type) else RemoteTap(x, y)
                }
                "ping" -> Ping
                "agent_config" -> Reconfigure
                "camera_presence" -> CameraPresence(obj.bool("house_empty"))
                "intercom" -> obj.obj("call")?.let { IntercomCall(it) } ?: Ignored(type)
                "use" -> UsePolicy.parse(obj.str("use"))?.let { Use(it) } ?: Ignored(type)
                "speaker_duck" -> SpeakerDuck((obj.num("seconds") ?: 3.0).toInt().coerceIn(1, 30))
                else -> Ignored(type)
            }
        }
    }
}

internal fun JsonObject.str(key: String): String? = (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content
internal fun JsonObject.bool(key: String): Boolean? = (this[key] as? JsonPrimitive)?.booleanOrNull
internal fun JsonObject.num(key: String): Double? = (this[key] as? JsonPrimitive)?.let { if (it.isString) it.content.toDoubleOrNull() else it.doubleOrNull }
internal fun JsonObject.int(key: String): Int? = (this[key] as? JsonPrimitive)?.intOrNull
internal fun JsonObject.obj(key: String): JsonObject? = this[key] as? JsonObject
