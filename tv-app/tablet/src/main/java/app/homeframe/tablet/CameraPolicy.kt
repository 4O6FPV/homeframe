package app.homeframe.tablet

import kotlinx.serialization.json.JsonObject

/**
 * The security-camera stream as the server serves it (`camera` in `GET /api/agent/config`,
 * backend panels/tablet_camera.py). [url] is a secret (it may carry a password): it is
 * never logged, never reported, and never written anywhere but memory.
 */
data class CameraConfig(
    val enabled: Boolean = false,
    val url: String? = null,
    val onlyWhenPlugged: Boolean = true,
    val width: Int = 1280,
    val height: Int = 720,
    val fps: Int = 5,
    val bitrateKbps: Int = 1200,
    /** When it streams; a server from before modes says only [enabled], which was `always`. */
    val mode: CameraMode = if (enabled) CameraMode.ALWAYS else CameraMode.OFF,
    /** Open the front camera for motion alone when nothing else has it (default off). */
    val motionSensor: Boolean = false,
) {
    /** Everything but the URL, for a log line. */
    override fun toString(): String =
        "CameraConfig(mode=${mode.wire}, url=${RtspUrl.mask(url)}, onlyWhenPlugged=$onlyWhenPlugged, " +
            "${width}x$height@$fps, ${bitrateKbps}kbps, motionSensor=$motionSensor)"

    companion object {
        /** The served object; anything missing or out of range is the default. */
        fun from(o: JsonObject): CameraConfig {
            val d = CameraConfig()
            val size = o.str("resolution")?.let { parseSize(it) }
            val enabled = o.bool("enabled") ?: false
            return CameraConfig(
                enabled = enabled,
                url = o.str("url")?.takeIf { it.isNotBlank() },
                onlyWhenPlugged = o.bool("only_when_plugged") ?: d.onlyWhenPlugged,
                width = size?.first ?: d.width,
                height = size?.second ?: d.height,
                fps = o.int("fps")?.takeIf { it in 1..30 } ?: d.fps,
                bitrateKbps = o.int("bitrate_kbps")?.takeIf { it in 100..8000 } ?: d.bitrateKbps,
                // An unknown mode from a newer server is off: never stream on a guess.
                mode = o.str("mode")?.let { CameraMode.from(it) }
                    ?: if (o.containsKey("mode")) CameraMode.OFF else if (enabled) CameraMode.ALWAYS else CameraMode.OFF,
                motionSensor = o.bool("motion_sensor") ?: false,
            )
        }

        /** "1280x720" as (1280, 720), within what a tablet camera can give. */
        fun parseSize(s: String): Pair<Int, Int>? {
            val m = Regex("^(\\d{3,4})x(\\d{3,4})$").matchEntire(s.trim()) ?: return null
            val w = m.groupValues[1].toInt(); val h = m.groupValues[2].toInt()
            return if (w in 160..1920 && h in 120..1920) w to h else null
        }
    }
}

/** When the security camera streams (`mode` in the served `camera`). */
enum class CameraMode(val wire: String) {
    OFF("off"),
    ALWAYS("always"),
    /** Only while the server says every household person is known to be out. */
    AWAY("away");

    companion object {
        fun from(s: String): CameraMode? = entries.firstOrNull { it.wire == s }
    }
}

/**
 * Whether the house is empty, as the server last said (`house_empty`: its agent config,
 * the `camera_presence` directive, every heartbeat reply), and when. An answer not heard
 * again within [maxAgeMs] is forgotten: a tablet cut off from the server cannot know
 * that somebody came home, so it stops rather than streams. The server repeats it every
 * heartbeat, so a few minutes is several missed in a row.
 */
class HousePresence(private val maxAgeMs: Long = 3 * 60_000L) {
    private var empty: Boolean? = null
    private var heardAt = Long.MIN_VALUE / 2

    @Synchronized fun heard(houseEmpty: Boolean?, atMs: Long) {
        empty = houseEmpty
        heardAt = atMs
    }

    /** True empty, false someone home, null unknown or not heard lately. */
    @Synchronized fun empty(atMs: Long): Boolean? = if (atMs - heardAt > maxAgeMs) null else empty
}

/** Whether to stream now, and why not: the reason is the report's `camera_error`. */
data class CameraDecision(val stream: Boolean, val reason: String? = null)

/**
 * When the camera runs. It is a security camera, so the screen does not matter; the
 * mode, the household, heat and the charger do. In [CameraMode.AWAY] it streams only on
 * the server's word that the house is empty; unknown is not empty. A tablet that reached
 * [HOT_C] stops, and starts again only once it is back under [COOL_C], so it does not
 * flap around the line.
 */
