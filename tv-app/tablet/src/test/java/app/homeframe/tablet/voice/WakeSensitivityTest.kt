package app.homeframe.tablet.voice

import app.homeframe.tablet.VoiceConfig
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** #275: the admin's wake sensitivity, by the Pi agent's math (agent voice.py `threshold`). */
class WakeSensitivityTest {
    @After fun reset() { WakeSensitivity.level = null }

    @Test
    fun the_threshold_is_the_agents() {
        // The agent's own examples (agent tests/test_voice.py).
        assertEquals(0.7f, WakeSensitivity.threshold(0.85f, "more"))
        assertEquals(0.94f, WakeSensitivity.threshold(0.97f, "more"))
        assertEquals(0.925f, WakeSensitivity.threshold(0.85f, "less"))
        assertEquals(0.4f, WakeSensitivity.threshold(0.85f, "most"))
        // Clamped as the agent clamps.
        assertEquals(0.05f, WakeSensitivity.threshold(0.5f, "most"))
        assertEquals(0.995f, WakeSensitivity.threshold(0.999f, "less"))
        // Standard, or a level this app does not know: the model's own cutoff.
        assertEquals(0.85f, WakeSensitivity.threshold(0.85f, null))
        assertEquals(0.85f, WakeSensitivity.threshold(0.85f, "extreme"))
    }

    @Test
    fun a_change_applies_to_the_next_window_with_no_reload() {
        var level: String? = null
        val window = WakeWindow(cutoff = 0.85f, size = 2) { level }
        assertFalse(window.add(0.75f))
        assertFalse(window.add(0.75f)) // 0.75 is under the model's 0.85
        level = "more"
        assertTrue(window.add(0.75f)) // over 0.70, the same window
        level = null
        assertFalse(window.add(0.75f))
    }

    @Test
    fun the_served_level_reaches_every_wake_window() {
        val window = WakeWindow(cutoff = 0.85f, size = 1)
        assertFalse(window.add(0.8f))
        WakeSensitivity.level = "more"
        assertTrue(window.add(0.8f))
        // A stop word's window ignores it.
        val stop = WakeWindow(cutoff = 0.85f, size = 1) { null }
        assertFalse(stop.add(0.8f))
    }

    @Test
    fun the_config_reads_the_sensitivity() {
        fun from(s: String) = VoiceConfig.from(Json.parseToJsonElement(s).jsonObject)
        assertEquals("most", from("""{"enabled":true,"sensitivity":"most"}""").sensitivity)
        assertNull(from("""{"enabled":true,"sensitivity":null}""").sensitivity)
        assertNull(from("""{"enabled":true}""").sensitivity)
        assertNull(from("""{"enabled":true,"sensitivity":"extreme"}""").sensitivity)
    }
}
