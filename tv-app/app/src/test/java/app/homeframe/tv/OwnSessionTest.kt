package app.homeframe.tv

import app.homeframe.tv.OwnPlaybackLogic.STATE_PAUSED
import app.homeframe.tv.OwnPlaybackLogic.STATE_PLAYING
import app.homeframe.tv.OwnPlaybackLogic.STATE_STOPPED
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * What Homeframe's media session says (#107): playing only while it plays media somebody chose,
 * STOPPED (idle to Home Assistant) otherwise, never NONE (which sends HA to the audio log).
 */
class OwnSessionTest {
    private fun music(state: String, inDen: Boolean = true) = MusicSession(active = true, rooms = listOf(
        MusicRoom("den", "Den", inSession = inDen, tv = "tv-den"), MusicRoom("kitchen", "Kitchen", inSession = true)),
        now_playing = MusicNowPlaying(state = state, title = "Song", artist = "Band", album = "Record"))

    @Test fun theValuesAreAndroidsPlaybackStates() {
        assertEquals(android.media.session.PlaybackState.STATE_STOPPED, STATE_STOPPED)
        assertEquals(android.media.session.PlaybackState.STATE_PAUSED, STATE_PAUSED)
        assertEquals(android.media.session.PlaybackState.STATE_PLAYING, STATE_PLAYING)
    }

    @Test fun homePhotosAndNothingAreIdleNotNone() {
        val idle = OwnPlaybackLogic.report(null, "tv-den", musicScreen = false, cameraSound = false)
        assertEquals(STATE_STOPPED, idle.state)
        assertFalse(idle.active)
        assertTrue(idle.state != 0)          // NONE: HA would fall back to the audio log
        // music mode ended, or never this room's and its screen not up: idle
        assertEquals(OwnPlaybackLogic.IDLE, OwnPlaybackLogic.report(music("playing").copy(active = false), "tv-den", true, false))
        assertEquals(OwnPlaybackLogic.IDLE, OwnPlaybackLogic.report(music("playing", inDen = false), "tv-den", false, false))
        assertEquals(OwnPlaybackLogic.IDLE, OwnPlaybackLogic.report(music("playing"), "", false, false))
    }

    @Test fun musicModePlayingIsPlaying() {
        val here = OwnPlaybackLogic.report(music("playing"), "tv-den", musicScreen = false, cameraSound = false)
        assertEquals(OwnPlaybackLogic.Report(STATE_PLAYING, active = true, reason = "music"), here)
        // another room's music with this TV's music screen up: somebody here chose to watch it
        assertEquals(STATE_PLAYING, OwnPlaybackLogic.report(music("playing", inDen = false), "tv-den", true, false).state)
        assertEquals(Triple("Song", "Band", "Record"), OwnPlaybackLogic.metadata(here, music("playing")))
    }

    @Test fun pausedMusicIsPausedOnlyOnItsScreenAndNeverActive() {
        val onScreen = OwnPlaybackLogic.report(music("paused"), "tv-den", musicScreen = true, cameraSound = false)
        assertEquals(STATE_PAUSED, onScreen.state)
        assertFalse(onScreen.active)
        assertEquals(OwnPlaybackLogic.IDLE, OwnPlaybackLogic.report(music("paused"), "tv-den", false, false))
        assertEquals(OwnPlaybackLogic.IDLE, OwnPlaybackLogic.report(music("idle"), "tv-den", true, false))
    }

    @Test fun aCameraWithSoundIsPlaying() {
        val cam = OwnPlaybackLogic.report(null, "tv-den", musicScreen = false, cameraSound = true)
        assertEquals(OwnPlaybackLogic.Report(STATE_PLAYING, active = true, reason = "camera"), cam)
        assertEquals(Triple("", "", ""), OwnPlaybackLogic.metadata(cam, music("playing")))
    }
}