class CameraPolicy {
    /** At or over [HOT_C], not yet back under [COOL_C]: no camera for anything. */
    var hot = false; private set

    fun decide(
        cfg: CameraConfig?,
        plugged: Boolean?,
        batteryTempC: Double?,
        hasPermission: Boolean,
        houseEmpty: Boolean? = null,
    ): CameraDecision {
        if (batteryTempC != null) {
            if (batteryTempC >= HOT_C) hot = true else if (batteryTempC < COOL_C) hot = false
        }
        return when {
            // `always` is on only when the server also says `enabled` (it says both, or
            // neither); in `away` its `enabled` is for apps from before modes.
            cfg == null || cfg.mode == CameraMode.OFF || (cfg.mode == CameraMode.ALWAYS && !cfg.enabled) -> CameraDecision(false)
            cfg.url == null -> CameraDecision(false, "no stream URL")
            cfg.mode == CameraMode.AWAY && houseEmpty == null -> CameraDecision(false, AWAY_UNKNOWN)
            cfg.mode == CameraMode.AWAY && !houseEmpty!! -> CameraDecision(false, AWAY_HOME)
            cfg.onlyWhenPlugged && plugged != true -> CameraDecision(false, "unplugged")
            hot -> CameraDecision(false, "too hot (${"%.1f".format(java.util.Locale.ROOT, batteryTempC ?: HOT_C)} °C)")
            !hasPermission -> CameraDecision(false, "no camera permission")
            else -> CameraDecision(true)
        }
    }

    companion object {
        const val HOT_C = 42.0
        const val COOL_C = 39.0
        /** Not streaming in `away`, and why: the report's `camera_error`, the console's words. */
        const val AWAY_UNKNOWN = "waiting: presence unknown"
        const val AWAY_HOME = "waiting: someone is home"
    }
}

/**
 * Who may open the front camera. One owner at a time, in this order: an intercom call
 * showing the camera ([CallCamera]), the security-camera stream ([CameraStreamer]), then
 * the app's own small camera for face wake, the motion sensor and counting ([FaceSense]).
 */
object CameraOwners {
    /** The stream may run: never while a call has the camera. */
    fun stream(wanted: Boolean, callHolds: Boolean): Boolean = wanted && !callHolds

    /** [FaceSense]'s own camera may be open: something wants it, and neither of the others has the camera. */
    fun own(wanted: Boolean, streamerHolds: Boolean, callHolds: Boolean): Boolean =
        wanted && !streamerHolds && !callHolds
}

/** Choosing what the camera and encoder run at, from what the camera offers. */
object CameraChoice {
    /**
     * The offered size nearest [wanted] in area with the same orientation, preferring one
     * no bigger than asked (a 4K sensor asked for 720p must not hand the encoder 4K).
     */
    fun size(offered: List<Pair<Int, Int>>, wanted: Pair<Int, Int>): Pair<Int, Int>? {
        if (offered.isEmpty()) return null
        offered.firstOrNull { it == wanted }?.let { return it }
        val area = wanted.first.toLong() * wanted.second
        val landscape = wanted.first >= wanted.second
        val sameShape = offered.filter { (it.first >= it.second) == landscape }.ifEmpty { offered }
        val notBigger = sameShape.filter { it.first.toLong() * it.second <= area }
        val pool = notBigger.ifEmpty { sameShape }
        return pool.minByOrNull { kotlin.math.abs(it.first.toLong() * it.second - area) }
    }

    /**
     * The face-wake output's size beside an encoder of [w]×[h] (FaceSense): the same
     * shape, its long side about [FACE_LONG_SIDE] (the detector shrinks it to 480 anyway).
     */
    fun faceSize(offered: List<Pair<Int, Int>>, w: Int, h: Int): Pair<Int, Int>? {
        val long = maxOf(w, h).coerceAtLeast(1)
        return size(offered, Pair(w * FACE_LONG_SIDE / long, h * FACE_LONG_SIDE / long))
    }

    const val FACE_LONG_SIDE = 640

    /**
     * An auto-exposure frame-rate range for [fps]: the tightest one containing it (a
     * fixed [5,5] keeps the stream steady where [5,30] would wander), else the one whose
     * top is nearest. The encoder drops what the camera sends above [fps].
     */
    fun fpsRange(offered: List<Pair<Int, Int>>, fps: Int): Pair<Int, Int>? {
        if (offered.isEmpty()) return null
        val containing = offered.filter { fps in it.first..it.second }
        if (containing.isNotEmpty()) return containing.minWith(compareBy({ it.second - it.first }, { it.second }))
        return offered.minWith(compareBy({ kotlin.math.abs(it.second - fps) }, { it.second - it.first }))
    }
}
