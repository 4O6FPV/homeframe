package app.homeframe.tv

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime

/** The demo house (DemoHouse, DemoHub, DemoMusic): the in-app hub answers as the server would. */
class DemoHouseTest {
    private val zone = ZoneId.of("America/Chicago")
    // 10:15 on 2027-03-10 in Chicago: the viewer's day is three months after the capture's
    private val now = ZonedDateTime.of(2027, 3, 10, 10, 15, 0, 0, zone).toInstant().toEpochMilli()

    private val raw = """
    {"schema":1,"captured_at":"2026-12-01T00:36:28+00:00","room":"living_room","pictures":["01-dawn-ridges.jpg"],
     "states":{
       "light.living_room_ceiling":{"s":"on","a":{"friendly_name":"Ceiling","brightness":180}},
       "light.living_room_floor_lamp":{"s":"off","a":{"friendly_name":"Floor Lamp"}},
       "cover.living_room_blinds":{"s":"open","a":{"current_position":70}},
       "lock.front_door":{"s":"unlocked","a":{}},
       "weather.forecast_home":{"s":"partlycloudy","a":{"temperature":12.4,"wind_speed":14.0,"pressure":1016,"temperature_unit":"°C","wind_speed_unit":"km/h","pressure_unit":"hPa"}},
       "climate.living_room":{"s":"heat","a":{"temperature":21,"current_temperature":20.5,"min_temp":7,"max_temp":30,"target_temp_step":0.5}},
       "sensor.office_temperature":{"s":"20.1","a":{"unit_of_measurement":"°C"}},
       "media_player.living_room_speaker":{"s":"playing","a":{"media_title":"Morning Light","entity_picture":"/demo/cover/quiet-hours"}},
       "scene.movie_night":{"s":"2026-01-01T19:00:00+00:00","a":{}},
       "sensor.homeframe_plex_new":{"s":"1","a":{"machine_id":"demo-house","items":[{"rating_key":"9101","title":"A","added_hours_ago":6}]}}
     },
     "events":[
       {"summary":"Dentist (Sam)","start":"2026-12-01T15:30:00+00:00","end":"2026-12-01T16:15:00+00:00","entity_id":"calendar.family"},
       {"summary":"Bins out","start":"2026-12-02","end":"2026-12-03","entity_id":"calendar.family"},
       {"summary":"School trip","start":"2026-12-02T09:00:00+00:00","end":"2026-12-02T15:00:00+00:00","entity_id":"calendar.school"},
       {"summary":"Grandparents visit","start":"2026-12-06","end":"2026-12-08","entity_id":"calendar.family"}
     ],
     "forecast":{"daily":[{"datetime":"x","condition":"sunny","temperature":13},{"datetime":"x","condition":"rainy","temperature":14}],
                 "hourly":[{"datetime":"x","condition":"cloudy","temperature":12},{"datetime":"x","condition":"cloudy","temperature":11}]},
     "bundle":{"tv":{"id":"demo-living-room","room":"living_room"},"config":{"layout":"frame","weather_entity":"weather.forecast_home","ha_transport":"proxy"}},
     "plex":{"rows":{"continue":[]},"details":{"9101":{"title":"A"}},"art":{"9101":{"title":"A","colors":["#000000","#ffffff"],"motif":"sun"}}},
     "music":{"playlists":[{"media_type":"playlist","uri":"library://playlist/quiet-hours","name":"Quiet Hours","image":"/demo/cover/quiet-hours"}],
              "covers":{"quiet-hours":{"title":"Quiet Hours","colors":["#264653","#e9c46a"]}},
              "tracks":[{"id":"q1","uri":"library://track/1","title":"Morning Light","artist":"The Demo Band","album":"Quiet Hours","image":"/demo/cover/quiet-hours","duration":214.0},
                        {"id":"q2","uri":"library://track/2","title":"Kettle Song","artist":"The Demo Band","album":"Quiet Hours","image":"/demo/cover/quiet-hours","duration":187.0}],
              "rooms":[{"id":"living_room","name":"Living Room","in":false,"available":true,"audio":"speaker","tv":"demo-living-room","volume":32},
                       {"id":"kitchen","name":"Kitchen","in":false,"available":true,"audio":"speaker","volume":25}]}}
    """.trimIndent()

