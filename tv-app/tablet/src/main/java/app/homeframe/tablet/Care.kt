package app.homeframe.tablet

import android.content.pm.ActivityInfo
import kotlinx.serialization.json.JsonObject
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.log10
import kotlin.math.roundToInt

/**
 * The tablet's own care of its glass and of who is in front of it, as the server
 * sets it per tablet (`display` in `GET /api/agent/config`, backend models/panel.py
 * `TabletDisplay`): wake on a face, a slight pixel shift against burn-in, and
 * brightness from the light sensor. All on unless the server says otherwise.
 */
data class DisplayCare(
    val faceWake: Boolean = true,
    val autoBrightness: Boolean = true,
    val burnInShift: Boolean = true,
    /** How often the page moves by one pixel. */
    val burnInMinutes: Int = 3,
    /** How far from where it belongs the page may wander, each way, in device pixels. */
    val burnInPx: Int = 4,
    /** Which way up: "auto" turns with the tablet, the rest hold it (a stand, a case). */
    val orientation: String = "auto",
) {
    companion object {
        val ORIENTATIONS = setOf("auto", "landscape", "landscape_reverse", "portrait", "portrait_reverse")

        /** The served object; anything missing or out of range is the default. */
        fun from(o: JsonObject): DisplayCare {
            val d = DisplayCare()
            return DisplayCare(
                faceWake = o.bool("face_wake") ?: d.faceWake,
                autoBrightness = o.bool("auto_brightness") ?: d.autoBrightness,
                burnInShift = o.bool("burn_in_shift") ?: d.burnInShift,
                burnInMinutes = o.int("burn_in_minutes")?.takeIf { it in 1..60 } ?: d.burnInMinutes,
                burnInPx = o.int("burn_in_px")?.takeIf { it in 1..12 } ?: d.burnInPx,
                orientation = o.str("orientation")?.takeIf { it in ORIENTATIONS } ?: d.orientation,
            )
        }
    }
}

/** The served orientation as an activity's requested orientation. */
object OrientationPolicy {
    fun requested(orientation: String): Int = when (orientation) {
        "landscape" -> ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
        "landscape_reverse" -> ActivityInfo.SCREEN_ORIENTATION_REVERSE_LANDSCAPE
        "portrait" -> ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
        "portrait_reverse" -> ActivityInfo.SCREEN_ORIENTATION_REVERSE_PORTRAIT
        // Turns with the tablet even with the system's auto-rotate off.
        else -> ActivityInfo.SCREEN_ORIENTATION_FULL_SENSOR
    }
}

/**
 * When the front camera looks for a face. Only while nobody is using the screen: it
 * rests on a face the page wears, or it is black but the display is still awake (the
 * black window before the tablet's own timeout). Never while it is in use (a face
 * would wake nothing), never with the display really off, never with the kiosk behind
 * another app, and never on the night face: somebody walking past a bedroom tablet at
 * 2 a.m. must not light it. A hand at the proximity sensor still does.
 */
object FaceWakePolicy {
    fun watch(enabled: Boolean, foreground: Boolean, interactive: Boolean, applied: String, powered: Boolean): Boolean = when {
        !enabled || !foreground || !interactive -> false
        applied == NIGHT -> false
        !powered -> true
        else -> applied in ScreenController.PAGE_MODES
    }

    /**
     * `face_wake` in the report: `off` (the setting), `idle` (not looking now: the
     * screen is in use, off or behind), `watching` (its own low-rate camera),
     * `watching_stream` (frames from the security-camera stream), or why it cannot.
     */
    fun state(enabled: Boolean, watching: Boolean, fromStream: Boolean, error: String?): String = when {
        !enabled -> "off"
        !watching -> "idle"
        error != null -> error
        fromStream -> "watching_stream"
        else -> "watching"
    }

    const val NIGHT = "night"
}

/**
 * Which camera frames to look at, and when a face counts. At most one frame every
 * [intervalMs] (the camera may deliver five a second: the stream's rate). A face must
 * be in [needed] looked-at frames in a row, so one odd frame (a poster, a pattern on
 * a cushion) is not a person; after a wake, [cooldownMs] of quiet so a person
 * standing there is one wake, not one every second.
 */
