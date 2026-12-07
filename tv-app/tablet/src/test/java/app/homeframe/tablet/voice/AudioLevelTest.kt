package app.homeframe.tablet.voice

import com.google.protobuf.ByteString
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AudioLevelTest {
    private fun pcm(vararg samples: Int) = ByteString.copyFrom(ByteArray(samples.size * 2).also { b ->
        samples.forEachIndexed { i, s -> b[2 * i] = (s and 0xFF).toByte(); b[2 * i + 1] = (s shr 8).toByte() }
    })

    @Test
    fun peak_is_the_loudest_sample_either_sign() {
        assertEquals(0, AudioLevel.peakOf(pcm(0, 0, 0)))
        assertEquals(1200, AudioLevel.peakOf(pcm(5, -1200, 300)))
        assertEquals(32768, AudioLevel.peakOf(pcm(-32768)))
        assertEquals(32767, AudioLevel.peakOf(pcm(32767, 1)))
    }

    @Test
    fun a_run_of_zeros_is_silent_and_no_audio_is_not() {
        val level = AudioLevel()
        assertFalse(level.silent)
        level.add(pcm(0, 0))
        level.add(pcm(0))
        assertTrue(level.silent)
        assertEquals(6L, level.bytes)
        level.add(pcm(0, 40))
        assertFalse(level.silent)
        assertEquals(40, level.peak)
        level.reset()
        assertEquals(0L, level.bytes)
        assertFalse(level.silent)
    }
}
