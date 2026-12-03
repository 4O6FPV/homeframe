package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** A Guest TV's music (#106): the controls it may not use are not drawn, its keys stay the TV's. */
class GuestMusicTest {
    private val session = MusicSession(active = true, rooms = listOf(
        MusicRoom("den", "Den", inSession = true, audio = "tv", tv = "tv-den", volume = 30),
        MusicRoom("kitchen", "Kitchen", inSession = true, volume = 20)),
        now_playing = MusicNowPlaying(state = "playing", title = "Song"),
        queue = MusicQueue(index = 0, items = listOf(MusicQueueItem("a", title = "Now"), MusicQueueItem("b", title = "Next"))))
    private val guest = MusicAccess("queue", play_next = false)
    private val guestNext = MusicAccess("queue", play_next = true)
    private val none = MusicAccess("none", play_next = false)

    @Test fun theConfigCarriesTheMusicLevelAndAnOlderHubIsFull() {
        val b = json.decodeFromString<Bundle>("""{"access": {"music": "queue", "play_next": true}}""")
        assertEquals("queue", b.access.level)
        assertTrue(b.access.canAdd && b.access.playNext && !b.access.full)
        assertTrue(json.decodeFromString<Bundle>("{}").access.full)
        // a level this app doesn't know (a newer hub) reads as full, as the walls read it
        assertTrue(json.decodeFromString<Bundle>("""{"access": {"music": "party"}}""").access.full)
        assertTrue(MusicAccess("full", play_next = false).playNext)
    }

    @Test fun aGuestsStageIsTheQueueAndAddSongs() {
        assertEquals(listOf(listOf("queue", "search")), MusicModeLogic.stageRows(session, "tv-den", guest))
        assertEquals(listOf(listOf("queue")), MusicModeLogic.stageRows(session, "tv-den", none))
        assertEquals("queue", MusicModeLogic.stageStart(guest))
        assertEquals(MusicModeLogic.STAGE_START, MusicModeLogic.stageStart(MusicAccess()))
        // the hosts' stage is as it was: transport and volume, then this room, rooms, queue, search, end
        assertEquals(listOf("prev", "toggle", "next", "shuffle", "repeat", "volume"), MusicModeLogic.stageRows(session, "tv-den")[0])
        assertEquals(listOf("this_room", "rooms", "queue", "search", "end"), MusicModeLogic.stageRows(session, "tv-den")[1])
        // focus moves only between what is drawn
        val rows = MusicModeLogic.stageRows(session, "tv-den", guest)
        assertEquals("queue", MusicModeLogic.moveFocus(rows, "toggle", MusicModeLogic.Dir.UP))
        assertEquals("search", MusicModeLogic.moveFocus(rows, "queue", MusicModeLogic.Dir.RIGHT))
        assertEquals("queue", MusicModeLogic.moveFocus(rows, "queue", MusicModeLogic.Dir.DOWN))
    }

    @Test fun aGuestsKeysAndQueueLeaveTheMusicAlone() {
        assertTrue(MusicModeLogic.routesVolume(session, "tv-den"))
        assertFalse(MusicModeLogic.routesVolume(session, "tv-den", guest))
        assertTrue(MusicModeLogic.controlsSession(session, "tv-den", MusicAccess()))
        assertFalse(MusicModeLogic.controlsSession(session, "tv-den", guest))
        assertFalse(MusicModeLogic.controlsSession(session, "tv-study", MusicAccess()))
        assertTrue(MusicModeLogic.queueActions(session, 1, guest).isEmpty())
        assertTrue(MusicModeLogic.queueActions(session, 1).isNotEmpty())
    }

    @Test fun aGuestAddsSongsOneAtATimeAndNextOnlyWhereAllowed() {
        assertEquals(listOf("add"), MusicModeLogic.guestAdds("track", guest))
        assertEquals(listOf("add", "next"), MusicModeLogic.guestAdds("track", guestNext))
        assertTrue(MusicModeLogic.guestAdds("album", guestNext).isEmpty())
        assertTrue(MusicModeLogic.guestAdds("playlist", guestNext).isEmpty())
        assertTrue(MusicModeLogic.guestAdds("track", none).isEmpty())
        assertTrue(MusicModeLogic.guestAdds("track", MusicAccess()).isEmpty())   // the hosts have their own menu
    }

    @Test fun anAddSaysWhereTheSongIsInLine() {
        assertEquals("Added · 3rd in line", MusicModeLogic.addedWords("""{"active": true, "added": {"position": 3, "in_line": "3rd in line"}}"""))
        assertEquals("Added · 11th in line", MusicModeLogic.addedWords("""{"added": {"position": 11}}"""))
        assertEquals("Added", MusicModeLogic.addedWords("""{"active": true}"""))
        assertEquals("Added", MusicModeLogic.addedWords("not json"))
        assertEquals(listOf("1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "101st", "111th"),
            listOf(1, 2, 3, 4, 11, 12, 13, 21, 22, 101, 111).map { MusicModeLogic.ordinal(it) })
    }
}