    private fun house(at: Long = now) = DemoHouse(raw, zone) { at }

    private fun day(i: Long): LocalDate = LocalDate.of(2027, 3, 10).plusDays(i)

    // --- the viewer's day ---------------------------------------------------------------

    @Test fun eventsAreOnTheViewersDaysAtTheSameHours() {
        val h = house()
        val from = day(0).atStartOfDay(zone).toInstant()
        val events = h.events(listOf("calendar.family", "calendar.school"), from, from.plusSeconds(2 * 86_400)).map { it.jsonObject }
        val byTitle = events.associateBy { it["summary"]!!.jsonPrimitive.content }
        // 15:30 UTC on the capture's day: 15:30 here today (a normal afternoon hour wherever it is shown)
        assertEquals(day(0).atTime(15, 30).atZone(zone).toOffsetDateTime().toString(),
            java.time.OffsetDateTime.parse(byTitle.getValue("Dentist (Sam)")["start"]!!.jsonPrimitive.content).toString())
        // an all-day event the day after the capture: tomorrow, as a date
        assertEquals(day(1).toString(), byTitle.getValue("Bins out")["start"]!!.jsonPrimitive.content)
        assertTrue("School trip" in byTitle)
        // five days on is outside the two days asked for
        assertFalse("Grandparents visit" in byTitle)
    }

    @Test fun anEventWrittenAtTheHousesHourKeepsThatHour() {
        // the capture writes the house's events at the house's hours, not in UTC
        val h = DemoHouse(raw.replace("2026-12-01T15:30:00+00:00", "2026-12-01T15:30:00-05:00"), zone) { now }
        val from = day(0).atStartOfDay(zone).toInstant()
        val dentist = h.events(listOf("calendar.family"), from, from.plusSeconds(86_400)).map { it.jsonObject }
            .first { it["summary"]!!.jsonPrimitive.content == "Dentist (Sam)" }
        assertEquals(day(0).atTime(15, 30).atZone(zone).toOffsetDateTime().toString(),
            java.time.OffsetDateTime.parse(dentist["start"]!!.jsonPrimitive.content).toString())
    }

    @Test fun eventsOfOneCalendarOnly() {
        val from = day(0).atStartOfDay(zone).toInstant()
        val events = house().events(listOf("calendar.school"), from, from.plusSeconds(3 * 86_400))
        assertEquals(listOf("School trip"), events.map { it.jsonObject["summary"]!!.jsonPrimitive.content })
    }

    @Test fun theForecastStartsToday() {
        val h = house()
        val daily = h.forecast("daily").map { it.jsonObject }
        assertEquals(day(0).atTime(12, 0).atZone(zone).toOffsetDateTime(), java.time.OffsetDateTime.parse(daily[0]["datetime"]!!.jsonPrimitive.content))
        assertEquals(day(1).atTime(12, 0).atZone(zone).toOffsetDateTime(), java.time.OffsetDateTime.parse(daily[1]["datetime"]!!.jsonPrimitive.content))
        assertEquals("rainy", daily[1]["condition"]!!.jsonPrimitive.content)
        val hourly = h.forecast("hourly").map { it.jsonObject }
        assertEquals(day(0).atTime(10, 0).atZone(zone).toOffsetDateTime(), java.time.OffsetDateTime.parse(hourly[0]["datetime"]!!.jsonPrimitive.content))
        assertEquals(day(0).atTime(11, 0).atZone(zone).toOffsetDateTime(), java.time.OffsetDateTime.parse(hourly[1]["datetime"]!!.jsonPrimitive.content))
    }

