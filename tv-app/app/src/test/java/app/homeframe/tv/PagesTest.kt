package app.homeframe.tv

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId

/** The calendar page and the lists page (#241, Pages.kt): their data, without Android. */
class PagesTest {
    private val zone = ZoneId.of("America/Los_Angeles")
    private val today = LocalDate.of(2026, 12, 12)
    private fun at(day: LocalDate, hour: Int, minute: Int = 0) = day.atTime(hour, minute).atZone(zone).toInstant().toEpochMilli()

    @Test fun theCalendarPagesAWeekAtATimeFromToday() {
        assertEquals(today, CalendarWeek.start(today, 0))
        assertEquals(today.plusDays(7), CalendarWeek.start(today, 1))
        assertEquals(today.minusDays(14), CalendarWeek.start(today, -2))
    }

    @Test fun eachDayHasItsOwnEventsAllDayFirstThenByTime() {
        val events = listOf(
            CalEvent("Dentist", at(today, 15), false, "family"),
            CalEvent("Recycling", at(today, 0), true, "house"),
            CalEvent("Breakfast", at(today, 8, 30), false, "family"),
            CalEvent("Soccer", at(today.plusDays(2), 10), false, "kids"),
            CalEvent("Next week", at(today.plusDays(7), 10), false, "kids"),
        )
        val days = CalendarWeek.days(today, events, emptyList(), zone)
        assertEquals(7, days.size)
        assertEquals((0L..6L).map { today.plusDays(it) }, days.map { it.first })
        assertEquals(listOf("Recycling", "Breakfast", "Dentist"), days[0].second.map { it.title })
        assertTrue(days[1].second.isEmpty())
        assertEquals(listOf("Soccer"), days[2].second.map { it.title })
        // the next week's are the next page's
        assertTrue(days.none { (_, list) -> list.any { it.title == "Next week" } })
    }

    @Test fun anEventThatSpansDaysIsOnEachDayItCovers() {
        val trip = CalEvent("Trip", at(today, 0), true, "family", at(today.plusDays(3), 0))      // Sat-Mon, end exclusive
        val late = CalEvent("Late show", at(today, 22), false, "family", at(today.plusDays(1), 1))
        val toMidnight = CalEvent("Party", at(today, 20), false, "family", at(today.plusDays(1), 0))
        val days = CalendarWeek.days(today, listOf(trip, late, toMidnight), emptyList(), zone)
        assertEquals(listOf("Trip", "Party", "Late show"), days[0].second.map { it.title })
        assertEquals(listOf("Trip", "Late show"), days[1].second.map { it.title })
        assertEquals(listOf("Trip"), days[2].second.map { it.title })
        assertTrue(days[3].second.isEmpty())
        // started last week: on this page's first days too
        val started = CalEvent("Visit", at(today.minusDays(2), 0), true, "family", at(today.plusDays(2), 0))
        assertEquals(listOf(true, true, false), CalendarWeek.days(today, listOf(started), emptyList(), zone).take(3).map { it.second.isNotEmpty() })
        // no end known: its start's day only; a very long one is capped
        assertEquals(listOf(today), covers(CalEvent("x", at(today, 9), false, "f"), zone))
        assertEquals(MAX_SPAN, covers(CalEvent("y", at(today, 0), true, "f", at(today.plusDays(400), 0)), zone).size)
    }

    @Test fun startsAndEndsAreReadAsTheServerSendsThem() {
        assertEquals(LocalDate.of(2026, 12, 12).atStartOfDay(zone).toInstant().toEpochMilli(), CalendarTimes.epoch("2026-12-12", zone))
        assertEquals(java.time.OffsetDateTime.parse("2026-12-12T15:30:00-08:00").toInstant().toEpochMilli(),
            CalendarTimes.epoch("2026-12-12T15:30:00-08:00", zone))
        assertNull(CalendarTimes.epoch("soon", zone))
    }

    @Test fun theTvsHiddenWordsHideEventsOnThePageToo() {
        val events = listOf(CalEvent("Work: standup", at(today, 9), false, "w"), CalEvent("Lunch", at(today, 12), false, "f"))
        val days = CalendarWeek.days(today, events, listOf("WORK:", " "), zone)
        assertEquals(listOf("Lunch"), days[0].second.map { it.title })
    }

