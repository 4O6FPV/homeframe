package app.homeframe.tablet

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * People and dogs in front of the tablet, counted on the tablet (docs/TABLET-APP.md,
 * "Presence"): the front camera's frames through an on-device object detector
 * ([PresenceSense]), and only the counts, the room's darkness and a time reach the
 * server. No frame, crop or embedding leaves the tablet or is stored.
 *
 * This file is the pure part: the served setting, the counting, the window, the
 * report and the frame conversion, all tested on the JVM.
 */

/** `presence` in the agent config and heartbeat reply. Off until the server says. */
data class PresenceConfig(val enabled: Boolean = false, val fps: Double = DEFAULT_FPS) {
    /** Milliseconds between looked-at frames. */
    val intervalMs: Long get() = (1000.0 / fps).toLong()

    companion object {
        const val DEFAULT_FPS = 1.0
        const val MIN_FPS = 0.1
        const val MAX_FPS = 5.0

        /** The served object; anything missing or out of range is the default. */
        fun from(o: JsonObject): PresenceConfig = PresenceConfig(
            enabled = o.bool("enabled") ?: false,
            fps = o.num("fps")?.takeIf { it.isFinite() && it in MIN_FPS..MAX_FPS } ?: DEFAULT_FPS,
        )
    }
}

/**
 * When presence may look: the setting on, the kiosk in front, the camera allowed and
 * not too hot. The kiosk also rests it in the dark ([DarkPause]).
 */
object PresencePolicy {
    fun run(cfg: PresenceConfig, foreground: Boolean, hasPermission: Boolean, hot: Boolean): Boolean =
        cfg.enabled && foreground && hasPermission && !hot
}

/**
 * Presence rests in the dark: in a dark room with the screen
 * asleep the detector sees nothing worth counting (its counts flap 0-1 on noise) and
 * costs a core's worth of camera and inference all night. So it counts only while the
 * room is lit or the screen is awake, and is [paused] otherwise; a paused tablet
 * reports `presence_paused: "dark"`, which the server reads as unknown, never as an
 * empty room.
 *
 * Lit and dark are the light sensor's (smoothed) lux with hysteresis: dark at or under
 * [darkLux] for [pauseAfterMs] pauses it; [litLux] or more, or the screen waking,
 * resumes it at once; in between it stays as it is. No light sensor (or no reading
 * yet) never pauses: without a way to tell, it counts as before.
 */
class DarkPause(
    private val darkLux: Double = DARK_LUX,
    private val litLux: Double = LIT_LUX,
    private val pauseAfterMs: Long = PAUSE_AFTER_MS,
) {
    /** Resting in the dark now. */
    var paused = false; private set
    private var darkSince: Long? = null

    /** The room's [lux] (null: unknown) and whether the screen is awake, at [atMs]; returns [paused]. */
    fun update(lux: Double?, screenAwake: Boolean, atMs: Long): Boolean {
        when {
            screenAwake || lux == null || lux >= litLux -> { darkSince = null; paused = false }
            lux <= darkLux -> {
                val since = darkSince ?: atMs.also { darkSince = it }
                if (atMs - since >= pauseAfterMs) paused = true
            }
            // Between the two: as it was, and the dark has to start again from here.
            else -> darkSince = null
        }
        return paused
    }

    companion object {
        /** A bedroom with the lights out (a lamp at the bedside is tens of lux, a lit room hundreds). */
        const val DARK_LUX = 5.0
        const val LIT_LUX = 15.0
        /** Lights out and the screen asleep for a minute: a light switched off and on again does not flap it. */
        const val PAUSE_AFTER_MS = 60_000L
        /** `presence_paused` in the report. */
        const val REASON = "dark"
    }
}

/** What one frame's detections count as: COCO `person` and `dog` at [MIN_SCORE] or more. */
object PresenceCount {
    const val MIN_SCORE = 0.5f
    const val PERSON = "person"
    const val DOG = "dog"

    /** (people, dogs) from each detection's best (label, score). */
    fun count(detections: List<Pair<String, Float>>): Pair<Int, Int> {
        var people = 0
        var dogs = 0
        for ((label, score) in detections) {
            if (score < MIN_SCORE) continue
            when (label.lowercase()) {
                PERSON -> people++
                DOG -> dogs++
            }
        }
        return people to dogs
    }
}

/** `presence` in the agent report (the shared contract): counts, darkness 0..1, when, frames a second. */
data class PresenceReport(val people: Int, val dogs: Int, val light: Double?, val at: Long, val fps: Double) {
    fun toJson(): JsonObject = buildJsonObject {
        put("people", people.coerceAtLeast(0))
        put("dogs", dogs.coerceAtLeast(0))
        put("light", light?.let { Math.round(it.coerceIn(0.0, 1.0) * 1000) / 1000.0 })
        put("at", at)
        put("fps", Math.round(fps * 100) / 100.0)
    }
}

