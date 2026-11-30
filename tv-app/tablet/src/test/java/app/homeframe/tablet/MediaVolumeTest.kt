package app.homeframe.tablet

import org.junit.Assert.assertEquals
import org.junit.Test

class MediaVolumeTest {
    @Test fun a_percent_is_the_nearest_step() {
        assertEquals(0, AlarmVolumeRule.steps(0, 15))
        assertEquals(6, AlarmVolumeRule.steps(40, 15))
        assertEquals(15, AlarmVolumeRule.steps(150, 15))
    }

    @Test fun a_ringing_alarm_gets_the_whole_stream_and_gives_it_back() {
        // Turned down for the night, then an alarm rings: full, the level kept.
        val up = AlarmVolumeRule.next(ringing = true, current = 3, max = 15, saved = null, raised = null)
        assertEquals(AlarmVolumeRule.Plan(15, 3, 15), up)
        // Still ringing: nothing more.
        assertEquals(AlarmVolumeRule.Plan(null, 3, 15), AlarmVolumeRule.next(true, 15, 15, 3, 15))
        // Dismissed: back to 3.
        assertEquals(AlarmVolumeRule.Plan(3, null, null), AlarmVolumeRule.next(false, 15, 15, 3, 15))
    }

    @Test fun a_person_who_changed_it_mid_ring_is_left_alone_and_full_is_not_touched() {
        assertEquals(AlarmVolumeRule.Plan(null, null, null), AlarmVolumeRule.next(false, 8, 15, 3, 15))
        assertEquals(AlarmVolumeRule.Plan(null, null, null), AlarmVolumeRule.next(true, 15, 15, null, null))
    }

    @Test fun the_volume_directive_is_read() {
        val d = Directive.parse("""{"type":"volume","percent":35}""")
        assertEquals(Directive.Volume(35), d)
    }
}