    private fun answer(text: String): JsonObject = Json.parseToJsonElement(text).jsonObject

    private val two = answer("""
        {"type":"tv_answer","id":3,"ok":true,"lists":[
          {"id":"todo.homeframe_shopping","name":"Shopping","may_check":true,"read":true,
           "items":[{"uid":"a","summary":"Milk","done":false},{"uid":"b","summary":"Eggs","done":true}]},
          {"id":"todo.chores","name":"Chores","may_check":false,"read":false,"items":[]}]}
    """)

    @Test fun theServersListsAreRead() {
        val lists = Lists.parse(two)!!
        assertEquals(listOf("Shopping", "Chores"), lists.map { it.name })
        assertEquals(listOf("Milk"), lists[0].open.map { it.summary })
        assertEquals(listOf("Eggs"), lists[0].done.map { it.summary })
        assertTrue(lists[0].mayCheck && lists[0].read)
        assertFalse(lists[1].mayCheck || lists[1].read)
        assertNull(Lists.parse(answer("""{"type":"tv_answer","id":3,"ok":false,"error":"x"}""")))
        assertNull(Lists.parse(null))
        assertEquals(emptyList<HouseList>(), Lists.parse(answer("""{"ok":true,"lists":[]}""")))
    }

    @Test fun theListAskedForIsOpenedByItsIdThenItsName() {
        val lists = Lists.parse(two)!!
        assertEquals(0, Lists.pick(lists, "shopping"))
        assertEquals(0, Lists.pick(lists, "Shopping list"))
        assertEquals(1, Lists.pick(lists, "chores"))
        assertEquals(0, Lists.pick(lists, null))
        assertEquals(0, Lists.pick(lists, "costco"))
        assertEquals(0, Lists.pick(emptyList(), "shopping"))
    }

    @Test fun tickingAnItemChangesOnlyThatItem() {
        val lists = Lists.parse(two)!!
        val ticked = Lists.ticked(lists, "todo.homeframe_shopping", "a", true)
        assertTrue(ticked[0].items.all { it.done })
        assertEquals(lists[1], ticked[1])
        assertEquals(lists, Lists.ticked(ticked, "todo.homeframe_shopping", "a", false))
    }

    @Test fun aQuestionToTheServerWaitsForItsOwnAnswer() = runBlocking {
        var sent: JsonObject? = null
        val got = HubAsk.ask("tv_list_check", mapOf("list" to "todo.x", "uid" to "a", "done" to true), send = { msg ->
            sent = msg
            HubAsk.answer(buildJsonObject { put("type", "tv_answer"); put("id", 999_999) })        // somebody else's
            HubAsk.answer(buildJsonObject { put("type", "tv_answer"); put("id", msg["id"]!!.jsonPrimitive.intOrNull!!); put("ok", true) })
            true
        })
        assertEquals("tv_list_check", sent!!["type"]!!.jsonPrimitive.content)
        assertEquals(true, sent!!["done"]!!.jsonPrimitive.booleanOrNull)
        assertEquals(true, got!!["ok"]!!.jsonPrimitive.booleanOrNull)
        // no socket: no answer, at once
        assertNull(HubAsk.ask("tv_lists", send = { false }))
    }

    @Test fun theDemoHouseHasListsToTick() {
        val demo = DemoLists()
        val lists = Lists.parse(buildJsonObject { put("ok", true); put("lists", demo.json()) })!!
        assertEquals("Shopping", lists[0].name)
        val milk = lists[0].open.first()
        assertTrue(demo.tick(lists[0].id, milk.uid, true))
        assertFalse(demo.tick(lists[0].id, "nope", true))
        val again = Lists.parse(buildJsonObject { put("ok", true); put("lists", demo.json()) })!!
        assertTrue(again[0].items.first { it.uid == milk.uid }.done)
    }

    @Test fun theAppSaysItHasThePages() {
        assertEquals(listOf("calendar", "lists"), Pages.HAS)
        assertEquals("calendar", ScreenCommands.screenFor("show_calendar"))
        assertEquals("lists", ScreenCommands.screenFor("show_lists"))
        assertEquals("HomeActivity", ScreenCommands.expectedActivity("show_lists"))
        assertTrue("show_calendar" in ScreenCommands.YANKS)
    }
}
