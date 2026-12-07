package app.homeframe.tablet.voice

import com.google.protobuf.ByteString
import kotlin.math.abs
import kotlin.math.max

/**
 * The level of 16-bit little-endian PCM as it is sent: the loudest sample and the byte
 * count, so a run's log says whether Home Assistant was sent sound or silence.
 */
class AudioLevel {
    var bytes = 0L
        private set
    var peak = 0
        private set

    /** Some audio, and every sample of it zero. */
    val silent: Boolean get() = bytes > 0 && peak == 0

    fun add(audio: ByteString) {
        bytes += audio.size()
        peak = max(peak, peakOf(audio))
    }

    fun reset() {
        bytes = 0
        peak = 0
    }

    companion object {
        /** The largest absolute sample (0..32768); an odd trailing byte is ignored. */
        fun peakOf(audio: ByteString): Int {
            var p = 0
            var i = 0
            while (i + 1 < audio.size()) {
                val sample = ((audio.byteAt(i).toInt() and 0xFF) or (audio.byteAt(i + 1).toInt() shl 8)).toShort().toInt()
                p = max(p, abs(sample))
                i += 2
            }
            return p
        }
    }
}
