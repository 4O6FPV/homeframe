package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** The mute key twice in quick succession: unmute, then mute again, whatever the pushes say meanwhile. */
class MuteKeyTest {
    private val tv = "tv1"
    private fun session(muted: Boolean) = MusicSession(active = true, rooms = listOf(
        MusicRoom(id = "bed", name = "Bedroom", inSession = true, tv = tv, muted = muted),
        MusicRoom(id = "kit", name = "Kitchen", inSession = true, muted = false),
        MusicRoom(id = "gar", name = "Garage", inSession = false)))

    @Test fun nothingPendingIsTheSameSession() {
        val s = session(true)
        assertSame(s, MusicModeLogic.withPendingMutes(s, emptyMap(), 1000L))
    }

    @Test fun secondPressMutesAgainDespiteAStalePush() {
        val stale = session(muted = true)                       // the server still says muted
        val first = MusicModeLogic.muteKey(stale, tv)!!
        assertFalse(first.second)                               // press 1: unmute
        val pending = mapOf("bed" to (false to 10_000L))
        val seen = MusicModeLogic.withPendingMutes(stale, pending, 11_600L)   // a stale push 1.6 s later
        assertFalse(seen.rooms.first { it.id == "bed" }.muted)
        assertTrue(MusicModeLogic.muteKey(seen, tv)!!.second)   // press 2: mute
    }

    @Test fun pendingExpiresAndThePushWins() {
        val pending = mapOf("bed" to (false to 10_000L))
        val later = MusicModeLogic.withPendingMutes(session(true), pending, 10_000L + MusicModeLogic.MUTE_PENDING_MS + 1)
        assertTrue(later.rooms.first { it.id == "bed" }.muted)
    }

    @Test fun muteAllCoversRoomsInTheSessionOnly() {
        val s = MusicModeLogic.withPendingMutes(session(false), mapOf("" to (true to 5L)), 10L)
        assertEquals(listOf(true, true, false), s.rooms.map { it.muted })
    }

    @Test fun theNewerOfAllAndOneRoomWins() {
        val s = MusicModeLogic.withPendingMutes(session(false), mapOf("" to (true to 5L), "kit" to (false to 7L)), 10L)
        assertEquals(listOf(true, false), s.rooms.take(2).map { it.muted })
    }
}