    @Test fun theSunFollowsTheViewersClock() {
        assertEquals("above_horizon", house().state(DemoHouse.SUN)!!.first)
        val night = day(0).atTime(21, 0).atZone(zone).toInstant().toEpochMilli()
        assertEquals("below_horizon", house(night).state(DemoHouse.SUN)!!.first)
        val early = day(0).atTime(6, 59).atZone(zone).toInstant().toEpochMilli()
        assertEquals("below_horizon", house(early).state(DemoHouse.SUN)!!.first)
    }

    // --- states and calls ---------------------------------------------------------------

    @Test fun picturesAreTheInAppHubsAndNewInPlexIsNew() {
        val h = house()
        val c = h.compressed(listOf("media_player.living_room_speaker", "sensor.homeframe_plex_new", "light.nope"))
        assertEquals(Demo.HUB + "/demo/cover/quiet-hours",
            c["media_player.living_room_speaker"]!!.jsonObject["a"]!!.jsonObject["entity_picture"]!!.jsonPrimitive.content)
        val item = c["sensor.homeframe_plex_new"]!!.jsonObject["a"]!!.jsonObject["items"]!!.jsonArray[0].jsonObject
        assertEquals(now / 1000.0 - 6 * 3600, item["added"]!!.jsonPrimitive.doubleOrNull!!, 0.001)
        assertNull(item["added_hours_ago"])
        assertFalse("light.nope" in c)
    }

    @Test fun lightsSwitchAndDimAsHomeAssistantWould() {
        val h = house()
        val target = buildJsonObject { put("entity_id", "light.living_room_floor_lamp") }
        assertEquals(listOf("light.living_room_floor_lamp"), h.call("light", "turn_on", buildJsonObject { put("brightness_pct", 50) }, target).changed)
        assertEquals("on", h.state("light.living_room_floor_lamp")!!.first)
        assertEquals(128, h.state("light.living_room_floor_lamp")!!.second["brightness"]!!.jsonPrimitive.content.toInt())
        // the TV's quick control: homeassistant.toggle
        h.call("homeassistant", "toggle", JsonObject(emptyMap()), target)
        assertEquals("off", h.state("light.living_room_floor_lamp")!!.first)
        assertNull(h.state("light.living_room_floor_lamp")!!.second["brightness"])
    }

    @Test fun coversLocksAndSpeakers() {
        val h = house()
        fun t(id: String) = buildJsonObject { put("entity_id", id) }
        h.call("homeassistant", "toggle", JsonObject(emptyMap()), t("cover.living_room_blinds"))
        assertEquals("closed", h.state("cover.living_room_blinds")!!.first)
        h.call("cover", "set_cover_position", buildJsonObject { put("position", 40) }, t("cover.living_room_blinds"))
        assertEquals("open" to 40, h.state("cover.living_room_blinds")!!.let { it.first to it.second["current_position"]!!.jsonPrimitive.content.toInt() })
        h.call("lock", "lock", JsonObject(emptyMap()), t("lock.front_door"))
        assertEquals("locked", h.state("lock.front_door")!!.first)
        h.call("media_player", "media_play_pause", JsonObject(emptyMap()), t("media_player.living_room_speaker"))
        assertEquals("paused", h.state("media_player.living_room_speaker")!!.first)
        // a call for something the house does not have changes nothing
        assertTrue(h.call("light", "turn_on", JsonObject(emptyMap()), t("light.garden")).changed.isEmpty())
    }

    @Test fun movieNightDimsTheRoomAndDrawsTheBlinds() {
        val h = house()
        val changed = h.call("scene", "turn_on", JsonObject(emptyMap()), buildJsonObject { put("entity_id", "scene.movie_night") }).changed
        assertTrue("cover.living_room_blinds" in changed)
        assertEquals("closed", h.state("cover.living_room_blinds")!!.first)
        assertEquals(40, h.state("light.living_room_ceiling")!!.second["brightness"]!!.jsonPrimitive.content.toInt())
    }

