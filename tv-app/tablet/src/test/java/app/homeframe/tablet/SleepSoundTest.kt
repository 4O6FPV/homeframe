package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SleepSoundTest {
    private fun obj(text: String) = Json.parseToJsonElement(text).jsonObject
    private val t0 = 1_800_000_000_000L

    @Test fun the_served_block_is_read_and_nonsense_is_silence() {
        val c = AgentConfig().merge(obj("""{"sleep_sound":{"playing":true,"sound":"rain-light","volume":35,"until":${t0 + 60_000},"fade_seconds":120}}"""))
        assertEquals(SleepSoundConfig(true, "rain-light", 35, t0 + 60_000, 120), c.sleepSound)
        assertFalse(SleepSoundConfig.from(obj("""{"playing":true,"sound":"../etc"}""")).playing)
        // A reply without the block changes nothing.
        assertEquals(c.sleepSound, c.merge(obj("""{"heartbeat_seconds":30}""")).sleepSound)
    }

    @Test fun it_plays_at_its_volume_and_fades_to_silence_at_its_end() {
        val cfg = SleepSoundConfig(true, "fan", 50, t0 + 120_000, 120)
        assertEquals(0.5f, SleepFade.level(cfg.copy(until = null), t0), 0.0001f)
        assertEquals(0.5f, SleepFade.level(cfg, t0), 0.0001f)
        val mid = SleepFade.level(cfg, t0 + 60_000)
        assertTrue(mid > 0f && mid < 0.5f)
        assertEquals(0f, SleepFade.level(cfg, t0 + 120_000), 0f)
        assertEquals(0f, SleepFade.level(cfg.copy(playing = false), t0), 0f)
    }
}
