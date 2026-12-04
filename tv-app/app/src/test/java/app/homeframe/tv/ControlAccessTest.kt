package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** A Kid or Guest TV (#66): doors as status only, nothing drawn its profile can never switch. */
class ControlAccessTest {
    private val kid = MusicAccess(profile = "kid", doors = "status", blocked = listOf("scene.party", "media_player.den"), ask = "ask_adult")

    @Test fun theConfigCarriesWhatItMaySwitchAndAnOlderHubDrawsEverything() {
        val b = json.decodeFromString<Bundle>(
            """{"access": {"music": "full", "profile": "guest", "doors": "status", "blocked": ["lock.front_door"], "ask": "not_here"}}""")
        assertEquals("guest", b.access.profile)
        assertTrue(b.access.doorsStatus)
        assertFalse(b.access.maySwitch("lock.front_door"))
        val old = json.decodeFromString<Bundle>("""{"access": {"music": "queue"}}""").access
        assertFalse(old.doorsStatus)
        assertTrue(old.maySwitch("lock.front_door") && old.maySwitch("cover.garage_door"))
        assertTrue(old.mayRun("lock.lock", mapOf("entity_id" to "lock.front_door")))
    }

    @Test fun locksTheAlarmAndTheGarageAreStatusOnly() {
        assertFalse(kid.maySwitch("lock.front_door"))
        assertFalse(kid.maySwitch("alarm_control_panel.home"))
        assertFalse(kid.maySwitch("cover.garage_door"))
        assertFalse(kid.maySwitch("scene.party"))
        assertTrue(kid.maySwitch("light.den"))
        assertTrue(kid.maySwitch("scene.cozy"))
    }

    @Test fun anEndedGuestSwitchesNothing() {
        val ended = MusicAccess(profile = "guest", doors = "status", ended = true)
        assertFalse(ended.maySwitch("light.den"))
        assertFalse(ended.mayRun("light.turn_off", mapOf("entity_id" to "light.den")))
    }

    @Test fun alertChipsKeepOnlyTheButtonsItMayPress() {
        val chip = mapOf("key" to "front", "title" to "Front door unlocked", "actions" to listOf(
            mapOf("label" to "Lock it", "service" to "lock.lock", "data" to mapOf("entity_id" to "lock.front_door")),
            mapOf("label" to "Close", "service" to "cover.close_cover", "data" to mapOf("entity_id" to "cover.garage_door")),
            mapOf("label" to "Pause", "service" to "media_player.media_pause", "data" to mapOf("entity_id" to listOf("media_player.den"))),
            mapOf("label" to "Lights off", "service" to "light.turn_off", "data" to mapOf("entity_id" to "light.den"))))
        assertEquals(listOf("Lights off"), ChipLogic.parse(chip, access = kid).actions.map { it.label })
        assertEquals(4, ChipLogic.parse(chip).actions.size)
    }

    @Test fun lockUpAndCloseTheGarageAreNotOffered() {
        val e = HouseEntities(front_lock = "lock.front_door", garage_door = "cover.garage_door")
        val states = mapOf("lock.front_door" to EntityState("lock.front_door", "unlocked", emptyMap()),
            "cover.garage_door" to EntityState("cover.garage_door", "open", emptyMap()))
        assertTrue(buttonVisible("lock_up", states, 0L, e))
        assertTrue(buttonVisible("garage_close", states, 0L, e))
        assertFalse(buttonVisible("lock_up", states, 0L, e, kid))
        assertFalse(buttonVisible("garage_close", states, 0L, e, kid))
    }
}