    @Test fun callsThatAnswerFromTheHouse() {
        val h = house()
        val fc = h.call("weather", "get_forecasts", buildJsonObject { put("type", "daily") }, buildJsonObject { put("entity_id", "weather.forecast_home") })
        assertEquals(2, fc.response!!.jsonObject["weather.forecast_home"]!!.jsonObject["forecast"]!!.jsonArray.size)
        val lib = h.call("music_assistant", "get_library", buildJsonObject { put("media_type", "playlist") }, null)
        assertEquals(Demo.HUB + "/demo/cover/quiet-hours", lib.response!!.jsonObject["items"]!!.jsonArray[0].jsonObject["image"]!!.jsonPrimitive.content)
        val found = h.call("music_assistant", "search", buildJsonObject { put("name", "kettle") }, null).response!!.jsonObject
        assertEquals("Kettle Song", found["tracks"]!!.jsonArray.single().jsonObject["name"]!!.jsonPrimitive.content)
        assertTrue(found["playlists"]!!.jsonArray.isEmpty())
    }

    @Test fun configPatchesAreKept() {
        val h = house()
        h.patchConfig(buildJsonObject { put("layout", "panel") })
        val msg = h.configMessage()
        assertEquals("config", msg["type"]!!.jsonPrimitive.content)
        assertEquals("panel", msg["config"]!!.jsonObject["layout"]!!.jsonPrimitive.content)
        assertEquals("proxy", msg["config"]!!.jsonObject["ha_transport"]!!.jsonPrimitive.content)
        assertNotNull(decodeBundle(msg.toString()))
    }

    // --- the in-app hub -----------------------------------------------------------------

    private fun hub(): Pair<DemoHub, MutableList<JsonObject>> {
        val out = mutableListOf<JsonObject>()
        return DemoHub(house()) { out += json.parseToJsonElement(it).jsonObject } to out
    }

    @Test fun theHubAnswersTheListsPageAndAGuestTvGetsNone() {
        val (h, out) = hub()
        h.receive(buildJsonObject { put("type", "tv_lists"); put("id", 5) })
        val lists = Lists.parse(out.last())!!
        assertTrue(lists.isNotEmpty() && lists[0].mayCheck)
        h.receive(buildJsonObject { put("type", "tv_list_check"); put("id", 6); put("list", lists[0].id); put("uid", lists[0].open[0].uid); put("done", true) })
        assertEquals(true, out.last()["ok"]!!.jsonPrimitive.booleanOrNull)
        assertTrue(h.config()["access"] == null || h.config()["access"]!!.jsonObject["lists"] == null)

        val gout = mutableListOf<JsonObject>()
        val guest = DemoHub(house(), guest = true) { gout += json.parseToJsonElement(it).jsonObject }
        assertEquals(false, guest.config()["access"]!!.jsonObject["lists"]!!.jsonPrimitive.booleanOrNull)
        guest.receive(buildJsonObject { put("type", "tv_lists"); put("id", 7) })
        assertEquals(emptyList<HouseList>(), Lists.parse(gout.last()))
        guest.receive(buildJsonObject { put("type", "tv_list_check"); put("id", 8); put("list", lists[0].id); put("uid", "s1") })
        assertEquals(false, gout.last()["ok"]!!.jsonPrimitive.booleanOrNull)
    }

    @Test fun aGuestDemoTvHasLiveGrantsAndTheHouseNone() {
        assertTrue(hub().first.config()["access"]?.jsonObject?.get("granted") == null)
        val guest = DemoHub(house(), guest = true) { }
        val access = json.decodeFromString<Bundle>(guest.config().toString()).access
        assertEquals(listOf("media", "things"), access.granted.map { it.capability })
        assertTrue(access.granted.all { it.until_ms > System.currentTimeMillis() })
        assertEquals(listOf("Reading lamp"), GrantLogic.thingNames(access.granted[1]))
    }