class FaceGate(
    private val intervalMs: Long = 500,
    private val needed: Int = 2,
    private val cooldownMs: Long = 10_000,
) {
    private var lastLook = Long.MIN_VALUE / 2
    private var lastFired = Long.MIN_VALUE / 2
    private var streak = 0

    /** Whether to look at a frame that arrived [atMs]. */
    fun look(atMs: Long): Boolean {
        if (atMs - lastLook < intervalMs || atMs - lastFired < cooldownMs) return false
        lastLook = atMs
        return true
    }

    /** What a looked-at frame found; true when it is a wake. */
    fun found(faces: Int, atMs: Long): Boolean {
        streak = if (faces > 0) streak + 1 else 0
        if (streak < needed) return false
        streak = 0
        lastFired = atMs
        return true
    }

    /** Watching started again: an old half-streak is not evidence. */
    fun reset() { streak = 0 }
}

/**
 * A camera frame's luminance as a small gray RGB_565 picture the size the legacy
 * face detector wants: shrunk by a whole factor so its long side is at most
 * [maxSide], turned upright by [rotation] degrees clockwise, and an even width
 * (android.media.FaceDetector refuses an odd one). Gray is enough to find a face,
 * and the copy never leaves memory.
 */
object FaceFrame {
    class Picture(val width: Int, val height: Int, val pixels: ShortArray)

    fun step(width: Int, height: Int, maxSide: Int): Int {
        val long = maxOf(width, height)
        return ((long + maxSide - 1) / maxSide).coerceAtLeast(1)
    }

    fun picture(luma: ByteArray, width: Int, height: Int, rowStride: Int, rotation: Int, maxSide: Int = 480): Picture {
        val s = step(width, height, maxSide)
        val sw = width / s
        val sh = height / s
        val turned = rotation == 90 || rotation == 270
        val outW0 = if (turned) sh else sw
        val outH = if (turned) sw else sh
        val outW = outW0 and 1.inv() // even
        val px = ShortArray(outW * outH)
        for (oy in 0 until outH) for (ox in 0 until outW) {
            // Where (ox, oy) of the upright picture comes from in the shrunk frame.
            val (x, y) = when (rotation) {
                90 -> Pair(oy, sh - 1 - ox)
                180 -> Pair(sw - 1 - ox, sh - 1 - oy)
                270 -> Pair(sw - 1 - oy, ox)
                else -> Pair(ox, oy)
            }
            val g = luma[(y * s) * rowStride + x * s].toInt() and 0xff
            px[oy * outW + ox] = grey565(g)
        }
        return Picture(outW, outH, px)
    }

    fun grey565(g: Int): Short = (((g shr 3) shl 11) or ((g shr 2) shl 5) or (g shr 3)).toShort()

    /**
     * Degrees to turn a front-camera frame clockwise so faces stand upright on this
     * display (CameraX's relative rotation for a front lens: sensor + display).
     */
    fun rotation(sensorOrientation: Int, displayRotationDegrees: Int): Int =
        ((sensorOrientation + displayRotationDegrees) % 360 + 360) % 360 / 90 * 90
}

/** When the page may be nudged against burn-in: lit, showing, and nobody's finger on it. */
object BurnInPolicy {
    fun shift(enabled: Boolean, powered: Boolean, blackedOut: Boolean, msSinceTouch: Long): Boolean =
        enabled && powered && !blackedOut && msSinceTouch >= QUIET_MS

    /** A page that moves under a finger is a missed tap: a minute without one first. */
    const val QUIET_MS = 60_000L
}

/**
 * Where the page sits, one pixel at a time: every point of the square [-px, px]² in
 * a snake (each step one pixel from the last), then back the same way, so no edge is
 * ever more than [px] from where it belongs and no step is a jump anyone sees.
 */
