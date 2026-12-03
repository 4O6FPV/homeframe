package app.homeframe.tablet.speaker

import kotlin.math.abs
import kotlin.math.roundToLong

/**
 * The audio waiting to be played, on the server's timeline, and where the output is in
 * it: the player's half of Sendspin's "Playback synchronization", without Android.
 *
 * Positions are frames since [base] (the stream's first chunk), so timestamps of any
 * size stay exact. The output asks for blocks with the frame the server's clock says
 * it should be playing ([render]'s `want`); this keeps its own cursor and corrects it
 * the way the spec suggests: a frame or two dropped or repeated per block while the error is
 * small (inaudible, at most 0.42% speed at 10 ms blocks), a jump when it is large or
 * playback starts.
 */
class PcmTimeline(
    val format: PcmFormat = PcmFormat(),
    /** Within this many frames, nothing is corrected (AudioTimestamp's jitter). */
    private val deadbandFrames: Double = format.sampleRate * 0.0004,
    /** Beyond this, the cursor jumps instead of easing back. */
    private val snapFrames: Double = format.sampleRate * 0.03,
    /** Told of each jump and underrun (frames), for the logs. */
    private val event: (String) -> Unit = {},
) {
    private class Chunk(val start: Long, val samples: ShortArray, val frames: Int) {
        val end: Long get() = start + frames
    }

    private val ch = format.channels
    private val rate = format.sampleRate
    private val chunks = ArrayDeque<Chunk>()
    private var base: Long? = null
    /** The next frame to play; null until playback (re)starts. */
    private var cursor: Long? = null

    /** What the last [render] did, for the tests and the logs. */
    var corrections = 0L; private set
    var snaps = 0L; private set
    var underruns = 0L; private set
    /** Frames taken in, and the output's error against the clock at the last block (frames; + is early). */
    var received = 0L; private set
    var lastError = 0.0; private set

    @Synchronized
    fun bufferedFrames(): Long = chunks.sumOf { it.frames.toLong() }

    private fun frameOf(serverUs: Long): Long = ((serverUs - base!!) * rate.toDouble() / 1_000_000.0).roundToLong()

    /** Frames since [base] for a server time, as a fraction. */
    @Synchronized
    fun position(serverUs: Long): Double? = base?.let { (serverUs - it) * rate.toDouble() / 1_000_000.0 }

    /** One chunk of little-endian PCM16; [serverUs] is when its first frame plays. */
    @Synchronized
    fun add(serverUs: Long, data: ByteArray, offset: Int, length: Int) {
        val frames = length / format.bytesPerFrame
        if (frames <= 0) return
        if (base == null) base = serverUs
        var start = frameOf(serverUs)
        val last = chunks.lastOrNull()
        // Timestamps in microseconds round: a chunk a frame off the last one's end follows it.
        if (last != null && abs(start - last.end) <= 1) start = last.end
        val samples = ShortArray(frames * ch)
        var i = offset
        for (s in samples.indices) {
            samples[s] = ((data[i].toInt() and 0xFF) or (data[i + 1].toInt() shl 8)).toShort()
            i += 2
        }
        var chunk = Chunk(start, samples, frames)
        // Overlapping what is queued (a resend after a clear from a timestamp): keep the new tail only.
        if (last != null && chunk.start < last.end) {
            val skip = (last.end - chunk.start).toInt()
            if (skip >= chunk.frames) return
            chunk = Chunk(last.end, samples.copyOfRange(skip * ch, samples.size), frames - skip)
        }
        chunks.addLast(chunk)
        received += chunk.frames
    }

    /** `stream/clear`: everything, or only what plays at or after [fromServerUs]. */
    @Synchronized
    fun clear(fromServerUs: Long?) {
        if (fromServerUs == null || base == null) {
            chunks.clear()
            cursor = null
            base = null
            return
        }
        val from = frameOf(fromServerUs)
        while (chunks.isNotEmpty() && chunks.last().start >= from) chunks.removeLast()
        val last = chunks.lastOrNull() ?: return
        if (last.end > from) {
            chunks.removeLast()
            chunks.addLast(Chunk(last.start, last.samples.copyOfRange(0, ((from - last.start) * ch).toInt()), (from - last.start).toInt()))
        }
    }

    /**
     * Fills [out] with [frames] frames for an output whose first frame plays when the
     * server's timeline is at [want] (frames since the stream's start; null: the clock
     * is not known yet, so silence). Returns whether any audio was in it.
     */
    @Synchronized
    fun render(out: ShortArray, frames: Int, want: Double?): Boolean {
        java.util.Arrays.fill(out, 0, frames * ch, 0)
        if (want == null || base == null) return false
        var known = cursor
        if (known != null && abs(known - want) > snapFrames) {
            event("jump: cursor %d want %.1f queued %s".format(known, want, span()))
            known = null
            cursor = null
            snaps++
        }
        var at = 0
        var dup = 0
        var c: Long
        if (known == null) {
            val first = chunks.firstOrNull() ?: return false
            val target = want.roundToLong()
            if (first.start >= target + frames) return false // not yet
            if (first.start > target) {
                at = (first.start - target).toInt() // silence until it starts
                c = first.start
            } else {
                c = target // late audio before it is dropped
            }
        } else {
            c = known
            val err = c - want // positive: the output is ahead of the server's clock
            lastError = err
            // One frame a block, two while the error is over 2 ms: at most 0.42% speed at 10 ms
            // blocks, under the spec's 0.5%, and back within a millisecond in seconds.
            val step = if (abs(err) > format.sampleRate * 0.002 && frames >= 400) 2 else 1
            if (err > deadbandFrames) { dup = step; corrections++ } else if (err < -deadbandFrames) { c += step; corrections++ }
        }
        dropBefore(c)
        var any = false
        repeat(dup) {
            // The frame at the cursor plays again: the output waits a frame.
            any = copyFrame(c, out, at) || any
            at++
        }
        var idx = 0
        while (at < frames) {
            while (idx < chunks.size && chunks[idx].end <= c) idx++
            if (idx >= chunks.size) {
                // Nothing left: an underrun. Playback starts again, in sync, from the next data.
                event("underrun: cursor %d want %.1f".format(c, want))
                underruns++
                cursor = null
                return any
            }
            val chunk = chunks[idx]
            if (chunk.start > c) { // a gap in the stream: silence
                val n = minOf((frames - at).toLong(), chunk.start - c).toInt()
                at += n
                c += n
                continue
            }
            val n = minOf((frames - at).toLong(), chunk.end - c).toInt()
            System.arraycopy(chunk.samples, ((c - chunk.start) * ch).toInt(), out, at * ch, n * ch)
            any = true
            at += n
            c += n
        }
        cursor = c
        dropBefore(c)
        return any
    }

    private fun copyFrame(frame: Long, out: ShortArray, at: Int): Boolean {
        val chunk = chunks.firstOrNull { frame >= it.start && frame < it.end } ?: return false
        System.arraycopy(chunk.samples, ((frame - chunk.start) * ch).toInt(), out, at * ch, ch)
        return true
    }

    private fun span(): String = if (chunks.isEmpty()) "none" else "${chunks.first().start}..${chunks.last().end}"

    private fun dropBefore(frame: Long) {
        while (chunks.isNotEmpty() && chunks.first().end <= frame) chunks.removeFirst()
    }
}