    @Test fun theHubSendsTheConfigAndStatesAndAnswersCalls() {
        val (h, out) = hub()
        h.open()
        assertEquals("config", out.last()["type"]!!.jsonPrimitive.content)
        h.receive(buildJsonObject {
            put("type", "ha_subscribe"); putJsonArray("entity_ids") { add(JsonPrimitive("light.living_room_ceiling")); add(JsonPrimitive("sun.sun")) }
        })
        val snap = out.last()
        assertEquals("ha_states", snap["type"]!!.jsonPrimitive.content)
        assertEquals(setOf("light.living_room_ceiling", "sun.sun"), snap["a"]!!.jsonObject.keys)
        h.receive(buildJsonObject {
            put("type", "ha_call"); put("id", 7); put("domain", "light"); put("service", "turn_off")
            put("target", buildJsonObject { put("entity_id", "light.living_room_ceiling") })
        })
        val result = out[out.size - 2]
        assertEquals("ha_result" to 7, result["type"]!!.jsonPrimitive.content to result["id"]!!.jsonPrimitive.content.toInt())
        assertTrue(result["ok"]!!.jsonPrimitive.content.toBoolean())
        // the change follows, as Home Assistant's state_changed would
        assertEquals("off", out.last()["a"]!!.jsonObject["light.living_room_ceiling"]!!.jsonObject["s"]!!.jsonPrimitive.content)
    }

    @Test fun theHubAnswersTheCalendarAndTheButtons() {
        val (h, out) = hub()
        h.receive(buildJsonObject {
            put("type", "ha_subscribe"); putJsonArray("entity_ids") { add(JsonPrimitive("light.living_room_ceiling")); add(JsonPrimitive("light.living_room_floor_lamp")) }
        })
        val start = day(0).atStartOfDay(zone).toOffsetDateTime().toString()
        val end = day(2).atStartOfDay(zone).toOffsetDateTime().toString()
        h.receive(buildJsonObject {
            put("type", "ha_calendar"); put("id", 3); put("start", start); put("end", end)
            putJsonArray("entity_ids") { add(JsonPrimitive("calendar.family")) }
        })
        assertEquals(listOf("Dentist (Sam)", "Bins out"), out.last()["events"]!!.jsonArray.map { it.jsonObject["summary"]!!.jsonPrimitive.content })
        // Lights: one is on, so the room's lights go off
        h.receive(buildJsonObject {
            put("type", "tv_action"); put("id", "a1"); put("action", "button"); put("data", buildJsonObject { put("action", "lights_toggle") })
        })
        assertEquals("action_result", out.last()["type"]!!.jsonPrimitive.content)
        val diff = out[out.size - 2]["a"]!!.jsonObject
        assertEquals(setOf("off"), diff.values.map { it.jsonObject["s"]!!.jsonPrimitive.content }.toSet())
    }

    // --- music mode ------------------------------------------------------------------------

    @Test fun musicModeStartsAndEndsOnTheHousesSpeakers() {
        DemoMusic.reset()
        val h = house()
        val off = DemoMusic.call(h, "GET", "", JsonObject(emptyMap()), now).jsonObject
        assertEquals("false", off["active"]!!.jsonPrimitive.content)        // said, not left out
        val on = MusicModeLogic.replySession(DemoMusic.call(h, "POST", "/start",
            buildJsonObject { putJsonArray("rooms") { add(JsonPrimitive("living_room")) } }, now).toString())!!
        assertTrue(on.active)
        assertEquals(listOf("living_room"), on.rooms.filter { it.inSession }.map { it.id })
        assertEquals("Morning Light", on.now_playing!!.title)
        val next = MusicModeLogic.replySession(DemoMusic.call(h, "POST", "/transport", buildJsonObject { put("action", "next") }, now).toString())!!
        assertEquals("Kettle Song", next.now_playing!!.title)
        val ended = MusicModeLogic.replySession(DemoMusic.call(h, "POST", "/end", JsonObject(emptyMap()), now).toString())!!
        assertFalse(ended.active)
    }

    // --- the house the build made -------------------------------------------------------

