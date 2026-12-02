package app.homeframe.tv

import app.homeframe.tv.ScreenCommands.Gate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ScreenCommandsTest {
    private val now = 1_800_000_000_000L
    private val min = 60_000L

    @Test fun theBriefPausesAVideoLeftOnOvernight() {
        // 2026-12-02: YouTube playing since 22:01, nobody near the remote, 06:00 brief held back
        assertEquals(Gate.PAUSE_THEN_RUN,
            ScreenCommands.gate("show_morning", mapOf("minutes" to 200), playing = true, lastKeyAt = now - 8 * 60 * min, now = now))
    }

    @Test fun theBriefWaitsForSomebodyWatching() {
        assertEquals(Gate.HOLD, ScreenCommands.gate("show_morning", emptyMap(), true, now - 5 * min, now))
        assertEquals(Gate.HOLD, ScreenCommands.gate("show_morning", emptyMap(), true, now - ScreenCommands.UNATTENDED_MS + 1, now))
        assertEquals(Gate.PAUSE_THEN_RUN, ScreenCommands.gate("show_morning", emptyMap(), true, now - ScreenCommands.UNATTENDED_MS, now))
    }

    @Test fun noKeySeenSinceTheAppStartedCountsAsNobodyWatching() {
        assertEquals(Gate.PAUSE_THEN_RUN, ScreenCommands.gate("show_morning", emptyMap(), true, 0L, now))
    }

    @Test fun theCommandMaySayHowLongIsUnattended() {
        val data = mapOf("unattended_minutes" to 5L)
        assertEquals(Gate.PAUSE_THEN_RUN, ScreenCommands.gate("show_morning", data, true, now - 6 * min, now))
        assertEquals(Gate.HOLD, ScreenCommands.gate("show_morning", data, true, now - 4 * min, now))
        assertEquals(Gate.HOLD, ScreenCommands.gate("show_morning", mapOf("unattended_minutes" to "45"), true, now - 40 * min, now))
        assertEquals(ScreenCommands.UNATTENDED_MS, ScreenCommands.unattendedMs(mapOf("unattended_minutes" to "x")))
    }

    @Test fun otherScreenTakeoversStillWaitForWhatPlays() {
        for (a in listOf("go_home", "show_night", "show_weather", "start_screensaver"))
            assertEquals(a, Gate.HOLD, ScreenCommands.gate(a, emptyMap(), true, 0L, now))
    }

    @Test fun forceNothingPlayingAndAskedForThingsRunAtOnce() {
        assertEquals(Gate.RUN, ScreenCommands.gate("show_morning", mapOf("force" to true), true, now, now))
        assertEquals(Gate.RUN, ScreenCommands.gate("show_night", mapOf("force" to "true"), true, now, now))
        assertEquals(Gate.RUN, ScreenCommands.gate("show_morning", emptyMap(), false, now, now))
        for (a in listOf("show_alert", "show_camera", "show_cameras", "open_app", "search"))
            assertEquals(a, Gate.RUN, ScreenCommands.gate(a, emptyMap(), true, now, now))
    }

    @Test fun eachScreenCommandNamesTheActivityThatMustBeInFront() {
        assertEquals("HomeActivity", ScreenCommands.expectedActivity("show_morning"))
        assertEquals("HomeActivity", ScreenCommands.expectedActivity("go_home"))
        assertEquals("CamerasActivity", ScreenCommands.expectedActivity("show_camera"))
        assertEquals("SlideshowActivity", ScreenCommands.expectedActivity("start_screensaver"))
        assertNull(ScreenCommands.expectedActivity("show_alert"))
        assertNull(ScreenCommands.expectedActivity("open_app"))
        assertEquals("morning", ScreenCommands.screenFor("show_morning"))
        assertNull(ScreenCommands.screenFor("go_home"))
    }

    @Test fun aHeldCommandSaysWhy() {
        assertEquals("com.example.video is playing", ScreenCommands.heldWhy("com.example.video", 0L, now))
        assertEquals("com.example.video is playing; remote used 3 min ago",
            ScreenCommands.heldWhy("com.example.video", now - 3 * min - 5_000, now))
    }
}
