package app.homeframe.tablet

import kotlin.math.abs

/**
 * Motion from the front camera's frames, for `binary_sensor.<tablet>_motion` (docs/
 * TABLET-APP.md, "Motion sensor"). The frames are the ones the camera is already taking
 * for face wake or the security-camera stream ([FaceSense]); only the motion sensor
 * setting opens the camera for motion alone ([MotionPolicy]).
 *
 * Frame differencing on a coarse grid: the luminance plane is averaged into
 * [cols]×[rows] cells (every [step]th pixel each way), each cell is compared with the
 * same cell of the last frame looked at, and a frame "moves" when at least [minCells]
 * cells changed by [cellDelta] levels or more. The whole picture's mean is taken out of
 * both first, so the camera's auto exposure, or a lamp switched on, moving every cell
 * alike is not motion. A frame more than [maxGapMs] after the last is a new baseline:
 * the camera was closed in between, and the room it saw then is not evidence.
 *
 * Nothing is kept but the last frame's cell averages: a few hundred numbers, no picture.
 */
class MotionDetector(
    private val cols: Int = 16,
    private val rows: Int = 12,
    private val step: Int = 4,
    private val cellDelta: Int = 14,
    private val minCells: Int = 3,
    private val maxGapMs: Long = 3_000,
) {
    private var previous: IntArray? = null
    private var previousMean = 0
    private var lastAt = Long.MIN_VALUE / 2
    private var lastSize = 0 to 0

    /** Whether this frame moved against the last one; the first frame of a run never does. */
    fun frame(luma: ByteArray, width: Int, height: Int, rowStride: Int, atMs: Long): Boolean {
        if (width < cols || height < rows || rowStride < width || luma.size < rowStride * (height - 1) + width) return false
        val cells = cells(luma, width, height, rowStride)
        val mean = cells.sum() / cells.size
        val before = previous
        val fresh = before == null || atMs - lastAt > maxGapMs || lastSize != (width to height)
        previous = cells
        lastAt = atMs
        lastSize = width to height
        val beforeMean = previousMean
        previousMean = mean
        if (fresh) return false
        var changed = 0
        for (i in cells.indices) {
            if (abs((cells[i] - mean) - (before!![i] - beforeMean)) >= cellDelta) changed++
        }
        return changed >= minCells
    }

    /** Start over: the next frame is a baseline. */
    fun reset() { previous = null }

    private fun cells(luma: ByteArray, width: Int, height: Int, rowStride: Int): IntArray {
        val out = IntArray(cols * rows)
        val cw = width / cols
        val ch = height / rows
        for (r in 0 until rows) for (c in 0 until cols) {
            var sum = 0
            var n = 0
            var y = r * ch
            while (y < (r + 1) * ch) {
                var x = c * cw
                val row = y * rowStride
                while (x < (c + 1) * cw) {
                    sum += luma[row + x].toInt() and 0xFF
                    n++
                    x += step
                }
                y += step
            }
            out[r * cols + c] = if (n == 0) 0 else sum / n
        }
        return out
    }
}

/**
 * Moving frames into a motion sensor that does not flicker. On after [needed] moving
 * frames in a row (one odd frame, a flicker or a car's lights across the ceiling, is not
 * a person); off once nothing has moved for [holdMs], frames or not (the camera may have
 * closed: [tick] ends it). Each method answers the new state when it changed, else null,
 * so only changes are sent to the server.
 */
class MotionDebounce(private val needed: Int = 2, private val holdMs: Long = 30_000) {
    var on = false; private set
    private var streak = 0
    private var lastMoved = Long.MIN_VALUE / 2

    fun frame(moving: Boolean, atMs: Long): Boolean? {
        streak = if (moving) streak + 1 else 0
        if (streak >= needed) {
            lastMoved = atMs
            if (!on) { on = true; return true }
            return null
        }
        return tick(atMs)
    }

    fun tick(atMs: Long): Boolean? {
        if (on && atMs - lastMoved >= holdMs) {
            on = false
            streak = 0
            return false
        }
        return null
    }
}

/** When the motion sensor may open the camera itself, and whose frames it reads. */
object MotionPolicy {
    /**
     * The motion sensor setting opens the front camera only when nothing else has it,
     * under the stream's own guards: not while hot, and not unplugged when the camera is
     * set to run only plugged in.
     */
    fun ownCamera(cfg: CameraConfig?, plugged: Boolean?, hot: Boolean, hasPermission: Boolean): Boolean =
        cfg != null && cfg.motionSensor && !hot && hasPermission && (!cfg.onlyWhenPlugged || plugged == true)

    /** `motion_source` in the report: the stream's frames, face wake's camera, or the sensor's own. */
    fun source(streamTap: Boolean, ownOpen: Boolean, faceWatching: Boolean): String? = when {
        streamTap -> "stream"
        ownOpen && faceWatching -> "face_wake"
        ownOpen -> "motion_sensor"
        else -> null
    }
}
