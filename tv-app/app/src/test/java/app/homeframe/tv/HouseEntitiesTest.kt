package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The house's entity ids come from the hub (config.entities): set roles show, unset ones hide. */
class HouseEntitiesTest {
    private val raw = """{"config":{"weather_entity":"weather.home","music_players":[],"entities":{
        "people":["person.ann","person.bo"],"person_rooms":{"person.ann":"sensor.ann_room"},
        "alarms":["input_datetime.alarm_ann"],
        "leave_by":[{"sensor":"sensor.bo_leave_by","works_today":"sensor.bo_works_today","person":"person.bo"}],
        "travel":["sensor.commute"],"car":{"name":"Zippy","range":"sensor.zippy_range","cable":"binary_sensor.zippy_cable"},
        "packages":"input_number.parcels","pets_fed":"input_datetime.fed","front_lock":"lock.porch",
        "garage_door":"cover.big_door","door_sensors":["binary_sensor.gate"],"guest_mode":"input_boolean.visitors",
        "plex_new":"sensor.plex_fresh","plex_watchlist":"sensor.plex_wl","bedtime":{"timer":"timer.lights_out"},
        "tv_rooms":["den"],"names":{"binary_sensor.gate":"Gate"},"scripts":{"homeframe_action":"script.my_tv_action"},
        "command_sensor":"sensor.my_tv_commands",
        "future_role":"x"}}}"""

    private fun st(id: String, state: String, attrs: Map<String, Any?> = emptyMap()) = id to EntityState(id, state, attrs)

    /** What the old app read by name, all in a state that would have made a line. */
    private val oldHouse = mapOf(
        st("person.alex", "home"), st("lock.front_door_lock", "unlocked"), st("cover.garage_door", "open"),
        st("input_number.packages_at_door", "3"), st("input_boolean.laundry_washer_pending_alex", "on"),
        st("binary_sensor.front_gate_sensor_door", "on"),
    )

    @Test fun parsesTheRolesAndIgnoresUnknownOnes() {
        val e = json.decodeFromString<Bundle>(raw).config.entities
        assertEquals(listOf("person.ann", "person.bo"), e.people)
        assertEquals("person.bo", e.leave_by.single().person)
        assertEquals("Zippy", e.car.name)
        assertEquals("timer.lights_out", e.bedtime.timer)
        // roles an older server sent (tv_rooms, scripts) are ignored, not an error
        assertEquals("sensor.my_tv_commands", e.commandSensor)
    }

    @Test fun noEntitiesMeansNoHouseholdIdsAreSubscribed() {
        val ids = subscribedEntities(json.decodeFromString<Bundle>("{}").config, "office")
        for (prefix in listOf("media_player.", "input_select.", "climate."))
            assertTrue("$prefix in $ids", ids.none { it.startsWith(prefix) })
        for (prefix in listOf("person.", "lock.", "cover.", "input_number.", "input_datetime.", "binary_sensor.", "input_boolean."))
            assertTrue("$prefix in $ids", ids.none { it.startsWith(prefix) })
        assertFalse(ids.any { it.startsWith("sensor.homeframe_") && it.endsWith("_tv") })
        assertFalse("no command sensor unless the house has one", ids.any { it.startsWith("sensor.homeframe_") })
        assertFalse(ids.any { it.startsWith("timer.homeframe_") })
    }

    @Test fun theHousesSleepEntityAndSpeakersComeFromTheHub() {
        val cfg = json.decodeFromString<Bundle>(
            """{"config":{"sleep_entity":"input_select.house_sleep","music_players":["media_player.den"],"ma_entry":"m1"}}""").config
        val ids = subscribedEntities(cfg, "den")
        assertTrue("input_select.house_sleep" in ids && "media_player.den" in ids)
        // Where OK plays with no speaker of its own: the music card's first speaker HA has, else nowhere.
        val den = mapOf(st("media_player.den", "idle"))
        assertEquals("media_player.den", defaultSpeaker(cfg, den))
        assertEquals("", defaultSpeaker(cfg, emptyMap()))
        assertEquals("", defaultSpeaker(json.decodeFromString<Bundle>("{}").config, den))
    }

