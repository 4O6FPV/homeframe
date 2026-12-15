package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A temporary grant to the TV (#150): parsed from `access.granted`, its time left counted on the TV's own clock. */
class GrantLogicTest {
    private val now = 1_800_000_000_000L
    private fun grant(id: String, minutes: Long, capability: String = "media", entities: List<String> = emptyList()) =
        AccessGrant(id = id, capability = capability, entities = entities, until_ms = now + minutes * 60_000)

    @Test fun theConfigCarriesTheGrantsAndAnOlderHubNone() {
        val b = json.decodeFromString<Bundle>("""{"access": {"profile": "guest", "granted": [
            {"id": "g1", "capability": "things", "entities": ["light.porch"], "names": {"light.porch": "Porch light"},
             "rooms": [], "until": "2027-01-15T08:00:00+00:00", "until_ms": $now, "later": 1}]}}""")
        val g = b.access.granted.single()
        assertEquals("things", g.capability)
        assertEquals(listOf("Porch light"), GrantLogic.thingNames(g))
        assertEquals(now, g.until_ms)
        assertTrue(json.decodeFromString<Bundle>("""{"access": {"music": "full"}}""").access.granted.isEmpty())
    }

    @Test fun minutesRoundUpAndTheLastMinuteIsNeverZero() {
        assertEquals(42, GrantLogic.left(grant("a", 42), now)!!.minutes)
        assertEquals(1, GrantLogic.left(grant("a", 1), now + 59_000)!!.minutes)
        assertEquals(2, GrantLogic.left(grant("a", 2), now + 1)!!.minutes)
    }

    @Test fun pastTwoHoursItSaysTheEndTime() {
        assertEquals(120, GrantLogic.left(grant("a", 120), now)!!.minutes)
        val long = GrantLogic.left(grant("a", 121), now)!!
        assertNull(long.minutes)
        assertEquals(now + 121 * 60_000, long.untilMs)
    }

    @Test fun anEndedGrantGoesOnTheTvsOwnClock() {
        val g = grant("a", 5)
        assertNull(GrantLogic.left(g, g.until_ms))
        assertTrue(GrantLogic.live(listOf(g), g.until_ms).isEmpty())
        assertEquals(listOf("soon", "later"), GrantLogic.live(listOf(grant("later", 50), grant("soon", 10), grant("gone", -1)), now).map { it.id })
    }

    @Test fun aQuickControlKnowsTheGrantThatAddedIt() {
        val grants = listOf(grant("lamp", 30, "things", listOf("light.lamp")), grant("lamp2", 90, "things", listOf("light.lamp")),
            grant("tv", 60))
        assertEquals("lamp2", GrantLogic.forThing(grants, "light.lamp", now)!!.id)
        assertNull(GrantLogic.forThing(grants, "light.den", now))
        assertNull(GrantLogic.forThing(grants, "light.lamp", now + 91 * 60_000))
    }

    @Test fun aThingWithoutANameIsSaidByItsId() {
        assertEquals(listOf("reading lamp"), GrantLogic.thingNames(AccessGrant(capability = "things", entities = listOf("light.reading_lamp"))))
    }
}