class PixelShift(private val px: Int) {
    private val path: List<Pair<Int, Int>> = buildList {
        for ((row, y) in (-px..px).withIndex()) {
            val xs = if (row % 2 == 0) (-px..px) else (px downTo -px)
            for (x in xs) add(Pair(x, y))
        }
    }
    private var i = path.indexOf(Pair(0, 0))
    private var dir = 1

    val offset: Pair<Int, Int> get() = path[i]

    fun next(): Pair<Int, Int> {
        if (path.size > 1) {
            if (i + dir !in path.indices) dir = -dir
            i += dir
        }
        return path[i]
    }
}

/**
 * The server's level walked to, not jumped to (the directive's `ramp_ms`, #112): a
 * screen whose brightness follows the room moves a point at a time over the ramp, so a
 * lamp switched on does not make the glass flash. Linear in the level, on the caller's
 * clock; [at] is the level to wear now.
 */
class BrightnessRamp {
    private var from = 0
    private var to = 0
    private var startMs = 0L
    private var durationMs = 0L
    /** Still on its way; false once [at] has given the last level, or after [stop]. */
    var running = false; private set

    fun start(from: Int, to: Int, durationMs: Long, nowMs: Long) {
        this.from = from
        this.to = to
        this.startMs = nowMs
        this.durationMs = durationMs
        running = from != to && durationMs > 0
    }

    fun stop() { running = false }

    fun at(nowMs: Long): Int {
        if (!running) return to
        val t = ((nowMs - startMs).toDouble() / durationMs).coerceIn(0.0, 1.0)
        if (t >= 1.0) running = false
        return (from + (to - from) * t).roundToInt()
    }
}

/**
 * Brightness from the light sensor, under the server's word. The server's brightness
 * (day, or the night level when it dims) is the ceiling; a dark room takes the screen
 * down to [floor] of it, a lit one ([fullLux] and up) to all of it, on a log curve
 * (the eye's). The night face stays at the floor whatever the room.
 *
 * No flicker: the reading is smoothed over [tauMs], a new level is taken only when it
 * differs from the one in use by [deadband] of the range, and the glass walks to it
 * at most [stepPerTick] points per tick. A new ceiling from the server applies at once.
 */
class AutoBrightness(
    private val floor: Double = 0.25,
    private val fullLux: Double = 300.0,
    private val tauMs: Long = 4_000,
    private val deadband: Double = 0.08,
    private val stepPerTick: Int = 3,
) {
    private var smoothed: Double? = null
    private var lastSampleAt = 0L
    /** The fraction of the ceiling in use (after the deadband). */
    var fraction: Double = 1.0; private set
    /** What is on the glass now; null before the first step. */
    var shown: Int? = null; private set
    private var lastCap: Int? = null
    private var lastNight = false

    val lux: Double? get() = smoothed?.let { Math.pow(10.0, it) - 1 }

    fun curve(lux: Double): Double {
        val t = (log10(1 + lux.coerceAtLeast(0.0)) / log10(1 + fullLux)).coerceIn(0.0, 1.0)
        return floor + (1 - floor) * t
    }

    fun sample(lux: Float, atMs: Long) {
        val v = log10(1 + lux.toDouble().coerceAtLeast(0.0))
        val s = smoothed
        smoothed = if (s == null) v else {
            val a = 1 - exp(-(atMs - lastSampleAt).coerceAtLeast(0).toDouble() / tauMs)
            s + a * (v - s)
        }
        lastSampleAt = atMs
        val want = curve(this.lux ?: 0.0)
        if (s == null || abs(want - fraction) >= deadband) fraction = want
    }

    /** What the glass should show now under [cap]. */
    fun step(cap: Int, night: Boolean): Int {
        val c = cap.coerceIn(1, 100)
        val f = if (night) floor else fraction
        val target = (c * f).roundToInt().coerceIn(1, c)
        val now = shown
        val next = when {
            now == null || c != lastCap || night != lastNight || smoothed == null -> target
            abs(target - now) <= stepPerTick -> target
            target > now -> now + stepPerTick
            else -> now - stepPerTick
        }
        lastCap = c
        lastNight = night
        shown = next
        return next
    }
}