    @Test fun configuredIdsAreSubscribed() {
        val cfg = json.decodeFromString<Bundle>(raw).config
        val ids = subscribedEntities(cfg, "den")
        for (id in listOf("person.ann", "sensor.ann_room", "input_datetime.alarm_ann", "sensor.bo_leave_by", "sensor.bo_works_today",
            "sensor.commute", "sensor.zippy_range", "binary_sensor.zippy_cable", "input_number.parcels", "lock.porch",
            "cover.big_door", "binary_sensor.gate", "input_boolean.visitors", "sensor.plex_fresh", "timer.lights_out",
            "sensor.my_tv_commands"))
            assertTrue("$id subscribed", id in ids)
        assertFalse("watchlist only with its card", "sensor.plex_wl" in ids)
        assertTrue("sensor.plex_wl" in subscribedEntities(cfg.copy(watchlist_card = true), "den"))
        assertFalse(ids.any { it.isBlank() })
    }

    @Test fun absentRolesHideTheirLines() {
        val cfg = json.decodeFromString<Bundle>("{}").config
        val items = listOf("people", "doors", "dogs", "packages", "laundry", "alerts", "leave_by", "alarms")
        assertEquals(emptyList<InfoPanel.Line>(), InfoPanel.lines(items, oldHouse, guest = false, cfg = cfg))
    }

    @Test fun configuredRolesMakeTheirLines() {
        val cfg = json.decodeFromString<Bundle>(raw).config
        val s = mapOf(
            st("person.ann", "home"), st("sensor.ann_room", "Kitchen"), st("person.bo", "not_home", mapOf("friendly_name" to "Bo")),
            st("lock.porch", "unlocked"), st("cover.big_door", "open"), st("binary_sensor.gate", "on"), st("input_number.parcels", "2"),
        )
        val text = InfoPanel.lines(listOf("people", "doors", "packages"), s, guest = false, cfg = cfg).map { it.text }
        assertEquals(listOf("ann · Kitchen", "Bo · away", "Front door unlocked", "Garage open", "Gate open", "2 packages at the door"), text)
        // guests don't see who's where
        assertTrue(InfoPanel.lines(listOf("people"), s, guest = true, cfg = cfg).isEmpty())
    }

    @Test fun buttonsWithoutTheirEntityDoNotShow() {
        val none = HouseEntities()
        val now = System.currentTimeMillis()
        assertFalse(buttonVisible("lock_up", oldHouse, now, none))
        assertFalse(buttonVisible("garage_close", oldHouse, now, none))
        assertFalse(buttonVisible("dogs_fed", oldHouse, now, none))
        val set = HouseEntities(front_lock = "lock.porch", garage_door = "cover.big_door")
        val s = mapOf(st("lock.porch", "unlocked"), st("cover.big_door", "closed"))
        assertTrue(buttonVisible("lock_up", s, now, set))
        assertFalse(buttonVisible("garage_close", s, now, set))
    }

    @Test fun roomTimerAndPetNotes() {
        val e = HouseEntities(timers = listOf("timer.kitchen_timer", "timer.office_timer"))
        assertEquals("timer.office_timer", e.roomTimer("office"))
        // No timer named for the room and none picked: no guess from a "kitchen" in a name.
        assertEquals(null, e.roomTimer("garage"))
        assertEquals("timer.kitchen_timer", e.copy(quick_timer = "timer.kitchen_timer").roomTimer("garage"))
        assertEquals("timer.only", HouseEntities(timers = listOf("timer.only")).roomTimer("garage"))
        assertEquals(null, HouseEntities().roomTimer("office"))
        assertEquals(listOf("Hi", "Rex loves you"), withPets(listOf("Hi", "{pets} loves you"), "Rex"))
        assertEquals(listOf("Hi"), withPets(listOf("Hi", "{pets} loves you"), ""))
    }
}
