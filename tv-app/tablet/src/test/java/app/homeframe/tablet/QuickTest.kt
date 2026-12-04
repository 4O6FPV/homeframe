package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime

/** Quick add, share, the widgets and the offline queue (#127, QuickLogic.kt). */
class QuickTest {
    private val la = ZoneId.of("America/Los_Angeles")

    @Test fun `an event starts at the next half hour at least a quarter of an hour away`() {
        fun at(h: Int, m: Int) = ZonedDateTime.of(2026, 12, 4, h, m, 0, 0, la)
        assertEquals(at(14, 30), QuickDefaults.start(at(14, 10)))
        assertEquals(at(15, 0), QuickDefaults.start(at(14, 20)))
        assertEquals(at(15, 0), QuickDefaults.start(at(14, 30)))
        assertEquals(at(15, 30), QuickDefaults.start(at(14, 50)))
        // Late in the evening it runs into tomorrow, which the sheet then says.
        assertEquals(ZonedDateTime.of(2026, 12, 5, 0, 0, 0, 0, la), QuickDefaults.start(at(23, 40)))
    }

    @Test fun `times go out with the phone's own offset, an all-day event ends the next day`() {
        val (start, end) = QuickDefaults.timed(ZonedDateTime.of(2026, 12, 4, 15, 30, 12, 5, la))
        assertEquals("2026-12-04T15:30:00-08:00", start)
        assertEquals("2026-12-04T16:30:00-08:00", end)
        assertEquals("2026-12-04" to "2026-12-05", QuickDefaults.allDay(LocalDate.of(2026, 12, 4)))
    }

    @Test fun `the choices and what a Kid's phone may add`() {
        val said = QuickChoices.from(Json.parseToJsonElement("""
            {"calendars":[],"calendar":null,
             "lists":[{"id":"todo.shopping","name":"Shopping"},{"id":"todo.chores","name":"Chores"}],"list":"todo.shopping",
             "meals":false,"slots":["breakfast","lunch","dinner","side"],"slot":"dinner",
             "screens":[{"id":"kitchen","name":"Kitchen wall","room":"Kitchen","online":true,"night":false},
                        {"id":"tv:office","name":"Office TV","online":false}],
             "inbox":true,"show_seconds":{"short":60,"long":600}}
        """).jsonObject)
        assertEquals(listOf(QuickKind.TODO), said.kinds(known = true))
        assertEquals(QuickKind.entries.toList(), QuickChoices().kinds(known = false))
        assertEquals("Shopping", said.listName(null))
        assertEquals("Chores", said.listName("todo.chores"))
        assertNull(said.calendarName(null))
        assertEquals("Kitchen", said.screens[0].detail)
        assertFalse(said.screens[1].online)
        assertEquals(600, said.showLong)
        assertEquals(QuickKind.EVENT, QuickKind.of("event"))
        assertEquals(QuickKind.TODO, QuickKind.of(null))
        assertEquals(QuickKind.TODO, QuickKind.of("nonsense"))
    }

    @Test fun `what an answer means for the queue`() {
        assertEquals(Outcome.SENT, OutboxPolicy.outcome(200))
        assertEquals(Outcome.RETRY, OutboxPolicy.outcome(null))
        assertEquals(Outcome.RETRY, OutboxPolicy.outcome(503))
        assertEquals(Outcome.RETRY, OutboxPolicy.outcome(429))
        assertEquals(Outcome.RETRY, OutboxPolicy.outcome(401))
        assertEquals(Outcome.DROP, OutboxPolicy.outcome(403))
        assertEquals(Outcome.DROP, OutboxPolicy.outcome(422))
        assertEquals(Outcome.DROP, OutboxPolicy.outcome(409))
    }

    @Test fun `the queue survives being written and read back, in order`() {
        val a = Pending("id-1", "todo", "Eggs", buildJsonObject { put("kind", "todo"); put("title", "Eggs") }, 1L)
        val b = Pending("id-2", "share", "trip.pdf", buildJsonObject { put("to", "inbox") }, 2L, tries = 3, file = "/x/y", mime = "application/pdf")
        val back = Pending.parseAll(Pending.writeAll(listOf(a, b)))
        assertEquals(listOf(a, b), back)
        assertEquals(emptyList<Pending>(), Pending.parseAll("not json"))
        assertEquals(emptyList<Pending>(), Pending.parseAll(""))
    }

    @Test fun `a tick shows at once and stays until the server has it`() {
        val chores = ChoreItem.parseAll(Json.parseToJsonElement("""
            [{"id":"feed","name":"Feed the cat","points":2,"done":false},
             {"id":"bins","name":"Bins out","points":0,"done":true},
             {"id":"bed","name":"Make the bed","done":false}]
        """))
        val tick = Pending("q1", "chore", "Feed the cat", buildJsonObject { put("kind", "chore"); put("chore_id", "feed"); put("done", true) }, 1L)
        val shown = ChoresView.shown(chores, listOf(tick))
        assertEquals(listOf("bed", "feed", "bins"), shown.map { it.id })
        assertTrue(shown.first { it.id == "feed" }.done)
        assertEquals(1, ChoresView.left(shown))
        val untick = tick.copy(body = buildJsonObject { put("kind", "chore"); put("chore_id", "bins"); put("done", false) })
        assertFalse(ChoresView.shown(chores, listOf(untick)).first { it.id == "bins" }.done)
        assertEquals(chores, ChoreItem.parseAll(Json.parseToJsonElement(ChoreItem.writeAll(chores))))
    }

    @Test fun `the household's answer`() {
        val h = Household.from(Json.parseToJsonElement("""{"home":["Sam"],"away":["Alex"],"open":["Back door"],"open_count":3}""").jsonObject)!!
        assertEquals(listOf("Sam"), h.home)
        assertEquals(3, h.openCount)
        // A Kid's phone is not told what is open: no line at all, not "all closed".
        val kid = Household.from(Json.parseToJsonElement("""{"home":[],"away":[]}""").jsonObject)!!
        assertNull(kid.open)
        assertNull(Household.from(null))
    }

    @Test fun `what can be shared`() {
        assertEquals(ShareKind.PHOTO, ShareKind.of("image/jpeg"))
        assertEquals(ShareKind.PHOTO, ShareKind.of("IMAGE/HEIC"))
        assertEquals(ShareKind.PDF, ShareKind.of("application/pdf"))
        assertEquals(ShareKind.OTHER, ShareKind.of("text/plain"))
        assertEquals(ShareKind.OTHER, ShareKind.of(null))
    }
}