/**
 * The counts over the last [windowMs]: the most people and the most dogs any looked-at
 * frame in it saw (one frame where a person turned away is not an empty room). Each
 * [frame] answers whether the counts changed enough to tell the server before the next
 * heartbeat: they differ from what was last told, and [minGapMs] has passed since (a
 * count flickering 1-2-1 is one early report every few seconds at most, not one a
 * frame; a change held back is told by the next frame after the gap, or by the
 * heartbeat). [report] is null once no frame has been looked at for [windowMs]: a
 * camera that stopped is not an empty room.
 *
 * Times are elapsed-realtime milliseconds except `wallMs` (the report's `at`).
 */
class PresenceWindow(private val windowMs: Long = 10_000, private val minGapMs: Long = 5_000) {
    private class Sample(val atMs: Long, val people: Int, val dogs: Int)

    private val samples = ArrayDeque<Sample>()
    private var light: Double? = null
    private var wallAt = 0L
    private var told: Pair<Int, Int>? = null
    private var toldAt = Long.MIN_VALUE / 2

    @Synchronized
    fun frame(people: Int, dogs: Int, light: Double?, atMs: Long, wallMs: Long): Boolean {
        samples.addLast(Sample(atMs, people, dogs))
        prune(atMs)
        this.light = light
        wallAt = wallMs
        val now = counts()
        if (now == told || atMs - toldAt < minGapMs) return false
        // The very first counts go out with the next heartbeat; only a change is early.
        val first = told == null
        told = now
        toldAt = atMs
        return !first
    }

    @Synchronized
    fun report(atMs: Long, fallbackFps: Double): PresenceReport? {
        val last = samples.lastOrNull() ?: return null
        if (atMs - last.atMs > windowMs) return null
        prune(atMs)
        val (people, dogs) = counts()
        return PresenceReport(people, dogs, light, wallAt, measuredFps() ?: fallbackFps)
    }

    /** Forget everything: presence stopped, and what it saw is no longer the room. */
    @Synchronized
    fun reset() {
        samples.clear()
        light = null
        told = null
        toldAt = Long.MIN_VALUE / 2
    }

    private fun prune(atMs: Long) {
        while (samples.size > 1 && atMs - samples.first().atMs > windowMs) samples.removeFirst()
    }

    private fun counts(): Pair<Int, Int> = (samples.maxOfOrNull { it.people } ?: 0) to (samples.maxOfOrNull { it.dogs } ?: 0)

    /** Frames looked at a second over the window, once there are two; a slow tablet shows here. */
    private fun measuredFps(): Double? {
        if (samples.size < 2) return null
        val span = samples.last().atMs - samples.first().atMs
        return if (span <= 0) null else (samples.size - 1) * 1000.0 / span
    }
}

/**
 * A camera frame (YUV 4:2:0, any plane strides) as a small upright ARGB picture for the
 * detector, and the frame's mean luma (0..1, the darkness hint). The picture is shrunk
 * by a whole step so its long side is at most [maxSide] (the detector's input is
 * 320×320), and turned [rotation] degrees clockwise as [FaceFrame.picture] turns it.
 */
object PresenceFrame {
    class Rgb(val width: Int, val height: Int, val pixels: IntArray, val luma: Double)

    fun rgb(
        y: ByteArray, yRowStride: Int,
        u: ByteArray, v: ByteArray, uvRowStride: Int, uvPixelStride: Int,
        width: Int, height: Int, rotation: Int, maxSide: Int = 320,
    ): Rgb? {
        if (width < 2 || height < 2 || yRowStride < width) return null
        if (y.size < yRowStride * (height - 1) + width) return null
        val uvLast = uvRowStride * ((height - 1) / 2) + ((width - 1) / 2) * uvPixelStride
        if (u.size <= uvLast || v.size <= uvLast) return null
        val s = FaceFrame.step(width, height, maxSide)
        val sw = width / s
        val sh = height / s
        val turned = rotation == 90 || rotation == 270
        val outW = if (turned) sh else sw
        val outH = if (turned) sw else sh
        val px = IntArray(outW * outH)
        var lumaSum = 0L
        for (oy in 0 until outH) for (ox in 0 until outW) {
            val (x, yy) = when (rotation) {
                90 -> Pair(oy, sh - 1 - ox)
                180 -> Pair(sw - 1 - ox, sh - 1 - oy)
                270 -> Pair(sw - 1 - oy, ox)
                else -> Pair(ox, oy)
            }
            val fx = x * s
            val fy = yy * s
            val l = y[fy * yRowStride + fx].toInt() and 0xff
            val uvi = (fy / 2) * uvRowStride + (fx / 2) * uvPixelStride
            px[oy * outW + ox] = argb(l, (u[uvi].toInt() and 0xff) - 128, (v[uvi].toInt() and 0xff) - 128)
            lumaSum += l
        }
        return Rgb(outW, outH, px, lumaSum / (outW * outH * 255.0))
    }

    /** BT.601 video range: one luma and its chroma (centered on 0) as opaque ARGB. */
    fun argb(luma: Int, u: Int, v: Int): Int {
        val c = (luma - 16).coerceAtLeast(0) * 1192
        val r = ((c + 1634 * v + 512) shr 10).coerceIn(0, 255)
        val g = ((c - 833 * v - 400 * u + 512) shr 10).coerceIn(0, 255)
        val b = ((c + 2066 * u + 512) shr 10).coerceIn(0, 255)
        return (0xff shl 24) or (r shl 16) or (g shl 8) or b
    }
}
