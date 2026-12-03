package app.homeframe.tablet.speaker

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTimestamp
import android.media.AudioTrack
import android.os.Process
import android.util.Log
import kotlin.math.abs
import kotlin.math.pow

/**
 * Plays a Sendspin stream in sync: an [AudioTrack] on the media stream, fed in 10 ms
 * blocks from a [PcmTimeline], each block asked for at the server time it will be heard
 * (the track's [AudioTimestamp] says when a written frame leaves the speaker, the
 * session's [ClockMap] turns that into the server's clock).
 *
 * Its loudness: the server's player volume as the spec's curve (`(v/100)^1.5`), under
 * the tablet's media stream, times [focus] (ducked or silenced while something else
 * on the tablet speaks: [SpeakerFocus]). Changes ramp over a block, so nothing clicks.
 */
class SyncAudio(
    private val clock: () -> ClockMap?,
    private val outputDelayMs: () -> Int,
    private val focus: () -> Float,
) : PlayerSink {
    private val tag = "HfSpeaker"
    @Volatile private var timeline: PcmTimeline? = null
    @Volatile private var thread: Thread? = null
    @Volatile private var running = false
    @Volatile private var gain = 1f
    @Volatile var playing = false; private set

    override fun start(format: PcmFormat) {
        end()
        var told = 0
        val t = PcmTimeline(format, event = { if (told++ < 20) Log.i(tag, it) })
        timeline = t
        running = true
        thread = Thread({ loop(t, format) }, "sendspin-audio").apply { isDaemon = true; start() }
        Log.i(tag, "stream started (${format.sampleRate} Hz, ${format.channels} ch)")
    }

    override fun clear(fromServerUs: Long?) {
        timeline?.clear(fromServerUs)
    }

    override fun end() {
        if (running) Log.i(tag, "stream ended")
        running = false
        thread?.let { if (it !== Thread.currentThread()) it.join(500) }
        thread = null
        timeline = null
        playing = false
    }

    override fun chunk(serverUs: Long, data: ByteArray, offset: Int, length: Int) {
        timeline?.add(serverUs, data, offset, length)
    }

    override fun volume(volume: Int, muted: Boolean) {
        gain = if (muted) 0f else (volume.coerceIn(0, 100) / 100.0).pow(1.5).toFloat()
    }

    private fun loop(t: PcmTimeline, f: PcmFormat) {
        Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
        val mask = if (f.channels == 1) AudioFormat.CHANNEL_OUT_MONO else AudioFormat.CHANNEL_OUT_STEREO
        val min = AudioTrack.getMinBufferSize(f.sampleRate, mask, AudioFormat.ENCODING_PCM_16BIT)
        val track = try {
            AudioTrack.Builder()
                .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
                .setAudioFormat(AudioFormat.Builder().setSampleRate(f.sampleRate).setChannelMask(mask)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
                // About 100 ms: enough against a late scheduler, little to undo after a clear.
                .setBufferSizeInBytes(maxOf(min * 2, f.sampleRate / 10 * f.bytesPerFrame))
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build()
        } catch (e: Exception) {
            Log.w(tag, "no audio track (${e.javaClass.simpleName})")
            return
        }
        val block = f.sampleRate / 100
        val out = ShortArray(block * f.channels)
        val ts = AudioTimestamp()
        var written = 0L
        var applied = 0f
        // When frame 0 played (ns), from the track's timestamps, smoothed; null until two agree.
        var zeroNs: Double? = null
        var lastZero = Double.NaN
        var statsAt = System.nanoTime()
        try {
            track.play()
            while (running) {
                // When the next frame written will be heard: from when frame 0 was, by the
                // track's own timestamps. Nothing plays until two of them agree (the first
                // ones after a start are rough), so playback starts in place, with no jump.
                if (track.getTimestamp(ts) && ts.framePosition > 0) {
                    val zero = ts.nanoTime - ts.framePosition * 1e9 / f.sampleRate
                    val z = zeroNs
                    zeroNs = when {
                        z != null -> z + (zero - z) * 0.05
                        abs(zero - lastZero) < 500_000 -> zero
                        else -> null
                    }
                    lastZero = zero
                }
                val presentNs = zeroNs?.let { (it + written * 1e9 / f.sampleRate).toLong() }
                val map = clock()
                val want = if (map == null || presentNs == null) null
                else t.position(map.serverTime(presentNs / 1000) + outputDelayMs() * 1000L)
                val any = t.render(out, block, want)
                playing = any
                val target = gain * focus()
                if (any) applyGain(out, f.channels, applied, target)
                applied = target
                var off = 0
                while (off < out.size && running) {
                    val n = track.write(out, off, out.size - off, AudioTrack.WRITE_BLOCKING)
                    if (n < 0) { Log.w(tag, "audio write failed ($n)"); running = false; break }
                    off += n
                }
                written += block
                if (System.nanoTime() - statsAt > 60_000_000_000L) {
                    statsAt = System.nanoTime()
                    // How it keeps time, for the logs (no content, only counts).
                    Log.i(tag, "sync: audio=$any error=%.2f ms received=%d s buffered=%d ms corrections=%d snaps=%d underruns=%d".format(
                        t.lastError * 1000.0 / f.sampleRate, t.received / f.sampleRate, t.bufferedFrames() * 1000 / f.sampleRate,
                        t.corrections, t.snaps, t.underruns))
                }
            }
        } catch (e: Exception) {
            Log.w(tag, "audio stopped (${e.javaClass.simpleName})")
        } finally {
            runCatching { track.pause(); track.flush(); track.stop() }
            track.release()
            playing = false
        }
    }

    /** Ramps from [from] to [to] across the block. */
    private fun applyGain(buf: ShortArray, ch: Int, from: Float, to: Float) {
        if (from == 1f && to == 1f) return
        val frames = buf.size / ch
        for (i in 0 until frames) {
            val g = from + (to - from) * i / frames
            for (c in 0 until ch) {
                val k = i * ch + c
                buf[k] = (buf[k] * g).toInt().coerceIn(Short.MIN_VALUE.toInt(), Short.MAX_VALUE.toInt()).toShort()
            }
        }
    }
}
