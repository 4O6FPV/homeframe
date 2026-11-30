package app.homeframe.tablet

import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SoundLevelsTest {
    private fun obj(s: String) = json.parseToJsonElement(s).jsonObject

    @Test fun the_levels_come_with_the_config_and_survive_a_merge_without_them() {
        val c = AgentConfig().merge(obj("""{"volume":{"replies":30,"announcements":70,"calls":150,"alarms":null}}"""))
        assertEquals(SoundLevels(replies = 30, announcements = 70, calls = 100, alarms = null), c.volume)
        // A heartbeat reply says nothing of them: kept.
        assertEquals(c.volume, c.merge(obj("""{"heartbeat_seconds":30}""")).volume)
        assertNull(AgentConfig().volume)
    }

    @Test fun the_directive_carries_the_levels_and_an_older_one_the_stream_alone() {
        val d = Directive.parse("""{"type":"volume","percent":70,"levels":{"replies":30,"announcements":70}}""")
        assertEquals(Directive.Volume(70, SoundLevels(replies = 30, announcements = 70)), d)
        assertEquals(Directive.Volume(35), Directive.parse("""{"type":"volume","percent":35}"""))
        // Levels with no stream to set (nothing known of replies or announcements).
        assertEquals(Directive.Volume(null, SoundLevels(calls = 50)), Directive.parse("""{"type":"volume","levels":{"calls":50}}"""))
        assertEquals(Directive.Ignored("volume"), Directive.parse("""{"type":"volume"}"""))
        val screen = ScreenController { "http://server" }
        assertEquals(listOf(Action.SetVolume(70, SoundLevels(replies = 30, announcements = 70))), screen.handle(d!!))
    }

    @Test fun the_stream_is_the_louder_and_the_quieter_is_turned_down_under_it() {
        val levels = SoundLevels(replies = 30, announcements = 70)
        assertEquals(70, levels.master)
        assertEquals(1f, levels.announcementsGain(), 0f)
        // 30% under 70% on the speaker curve: -36.6 dB against -16.05, about -20.6 dB.
        assertEquals(0.0936f, levels.repliesGain(), 0.001f)
        // Equal levels: both at full gain.
        assertEquals(1f, SoundLevels(replies = 40, announcements = 40).repliesGain(), 0f)
        // Not set: as before levels, and the stream is left alone.
        assertNull(SoundLevels(calls = 20).master)
        assertEquals(1f, SoundLevels().repliesGain(), 0f)
        // Only one set: it is the stream, the other plays at it.
        assertEquals(50, SoundLevels(replies = 50).master)
        assertEquals(1f, SoundLevels(replies = 50).announcementsGain(), 0f)
        // Silence is silence.
        assertEquals(0f, SoundLevels(replies = 0, announcements = 60).repliesGain(), 0f)
        assertEquals(0f, SoundLevels(replies = 0, announcements = 0).announcementsGain(), 0f)
    }

    @Test fun the_gain_follows_the_curve_and_never_rises_as_the_level_falls() {
        assertEquals(0.0, SoundMix.db(100), 1e-9)
        assertEquals(-41.7, SoundMix.db(20), 1e-9)
        assertEquals(-56.2, SoundMix.db(1), 1e-9)
        var last = 1f
        for (level in 100 downTo 0) {
            val g = SoundMix.gain(level, 100)
            assertTrue("$level: $g", g <= last)
            last = g
        }
        assertEquals(0f, last, 0f)
    }

    @Test fun a_call_is_set_in_steps_of_its_stream_and_never_under_its_minimum() {
        assertEquals(4, SoundMix.callSteps(80, 1, 5))
        assertEquals(1, SoundMix.callSteps(0, 1, 5))
        assertEquals(5, SoundMix.callSteps(100, 1, 5))
        assertEquals(0, SoundMix.callSteps(0, 0, 7))
    }

    @Test fun an_alarm_without_a_volume_rings_at_the_screens_level_and_its_own_wins() {
        assertEquals(60, SoundMix.alarmPeak(60, 30))
        assertEquals(30, SoundMix.alarmPeak(null, 30))
        assertEquals(10, SoundMix.alarmPeak(null, 0))
        assertEquals(80, SoundMix.alarmPeak(null, null))
        val ring = AlarmRing.from(obj("""{"id":"a","at":1800000000000}"""))!!
        assertNull(ring.volume)
        assertEquals(ring, AlarmRing.from(ring.toJson()))
    }
}