    /**
     * The real house.json (tv-app/scripts/demo-assets.sh makes it before the build): every
     * entity the TV's config names is in the house, and the in-app hub serves it. Skipped in a
     * quick local build without the demo assets; CI always has them.
     */
    @Test fun theBuiltHouseServesEverythingItsConfigNames() {
        val f = listOf(File("../demo-assets/tv/demo/house.json"), File("demo-assets/tv/demo/house.json")).firstOrNull { it.exists() }
        assumeTrue("no demo assets in this build", f != null)
        val h = DemoHouse(f!!.readText(), zone) { now }
        val bundle = decodeBundle(h.configMessage().toString())!!
        val cfg = bundle.config
        val named = subscribedEntities(cfg, h.room, cfg.room_lights) - cfg.sleep_entity
        val missing = named.filter { it.isNotBlank() && h.state(it) == null && !it.startsWith("calendar.") }
        assertTrue("the config names entities the house lacks: $missing", missing.isEmpty())
        assertEquals("proxy", cfg.ha_transport)
        assertTrue(bundle.wallpapers.isNotEmpty() && bundle.wallpapers.all { it.removePrefix("b/") in h.pictures })
        // every poster New in Plex and the rows show is painted, and their previews are there
        val items = h.state(cfg.entities.plex_new)!!.second["items"]!!.jsonArray.map { it.jsonObject }
        assertTrue(items.isNotEmpty())
        for (i in items) assertNotNull(h.plexArt(i["poster"]!!.jsonPrimitive.content.split('/')[3]))
        assertNotNull(h.plexFeed("rows")); assertNotNull(h.plexFeed("new"))
        val from = Instant.ofEpochMilli(now).minusSeconds(86_400)
        assertTrue(h.events(cfg.calendars, from, from.plusSeconds(10 * 86_400)).isNotEmpty())
        assertTrue(h.forecast("daily").isNotEmpty() && h.forecast("hourly").isNotEmpty())
        for (p in h.playlists()) assertNotNull(h.cover(p.jsonObject["image"]!!.jsonPrimitive.contentOrNull!!.substringAfterLast('/')))
    }

    @Test fun `a US viewer gets the weather in Fahrenheit and mph, a metric one as captured`() {
        val us = DemoHouse(raw, zone, imperial = true) { now }
        val w = us.state("weather.forecast_home")!!.second
        assertEquals(54.3, w["temperature"]!!.jsonPrimitive.doubleOrNull!!, 0.01)
        assertEquals("°F", w["temperature_unit"]!!.jsonPrimitive.content)
        assertEquals(8.7, w["wind_speed"]!!.jsonPrimitive.doubleOrNull!!, 0.01)
        assertEquals("mph", w["wind_speed_unit"]!!.jsonPrimitive.content)
        assertEquals(55.4, us.forecast("daily")[0].jsonObject["temperature"]!!.jsonPrimitive.doubleOrNull!!, 0.01)
        assertEquals("68.2", us.state("sensor.office_temperature")!!.first)
        val c = us.state("climate.living_room")!!.second
        assertEquals(70.0, c["temperature"]!!.jsonPrimitive.doubleOrNull!!, 0.01)
        // a set point asked for in °F comes back as asked
        us.call("climate", "set_temperature", buildJsonObject { put("entity_id", "climate.living_room"); put("temperature", 72) }, null)
        assertEquals(72.0, us.state("climate.living_room")!!.second["temperature"]!!.jsonPrimitive.doubleOrNull!!, 0.01)

        val metric = DemoHouse(raw, zone) { now }
        assertEquals("km/h", metric.state("weather.forecast_home")!!.second["wind_speed_unit"]!!.jsonPrimitive.content)
        assertEquals(13.0, metric.forecast("daily")[0].jsonObject["temperature"]!!.jsonPrimitive.doubleOrNull!!, 0.01)
    }

    @Test fun `the units follow the locale's region`() {
        assertTrue(DemoHouse.imperial(java.util.Locale.US))
        assertTrue(DemoHouse.imperial(java.util.Locale("en")))
        assertFalse(DemoHouse.imperial(java.util.Locale.UK))
        assertFalse(DemoHouse.imperial(java.util.Locale.GERMANY))
        assertFalse(DemoHouse.imperial(java.util.Locale("de")))
    }
}
