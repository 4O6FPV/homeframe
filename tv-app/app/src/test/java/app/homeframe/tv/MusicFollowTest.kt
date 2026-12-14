package app.homeframe.tv

import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Music that follows a person on the TV (docs/help/music-follow.md): the session's `follow`
 * block as the server sends it to every screen, what the Follow panel says and offers, and
 * where its button sits in the stage's focus map.
 */
class MusicFollowTest {
    private fun session(follow: String?) = MusicModeLogic.parse(json.parseToJsonElement("""
        {"active": true, "volume": 30,
         "rooms": [{"id": "kitchen", "name": "Kitchen", "in": true}, {"id": "den", "name": "Den", "in": false, "tv": "tv-den"}],
         "follow": ${follow ?: "null"}}
    """))!!

    private val off = """{"available": true, "on": false, "person": null, "status": "off", "room": null, "note": null,
        "paused": false, "back": false, "pinned": [], "moves": [], "by": null,
        "people": [{"id": "ana", "name": "Ana", "signal": true}, {"id": "ben", "name": "Ben", "signal": false}]}"""

    private fun on() = """{"available": true, "on": true, "person": {"id": "ana", "name": "Ana"},
        "status": "following", "room": "kitchen", "paused": false, "back": false, "pinned": [], "by": "Hall",
        "people": [{"id": "ana", "name": "Ana", "signal": true}],
        "moves": [{"at": 1, "who": "Ana", "from": null, "to": "Den"}, {"at": 2, "who": "Ana", "from": "Den", "to": "Kitchen"}],
        "note": null}"""

    @Test fun theFollowBlockParsesAsTheWallsGetIt() {
        val f = session(on()).follow!!
        assertTrue(f.on)
        assertEquals("Ana", f.person!!.name)
        assertEquals("kitchen", f.room)
        assertEquals(2, f.moves.size)
        assertNull(f.moves[0].from)
        // the house has it off (or an older server): no block, nothing shown
        assertNull(session(null).follow)
        assertNull(MusicModeLogic.parse(json.parseToJsonElement("""{"active": true}"""))!!.follow)
    }

    @Test fun offerFollowOnlyWhereTheHouseHasItOnAndNotOnAGuestsTv() {
        val full = MusicAccess()
        assertEquals(listOf("this_room", "rooms", "follow", "queue", "search", "end"), MusicModeLogic.stageRows(session(off), "tv-den", full)[1])
        assertEquals(listOf("this_room", "rooms", "queue", "search", "end"), MusicModeLogic.stageRows(session(null), "tv-den", full)[1])
        assertFalse(MusicModeLogic.showsFollow(session(off), MusicAccess(music = "queue")))
        assertFalse(MusicModeLogic.showsFollow(session(off).copy(active = false), full))
    }

    @Test fun offTheButtonsAreThePeopleTheHouseCanPlace() {
        val f = session(off).follow
        assertEquals(listOf("start:ana"), MusicModeLogic.followActions(f))
        assertEquals(listOf("Ana"), MusicModeLogic.followable(f).map { it.name })
        assertTrue(MusicModeLogic.followLines(f).isEmpty())
        assertTrue(MusicModeLogic.followMoves(f).isEmpty())
        // nobody placeable: no buttons (the panel says why)
        val nobody = f!!.copy(people = listOf(FollowPerson("ben", "Ben", signal = false)))
        assertTrue(MusicModeLogic.followActions(nobody).isEmpty())
    }

    @Test fun onItSaysWhereItPlaysAndOffersStopNewestMoveFirst() {
        val s = session(on())
        assertEquals(listOf("stop"), MusicModeLogic.followActions(s.follow))
        assertEquals("Kitchen", MusicModeLogic.followRoomName(s))
        assertEquals(listOf("Kitchen", "Den"), MusicModeLogic.followMoves(s.follow).map { it.to })
        assertTrue(MusicModeLogic.followLines(s.follow).isEmpty())
    }

    @Test fun pausedForSomeoneWhoLeftOffersResumeAndSaysWhy() {
        val f = session(on()).follow!!.copy(status = "paused", paused = true, back = true, note = FollowNote("paused_away"))
        assertEquals(listOf("resume", "stop"), MusicModeLogic.followActions(f))
        assertEquals(listOf(FollowLine("paused_away", "Ana"), FollowLine("back", "Ana")), MusicModeLogic.followLines(f))
    }

    @Test fun keptWhereItWasSaysWhyAndWhereItStillPlays() {
        val base = session(on()).follow!!
        val asleep = base.copy(note = FollowNote("asleep", room = "Den", kept = "Kitchen"))
        assertEquals(listOf(FollowLine("kept_asleep", "Ana", "Den"), FollowLine("still_in", room = "Kitchen")), MusicModeLogic.followLines(asleep))
        assertEquals(listOf(FollowLine("waiting_lost", "Ana")), MusicModeLogic.followLines(base.copy(note = FollowNote("lost"))))
        assertEquals(listOf(FollowLine("left", "Ana", "Den")), MusicModeLogic.followLines(base.copy(note = FollowNote("left", room = "Den"))))
        // a code this TV does not know yet says nothing rather than something wrong
        assertTrue(MusicModeLogic.followLines(base.copy(note = FollowNote("something_new"))).isEmpty())
    }

    @Test fun whatItSends() {
        val start = MusicModeLogic.followBody(true, "ana")
        assertEquals("true", start["on"]!!.jsonPrimitive.content)
        assertEquals("ana", start["person"]!!.jsonPrimitive.content)
        val stop = MusicModeLogic.followBody(false, "ana")
        assertEquals("false", stop["on"]!!.jsonPrimitive.content)
        assertNull(stop["person"])
    }

    @Test fun theTestBuildsPretendSessionFollowsAndStops() {
        val s = MusicModeFake.session("tv-a", 1_000_000L)
        assertTrue(MusicModeLogic.showsFollow(s, MusicAccess()))
        val following = MusicModeFake.apply(s, "/follow", MusicModeLogic.followBody(true, "person_a"), 1_000_000L)
        assertTrue(following.follow!!.on)
        assertEquals("Person A", following.follow!!.person!!.name)
        assertEquals(listOf("stop"), MusicModeLogic.followActions(following.follow))
        val stopped = MusicModeFake.apply(following, "/follow", MusicModeLogic.followBody(false), 1_000_000L)
        assertFalse(stopped.follow!!.on)
    }
}
